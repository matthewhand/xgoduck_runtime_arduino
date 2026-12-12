"""Fit and replay a bounded skating lean with the V5 low-scale cover."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from importlib import import_module
from itertools import product
import json
import math
from pathlib import Path
import runpy
from statistics import median
import sys

import numpy as np


guards = import_module('check-tail-guards')
train, triple = guards.train, guards.triple
CONTROL, PREVIOUS = guards.LOW_SCALE_SKATE
LAYOUT = 'low-scales'
FIT = (
    ('flat', .72, 1), ('flat', .86, -1), ('tiles-450', .75, -2),
    ('cross-left', .71, -1), ('cross-right', .85, 1), ('downhill', .72, 1),
)
EVALUATION = tuple(row[1:] for row in train.RESERVED)
DOWNHILL_FIT = (('downhill', .74, -1), ('downhill', .86, 2), ('downhill', .87, -4))
WEIGHTS = ('extra_pitch_deg', 'hip_offset_rad', 'knee_offset_rad', 'ankle_offset_rad',
           'roll_backoff', 'steering_backoff', 'start_s')
LOW = np.array([0., -.115, -.115, -.10, 0., 0., .6])
HIGH = np.array([16., .115, .115, .10, 8., 4., 2.1])
UNCHANGED = np.array([0., 0., 0., 0., 0., 0., .6])
ROLLER = train.skate.roller_target


def configure(tail, profile, *, wave_hinges=()):
    sys.path.insert(0, str(tail))
    sys.path.insert(0, str(tail.parent / 'v5-slide-on-backpack/removable-rails'))
    from receiver_physics import exchange_installed_rails

    check = runpy.run_path(str(tail / 'roll-shoe-cover/check-cover.py'))
    shape = runpy.run_path(str(tail / 'recovery-shapes.py'))
    return guards.register(LAYOUT, profile, check, shape, exchange_installed_rails, wave_hinges=wave_hinges)


class ForwardLean:
    def __init__(self, weights, speed_gate, *, head_bias_deg=(0., 0.)):
        self.pitch, hip, knee, ankle, self.roll, self.steering, self.start = map(float, weights)
        self.trim = np.zeros(14)
        self.trim[[2, 3, 4, 11, 12, 13]] = [hip, knee, ankle, -hip, -knee, -ankle]
        self.speed_gate = speed_gate
        self.speed = 0.
        self.armed = None
        self.head_bias_deg = head_bias_deg

    def __call__(self, sim, policy, command, time, *, lean_scale=1.):
        previous_gain = min(1., max(0., (time - .6) / 1.4))
        start = self.start
        if self.speed_gate:
            check_at, limit = self.speed_gate
            start = max(start, check_at)
            if self.armed is None:
                self.speed += .18 * (float(sim.data.qvel[sim.root_dof]) - self.speed)
                if time >= check_at:
                    self.armed = self.speed < limit
        gain = min(1., max(0., (time - start) / 1.4))
        if self.speed_gate and not self.armed:
            gain = 0.
        w, x, y, z = sim.data.qpos[sim.root + 3:sim.root + 7]
        roll_load = max(0., abs(2 * (w*x + y*z)) - .04)
        steering_load = max(0., abs(command[2]) - .08)
        reserve = 1. / (1. + self.roll * roll_load + self.steering * steering_load)
        blend = gain * reserve
        pitch, neck, head = PREVIOUS
        if any(self.head_bias_deg):
            # Compensate only once the robot is actually moving forward.
            forward = float(sim.data.qvel[sim.root_dof:sim.root_dof+2] @ sim.data.xmat[sim.trunk, [0, 3]])
            speed = min(1., max(0., (forward - .25) / .25))
            bias = speed*speed*(3. - 2.*speed)
            neck += self.head_bias_deg[0] * bias
            head += self.head_bias_deg[1] * bias
        targets = ROLLER(sim, policy, command,
                         pitch_reference_rad=math.radians((pitch * previous_gain + self.pitch * blend) * lean_scale),
                         head=[math.radians(neck * previous_gain), math.radians(head * previous_gain), 0., 0.])
        return targets + self.trim * blend


def rollout(trial, weights=None, *, record=False, speed_gate=None):
    actuator = ForwardLean(weights, speed_gate) if weights is not None else None
    result = train.rollout((LAYOUT, *trial), CONTROL, posture=PREVIOUS, actuator=actuator, record=record)
    if speed_gate:
        result['lean_armed'] = actuator.armed
    return result


def fitness(weights):
    results = [rollout(trial, weights) for trial in FIT]
    clean = [row for row in results if row['passed'] and row['forward_m'] >= 1.]
    lean = median([row['mean_forward_lean_deg'] for row in clean]) if clean else -90.
    speed = median([row['average_m_s'] for row in clean]) if clean else 0.
    return len(clean), lean, speed


def fit(pool, seed, rounds, population):
    rng = np.random.default_rng(seed)
    best = UNCHANGED.copy()
    best_rank = fitness(best)
    history = []
    for step in range(rounds):
        if step == 0:
            samples = rng.uniform(LOW, HIGH, (population, len(LOW)))
            samples[:3] = [[6, 0, 0, 0, 3, 2, 1.], [10, 0, 0, 0, 5, 3, 1.3],
                           [14, 0, 0, 0, 7, 4, 1.6]]
        else:
            samples = np.clip(best + rng.normal(0., .26 * .71**(step - 1), (population, len(LOW))) * (HIGH - LOW),
                              LOW, HIGH)
        for weights, rank in zip(samples, pool.map(fitness, samples)):
            if rank > best_rank:
                best, best_rank = weights.copy(), rank
        history.append(dict(step=step + 1, clean=best_rank[0], lean_deg=best_rank[1], speed_m_s=best_rank[2]))
        print(f"Round {step + 1}: {best_rank[0]}/{len(FIT)} clean, {best_rank[1]:.2f}° median lean", flush=True)
    return best, history


def score_gate(job):
    weights, gate = job
    normal = [rollout(trial, weights, speed_gate=gate) for trial in FIT]
    downhill = [rollout(trial, weights, speed_gate=gate) for trial in DOWNHILL_FIT]
    clean = [row for row in normal if row['passed'] and row['forward_m'] >= 1.]
    down_clean = [row for row in downhill if row['passed'] and row['forward_m'] >= 1.]
    lean = median([row['mean_forward_lean_deg'] for row in clean]) if clean else -90.
    down_backoff = sum(row.get('lean_armed') is False for row in downhill)
    return len(clean), len(down_clean), lean, down_backoff


def fit_speed_gate(pool, weights):
    gates = [None, *product((.96, 1.14, 1.32), (.40, .44, .47, .50, .53))]
    ranks = list(pool.map(score_gate, [(weights, gate) for gate in gates]))
    fit_min = max(1, ranks[0][0] - 1)
    eligible = [(gate, score) for gate, score in zip(gates, ranks)
                if score[0] >= fit_min and score[2] >= .65 * ranks[0][2]]
    gate = max(eligible or [(None, ranks[0])],
               key=lambda row: (sum(row[1][:2]), row[1][1], row[1][3], row[1][2]))[0]
    print(f"Speed-gate fit: {gate}", flush=True)
    return gate, [dict(gate=value, fit_clean=rank[0], downhill_clean=rank[1], lean_deg=rank[2], downhill_backoff=rank[3])
                  for value, rank in zip(gates, ranks)]


def score_pairs(rows):
    before, after = rows[::2], rows[1::2]
    shared = [(a['result'], b['result']) for a, b in zip(before, after) if a['state'] == b['state'] == 'passed']
    return dict(before_clean=sum(row['state'] == 'passed' for row in before),
                after_clean=sum(row['state'] == 'passed' for row in after), matched_clean=len(shared),
                median_before_deg=median([a['mean_forward_lean_deg'] for a, _ in shared]) if shared else None,
                median_after_deg=median([b['mean_forward_lean_deg'] for _, b in shared]) if shared else None)


def build_report(output, mesh, weights, training, publish):
    rows = []
    for index, trial in enumerate(EVALUATION):
        terrain, grip, heading = trial
        name = train.skate.TERRAINS.get(terrain, {}).get('label', 'Flat · low grip' if index == 0 else 'Flat · high grip')
        for variant, parameters in (('before', None), ('after', weights)):
            speed_gate = training['speed_gate'] if variant == 'after' else None
            result = rollout(trial, parameters, record=True, speed_gate=speed_gate)
            result.update(guard_mesh=mesh, guard_finish='clear')
            case = dict(build=LAYOUT, move='skate', modules=[], grip=grip, fault={}, terrain=terrain, heading_deg=heading,
                        comparison_id=f'surface-{index + 1}', comparison_variant=variant)
            identity = [case, training['profile_sha256'], None if parameters is None else parameters.tolist(), speed_gate]
            key = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
            lean = result['mean_forward_lean_deg']
            label = f"{name} · {variant.capitalize()}" + (f" · {guards.lean_label(lean)}" if lean is not None else '')
            if not triple.valid_result(result):
                raise ValueError(f'Invalid recording for {label}')
            rows.append(triple.completed_row(dict(key=key, case=case, label=label), result))
    report = dict(schema=triple.REPLAY_SCHEMA, runner=triple.runner_identity(), settings={}, cases=rows,
                  created_at=triple.timestamp(), training=dict(training, comparison=score_pairs(rows)))
    if publish:
        identities = [{key: row[key] for key in ('key', 'case', 'label')} for row in rows]
        batch = triple.BatchStore.create(triple.CACHE, dict(report, cases=identities))
        for row in rows:
            batch.save(row)
        batch.save_compute(dict(workers=1, reused=0, ran=len(rows)))
        report = batch.report()
    triple.atomic_json(output / 'report.json', report)
    print(f"Replay {report.get('id', 'saved locally')}", report['training']['comparison'], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('design', type=Path, help='Low-scale export folder with physics.json and mesh.json')
    parser.add_argument('output', type=Path)
    parser.add_argument('--tail-dir', type=Path, default=train.TAIL_DIR)
    parser.add_argument('--jobs', type=int, choices=range(1, 9), default=4)
    parser.add_argument('--rounds', type=int, choices=range(1, 9), default=4)
    parser.add_argument('--population', type=int, choices=range(4, 49), default=20)
    parser.add_argument('--seed', type=int, default=512)
    parser.add_argument('--refine', type=Path, help='Start the speed-gate fit from a saved lean controller')
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Choose a new output folder')
    args.output.mkdir(parents=True)
    path = args.design / 'physics.json'
    profile = triple.read_json(path)
    mesh = triple.read_json(args.design / 'mesh.json')
    tail = args.tail_dir.resolve()
    configure(tail, profile)
    profile_hash = sha256(path.read_bytes()).hexdigest()
    with ProcessPoolExecutor(max_workers=args.jobs, initializer=configure, initargs=(tail, profile)) as pool:
        if args.refine:
            saved = triple.read_json(args.refine)
            if saved['profile_sha256'] != profile_hash:
                parser.error('The saved controller was fitted to a different guard.')
            weights = np.array([saved['weights'][key] for key in WEIGHTS], dtype=float)
            if not (np.isfinite(weights).all() and np.all(LOW <= weights) and np.all(weights <= HIGH)):
                parser.error('The saved controller has invalid weights.')
            seed, population, history = saved['seed'], saved['population'], saved['history']
        else:
            weights, history = fit(pool, args.seed, args.rounds, args.population)
            seed, population = args.seed, args.population
        gate, gate_history = fit_speed_gate(pool, weights)
    policy = triple.ROOT / 'python/xgoduck_roller.onnx'
    training = dict(seed=seed, control=CONTROL, previous_posture=PREVIOUS, population=population,
                    fitting_cases=FIT, evaluation_cases=EVALUATION, history=history,
                    downhill_fitting_cases=DOWNHILL_FIT, speed_gate=gate, speed_gate_history=gate_history,
                    weights=dict(zip(WEIGHTS, weights.tolist())), profile_sha256=profile_hash,
                    roller_policy_sha256=sha256(policy.read_bytes()).hexdigest())
    triple.atomic_json(args.output / 'controller.json', training)
    build_report(args.output, mesh, weights, training, args.publish)


if __name__ == '__main__':
    main()
