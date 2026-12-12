"""Audit terrain selection and forward lean with the saved mixed-course controller."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from importlib import import_module
from itertools import product
import json
import math
from pathlib import Path
from statistics import mean


mixed = import_module('check-mixed-skate-course')
lean, train, triple = mixed.lean, mixed.train, mixed.triple
CARPETS = {
    'Purple': mixed.COLORS['carpet'],
    'Charcoal': (.08, .09, .10),
    'Rust': (.49, .16, .09),
    'Ivory': (.72, .69, .58),
}
MINIMUM_LEAN = 10.
INTERIOR_M = (.18, .26)
CARPET_ENTRY_M = .08
STREAK_S = .16
CONTROLLER = None


def configure(design, lean_path, push_path, tail_dir):
    global CONTROLLER
    saved_lean, saved_push = [triple.read_json(path) for path in (lean_path, push_path)]
    profile_path = design / 'physics.json'
    if any(saved['profile_sha256'] != sha256(profile_path.read_bytes()).hexdigest()
           for saved in (saved_lean, saved_push)):
        raise ValueError('The controllers must match the low-scale guard.')
    lean.configure(tail_dir.resolve(), triple.read_json(profile_path))
    weights = [saved_lean['weights'][key] for key in lean.WEIGHTS]
    fitted = {kind: [saved_push['fitted'][kind][key] for key in mixed.push.NAMES]
              for kind in mixed.push.FITTING}
    CONTROLLER = triple.read_json(design / 'mesh.json'), weights, saved_lean['speed_gate'], fitted


def part_name(part):
    if 'tile_m' in part:
        return 'Dark tiles'
    if part['kind'] == 'carpet':
        return f"{part['carpet_name']} carpet"
    if part['grade_deg']:
        return f"{abs(part['grade_deg']):g}° {part['kind']}"
    return 'Flat'


def pitch(frame):
    w, x, y, z = frame['root'][3:]
    return math.degrees(math.asin(max(-1., min(1., 2*(w*y - x*z)))))


def audit(result, course):
    selections, flat_lean, diagnostics = [], {}, []
    for index, part in enumerate(course):
        start, end = part['from_x'], part['to_x']
        expected = part['kind']
        # The reflectance probes are forward of the trunk, including on an entry stall.
        entry = CARPET_ENTRY_M if expected == 'carpet' else INTERIOR_M[0]
        interior = [frame for frame in result['trace']
                    if start + entry <= frame['root'][0] <= end - INTERIOR_M[1]]
        if not interior or interior[-1]['time_s'] - interior[0]['time_s'] < STREAK_S - .001:
            continue
        name = part_name(part)
        selection = dict(segment=index+1, terrain=name, expected=expected, miss=None)
        streak = []
        for frame in interior:
            chosen = frame['detected']
            if chosen == expected:
                streak.clear()
                continue
            if streak and chosen != streak[-1]['detected']:
                streak.clear()
            streak.append(frame)
            first = streak[0]
            if frame['time_s'] - first['time_s'] >= STREAK_S - .001:
                label = f"{name} selected {mixed.LABELS[chosen].lower()}"
                miss = dict(time_s=first['time_s'], label=label, detected=chosen, kind='selection',
                            reflectance=first['reflectance'], sensed_grade_deg=first['sensed_grade_deg'])
                selection['miss'] = miss
                diagnostics.append(miss)
                break
        selections.append(selection)
        if expected == 'flat':
            steady = [frame for frame in interior if frame['time_s'] >= 2.5]
            if len(steady) >= 5:
                angle = round(mean(map(pitch, steady)), 2)
                flat_lean[str(index+1)] = angle
                if angle < MINIMUM_LEAN:
                    diagnostics.append(dict(time_s=steady[0]['time_s'], kind='lean',
                                            label=f'{name} averaged {angle:.1f}° forward lean'))
    physics_failure = result['failure']
    if physics_failure:
        diagnostics.append(dict(time_s=result['failed_at_s'], label=physics_failure, kind='physics'))
    diagnostics.sort(key=lambda event: event['time_s'])
    if diagnostics:
        first = diagnostics[0]
        result['events'] = [event for event in result['events'] if event['id'] != 'first-failure']
        result['events'] += [dict(event, id='first-failure' if index == 0 else f'audit-{index}')
                             for index, event in enumerate(diagnostics)]
        result['events'].sort(key=lambda event: event['time_s'])
        result.update(passed=False, failure=first['label'], outcome=first['label'],
                      failed_at_s=first['time_s'])
    result['flat_lean_deg'] = flat_lean
    result['audit'] = dict(selections=selections, diagnostics=diagnostics, physics_failure=physics_failure)
    tail = result['trace'][0].get('tail_hinge_deg', {})
    spans = {}
    for name in tail:
        angles = [frame['tail_hinge_deg'][name] for frame in result['trace']]
        spans[name] = round(max(angles) - min(angles), 2)
    result['audit']['tail_swing_deg'] = spans
    return result


def run(job):
    carpet, dark_tiles, angle = job
    course = mixed.sections(carpet_color=CARPETS[carpet], ramp_angle=angle, dark_tiles=dark_tiles)
    course[1]['carpet_name'] = carpet
    result = audit(mixed.course_run(*CONTROLLER, course=course), course)
    return result


def publish(rows, source, output, workers, audit_settings):
    identities = [{key: row[key] for key in ('key', 'label', 'case')} for row in rows]
    batch = triple.BatchStore.create(triple.CACHE, dict(schema=triple.REPLAY_SCHEMA,
        runner=triple.runner_identity(), settings={}, training=dict(source_sha256=source, **audit_settings),
        cases=identities))
    for row in rows:
        batch.save(row)
    batch.save_compute(dict(workers=workers, reused=0, ran=len(rows)))
    report = batch.report(include_trace=False)
    triple.atomic_json(output, report)
    print(f"Replay {report['id']} · {report['counts']}", flush=True)


def run_sweep(args):
    jobs = list(product(CARPETS, (False, True), (1, 3, 5)))
    paths = (args.design, args.lean_controller, args.push_controller, args.tail_dir)
    sources = (Path(__file__), Path(mixed.__file__), args.design / 'physics.json',
               args.design / 'mesh.json', args.lean_controller, args.push_controller)
    source = {path.name if path.suffix == '.py' else str(path):
              sha256(path.read_bytes()).hexdigest() for path in sources}
    settings = dict(minimum_flat_lean_deg=MINIMUM_LEAN,
                    interior_m=INTERIOR_M, carpet_entry_m=CARPET_ENTRY_M, wrong_mode_duration_s=STREAK_S)
    rows = []
    with ProcessPoolExecutor(max_workers=args.jobs, initializer=configure, initargs=paths) as pool:
        for (carpet, dark_tiles, angle), result in zip(jobs, pool.map(run, jobs)):
            label = f"{carpet} · ±{angle}° · {'dark tiles' if dark_tiles else 'plain floor'}"
            case = dict(build=lean.LAYOUT, move='skate', modules=[], fault={}, terrain='mixed',
                        carpet=carpet, dark_tiles=dark_tiles, ramp_angle_deg=angle)
            key = sha256(json.dumps([case, source, settings], sort_keys=True).encode()).hexdigest()
            if not triple.valid_result(result):
                raise ValueError(f'Invalid course recording for {label}.')
            result['skate']['terrain']['label'] = label
            row = triple.completed_row(dict(case=case, key=key, label=label), result)
            rows.append(row)
            if args.nominal and (carpet, dark_tiles, angle) == ('Purple', False, 3):
                nominal = triple.read_json(args.nominal)['cases'][0]['result']['trace']
                frames = [{key: frame[key] for key in nominal[0]} for frame in result['trace']]
                if json.loads(json.dumps(frames)) != nominal:
                    raise ValueError('The unvaried course no longer matches the saved recording.')
            print(label, result['outcome'], result['audit']['physics_failure'], result['flat_lean_deg'],
                  flush=True)
    publish(rows, source, args.output, args.jobs, settings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('design', type=Path)
    parser.add_argument('lean_controller', type=Path)
    parser.add_argument('push_controller', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--tail-dir', type=Path, default=train.TAIL_DIR)
    parser.add_argument('--jobs', type=int, choices=range(1, 9), default=4)
    parser.add_argument('--nominal', type=Path)
    run_sweep(parser.parse_args())


if __name__ == '__main__':
    main()
