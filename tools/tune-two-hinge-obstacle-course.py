"""Tune threshold approach on Level 1, then qualify on unseen starts."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from importlib import import_module
from itertools import product
import json
from pathlib import Path
from statistics import mean

import skate_threshold_step as stepper


matrix = import_module('check-backpack-obstacle-matrix')
obstacle, rise, triple = matrix.obstacle, matrix.rise, matrix.triple
BUILD = 'tail-2-bare'
FIT_SEED = 14027
SELECTION_SEED = 23101
FRESH_SEED = 27611
REFINEMENT_SEED = 38917
KNEE_REFINEMENT_SEED = 44263
BASELINE = (1., 1.)
GRID = (BASELINE, *((speed, pitch) for speed, pitch in product((.74, .88, 1., 1.16), (.62, .80, 1.))
                     if (speed, pitch) != BASELINE))


def smooth(value):
    x = min(1., max(0., value))
    return x*x*(3.-2.*x)


def threshold_adjustment(candidate, level):
    speed_scale, lean_scale, *lift = candidate
    toe_lift, knee_lift = (*lift, 0., 0.)[:2]
    centres = (obstacle.HIGH_THRESHOLD_X, obstacle.EXIT_THRESHOLD_X) if level == 2 else (obstacle.HIGH_THRESHOLD_X,)

    def adjust(x, speed):
        # The front skate is ahead of the trunk. Ease in before wheel contact
        # and restore cruise after the rear skate has cleared.
        weight = max(smooth((x-(centre-.34))/.15)*smooth(((centre+.15)-x)/.12) for centre in centres)
        ankle = max(smooth((x-(centre-.32))/.15)*smooth(((centre+.10)-x)/.12) for centre in centres)
        return speed*(1. + weight*(speed_scale-1.)), 1. + weight*(lean_scale-1.), toe_lift*ankle, knee_lift*ankle

    return adjust


def run(trial, candidate, level=1, *, record=True):
    paths = matrix.JOBS['paths']
    attachment, mesh = matrix.get_model(matrix.LAYOUTS[BUILD], paths[0], paths[2])
    step = stepper.SkateStep(candidate, level) if isinstance(candidate, stepper.StepSettings) else None
    adjustment = threshold_adjustment(candidate, level) if step is None and candidate != BASELINE else None
    result = obstacle.run_drop(trial, paths, matrix.JOBS['controllers'], matrix.JOBS['retry'], level=level,
                               attachment=attachment, guard_mesh=mesh,
                               skate_adjustment=adjustment, skate_step=step, record=record)
    if (record and not triple.valid_result(result)) or result['skate']['terrain']['tail_hinges'] != 2:
        raise ValueError('Invalid two-hinge replay.')
    return result


def score(trial, candidate):
    result = run(trial, candidate, record=False)
    metrics = result['scenario_metrics']
    quality = (result['passed'], len(metrics.get('course_milestones', {})),
               -abs((result.get('mean_forward_lean_deg') or 0.) - 12.5), metrics.get('course_distance_m', 0.))
    if isinstance(candidate, stepper.StepSettings):
        staggered = step_clean(result, 1)
        return staggered, *quality
    return quality


def rank(pool, candidates, trials):
    jobs = {candidate: [pool.submit(score, trial, candidate) for trial in trials] for candidate in candidates}
    scores = {candidate: tuple(map(mean, zip(*(job.result() for job in runs)))) for candidate, runs in jobs.items()}
    for candidate, value in sorted(scores.items(), key=lambda item: item[1], reverse=True):
        print(f'{candidate}: {value[0]*len(trials):.0f}/{len(trials)} clean', flush=True)
    return scores


def pairing(pool, inputs, selected, level, suite, source, previous=None, *, baseline=BASELINE):
    jobs = []
    for index, trial in inputs:
        for name, candidate in (('before', baseline), ('tuned', selected)):
            saved = previous and name == 'before'
            job = None if saved else pool.submit(run, trial, candidate, level)
            jobs.append((index, trial, name, candidate, job))
    rows = []
    for index, trial, name, candidate, job in jobs:
        height, grip, lateral, yaw = trial
        result = previous[index] if job is None else job.result()
        case = dict(build=BUILD, move='skate', modules=[], fault={}, terrain='ledge',
                    grip=grip, drop_m=height, start_offset_m=lateral, start_heading_deg=yaw,
                    trial_index=index, suite=suite, course_level=level, tail_hinges=2,
                    comparison_id=f'{suite}-{index}', comparison_variant=name,
                    scenario=dict(kind='skate-getup', variant='ledge'))
        key = sha256(json.dumps([case, candidate, source], sort_keys=True).encode()).hexdigest()
        variant = 'step-over' if name == 'tuned' and isinstance(selected, stepper.StepSettings) else name
        label = f'Level {level} · Start {index} · {variant}'
        rows.append(triple.completed_row(dict(case=case, key=key, label=label), result))
        lean = result.get('mean_forward_lean_deg')
        print(f'{suite} · {label}: {result["outcome"]}, lean {lean:.2f}°' if lean is not None
              else f'{suite} · {label}: {result["outcome"]}', flush=True)
    return rows


def clean_count(rows, variant):
    return sum(row['state'] == 'passed' and row['case']['comparison_variant'] == variant for row in rows)


def recorded_start(case):
    return tuple(case[name] for name in ('drop_m', 'grip', 'start_offset_m', 'start_heading_deg'))


def step_clean(result, level):
    crossings = result['scenario_metrics'].get('skate_steps', [])
    return result['passed'] and len(crossings) == level and all(bar['staggered'] for bar in crossings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('design', type=Path)
    parser.add_argument('lean_controller', type=Path)
    parser.add_argument('reference', type=Path)
    parser.add_argument('retry_report', type=Path)
    parser.add_argument('matrix_report', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--tail-dir', type=Path, default=rise.train.TAIL_DIR)
    parser.add_argument('--jobs', type=int, default=6, choices=range(1, 9))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--refine', type=Path, help='Refine a failed qualification with ankle or knee lift.')
    mode.add_argument('--step-over', type=Path, help='Compare staggered skating to the ankle-lift report.')
    parser.add_argument('--step-feedback', type=Path, help='Use a previous step-over run to fit an axle-triggered transfer.')
    args = parser.parse_args()
    if args.step_feedback and not args.step_over:
        parser.error('--step-feedback requires --step-over')
    original, repair, report = map(triple.read_json, (args.reference, args.retry_report, args.matrix_report))
    if repair['training']['reference'] != original['id'] or report['training']['retry_report'] != repair['id']:
        raise ValueError('The reference, retry and obstacle matrix must match.')
    batch = triple.BatchStore(triple.CACHE, report['id'])
    misses, previous = [], {}
    for row in report['cases']:
        case = row['case']
        if case['build'] == BUILD and row['state'] == 'failed':
            index = case['trial_index']
            trial = recorded_start(case)
            misses.append((index, trial))
            previous[index] = batch.case(row['key'])['result']
    if not misses:
        raise ValueError('The source matrix has no two-hinge misses to compare.')
    paths = args.design, args.lean_controller, args.tail_dir
    digests = {**report['training']['source_sha256'],
               **{str(path): sha256(path.read_bytes()).hexdigest() for path in (
                   Path(__file__), Path(obstacle.__file__), Path(rise.__file__), Path(rise.lean.__file__),
                   args.matrix_report, args.lean_controller)}}
    candidates = GRID
    seeds = dict(fit_seed=FIT_SEED, selection_seed=SELECTION_SEED, fresh_seed=FRESH_SEED)
    fit_starts = [trial for _, trial in misses] + obstacle.qualification_starts(FIT_SEED, 1)[::3]
    selection_starts = obstacle.qualification_starts(SELECTION_SEED, 1)
    finalists_to_check = 4
    baseline = BASELINE
    if args.refine:
        first = triple.read_json(args.refine)
        if first['training']['reference'] != report['id'] or first['training']['qualifications'][0]['passed']:
            raise ValueError('Refine a failed qualification of the same two-hinge model.')
        prior = tuple(first['training']['selected'])
        if first['training']['fresh_seed'] == FRESH_SEED:
            candidates = (prior, (*prior[:2], .10), (*prior[:2], .20), (*prior[:2], .30),
                          (1., .80, .20), (1.16, 1., .20), (1.22, .48, .24), (1.06, .48, .32))
            selection_seed, fresh_seed = 24109, REFINEMENT_SEED
            original_fits = [misses[0][1]]
        elif first['training']['fresh_seed'] == REFINEMENT_SEED:
            speed, pitch, *toe = prior
            approach = (speed, pitch, toe[0] if toe else 0.)
            candidates = (prior, (*approach, .06), (*approach, .12),
                          (1.16, .62, .12, .10), (1.22, .50, .12, .08),
                          (1.18, .35, .20, .06), (1.32, .35, .12, .08), (1.22, .50, .25, .08))
            selection_seed, fresh_seed = 32143, KNEE_REFINEMENT_SEED
            original_fits = [trial for _, trial in misses[:2]]
        else:
            raise ValueError('The knee refinement is the last configured search.')
        used = [row for row in first['cases'] if row['case']['suite'] == 'fresh-level-1'
                and row['case']['comparison_variant'] == 'tuned']
        failed = [recorded_start(row['case']) for row in used if row['state'] == 'failed']
        passed = [recorded_start(row['case']) for row in used if row['state'] == 'passed']
        fit_starts = [*original_fits, *failed, *passed[:2]]
        seeds = dict(previous_report=first['id'], selection_seed=selection_seed, fresh_seed=fresh_seed)
        selection_starts = obstacle.qualification_starts(selection_seed, 1)[::2]
        finalists_to_check = 3
        digests[str(args.refine)] = sha256(args.refine.read_bytes()).hexdigest()
    if args.step_over:
        ankle_report = triple.read_json(args.step_over)
        if (ankle_report['training']['reference'] != report['id']
                or ankle_report['training']['fresh_seed'] != REFINEMENT_SEED):
            raise ValueError('Step over must use the matching ankle-lift report.')
        baseline = tuple(ankle_report['training']['selected'])
        saved = triple.BatchStore(triple.CACHE, ankle_report['id'])
        rows = [row for row in ankle_report['cases'] if row['case']['suite'] == 'original-misses'
                and row['case']['comparison_variant'] == 'tuned' and row['state'] == 'failed']
        misses = [(row['case']['trial_index'], recorded_start(row['case'])) for row in rows]
        previous = {row['case']['trial_index']: saved.case(row['key'])['result'] for row in rows}
        selection_seed, fresh_seed = 60731, 63397
        seeds = dict(previous_report=ankle_report['id'], selection_seed=selection_seed, fresh_seed=fresh_seed)
        known = [recorded_start(row['case']) for row in ankle_report['cases'] if row['case']['suite'] == 'fresh-level-1'
                 and row['case']['comparison_variant'] == 'tuned']
        fit_starts = [trial for _, trial in misses] + known[::3]
        selection_starts = obstacle.qualification_starts(selection_seed, 1)[::2]
        finalists_to_check = 3
        candidates = tuple(stepper.StepSettings(*settings) for settings in (
            (1.15, .70, .28, .48, 0., .10), (1.15, .70, .42, .60, 0., .10),
            (1.24, .65, .42, .75, 0., .18), (1.20, .90, .45, .55, 0., .22),
            (1.24, .65, .50, .72, .024, .14), (1.24, .65, .40, .68, -.024, .14),
            (1.30, 1., .36, .58, .018, 0.), (1.27, .65, .52, .82, -.018, .25),
            (1.12, .80, .38, .36, .024, .12), (1.25, .50, .50, .50, .036, .15),
        ))
        for path in (args.step_over, Path(stepper.__file__)):
            digests[str(path)] = sha256(path.read_bytes()).hexdigest()
        if args.step_feedback:
            prior = triple.read_json(args.step_feedback)
            if (prior['training'].get('previous_report') != ankle_report['id']
                    or prior['training'].get('fresh_seed') != fresh_seed):
                raise ValueError('Use the matching position-timed step-over report.')
            selection_seed, fresh_seed = 67619, 71917
            seeds.update(selection_seed=selection_seed, fresh_seed=fresh_seed, earlier_step_report=prior['id'])
            selection_starts = obstacle.qualification_starts(selection_seed, 1)[::2]
            known = [recorded_start(row['case']) for row in prior['cases'] if row['case']['suite'] == 'fresh-level-1'
                     and row['case']['comparison_variant'] == 'tuned']
            fit_starts = [trial for _, trial in misses] + known[::3]
            candidates = tuple(stepper.StepSettings(speed, pitch, split, fold, transfer, support, True, toe)
                               for speed, pitch, split, fold, transfer, support, toe in (
                (1.16, .62, .25, .18, .002, .12, .20), (1.20, .68, .33, .26, .008, .17, .20),
                (1.25, .65, .42, .32, .004, .15, .13), (1.25, .75, .43, .40, .008, .18, .14),
                (1.30, .58, .48, .43, .002, .16, .19), (1.16, .82, .48, .32, .004, .20, .17),
                (1.18, .92, .39, .26, .006, 0., .19), (1.29, .88, .52, .25, .002, .13, .20),
                (1.12, .70, .42, .42, .006, .18, .12), (1.26, .60, .36, .30, .004, .27, .18),
            ))
            digests[str(args.step_feedback)] = sha256(args.step_feedback.read_bytes()).hexdigest()
    gate = []
    with ProcessPoolExecutor(max_workers=args.jobs, initializer=matrix.initialize,
                             initargs=(paths, original['training']['selected'], repair['training']['retry'])) as pool:
        fit = rank(pool, candidates, fit_starts)
        finalists = sorted(fit, key=fit.get, reverse=True)[:finalists_to_check]
        selection = rank(pool, finalists, selection_starts)
        winner = max(selection, key=lambda candidate: (selection[candidate], fit[candidate]))
        print(f'Frozen threshold tune: {winner}', flush=True)
        rows = pairing(pool, misses, winner, 1, 'original-misses', digests, previous, baseline=baseline)
        for level in (1, 2):
            fresh = pairing(pool, enumerate(obstacle.qualification_starts(seeds['fresh_seed'], level), 1),
                            winner, level, f'fresh-level-{level}', digests, baseline=baseline)
            rows.extend(fresh)
            clean = clean_count(fresh, 'tuned')
            staggered = sum(step_clean(row['result'], level) for row in fresh
                            if row['case']['comparison_variant'] == 'tuned') if args.step_over else None
            qualified = clean if staggered is None else staggered
            gate.append(dict(level=level, before=clean_count(fresh, 'before'), clean=clean, staggered=staggered,
                             total=obstacle.QUALIFICATION_TRIALS, passed=qualified >= obstacle.PROMOTION_PASSES))
            print(f'Fresh Level {level}: {clean}/{obstacle.QUALIFICATION_TRIALS} clean with the tune, '
                  f'{staggered} clean staggered' if args.step_over else
                  f'Fresh Level {level}: {clean}/{obstacle.QUALIFICATION_TRIALS} clean with the tune', flush=True)
            if not gate[-1]['passed']:
                break
    rise.wave.audit.publish(rows, digests, args.output, args.jobs,
                            dict(reference=report['id'], **seeds, selected=winner, qualifications=gate,
                                 method='step-over' if args.step_over else 'threshold-trim',
                                 promotion_passes=obstacle.PROMOTION_PASSES, minimum_lean_deg=rise.PASS_LEAN,
                                 physics_step_s=rise.SLOT/rise.SUBSTEPS, stop_solref=rise.STOP_SOLREF,
                                 stop_solimp=rise.STOP_SOLIMP, stop_max_overrun_deg=rise.STOP_MAX_OVERRUN_DEG))


if __name__ == '__main__':
    main()
