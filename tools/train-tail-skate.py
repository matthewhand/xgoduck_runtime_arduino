"""Tune the shipped roller policy's command schedule with a passive V5 tail fitted."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from importlib import import_module
from itertools import product
import json
from pathlib import Path
import runpy
from statistics import median
import sys
from uuid import uuid4

import numpy as np


triple = import_module('triple-m')
skate = import_module('check-skate-speed')
TAIL_DIR = triple.ROOT.parent / 'xgoduck_hardware/accessories/v5-raptor-tail'
BASELINE = (.4, .6, 0., 1.8)
CANDIDATES = (BASELINE, *product((.24, .32, .4), (0., .6, 1.1), (0., .06), (1.4, 2.2)))
LAYOUTS = {'curved': '167 mm curved tail', 'printable': '25 g printable tail', 'stock': 'Stock'}
FIT = (('curved', 'flat', .75, 0), ('curved', 'tiles-450', .72, 2),
       ('curved', 'carpet', .82, -2), ('curved', 'cross-left', .68, 0))
RESERVED = (('curved', 'flat', .62, -3), ('curved', 'flat', .90, 3),
            ('curved', 'tiles-600', .81, -3), ('curved', 'carpet', .66, 3),
            ('curved', 'uphill', .71, 2), ('curved', 'downhill', .79, -2),
            ('curved', 'cross-right', .75, -2), ('curved', 'cross-left', .86, 3))
TRANSFER = (('printable', 'flat', .75, 0), ('printable', 'tiles-600', .81, -3),
            ('printable', 'cross-right', .75, -2), ('stock', 'flat', .75, 0))
SUITES = {'fit': FIT, 'reserved': RESERVED, 'transfer': TRANSFER}
WORLDS = {}
CURVES = {}


def prepare(tail_dir):
    printable = runpy.run_path(str(tail_dir / 'tail_physics.py'))
    # The CAD generator imports its neighbours by name.
    sys.path.insert(0, str(tail_dir))
    curve = runpy.run_path(str(tail_dir / 'recovery-shapes.py'))
    profile = printable['read_profile']()
    study = triple.read_json(tail_dir / 'recovery-study.json')
    CURVES.update(curved=lambda spec: curve['build'](spec, length_mm=study['length_mm'],
                                                     width_factor=study['width_factor'], shoe=study['shoe']),
                  printable=lambda spec: printable['configure'](spec, profile, 'passive'),
                  stock=None)


def environment(layout, terrain_name):
    key = layout, terrain_name
    if key not in WORLDS:
        terrain = skate.TERRAINS[terrain_name] if terrain_name != 'flat' else {}
        sim, terrain, surface = skate.surface_model(terrain, attachment=CURVES[layout])
        policy_file = triple.ROOT / 'python/xgoduck_roller.onnx'
        policy = skate.load_roller_policy(pinned=(policy_file, sha256(policy_file.read_bytes()).hexdigest()))
        WORLDS[key] = sim, terrain, surface, policy
    return WORLDS[key]


def meshes_for_replay(sim):
    m = sim.model
    attachments = []
    for index in range(m.ngeom):
        name = m.geom(index).name
        if not name.startswith(('tail_', 'candidate_', 'recovery_rail_', 'printed_runner_', 'unloaded_rail_',
                                'cartridge_', 'stack_', 'empty_', 'feeler_')):
            continue
        mesh = int(m.geom_dataid[index])
        if mesh >= 0:
            start, length = int(m.mesh_faceadr[mesh]), int(m.mesh_facenum[mesh])
            points = m.mesh_vert[int(m.mesh_vertadr[mesh]) + m.mesh_face[start:start + length]]
            part = dict(triangles_m=points.reshape(-1).round(7).tolist())
            if name.startswith('printed_runner_'):
                part['guard_collider'] = True
            attachments.append((index, part))
        elif m.geom_type[index] == sim.mj.mjtGeom.mjGEOM_CAPSULE:
            radius, half, _ = m.geom_size[index]
            attachments.append((index, dict(capsule_m=[float(radius), float(2 * (half + radius))])))
    return attachments


def rollout(trial, controller, *, record=False, posture=None, actuator=None):
    layout, terrain_name, grip, heading = trial
    speed, ramp, swizzle, steering = controller
    sim, terrain, surface, policy = environment(layout, terrain_name)
    attachments = meshes_for_replay(sim) if record else []
    rotation = np.empty(4)

    def frame():
        sim.mj.mj_kinematics(sim.model, sim.data)
        poses = []
        for index, _ in attachments:
            sim.mj.mju_mat2Quat(rotation, sim.data.geom_xmat[index])
            poses.append(np.r_[sim.data.geom_xpos[index], rotation].round(7).tolist())
        return dict(attachment_poses=poses)

    result = skate.run(sim, policy, speed, 'Tail trial', grip, heading, record=record, surface=surface,
                       controller=(ramp, swizzle, steering), extra_frame=frame if attachments else None,
                       posture=posture, actuator=actuator)
    if result['failure'] is None and result['forward_m'] < .35:
        result['failure'] = 'Moved less than 0.35 m'
    result.update(passed=result['failure'] is None,
                  failed_at_s=result['elapsed_s'] if result['failure'] else None)
    if record:
        result.update(mass_g=round(float(sim.model.body_mass.sum()) * 1000, 2),
                      attachments=[geometry for _, geometry in attachments],
                      skate=dict(terrain=terrain or None, profile=LAYOUTS[layout],
                                 command_m_s=speed, average_m_s=result['average_m_s'],
                                 peak_half_second_m_s=result['peak_half_second_m_s']))
    return result


def fitness(controller):
    results = [rollout(trial, controller) for trial in FIT]
    clean = [r['average_m_s'] for r in results if r['passed']]
    return (len(clean), median(clean) if clean else 0., -max(r['max_side_m'] for r in results))


def pair(job):
    group, index, trial, winner = job
    layout, terrain, grip, heading = trial
    terrain_label = skate.TERRAINS[terrain]['label'] if terrain != 'flat' else 'Flat'
    rows = []
    for tag, controller in (('baseline', BASELINE), ('tuned', winner)):
        variant = dict(build=layout, move='skate', modules=[], grip=grip, fault={}, terrain=terrain, heading_deg=heading,
                       comparison_id=f'{group}-{index}', comparison_variant=tag)
        result = rollout(trial, controller, record=True)
        label = f"{LAYOUTS[layout]} + skates · {terrain_label} · {group} {index + 1} · {tag}"
        key = sha256(json.dumps([variant, controller], sort_keys=True).encode()).hexdigest()
        rows.append(triple.completed_row(dict(case=variant, key=key, label=label), result))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tail-dir', type=Path, default=TAIL_DIR, help='Path to the tail accessory in the hardware fork')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--jobs', type=int, choices=range(1, 9), default=4)
    parser.add_argument('--publish', action='store_true', help='Add the report to the local Duck Lab runner')
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Choose a new output directory.')
    tail_dir = args.tail_dir.resolve()
    sources = (*[tail_dir / name for name in ('tail-physics.json', 'tail_physics.py', 'size-study.py',
                'recovery-study.json', 'recovery-shapes.py')], Path(__file__), triple.TOOLS / 'check-skate-speed.py',
                triple.ROOT / 'python/xgoduck_roller.onnx')
    fingerprints = {path.name: sha256(path.read_bytes()).hexdigest() for path in sources}
    args.out.mkdir(parents=True)
    with ProcessPoolExecutor(max_workers=args.jobs, initializer=prepare, initargs=(tail_dir,)) as pool:
        ranks = list(pool.map(fitness, CANDIDATES))
        best = max(zip(ranks, CANDIDATES), key=lambda row: row[0])[1]
        print(f"Selected command schedule {best} from {len(CANDIDATES)} candidates", flush=True)
        jobs = [(name, index, trial, best) for name, trials in SUITES.items() for index, trial in enumerate(trials)]
        rows = [row for outcome in pool.map(pair, jobs) for row in outcome]
    training = dict(parameters=['forward command', 'ramp seconds', 'swizzle amplitude', 'steering gain'],
                    baseline=BASELINE, selected=best, candidates=list(zip(CANDIDATES, ranks)), trials=SUITES,
                    source_sha256=fingerprints)
    report = dict(schema=triple.REPLAY_SCHEMA, runner=triple.runner_identity(), settings={}, training=training,
                  id=uuid4().hex, created_at=triple.timestamp(), cases=rows,
                  compute=dict(workers=args.jobs, reused=0, ran=len(rows)))
    if args.publish:
        identities = [{k: row[k] for k in ('key', 'label', 'case')} for row in rows]
        batch = triple.BatchStore.create(triple.CACHE, dict(report, cases=identities))
        for row in rows:
            batch.save(row)
        batch.save_compute(report['compute'])
        report = batch.report()
    triple.atomic_json(args.out / 'report.json', report)
    print(f"Report {report['id']}", flush=True)
    for group in SUITES:
        for tag in ('baseline', 'tuned'):
            trials = [row['result'] for row in rows if row['case']['comparison_id'].startswith(group + '-')
                      and row['case']['comparison_variant'] == tag]
            speeds = [result['average_m_s'] for result in trials if result['passed']]
            speed = f"{median(speeds):.3f} m/s median" if speeds else 'no clean speed'
            print(f"{group} · {tag}: {len(speeds)}/{len(trials)} clean, {speed}", flush=True)


if __name__ == '__main__':
    main()
