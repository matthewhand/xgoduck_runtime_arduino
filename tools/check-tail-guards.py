"""Compare printed tail guards and measured skating lean in Duck Lab."""

import argparse
from hashlib import sha256
from importlib import import_module
import json
from pathlib import Path
import runpy
from statistics import median
import sys

import numpy as np


DESIGNS = {
    'full-scales': 'Full scales', 'short-scales': 'Short scales',
    'rounded-heel': 'Rounded heels', 'tucked-lip': 'Tucked lips', 'low-scales': 'Low scales',
}
CONTROL = (.32, 0., 0., 2.2)
LEAN = (None, (4, -12, -14), (8, -20, -24), (12, -28, -38), (16, -35, -48))
LOW_SCALE_SKATE = ((.28, 0., 0., 2.2), (12, -34, -47))
FALLS = (('back', 90), ('front', 90), ('left', 90), ('right', 85), ('right', 90), ('right', 95))
train = import_module('train-tail-skate')
triple = train.triple


def register(design, profile, check, shape, configure_rails, *, wave_hinges=()):
    def fit_guard(spec):
        options = {'wave_hinges': wave_hinges} if wave_hinges else {}
        shape['build'](spec, length_mm=167, width_factor=.9, **options)
        configure_rails(spec)
        check['add_guard'](spec, profile)

    train.CURVES[design] = fit_guard
    train.LAYOUTS[design] = DESIGNS[design]
    return fit_guard


def compare(design, profile, check):
    feet = [dict(side=side, angle_deg=angle, pitch_reference_deg=pitch,
                 result=check['trial'](profile, side=side, angle_deg=angle, pitch_deg=pitch))
            for pitch in (12, 17) for side, angle in (*FALLS, ('walk', 90))]
    roller = []
    settings = [(CONTROL, posture) for posture in LEAN]
    if design == 'low-scales':
        settings.append(LOW_SCALE_SKATE)
    for control, posture in settings:
        trials = [dict(suite=suite, terrain=terrain, grip=grip, heading_deg=heading,
                       result=train.rollout((design, terrain, grip, heading), control, posture=posture))
                  for suite, cases in (('fit', train.FIT), ('reserved', train.RESERVED))
                  for _, terrain, grip, heading in cases]
        roller.append(dict(control=control, posture=posture, trials=trials))
    return dict(feet=feet, skating=roller, mass_g=round(1000 * profile['mass_kg'], 3))


def roller_score(rollouts, suite):
    tested = [r['result'] for r in rollouts['trials'] if r['suite'] == suite]
    clean = [r for r in tested if r['passed']]
    return len(clean), median([r['mean_forward_lean_deg'] for r in clean]) if clean else -90.


def preferred_posture(summary):
    baseline = summary['skating'][0]
    fit_min = max(1, roller_score(baseline, 'fit')[0])
    surface_min = roller_score(baseline, 'reserved')[0]
    candidates = [row for row in summary['skating']
                  if roller_score(row, 'fit')[0] >= fit_min and roller_score(row, 'reserved')[0] >= surface_min]
    if not candidates:
        return baseline
    return max(candidates, key=lambda row: (roller_score(row, 'reserved')[0], roller_score(row, 'fit')[1]))


def lean_label(pitch):
    return f"{abs(pitch):g}° {'forward' if pitch >= 0 else 'back'}"


def make_recording(output, terrain, posture, group, name, design, *, grip=.75, heading=0, control=CONTROL):
    result = train.rollout((design, terrain, grip, heading), control, record=True, posture=posture)
    result['guard_mesh'] = triple.read_json(output / design / 'mesh.json')
    case = dict(build=design, move='skate', modules=[], grip=grip, fault={},
                terrain=terrain, heading_deg=heading, posture=posture, control=control,
                comparison_id=group, comparison_variant=name)
    key = sha256(json.dumps(case, sort_keys=True).encode()).hexdigest()
    pitch = result['mean_forward_lean_deg']
    label = f"{DESIGNS[design]} · Skate · {lean_label(pitch)}" if pitch is not None else f"{DESIGNS[design]} · early contact"
    return triple.completed_row(dict(key=key, case=case, label=label), result)


