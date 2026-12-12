"""Fit small skating controller adjustments with two or three passive tail hinges."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from importlib import import_module
from itertools import product
import json
from pathlib import Path


audit = import_module('check-mixed-skate-variants')
mixed, lean, train, triple = audit.mixed, audit.lean, audit.train, audit.triple
HINGES = {2: (.48,), 3: (.48, .76)}
FIT = (('Purple', 3.), ('Rust', 4.))
RESERVED = (('Charcoal', 2.5), ('Charcoal', 3.5), ('Rust', 4.5))
UNCHANGED = (1., 1.)
CANDIDATES = (UNCHANGED, *(pair for pair in product((.8, 1., 1.25), (.85, 1., 1.15))
                           if pair != UNCHANGED))
MODELS = {}


def prepare(design, lean_path, push_path, tail_dir):
    audit.configure(design, lean_path, push_path, tail_dir)
    profile = triple.read_json(design / 'physics.json')
    for count, pivots in HINGES.items():
        MODELS[count] = lean.configure(tail_dir, profile, wave_hinges=pivots)


def run(count, course_spec, candidate):
    pitch_scale, push_scale = candidate
    carpet, angle = course_spec
    mesh, weights, gate, fitted = audit.CONTROLLER
    pitch_index = lean.WEIGHTS.index('extra_pitch_deg')
    weights = weights.copy()
    weights[pitch_index] *= pitch_scale
    fitted = {kind: [values[0] * push_scale, *values[1:]] for kind, values in fitted.items()}
    course = mixed.sections(carpet_color=audit.CARPETS[carpet], ramp_angle=angle)
    course[1]['carpet_name'] = carpet
    result = mixed.course_run(mesh, weights, gate, fitted, course=course, attachment=MODELS[count])
    result = audit.audit(result, course)
    if len(result['audit']['tail_swing_deg']) != count:
        raise ValueError(f'Expected {count} passive hinges in the simulated tail.')
    return result


def rank(job):
    count, candidate = job
    results = [run(count, course, candidate) for course in FIT]
    floors = [min(result['flat_lean_deg'].values(), default=0.) for result in results]
    return (sum(result['passed'] for result in results),
            sum(result['audit']['physics_failure'] is None for result in results),
            min(result['forward_m'] for result in results),
            min(floors), -max(result['max_side_m'] for result in results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('design', type=Path)
    parser.add_argument('lean_controller', type=Path)
    parser.add_argument('push_controller', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--tail-dir', type=Path, default=train.TAIL_DIR)
    parser.add_argument('--jobs', type=int, choices=range(1, 9), default=4)
    args = parser.parse_args()
    paths = (args.design, args.lean_controller, args.push_controller, args.tail_dir)
    files = (Path(__file__), Path(audit.__file__), Path(mixed.__file__), Path(lean.__file__),
             args.design / 'physics.json', args.design / 'mesh.json', *paths[1:3],
             *(args.tail_dir / name for name in ('recovery-shapes.py', 'size-study.py', 'tail-physics.json')))
    source = {str(path): sha256(path.read_bytes()).hexdigest() for path in files}
    candidates = list(product(HINGES, CANDIDATES))
    with ProcessPoolExecutor(max_workers=args.jobs, initializer=prepare, initargs=paths) as pool:
        ranks = dict(zip(candidates, pool.map(rank, candidates)))
        selected = {count: max(CANDIDATES, key=lambda candidate: ranks[count, candidate]) for count in HINGES}
        print(f'Selected pitch and push multipliers: {selected}', flush=True)
        jobs = [(count, course, variant, candidate) for course in RESERVED for count in HINGES
                for variant, candidate in (('before', UNCHANGED), ('tuned', selected[count]))]
        clips = [pool.submit(run, count, course, candidate) for count, course, _, candidate in jobs]
        rows = []
        for (count, (carpet, angle), variant, candidate), clip in zip(jobs, clips):
            result = clip.result()
            label = f'{count} hinges · {carpet} · ±{angle:g}° · {variant}'
            case = dict(build=lean.LAYOUT, move='skate', modules=[], fault={}, terrain='mixed',
                        tail_hinges=count, carpet=carpet, ramp_angle_deg=angle,
                        comparison_id=f'wave-{count}-{carpet}-{angle:g}', comparison_variant=variant)
            key = sha256(json.dumps([case, candidate, source], sort_keys=True).encode()).hexdigest()
            if not triple.valid_result(result):
                raise ValueError(f'Invalid course recording for {label}.')
            result['skate']['terrain']['label'] = label
            rows.append(triple.completed_row(dict(case=case, key=key, label=label), result))
            print(label, result['outcome'], result['audit']['physics_failure'],
                  result['flat_lean_deg'], result['audit']['tail_swing_deg'], flush=True)
    audit.publish(rows, source, args.output, args.jobs, dict(fitting_courses=FIT, reserved_courses=RESERVED,
                  joint_locations=HINGES, selected=selected,
                  ranks=[(count, candidate, score) for (count, candidate), score in ranks.items()]))


if __name__ == '__main__':
    main()
