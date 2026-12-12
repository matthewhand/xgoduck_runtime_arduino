"""Fit a back-fall bracing retry and replay the original qualification set."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from importlib import import_module
import json
from pathlib import Path

import numpy as np


rise = import_module('train-tail-skate-getup')
triple = rise.triple
STALL = ('back', 89., .73, -5.)
LIMITS = np.array([.3, .6, 1.4, 1.4, 1.1, 2., 1.5, 2.2, .75, .3, .6, 1.4, 1.4, 1.1])


def fit_task(controller, retry):
    result = rise.rollout(STALL, controller, retry=retry)
    return rise.rank(result)


def fit(pool, controller, seed):
    random = np.random.default_rng(seed)
    origin = np.array(controller[:14])
    candidates = [np.zeros(14), -origin, *np.linspace(0., 1., 5)[1:-1, None] * origin]
    for center in (np.zeros(14), -origin, origin):
        candidates.extend(np.clip(center + random.normal(0., .62, (12, 14))*LIMITS, -LIMITS, LIMITS))
    jobs = [pool.submit(fit_task, controller, values) for values in candidates]
    scored = [(job.result(), candidate) for job, candidate in zip(jobs, candidates)]
    winning = max(scored, key=lambda item: item[0])
    print(f'Fitted retries: {sum(score[0] for score, _ in scored):.0f}/{len(scored)} pass the 89° case.',
          flush=True)
    return winning[1].tolist()


def run_regression(pool, old, controllers, retry):
    jobs = []
    for row in old['cases']:
        case = row['case']
        if case['suite'] != 'reserved' or case['comparison_variant'] != 'tuned':
            continue
        side = case['scenario']['variant']
        trial = side, case['fall_angle_deg'], case['grip'], case['tail_bend_deg']
        job = pool.submit(rise.rollout, trial, controllers[side], retry=retry if side == 'back' else None,
                          record=True)
        jobs.append((row, trial, job))
    return [(row, trial, job.result()) for row, trial, job in jobs]


def paired_rows(regression, old_batch, source, retry):
    for old, trial, result in regression:
        case = old['case']
        label = old['label'].removesuffix(' · tuned')
        baseline = old_batch.case(old['key'])['result']
        if not triple.valid_result(result):
            raise ValueError(f'Invalid recovery recording for {label}.')
        # The repaired case is part of this tuning iteration. Keep the 27
        # other inputs intact as the regression set.
        suite = 'retry-89' if trial == STALL else 'reserved'
        for tag, recording in (('before', baseline), ('retry', result)):
            identity = dict(case, comparison_variant=tag, suite=suite)
            key = sha256(json.dumps([identity, source, retry], sort_keys=True).encode()).hexdigest()
            yield triple.completed_row(dict(case=identity, key=key, label=f'{label} · {tag}'), recording)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('design', type=Path)
    parser.add_argument('lean_controller', type=Path)
    parser.add_argument('reference', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--tail-dir', type=Path, default=rise.train.TAIL_DIR)
    parser.add_argument('--seed', type=int, default=89)
    parser.add_argument('--jobs', type=int, choices=range(1, 9), default=4)
    args = parser.parse_args()
    old = triple.read_json(args.reference)
    params = old['training']
    expected = (list(rise.STOP_SOLREF), list(rise.STOP_SOLIMP), rise.SLOT / rise.SUBSTEPS, rise.STOP_MAX_OVERRUN_DEG)
    stored = tuple(params[key] for key in ('stop_solref', 'stop_solimp', 'physics_step_s', 'stop_max_overrun_deg'))
    if expected != stored:
        raise ValueError('The reference used different hinge stops or physics resolution.')
    old_batch = triple.BatchStore(triple.CACHE, old['id'])
    controllers = params['selected']
    paths = args.design, args.lean_controller, args.tail_dir
    sources = {**params['source_sha256'], **{str(path): sha256(path.read_bytes()).hexdigest()
               for path in (Path(__file__), Path(rise.__file__), args.reference)}}
    with ProcessPoolExecutor(max_workers=args.jobs, initializer=rise.prepare, initargs=paths) as pool:
        retry = fit(pool, controllers['back'], args.seed)
        regression = run_regression(pool, old, controllers, retry)
    rows = list(paired_rows(regression, old_batch, sources, retry))
    for row in rows[1::2]:
        result = row['result']
        status = 'Retry ran' if any(event['id'] == 'recovery-retry' for event in result['events']) else 'First attempt'
        print(row['label'], result['outcome'], status, result['scenario_metrics']['recovery_s'],
              round(result['forward_m'], 2), result['mean_forward_lean_deg'], flush=True)
    rise.wave.audit.publish(rows, sources, args.output, args.jobs,
                            dict(reference=old['id'], seed=args.seed, retry=retry, tuned_case=STALL,
                                 physics_step_s=expected[2], stop_solref=expected[0], stop_solimp=expected[1],
                                 stop_max_overrun_deg=expected[3]))


if __name__ == '__main__':
    main()
