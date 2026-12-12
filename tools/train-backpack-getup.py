"""Fit a small get-up correction in simulation and evaluate it on reserved falls."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from importlib import import_module
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import numpy as np


triple = import_module('triple-m')
BASE = triple.ROOT / 'python/xgoduck_getup.onnx'
WALK = triple.ROOT / 'python/xgoduck_walk.onnx'
FIT_JOINTS = (1, 2, 3, 4, 5, 6, 8, 10, 11, 12, 13)
MAX_CORRECTION = .24
TRIALS = {
    'fit': (
        ('charging', 30.18, 'right', .75, 2., 12.),
        ('charging', 22., 'right', .68, 2.14, 11.),
        ('guard', None, 'right', .78, 2.08, 12.),
        ('charging', 30.18, 'back', .75, 2.2, 12.),
    ),
    'reserved': (
        ('charging', 44.5, 'right', .83, 2.28, 13.),
        ('charging', 30.18, 'right', .86, 2.5, 10.5),
        ('charging', 30.18, 'back', .69, 2.12, 12.8),
        ('charging', 30.18, 'left', .75, 2.20, 12.),
        ('charging', 30.18, 'front', .77, 2.18, 12.),
        ('guard', None, 'right', .69, 2.32, 11.5),
        ('guard', None, 'back', .82, 2.24, 13.),
        ('guard', None, 'left', .72, 2.18, 12.),
        ('hub', None, 'right', .75, 2.40, 12.),
        ('hub', None, 'back', .78, 2.30, 12.),
        ('stock', None, 'right', .75, 2., 12.),
        ('stock', None, 'back', .75, 2., 12.),
    ),
}
LABELS = {'charging': 'Charging backpack', 'guard': 'Cushioned guard', 'hub': 'Guard with hub', 'stock': 'Stock'}
EXAMPLES = triple.read_json(triple.TOOLS / 'duck-hardware-examples.json')


def make_case(spec):
    layout, mass, side, grip, onset, force = spec
    if layout == 'charging':
        settings = triple.normalize(dict(moves=[], builds=['backpack'], scenarios=['fall-recovery'], pack_g=mass))
        modules = triple.cases_for(settings)[0]['modules']
    elif layout == 'stock':
        modules = []
    else:
        modules = EXAMPLES[{'guard': 'v5_cushioned_guard_30g', 'hub': 'rounded_guard_plus_usb_hub'}[layout]]
    return dict(build=layout, move='walk', modules=modules, grip=grip,
                fault=dict(tip=side, at_s=onset, force_n=force),
                scenario=dict(kind='fall-recovery', variant=side))


class CorrectedSession:
    def __init__(self, session, correction):
        self.session = session
        self.correction = correction
        self.input = session.get_inputs()[0].name

    def run(self, outputs, feed):
        actions, = self.session.run(outputs, feed)
        gravity_y = feed[self.input][:, 4:5]
        gate = np.clip((-gravity_y - np.float32(.30)) * np.float32(1 / .70), 0, 1)
        return [actions + gate * self.correction]


def evaluate(case, correction=None, *, getup_path=BASE):
    sim = triple.setup(case, dict(walk=(WALK, sha256(WALK.read_bytes()).hexdigest()),
                                  getup=(getup_path, sha256(getup_path.read_bytes()).hexdigest())))
    if correction is not None and np.any(correction):
        policy, home, scale, feed = sim.getup
        sim.getup = SimpleNamespace(file=policy.file, session=CorrectedSession(policy.session, correction)), home, scale, feed
    result = triple.run_scenario(sim, case, capture=triple.capture, tilt=triple.tilt,
                                 engage_lock=triple.engage_lock, load_roller=None)
    result.update(mass_g=round(float(sim.model.body_mass.sum()) * 1000, 2),
                  passed=result['failure'] is None and not result['skipped'])
    return result


def score(result):
    metrics = result['scenario_metrics']
    if result['passed']:
        return 12 - .25 * metrics['recovery_s'] + .15 * min(metrics['resumed_forward_m'], 2.)
    if result['skipped']:
        return -5.
    final = result['trace'][-1]['root']
    return min(final[2], .15) * 3 - (final[4] ** 2 + final[5] ** 2)


def fit_candidate(correction):
    results = [evaluate(make_case(spec), correction) for spec in TRIALS['fit']]
    return sum(map(score, results)) - .05 * float(correction @ correction), sum(r['passed'] for r in results)


def train(seed, rounds, population, workers):
    rng = np.random.default_rng(seed)
    best = np.zeros(14, dtype=np.float32)
    fitness, passes = fit_candidate(best)
    history = [dict(round=0, fitness=fitness, passed=passes)]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for step in range(rounds):
            noise = rng.standard_normal((population, len(FIT_JOINTS)))
            guesses = np.zeros((population, 14), dtype=np.float32)
            guesses[:, FIT_JOINTS] = np.clip(best[list(FIT_JOINTS)] + noise * (.16 * .72 ** step),
                                             -MAX_CORRECTION, MAX_CORRECTION)
            for candidate, (value, passed) in zip(guesses, pool.map(fit_candidate, guesses)):
                if value > fitness:
                    best, fitness, passes = candidate.copy(), value, passed
            history.append(dict(round=step + 1, fitness=fitness, passed=passes))
            print(f"Get-up round {step + 1}/{rounds}: {passes}/{len(TRIALS['fit'])} fitting trials", flush=True)
    return best, history


def export_policy(path, correction):
    import onnx
    from onnx import helper, numpy_helper

    model = onnx.load(BASE)
    graph = model.graph
    obs, action = graph.input[0].name, graph.output[0].name
    prefix = 'backpack_getup_'
    raw = prefix + 'base'
    for node in graph.node:
        for names in (node.input, node.output):
            for i, name in enumerate(names):
                if name == action:
                    names[i] = raw
    for value in graph.value_info:
        if value.name == action:
            value.name = raw
    constants = dict(gravity_index=np.array([4], dtype=np.int64), threshold=np.float32(.30),
                     inverse_range=np.float32(1 / .70), cap=np.float32(1), correction=correction)
    graph.initializer.extend(numpy_helper.from_array(np.asarray(value), prefix + name)
                             for name, value in constants.items())
    graph.node.extend([
        helper.make_node('Gather', [obs, prefix + 'gravity_index'], [prefix + 'gy'], axis=1),
        helper.make_node('Neg', [prefix + 'gy'], [prefix + 'side']),
        helper.make_node('Sub', [prefix + 'side', prefix + 'threshold'], [prefix + 'over']),
        helper.make_node('Relu', [prefix + 'over'], [prefix + 'positive']),
        helper.make_node('Mul', [prefix + 'positive', prefix + 'inverse_range'], [prefix + 'ramp']),
        helper.make_node('Min', [prefix + 'ramp', prefix + 'cap'], [prefix + 'gate']),
        helper.make_node('Mul', [prefix + 'gate', prefix + 'correction'], [prefix + 'offset']),
        helper.make_node('Add', [raw, prefix + 'offset'], [action]),
    ])
    metadata = model.metadata_props.add()
    metadata.key, metadata.value = 'backpack_getup_base_sha256', sha256(BASE.read_bytes()).hexdigest()
    onnx.checker.check_model(model)
    onnx.save(model, path)


def replay_pair(job):
    group, index, spec, adapted = job
    case = make_case(spec)
    pair, rows = f'{group}-{index}', []
    for tag, path in (('shipped', BASE), ('adapted', adapted)):
        result = evaluate(case, getup_path=path)
        variant = dict(case, comparison_id=pair, comparison_variant=tag)
        digest = sha256(path.read_bytes()).hexdigest()
        key = sha256(json.dumps([variant, digest], sort_keys=True).encode()).hexdigest()
        label = f"{LABELS[case['build']]} · {case['fault']['tip'].capitalize()} shove · {group} {index + 1} · {tag}"
        rows.append(triple.completed_row(dict(case=variant, key=key, label=label), result))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--rounds', type=int, choices=range(1, 9), default=4)
    parser.add_argument('--population', type=int, choices=range(4, 25), default=12)
    parser.add_argument('--jobs', type=int, choices=range(1, 9), default=4)
    parser.add_argument('--seed', type=int, default=512)
    parser.add_argument('--publish', action='store_true', help='Add the report to the local Duck Lab runner')
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Choose a new output directory.')
    args.out.mkdir(parents=True)
    candidate = (args.out / 'backpack-getup-candidate.onnx').resolve()
    correction, history = train(args.seed, args.rounds, args.population, args.jobs)
    export_policy(candidate, correction)
    jobs = [(group, index, spec, candidate) for group, specs in TRIALS.items()
            for index, spec in enumerate(specs)]
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        pairs = list(pool.map(replay_pair, jobs))
    rows = [row for pair in pairs for row in pair]
    training = dict(seed=args.seed, search=history, population=args.population,
                    weights_rad=correction.tolist(), trials=TRIALS,
                    shipped_sha256=sha256(BASE.read_bytes()).hexdigest(),
                    candidate_sha256=sha256(candidate.read_bytes()).hexdigest(),
                    implementation_sha256={path.name: sha256(path.read_bytes()).hexdigest()
                        for path in (Path(__file__), triple.TOOLS / 'triple_m_scenarios.py', triple.TOOLS / 'triple-m.py')})
    report = dict(schema=triple.REPLAY_SCHEMA, runner=triple.runner_identity(), settings={}, training=training,
                  id=uuid4().hex, created_at=triple.timestamp(), cases=rows,
                  compute=dict(workers=args.jobs, reused=0, ran=len(rows)))
    if args.publish:
        identities = [{k: row[k] for k in ('key', 'label', 'case')} for row in rows]
        plan = dict(report, cases=identities)
        batch = triple.BatchStore.create(triple.CACHE, plan)
        for row in rows:
            batch.save(row)
        batch.save_compute(report['compute'])
        report = batch.report()
    triple.atomic_json(args.out / 'report.json', report)
    print(f"Report {report['id']}", flush=True)
    for group in TRIALS:
        tests = [row for row in rows if row['case']['comparison_id'].startswith(f'{group}-')]
        for variant in ('shipped', 'adapted'):
            outcomes = [row['state'] for row in tests if row['case']['comparison_variant'] == variant]
            print(f"{group} · {variant}: {outcomes.count('passed')}/{len(outcomes)} passed, {outcomes.count('skipped')} skipped")


if __name__ == '__main__':
    main()