def record_walk(output, design, pitch, profile, check, primary):
    trace, meshes = [], []
    rotation = np.empty(4)

    def sample(sim):
        if not meshes:
            meshes.extend((i, part) for i, part in train.meshes_for_replay(sim) if not part.get('guard_collider'))
        sim.mj.mj_kinematics(sim.model, sim.data)
        poses = []
        for i, _ in meshes:
            sim.mj.mju_mat2Quat(rotation, sim.data.geom_xmat[i])
            poses.append(np.r_[sim.data.geom_xpos[i], rotation].round(7).tolist())
        frame = triple.capture(sim, dict(modules=[]))
        trace.append(dict(frame, attachment_poses=poses))

    result = check['trial'](profile, side='walk', pitch_deg=pitch, sample=sample)
    if result['passed']:
        settled = [frame for frame in trace if 5 <= frame['time_s'] <= 13]
        start = settled[0]['time_s']
        trace = [dict(frame, time_s=round(frame['time_s'] - start, 3)) for frame in settled]
    result.update(trace=trace, attachments=[part for _, part in meshes],
                  guard_mesh=triple.read_json(output / design / 'mesh.json'),
                  failure=None if result['passed'] else 'Did not complete the walking check')
    case = dict(build=design, move='walk', modules=[], fault={}, comparison_id='walk-lean',
                comparison_variant='more lean' if primary else 'original lean', pitch_reference_deg=pitch)
    key = sha256(json.dumps(case, sort_keys=True).encode()).hexdigest()
    mean = result['mean_forward_lean_deg']
    label = f"{DESIGNS[design]} · Walk · {lean_label(mean)}" if mean is not None else f"{DESIGNS[design]} · walk failed"
    return triple.completed_row(dict(key=key, case=case, label=label), result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='Directory holding the validated CAD design subfolders')
    parser.add_argument('--tail-dir', type=Path, default=train.TAIL_DIR)
    parser.add_argument('--design', choices=DESIGNS, action='append', help='Screen only the selected CAD designs')
    parser.add_argument('--publish-design', choices=DESIGNS, help='Save a comparison replay with this design first')
    parser.add_argument('--replay-only', action='store_true', help='Publish replays from the saved screen')
    args = parser.parse_args()
    if args.replay_only and not args.publish_design:
        parser.error('--replay-only requires --publish-design')
    directory = args.tail_dir.resolve()
    forms = runpy.run_path(str(directory / 'roll-shoe-cover/scute-cover.py'))
    check = runpy.run_path(str(directory / 'roll-shoe-cover/check-cover.py'))
    train.prepare(directory)
    shape = runpy.run_path(str(directory / 'recovery-shapes.py'))
    sys.path.insert(0, str(directory.parent / 'v5-slide-on-backpack/removable-rails'))
    from receiver_physics import exchange_installed_rails

    def run(design, profile):
        summary = compare(design, profile, check)
        candidate = preferred_posture(summary)
        summary['selected_posture'] = candidate['posture']
        right = [r for r in summary['feet'] if r['side'] == 'right' and r['pitch_reference_deg'] == 17]
        print(design, 'right recovery', sum(r['result']['passed'] for r in right), '/ 3',
              'posture', candidate['posture'], 'reserved clean / mean pitch', roller_score(candidate, 'reserved'), flush=True)
        return summary

    screen = args.output / 'guard-screen.json'
    summary = triple.read_json(screen) if args.replay_only or (args.design and screen.is_file()) else {}
    for design in [] if args.replay_only else args.design or DESIGNS:
        profile = check['profile'](lambda: forms['build'](design))
        register(design, profile, check, shape, exchange_installed_rails)
        summary[design] = run(design, profile)
        triple.atomic_json(screen, summary)
    if args.publish_design:
        profiles = {design: check['profile'](lambda: forms['build'](design)) for design in summary}
        for design, profile in profiles.items():
            register(design, profile, check, shape, exchange_installed_rails)
        publish(args.output, args.publish_design, summary, profiles, check)


def publish(output, design, summary, profiles, check):
    setting = preferred_posture(summary[design])
    control = setting.get('control', CONTROL)
    best = setting['posture']
    designs = [design, *(name for name in DESIGNS if name != design and name in summary)]
    rows = [make_recording(output, 'flat', best, 'guards', DESIGNS[key].lower(), key, control=control)
            for key in designs]
    if best is not None:
        rows.extend(make_recording(output, 'flat', posture, 'lean', name, design, control=control)
                    for posture, name in ((best, 'forward lean'), (None, 'original posture')))
    walking = [record_walk(output, design, pitch, profiles[design], check, pitch == 17) for pitch in (17, 12)]
    if all(row['result']['passed'] for row in walking):
        rows = [*walking, *rows]
    manifest = dict(schema=triple.REPLAY_SCHEMA, runner=triple.runner_identity(), settings={}, cases=[
                    {k: row[k] for k in ('key', 'case', 'label')} for row in rows])
    batch = triple.BatchStore.create(triple.CACHE, manifest)
    for row in rows:
        batch.save(row)
    batch.save_compute(dict(workers=1, reused=0, ran=len(rows)))
    report = batch.report()
    triple.atomic_json(output / 'guard-replay.json', report)
    print(f"Replay {report['id']} · first case {rows[0]['key']}")


if __name__ == '__main__':
    main()
