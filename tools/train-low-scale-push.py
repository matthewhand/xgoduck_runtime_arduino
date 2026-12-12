"""Fit carpet and uphill pushes around the low-scale skate controller."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from importlib import import_module
from itertools import product
import json
import math
from pathlib import Path
from statistics import median

import numpy as np


lean = import_module('train-low-scale-lean')
train, triple = lean.train, lean.triple
EVALUATION = lean.EVALUATION
FITTING = {
    'carpet': ((.60, -2), (.74, 0), (.82, 2)),
    'uphill': ((.64, -2), (.78, 0), (.84, 3)),
}
NAMES = ('forward_command_m_s', 'launch_ramp_s', 'pitch_reference_deg', 'head_fraction',
         'hip_pitch_rad', 'knee_pitch_rad', 'ankle_rad', 'toe_out_rad', 'spread_rad', 'cycle_s')
LOW = np.array([.18, 0., -8., 0., -.16, -.16, -.14, -.15, -.19, .65])
HIGH = np.array([.55, .85, 14., .65, .16, .16, .14, .22, .23, 1.50])
STOCK = np.array([.28, 0., 0., 0., 0., 0., 0., 0., 0., 1.])
LEG_JOINTS = (0, 1, 2, 3, 4, 9, 10, 11, 12, 13)


class PushStroke:
    def __init__(self, parameters):
        _, _, self.pitch, self.head, hip, knee, ankle, self.toe, self.spread, self.cycle = parameters
        self.offset = np.array([0., 0., hip, knee, ankle, 0., 0., -hip, -knee, -ankle])

    def __call__(self, sim, policy, command, elapsed):
        blend = min(1., max(0., elapsed / .6))
        pitch, neck, head = self.pitch, lean.PREVIOUS[1], lean.PREVIOUS[2]
        targets = lean.ROLLER(sim, policy, command, pitch_reference_rad=math.radians(pitch * blend),
                              head=[math.radians(neck * self.head * blend),
                                    math.radians(head * self.head * blend), 0., 0.])
        phase = math.tau * elapsed / self.cycle
        toe = self.toe * (.5 - .5 * math.cos(phase))
        spread = self.spread * (.5 - .5 * math.cos(phase - math.pi / 4))
        targets[list(LEG_JOINTS)] += self.offset * blend
        targets[[0, 1, 9, 10]] += np.array([-toe, spread, toe, -spread]) * blend
        return targets


def push(trial, parameters, *, record=False):
    speed, ramp = parameters[:2]
    control = (float(speed), float(ramp), lean.CONTROL[2], lean.CONTROL[3])
    return train.rollout((lean.LAYOUT, *trial), control, actuator=PushStroke(parameters), record=record)


def evaluate(request):
    terrain, parameters = request
    rows = [push((terrain, grip, heading), parameters) for grip, heading in FITTING[terrain]]
    safe = [row['elapsed_s'] == train.skate.DURATION and row['failure'] in (None, 'Moved less than 0.35 m') for row in rows]
    distance = [max(0., row['forward_m']) if valid else 0. for row, valid in zip(rows, safe)]
    return (sum(row['passed'] for row in rows), sum(safe), min(distance), median(distance),
            -max(row['max_side_m'] for row in rows))


def fit(pool, seed, rounds, population, terrain):
    rng = np.random.default_rng(seed)
    direct = [np.array([speed, ramp, *STOCK[2:]]) for speed, ramp in
              product((.22, .28, .34, .42, .52), (0., .55))]
    elite = [(evaluate((terrain, STOCK)), STOCK)]
    history = []
    for step in range(rounds):
        if step == 0:
            near_stock = np.clip(STOCK + rng.normal(0., .22, (population, len(STOCK))) * (HIGH - LOW), LOW, HIGH)
            candidates = [*direct, *near_stock]
        else:
            candidates = [np.clip(elite[index % len(elite)][1] +
                                  rng.normal(0., .21 * .76 ** (step - 1), len(STOCK)) * (HIGH - LOW), LOW, HIGH)
                          for index in range(population)]
        scores = pool.map(evaluate, [(terrain, params) for params in candidates])
        ranked = [*elite, *zip(scores, candidates)]
        elite = sorted(ranked, key=lambda item: item[0], reverse=True)[:4]
        best, _ = elite[0]
        history.append(dict(round=step + 1, clean=best[0], upright_in_lane=best[1],
                            min_m=best[2], median_m=best[3]))
        print(f'{terrain} round {step + 1}: {best[0]}/{len(FITTING[terrain])} clean, {best[3]:.2f} m median', flush=True)
    return elite[0][1], history


def record(mesh, prior, controller, fitted, profile_hash):
    rows = []
    weights = [controller['weights'][key] for key in lean.WEIGHTS]
    for trial, baseline in zip(EVALUATION, prior['cases'][1::2], strict=True):
        terrain, grip, heading = trial
        case = baseline['case']
        if (case['terrain'], case['grip'], case['heading_deg'], case['comparison_variant']) != (*trial, 'after'):
            raise ValueError('The previous comparison does not contain the same eight before-and-after pairs.')
        for stage in ('before', 'after'):
            candidate = fitted.get(terrain) if stage == 'after' else None
            result = (push(trial, candidate, record=True) if candidate is not None
                      else lean.rollout(trial, weights, speed_gate=controller['speed_gate'], record=True))
            if candidate is None:
                # Motor IDs are integers while recording and strings in the saved JSON.
                if json.loads(json.dumps(result['trace'])) != baseline['result']['trace']:
                    raise ValueError(f'Previous skating trace changed for {terrain} at grip {grip}')
                for key in ('passed', 'failure', 'forward_m', 'mean_forward_lean_deg'):
                    if result[key] != baseline['result'][key]:
                        raise ValueError(f'Previous skating trace changed for {terrain} at grip {grip}: {key}')
            result.update(guard_mesh=mesh, guard_finish='clear')
            case = dict(baseline['case'], comparison_variant=stage)
            key = sha256(json.dumps([case, profile_hash, prior['id'],
                                     candidate.tolist() if candidate is not None else None], sort_keys=True).encode()).hexdigest()
            label = baseline['label'].split(' · After', 1)[0] + f' · {stage.capitalize()}'
            if result['mean_forward_lean_deg'] is not None:
                label += f" · {lean.guards.lean_label(result['mean_forward_lean_deg'])}"
            if not triple.valid_result(result):
                raise ValueError(f'Invalid replay for {label}')
            rows.append(triple.completed_row(dict(key=key, case=case, label=label), result))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('design', type=Path)
    parser.add_argument('lean_run', type=Path, help='Previous qualified lean run with controller.json and report.json')
    parser.add_argument('output', type=Path)
    parser.add_argument('--tail-dir', type=Path, default=train.TAIL_DIR)
    parser.add_argument('--jobs', type=int, choices=range(1, 9), default=4)
    parser.add_argument('--rounds', type=int, choices=range(1, 10), default=5)
    parser.add_argument('--seed', type=int, default=425)
    parser.add_argument('--population', type=int, choices=range(8, 49), default=22)
    parser.add_argument('--fitted', type=Path, help='Re-evaluate a saved push controller without fitting again')
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Choose a new output folder')
    path = args.design / 'physics.json'
    profile_hash = sha256(path.read_bytes()).hexdigest()
    profile = triple.read_json(path)
    mesh = triple.read_json(args.design / 'mesh.json')
    saved = triple.read_json(args.lean_run / 'controller.json')
    previous = triple.read_json(args.lean_run / 'report.json')
    if (profile_hash != saved['profile_sha256'] or tuple(saved['control']) != lean.CONTROL
            or tuple(saved['previous_posture']) != lean.PREVIOUS
            or previous['training'].get('weights') != saved['weights']
            or previous['training'].get('speed_gate') != saved['speed_gate']):
        parser.error('The previous report, controller and low-scale CAD must match.')
    args.output.mkdir(parents=True)
    args.tail_dir = args.tail_dir.resolve()
    lean.configure(args.tail_dir, profile)
    if args.fitted:
        saved_push = triple.read_json(args.fitted)
        if saved_push['profile_sha256'] != profile_hash or saved_push['previous_report'] != previous['id']:
            parser.error('The saved push uses a different guard or lean controller.')
        fitted = {terrain: np.array([saved_push['fitted'][terrain][name] for name in NAMES]) for terrain in FITTING}
        if any(not np.all(np.isfinite(p) & (LOW <= p) & (p <= HIGH)) for p in fitted.values()):
            parser.error('The saved push controller has invalid parameters.')
        seed, history = saved_push['seed'], saved_push['history']
    else:
        fitted, history = {}, {}
        seed = args.seed
        with ProcessPoolExecutor(max_workers=args.jobs, initializer=lean.configure,
                                 initargs=(args.tail_dir, profile)) as pool:
            for offset, terrain in enumerate(FITTING):
                fitted[terrain], history[terrain] = fit(pool, seed + offset, args.rounds, args.population, terrain)
    settings = dict(seed=seed, fitting_cases=FITTING, evaluation_cases=EVALUATION,
                    previous_report=previous['id'], profile_sha256=profile_hash,
                    fitted={t: dict(zip(NAMES, p.tolist())) for t, p in fitted.items()}, history=history)
    triple.atomic_json(args.output / 'controller.json', settings)
    rows = record(mesh, previous, saved, fitted, profile_hash)
    compute = dict(workers=1, reused=0, ran=len(rows))
    report = dict(schema=triple.REPLAY_SCHEMA, runner=triple.runner_identity(), settings={}, cases=rows,
                  created_at=triple.timestamp(), training=settings, compute=compute)
    if args.publish:
        identities = [{key: row[key] for key in ('key', 'case', 'label')} for row in rows]
        batch = triple.BatchStore.create(triple.CACHE, dict(report, cases=identities))
        for row in rows:
            batch.save(row)
        batch.save_compute(compute)
        report = batch.report()
    triple.atomic_json(args.output / 'report.json', report)
    print(f"Replay {report.get('id', 'saved locally')}", lean.score_pairs(rows), flush=True)


if __name__ == '__main__':
    main()
