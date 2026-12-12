"""Exercise continuous skating, obstacle falls, and recovery with three passive tail hinges."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from importlib import import_module
import json
from pathlib import Path

import numpy as np


rise = import_module('train-tail-skate-getup')
triple = rise.triple
LEDGE_M = 1.1
GRIP = .75
DROPS_M = (.09, .12, .16)
FINISH_M = 6.2
HIGH_THRESHOLD_X, EXIT_THRESHOLD_X = 4.53, 5.88
EXTENDED_S = 12.5
QUALIFICATION_TRIALS = 10
PROMOTION_PASSES = 9
STAGES = {
    'tile': 'Grouted tile panels',
    'threshold_low': '4 mm threshold',
    'threshold_high': '7 mm threshold',
    'mat': 'Low-grip mat',
    'threshold_final': '9 mm exit threshold',
}
PAINT = {'platform': '#be7146', 'tile': '#657a83', 'threshold': '#c18a54', 'mat': '#537666'}


def add_platform(height, grip, spec):
    spec.worldbody.add_geom(name='ledge_platform', type=triple.mj.mjtGeom.mjGEOM_BOX,
                            pos=[(LEDGE_M-1.)/2., 0., height/2.], size=[(LEDGE_M+1.)/2., .5, height/2.],
                            contype=1, conaffinity=1, condim=3, friction=[grip, .005, .0001])


def add_extended_course(spec, level, grip):
    def surface(name, x, y, width, length, height, friction=grip):
        spec.worldbody.add_geom(name=name, type=triple.mj.mjtGeom.mjGEOM_BOX,
                                pos=[x, y, height/2], size=[length/2, width/2, height/2],
                                contype=1, conaffinity=1, condim=3, friction=[friction, .005, .0001],
                                priority=1)

    # 5 mm grout gaps expose the floor between the raised 3 mm panels.
    for row in range(10):
        for column in range(4):
            surface(f'tile_{row}_{column}', 2.55+.30*column, -1.65+.30*row, .295, .295, .003)
    surface('threshold_low', 3.85, -.55, 3., .09, .004)
    surface('threshold_high', HIGH_THRESHOLD_X, -.55, 3., .09, .007)
    surface('mat', 5.23, -.55, 3., .8, .002, friction=.36)
    if level == 2:
        surface('threshold_final', EXIT_THRESHOLD_X, -.55, 3., .09, .009)


def fall_direction(gravity):
    x, y, _ = gravity
    if abs(x) >= abs(y):
        return 'front' if x > 0. else 'back'
    return 'right' if y < 0. else 'left'


def run_drop(trial, paths, controllers, retry, *, level=0, attachment=None,
             guard_mesh=None, speed=None, head_bias_deg=(0., 0.), module_contacts=False,
             skate_adjustment=None, skate_step=None, record=True):
    height, grip, lateral, yaw_deg = trial
    extended = level > 0

    def course(spec):
        add_platform(height, grip, spec)
        if extended:
            add_extended_course(spec, level, grip)
        if module_contacts:
            for geom in spec.geoms:
                if geom.name.startswith(('ledge_platform', 'tile_', 'threshold_', 'mat')):
                    geom.conaffinity |= 4

    rise.prepare(*paths, extra_scene=course, attachment=attachment, guard_mesh=guard_mesh)
    sim, roller = rise.SIM, rise.ROLLER
    mj, model, data = sim.mj, sim.model, sim.data
    mj.mj_resetDataKeyframe(model, data, model.key('home').id)
    model.geom_friction[[sim.floor, *sim.feet], 0] = grip
    root = data.qpos[sim.root:sim.root+7]
    root[1] += lateral
    root[2] += height
    if yaw_deg:
        mj.mju_axisAngle2Quat(root[3:], np.array([0., 0., 1.]), np.deg2rad(yaw_deg))
    mj.mj_forward(model, data)
    platform = model.geom('ledge_platform').id
    fixture_stage = {}
    for index in range(model.ngeom):
        name = model.geom(index).name
        group = 'tile' if name.startswith('tile_') else name
        if group in STAGES:
            fixture_stage[index] = group
    fixtures = (platform, *fixture_stage)
    joints = rise.tail_joints(model)
    addresses, limits = model.jnt_qposadr[joints], model.jnt_range[joints]
    geometry = rise.replay_geometry(sim) if record else None
    start_x = float(root[0])
    controller = rise.lean.ForwardLean(rise.WEIGHTS, rise.GATE, head_bias_deg=head_bias_deg)
    speed = rise.lean.CONTROL[0] if speed is None else speed
    roller.reset_action_filter()
    phase = 'Skating towards the ledge'
    trace = [rise.record_pose(sim, geometry, phase, 0.)] if record else []
    events = []
    stop_overrun = peak_tilt = 0.
    ledge_at = impact_at = None
    failure = None
    for step in range(round(7. / rise.SLOT)):
        yaw = float(np.clip(-2.2*(root[1] + rise.heading(sim)), -.45, .45))
        data.ctrl[sim.actuators] = controller(sim, roller, [speed, 0., yaw], data.time)
        previous_time = float(data.time)
        for _ in range(rise.SUBSTEPS):
            mj.mj_step(model, data)
            stop_overrun = max(stop_overrun, rise.stop_overrun_degrees(data.qpos[addresses], limits))
        if data.time <= previous_time or not np.isfinite(data.qpos).all():
            raise ValueError('Invalid simulated pose during the obstacle approach.')
        if ledge_at is None and root[0] >= LEDGE_M:
            ledge_at = float(data.time)
            phase = 'Rolling off the ledge'
            rise.mark(events, 'ledge', phase, ledge_at)
        tilt = triple.tilt(sim)
        peak_tilt = max(peak_tilt, tilt)
        ground = [geom for geom, depth in rise.floor_pairs(sim) if geom not in sim.feet and depth < -.00015]
        if stop_overrun > rise.STOP_MAX_OVERRUN_DEG:
            failure = 'Tail exceeded its hinge stops on the approach'
            break
        if ground and tilt >= 55. and ledge_at is not None:
            impact_at = float(data.time)
            rise.mark(events, 'course-fall', 'Fall confirmed by body contact', impact_at)
            ground_names = sorted({model.geom(geom).name for geom in ground})
            events[-1].update(tilt_deg=round(tilt, 2), contacts=ground_names)
            break
        if record and step % 2 == 1:
            trace.append(rise.record_pose(sim, geometry, phase, 0.))
    obstacles = []
    for index in fixtures:
        group = fixture_stage.get(index, 'platform')
        color = PAINT['threshold' if group.startswith('threshold') else group]
        obstacles.append(dict(center_m=model.geom_pos[index].tolist(),
                              size_m=(model.geom_size[index]*2).tolist(), color=color))
    terrain = dict(label=f'{height*100:.0f} cm drop', obstacles=obstacles)
    if extended:
        terrain.update(label='Extended obstacle course', finish_x_m=FINISH_M, finish_y_m=[-2.05, .95])
    if impact_at is not None:
        mj.mj_forward(model, data)
        side = fall_direction(-data.xmat[sim.trunk, 6:9])
        milestones = {}

        def observe_skate(current):
            for contact in current.data.contact:
                a, b = contact.geom
                fixture = b if a in current.feet else a if b in current.feet else None
                surface = fixture_stage.get(fixture)
                if surface and contact.dist <= 0.:
                    milestones.setdefault(surface, round(float(current.data.time), 3))
            if root[0] >= FINISH_M and terrain['finish_y_m'][0] <= root[1] <= terrain['finish_y_m'][1]:
                milestones.setdefault('finish', round(float(current.data.time), 3))

        result = rise.rollout((side, 0., grip, 0.), controllers[side], retry=retry if side == 'back' else None,
                              record=record, from_fall=True, fixtures=fixtures,
                              skate_window=EXTENDED_S if extended else rise.SKATE_WINDOW,
                              observe_skate=observe_skate if extended else None,
                              speed=speed, head_bias_deg=head_bias_deg, skate_adjustment=skate_adjustment,
                              skate_step=skate_step)
        if record:
            result['trace'] = trace + result['trace']
            result['tail_swing_deg'] = {
                name: round(float(np.ptp([frame['tail_hinge_deg'][name] for frame in result['trace']])), 2)
                for name in geometry[2]
            }
        result['events'] = events + result['events']
        metrics = result['scenario_metrics']
        metrics.update(impact_at_s=round(impact_at, 3), fall_direction=side, impact_tilt_deg=round(tilt, 2),
                       stop_overrun_deg=max(stop_overrun, metrics['stop_overrun_deg']))
        if skate_step is not None:
            metrics['skate_steps'] = skate_step.crossings()
        if extended:
            metrics['course_milestones'] = milestones
            metrics['course_distance_m'] = float(root[0]) - start_x
            labels = {stage: STAGES[stage] for stage in dict.fromkeys(fixture_stage.values())}
            labels['finish'] = 'Finish line'
            for stage, at in milestones.items():
                rise.mark(result['events'], stage, 'Finish crossed' if stage == 'finish' else labels[stage], at)
                result['events'][-1]['course_checkpoint'] = True
            if result['passed'] and set(milestones) != set(labels):
                missing = ', '.join(labels[stage] for stage in labels if stage not in milestones)
                failure = f'Did not reach {missing}'
                result.update(passed=False, failure=failure, outcome=failure, failed_at_s=result['elapsed_s'])
                result['events'] = [event for event in result['events'] if event['id'] != 'skate-complete']
                rise.mark(result['events'], 'first-failure', failure, result['elapsed_s'])
            result['events'].sort(key=lambda event: event['time_s'])
    else:
        failure = failure or 'The ledge did not induce a confirmed fall'
        elapsed = round(float(data.time), 3)
        if record and trace[-1]['time_s'] < elapsed:
            trace.append(rise.record_pose(sim, geometry, phase, 0.))
        rise.mark(events, 'first-failure', failure, elapsed)
        result = dict(passed=False, failure=failure, outcome=failure, failed_at_s=elapsed, elapsed_s=elapsed,
                      forward_m=0., events=events,
                      mass_g=round(float(model.body_mass.sum())*1000, 2),
                      scenario_metrics=dict(impact_at_s=None, recovery_s=None, stop_overrun_deg=stop_overrun))
        if record:
            result.update(trace=trace, attachments=[part for _, part in geometry[1]],
                          guard_mesh=rise.MESH, guard_finish='clear')
    result['peak_tilt_deg'] = peak_tilt
    terrain['tail_hinges'] = len(joints)
    result['scenario_metrics']['moving_tail_mass_g'] = round(float(np.sum(model.body_mass[
        [i for i in range(model.nbody) if model.body(i).name.startswith(('study_link_', 'tail_proximal', 'tail_distal'))]
    ])) * 1000, 2)
    result['skate'] = dict(profile='Obstacle recovery', terrain=terrain)
    return result


def qualification_starts(seed, level):
    random = np.random.default_rng(seed + level)
    variations = random.uniform([.70, -.018, -2.], [.80, .018, 2.], (QUALIFICATION_TRIALS, 3))
    return [(DROPS_M[i % len(DROPS_M)], *map(float, values)) for i, values in enumerate(variations)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('design', type=Path)
    parser.add_argument('lean_controller', type=Path)
    parser.add_argument('reference', type=Path)
    parser.add_argument('retry_report', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--tail-dir', type=Path, default=rise.train.TAIL_DIR)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--extended', action='store_true', help='Replay the 6.2 m course at three ledge heights.')
    modes.add_argument('--qualify', action='store_true', help='Run ten trials per level. Promote after nine clean runs.')
    parser.add_argument('--seed', type=int, default=814, help='Reproduce the qualification starts.')
    args = parser.parse_args()
    reference, repaired = map(triple.read_json, (args.reference, args.retry_report))
    retry = repaired['training']['retry']
    if repaired['training']['reference'] != reference['id']:
        raise ValueError('The retry and original qualification reports must match.')
    controllers = reference['training']['selected']
    paths = args.design, args.lean_controller, args.tail_dir
    source = {**repaired['training']['source_sha256'], **{str(path): sha256(path.read_bytes()).hexdigest()
              for path in (Path(__file__), Path(rise.__file__), args.reference, args.retry_report)}}
    rows, qualifications = [], []
    workers = 4 if args.qualify else len(DROPS_M)
    levels = (1, 2) if args.qualify else (int(args.extended),)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for level in levels:
            if args.qualify:
                trials = qualification_starts(args.seed, level)
            else:
                trials = [(height, GRIP, 0., 0.) for height in DROPS_M]
            jobs = [pool.submit(run_drop, trial, paths, controllers, retry, level=level) for trial in trials]
            clean = 0
            for index, (trial, job) in enumerate(zip(trials, jobs), 1):
                height, grip, lateral, yaw_deg = trial
                result = job.result()
                label = f'{height*100:.0f} cm ledge' + (' course' if level else '')
                if args.qualify:
                    label = f'Level {level} · Trial {index} · {label}'
                case = dict(build=rise.lean.LAYOUT, move='skate', modules=[], fault={}, terrain='ledge',
                            grip=grip, drop_m=height, start_offset_m=lateral, start_heading_deg=yaw_deg,
                            suite=f'level-{level}' if args.qualify else 'obstacles', tail_hinges=3,
                            course_level=level, scenario=dict(kind='skate-getup', variant='ledge'))
                key = sha256(json.dumps([case, source], sort_keys=True).encode()).hexdigest()
                if not triple.valid_result(result):
                    raise ValueError(f'Invalid obstacle recording for {label}.')
                rows.append(triple.completed_row(dict(case=case, key=key, label=label), result))
                clean += result['passed']
                metrics = result['scenario_metrics']
                print(label, result['outcome'], metrics.get('course_milestones', {}),
                      round(result['forward_m'], 2), result.get('mean_forward_lean_deg'), flush=True)
            if args.qualify:
                promoted = clean >= PROMOTION_PASSES
                qualifications.append(dict(level=level, clean=clean, total=len(trials), passed=promoted))
                print(f'Level {level}: {clean}/{len(trials)} clean (needs {PROMOTION_PASSES}).', flush=True)
                if not promoted:
                    break
    extended = args.extended or args.qualify
    rise.wave.audit.publish(rows, source, args.output, workers,
                            dict(reference=reference['id'], retry_report=repaired['id'], ledge_x_m=LEDGE_M,
                                 drop_heights_m=DROPS_M, qualification_seed=args.seed if args.qualify else None,
                                 qualifications=qualifications, promotion_passes=PROMOTION_PASSES,
                                 extended=extended, finish_x_m=FINISH_M if extended else None,
                                 skate_window_s=EXTENDED_S if extended else rise.SKATE_WINDOW,
                                 physics_step_s=rise.SLOT/rise.SUBSTEPS, stop_solref=rise.STOP_SOLREF,
                                 stop_solimp=rise.STOP_SOLIMP, stop_max_overrun_deg=rise.STOP_MAX_OVERRUN_DEG))


if __name__ == '__main__':
    main()
