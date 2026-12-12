"""Fit and qualify a get-up to skating handoff with the passive three-hinge tail."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from importlib import import_module
import json
import math
from pathlib import Path
from statistics import mean

import numpy as np

wave = import_module('train-mixed-skate-tail')
lean, train, triple = wave.lean, wave.train, wave.triple
scenario = import_module('triple_m_scenarios')
heading, mark = scenario.heading, scenario.mark
SLOT = triple.SLOT_S
LANE = train.skate.LANE_HALF_WIDTH
RISE_LIMIT = 8.
SKATE_WINDOW = 5.
PASS_LEAN = 10.
PASS_DISTANCE = 1.
SUBSTEPS = 16
STOP_SOLREF = (-320000., -1120.)
STOP_SOLIMP = (.99, .999, .001, .5, 2.)
STOP_MAX_OVERRUN_DEG = 3.
KEEP = (0.,)*14 + (0., .38)
NOMINAL = (90., .75, 0.)
FIT = (NOMINAL, (88., .71, -4.), (93., .79, 4.))
RESERVED = ((85., .67, 7.), (89., .73, -5.), (90., .72, 3.), (90., .80, 0.),
            (91., .74, 0.), (91., .81, -3.), (96., .83, -7.))
SIM = ROLLER = MESH = WEIGHTS = GATE = None


class RiseTrim:
    """Bias the shipped network while fallen and fade the trim near upright."""

    def __init__(self, session, values, retry=None):
        self.session = session
        self.correction = np.asarray(values, dtype=np.float32)
        self.retry = None if retry is None else np.asarray(retry, dtype=np.float32)
        self.still_slots = 0
        self.retry_slots = 0

    def adjust(self, observation):
        if self.retry is None:
            return self.correction
        if not self.retry_slots:
            stalled = observation[5] > .75 and float(observation[:3] @ observation[:3]) < .25**2
            self.still_slots = self.still_slots + 1 if stalled else 0
            if self.still_slots * SLOT < .42:
                return self.correction
        self.retry_slots += 1
        mix = min(1., self.retry_slots * SLOT / .16)
        return (1.-mix)*self.correction + mix*self.retry

    def run(self, outputs, feed):
        raw, = self.session.run(outputs, feed)
        observation, = feed.values()
        gate = np.clip((observation[:, 5:6] + .94) / .55, 0., 1.)
        return [raw + self.adjust(observation[0]) * gate]


def prepare(design, lean_path, tail_dir, extra_scene=None, *, attachment=None, guard_mesh=None):
    global SIM, ROLLER, MESH, WEIGHTS, GATE
    profile_path = design / 'physics.json'
    prior = triple.read_json(lean_path)
    if prior['profile_sha256'] != sha256(profile_path.read_bytes()).hexdigest():
        raise ValueError('The lean controller must match the low-scale guard.')
    mount = attachment if attachment is not None else lean.configure(
        tail_dir, triple.read_json(profile_path), wave_hinges=wave.HINGES[3])
    def configure(spec):
        mount(spec)
        if extra_scene is not None:
            extra_scene(spec)

    SIM = triple.WalkSimulation(0., 0., configure=configure, skates=True)
    model = SIM.model
    model.opt.timestep = SLOT / SUBSTEPS
    hinges = tail_joints(model)
    # Limit forces need to resist floor impact during get-up. Spring and
    # damping inside the free range still come from the tail design.
    model.jnt_solref[hinges] = STOP_SOLREF
    model.jnt_solimp[hinges] = STOP_SOLIMP
    ROLLER = train.skate.load_roller_policy(pinned=(triple.ROOT / 'python/xgoduck_roller.onnx',
                                                    prior['roller_policy_sha256']))
    MESH = triple.read_json(design / 'mesh.json') if guard_mesh is None else guard_mesh
    WEIGHTS = [prior['weights'][name] for name in lean.WEIGHTS]
    GATE = prior['speed_gate']


def tail_joints(model):
    return [i for i in range(model.njnt)
            if model.joint(i).name.startswith(('study_pitch_', 'study_yaw_', 'passive_tail_'))]


def floor_pairs(sim, fixtures=()):
    return [(b if a == sim.floor or a in fixtures else a, contact.dist) for contact in sim.data.contact
            for a, b in (contact.geom,) if sim.floor in (a, b) or a in fixtures or b in fixtures]


def stop_overrun_degrees(angles, limits):
    if not len(angles):
        return 0.
    over = max(0., float(np.max(limits[:, 0] - angles)), float(np.max(angles - limits[:, 1])))
    return math.degrees(over)


def begin_recovery(sim):
    sim.recovery.reset()
    sim.recovery.phase, sim.recovery.phase_since = 'default_pose', float(sim.data.time)
    sim.fall_at_s, sim.getup_at_s, sim.resumed_at_s = round(float(sim.data.time), 3), None, None
    sim.obs.fill(0.)
    sim.footfalls = dict(left=0, right=0)
    sim.last_contact.clear()
    sim.path_m = 0.


def reset(sim, side, angle, grip, bend):
    mj, model, data = sim.mj, sim.model, sim.data
    mj.mj_resetDataKeyframe(model, data, model.key('home').id)
    model.geom_friction[[sim.floor, *sim.feet], 0] = grip
    addresses = model.jnt_qposadr[tail_joints(model)]
    for sign, address in zip((0., 1., -1.), addresses):
        data.qpos[address] = math.radians(sign * bend)
    root = sim.root
    mj.mju_axisAngle2Quat(data.qpos[root+3:root+7], np.asarray(triple.FALLS[side], dtype=float),
                         math.radians(angle))
    mj.mj_forward(model, data)
    # Use the actual collision surfaces to start each fall just off the floor.
    clearance = min(mj.mj_geomDistance(model, data, sim.floor, i, 1., None)
                    for i in range(model.ngeom) if model.geom_bodyid[i] and model.geom_contype[i])
    data.qpos[root+2] += .002 - clearance
    mj.mj_forward(model, data)


def replay_geometry(sim):
    model = sim.model
    wheels = [int(model.joint(name).qposadr[0]) for name in triple.WHEEL_NAMES]
    attached = [(geom, part) for geom, part in train.meshes_for_replay(sim) if not part.get('guard_collider')]
    hinges = {model.joint(i).name: int(model.jnt_qposadr[i]) for i in tail_joints(model)}
    return wheels, attached, hinges


def record_pose(sim, geometry, phase, forward):
    wheels, attached, hinges = geometry
    mj, model, data = sim.mj, sim.model, sim.data
    mj.mj_kinematics(model, data)
    poses, rotation = [], np.zeros(4)
    for geom, _ in attached:
        mj.mju_mat2Quat(rotation, data.geom_xmat[geom])
        poses.append(np.r_[data.geom_xpos[geom], rotation].round(7).tolist())
    return dict(triple.capture(sim, {'modules': []}, wheels=wheels), attachment_poses=poses,
                scenario_phase=phase, skate_forward_m=forward,
                tail_hinge_deg={name: round(math.degrees(float(data.qpos[address])), 3)
                                for name, address in hinges.items()})


def rollout(trial, controller, *, retry=None, record=False, from_fall=False, fixtures=(),
            skate_window=SKATE_WINDOW, observe_skate=None, speed=None, head_bias_deg=(0., 0.),
            skate_adjustment=None, skate_step=None):
    side, angle, grip, bend = trial
    *trim, ramp, blend = controller
    sim, roller = SIM, ROLLER
    mj, model, data = sim.mj, sim.model, sim.data
    if not from_fall:
        reset(sim, side, angle, grip, bend)
    begin_recovery(sim)
    fallen_at = float(data.time)
    joints = tail_joints(model)
    if not from_fall and len(joints) != 3:
        raise ValueError('Expected one pitch and two free yaw hinges.')
    hinge_addresses, limits = model.jnt_qposadr[joints], model.jnt_range[joints]
    stop_overrun = 0.
    root = data.qpos[sim.root:sim.root+7]
    wheels = [int(model.joint(name).qposadr[0]) for name in triple.WHEEL_NAMES]
    geometry = replay_geometry(sim) if record else None
    trace, events, pitches = [], [], []
    roam = lean.ForwardLean(WEIGHTS, GATE, head_bias_deg=head_bias_deg)
    speed = lean.CONTROL[0] if speed is None else speed
    roller.reset_action_filter()
    phase = 'Fall and settle'
    start = failure = None
    forward = sideways = wheel_turn = 0.
    wheel_travel = np.zeros(len(wheels))
    wheel_slots = 0
    last_wheels = data.qpos[wheels]
    skate_tilt = 0.
    threshold_tune_active = False
    step_phase = None
    height_score = 0.
    best_tilt = 180.

    def observe_stops(*_):
        nonlocal stop_overrun
        stop_overrun = max(stop_overrun, stop_overrun_degrees(data.qpos[hinge_addresses], limits))

    def sample():
        trace.append(record_pose(sim, geometry, phase, forward))

    policy = sim.getup[0]
    session = policy.session
    trim_session = RiseTrim(session, trim, retry) if any(trim) or retry is not None else None
    if trim_session:
        policy.session = trim_session
    try:
        if record:
            sample()
        for slot in range(round((RISE_LIMIT + skate_window) / SLOT)):
            previous_time = float(data.time)
            if start is None:
                sim.tick(observe_contacts=observe_stops, substeps=SUBSTEPS)
                if sim.getup_at_s is not None and phase == 'Fall and settle':
                    phase = 'Get-up policy'
                    mark(events, 'getup-policy', phase, sim.getup_at_s)
                if trim_session and trim_session.retry_slots == 1:
                    phase = 'Bracing retry'
                    mark(events, 'recovery-retry', phase, previous_time)
                if sim.resumed_at_s is not None:
                    start = float(data.time)
                    anchor = root[:2].copy()
                    yaw = heading(sim)
                    axis = np.array([math.cos(yaw), math.sin(yaw)])
                    normal = np.array([-axis[1], axis[0]])
                    # Begin from the achieved joint targets. Never reset the pose or wheels here.
                    anchor_ctrl = data.ctrl[sim.actuators].copy()
                    last_wheels = data.qpos[wheels]
                    phase = 'Skate handoff'
                    mark(events, 'skate-handoff', phase, start)
                elif data.time - fallen_at >= RISE_LIMIT - 1e-6:
                    failure = 'Did not stand within 8 s'
                if sim.getup_at_s is not None:
                    height_score = max(height_score, float(root[2]))
                    best_tilt = min(best_tilt, triple.tilt(sim))
            else:
                age = float(data.time) - start
                offset = root[:2] - anchor
                target_yaw = yaw + math.atan2(-float(offset @ normal), .35)
                steering = float(np.clip(2.2 * math.remainder(target_yaw - heading(sim), math.tau), -.45, .45))
                command = speed * (min(1., age / ramp) if ramp else 1.)
                lean_scale, toe_lift, knee_lift = 1., 0., 0.
                if skate_adjustment is not None:
                    original_command = command
                    command, lean_scale, toe_lift, knee_lift = skate_adjustment(float(root[0]), command)
                    adjusted = lean_scale != 1. or command != original_command or toe_lift != 0. or knee_lift != 0.
                    if not threshold_tune_active and adjusted:
                        mark(events, f'threshold-brace-{slot}', 'Threshold approach tune begins', data.time)
                    elif threshold_tune_active and not adjusted:
                        mark(events, f'threshold-clear-{slot}', 'Cruise posture restored', data.time)
                    threshold_tune_active = adjusted
                if skate_step is not None:
                    command, lean_scale, trim_step, next_phase = skate_step.command(sim, command)
                    if next_phase != step_phase:
                        step_phase = next_phase
                        if next_phase:
                            mark(events, f'skate-step-{slot}', next_phase, data.time)
                    if next_phase and phase != 'Skate handoff':
                        phase = next_phase
                    elif not next_phase and phase != 'Skate handoff':
                        phase = 'Skating away'
                target = roam(sim, roller, [command, 0., steering], age, lean_scale=lean_scale)
                if skate_step is not None:
                    target += trim_step
                if toe_lift:
                    # The ankle axes are mirrored. Negative left / positive
                    # right lifts both front rollers relative to the rear pair.
                    target[4] -= toe_lift
                    target[13] += toe_lift
                if knee_lift:
                    target[3] += knee_lift
                    target[12] -= knee_lift
                mix = min(1., age / blend) if blend else 1.
                mix = mix*mix*(3. - 2.*mix)
                data.ctrl[sim.actuators] = anchor_ctrl*(1.-mix) + target*mix
                if mix == 1. and phase == 'Skate handoff':
                    phase = 'Skating away'
                    mark(events, 'skating', phase, data.time)
                loaded = False
                for _ in range(SUBSTEPS):
                    mj.mj_step(model, data)
                    observe_stops()
                    if observe_skate is not None:
                        observe_skate(sim)
                    if skate_step is not None:
                        skate_step.observe(sim)
                    offset = root[:2] - anchor
                    forward = float(offset @ axis)
                    sideways = max(sideways, abs(float(offset @ normal)))
                    tilt = triple.tilt(sim)
                    skate_tilt = max(skate_tilt, tilt)
                    contacts = floor_pairs(sim, fixtures)
                    loaded |= any(geom in sim.feet and depth <= 0. for geom, depth in contacts)
                    body_hit = any(geom not in sim.feet and depth < -.00015 for geom, depth in contacts)
                    if tilt > 45. or root[2] < .085:
                        failure = 'Fell after the skate handoff'
                    elif body_hit:
                        failure = 'Body or tail touched down after standing'
                    elif sideways > LANE:
                        failure = 'Left the skate lane'
                    if failure:
                        break
                if not np.isfinite(data.qpos).all():
                    raise ValueError('Skating emitted a non-finite pose.')
                turns = data.qpos[wheels]
                wheel_travel += np.abs(turns - last_wheels)
                last_wheels = turns
                wheel_turn = float(np.min(wheel_travel))
                wheel_slots += loaded
                if age >= 2.5:
                    w, x, y, z = root[3:]
                    pitches.append(math.degrees(math.asin(float(np.clip(2*(w*y-x*z), -1., 1.)))))
            if data.time <= previous_time:
                raise ValueError('MuJoCo reset time during the recovery rollout.')
            if stop_overrun > STOP_MAX_OVERRUN_DEG:
                failure = 'Tail exceeded its hinge stops'
            done = start is not None and data.time >= start + skate_window - 1e-6
            if record and (slot % 2 == 1 or done or failure):
                sample()
            if done or failure:
                break
    finally:
        policy.session = session

    average = mean(pitches) if pitches else None
    if failure is None:
        if start is None:
            failure = 'Did not stand within 8 s'
        elif forward < PASS_DISTANCE or wheel_turn < math.pi or wheel_slots < .60 * skate_window / SLOT:
            failure = 'Did not sustain forward skating'
        elif average is None or average < PASS_LEAN:
            failure = 'Forward lean below 10°'
    elapsed = round(float(data.time), 3)
    if failure:
        mark(events, 'first-failure', failure, elapsed)
    else:
        mark(events, 'skate-complete', 'Clean skate-away', elapsed)
    result = dict(passed=failure is None, failure=failure, outcome=failure or 'Stood and skated away',
                  elapsed_s=elapsed, failed_at_s=elapsed if failure else None, forward_m=forward,
                  max_side_m=sideways, mean_forward_lean_deg=average, events=events,
                  scenario_metrics=dict(recovery_s=round(start - fallen_at, 3) if start is not None else None,
                                        skate_tilt_deg=skate_tilt, wheel_turn_rad=wheel_turn,
                                        wheel_contact_slots=wheel_slots, best_rise_tilt_deg=best_tilt,
                                        max_rise_height_m=height_score, stop_overrun_deg=stop_overrun))
    if record:
        result.update(trace=trace, mass_g=round(float(model.body_mass.sum())*1000, 2),
                      attachments=[part for _, part in geometry[1]], guard_mesh=MESH, guard_finish='clear',
                      skate=dict(profile='Get-up and skate away', terrain=dict(label='Flat')),
                      tail_swing_deg={name: round(float(np.ptp([frame['tail_hinge_deg'][name] for frame in trace])), 2)
                                      for name in geometry[2]})
    return result


def rank(result):
    metrics = result['scenario_metrics']
    recovered = metrics['recovery_s']
    # Progress toward standing matters when all early candidates still fail.
    return (float(result['passed']), float(recovered is not None),
            -(recovered or RISE_LIMIT), float(result['forward_m']),
            -float(metrics['best_rise_tilt_deg']), float(metrics['max_rise_height_m']),
            -float(result['max_side_m']))


def fit_candidate(side, controller):
    results = [rollout((side, *params), controller) for params in FIT]
    return tuple(map(mean, zip(*(rank(result) for result in results))))


def train_controllers(pool, seed, rounds, population):
    rng = np.random.default_rng(seed)
    sides = tuple(triple.FALLS)
    baseline = {side: pool.submit(fit_candidate, side, KEEP) for side in sides}
    scores = {side: run.result() for side, run in baseline.items()}
    selected = dict.fromkeys(sides, KEEP)
    history = {side: [scores[side]] for side in sides}
    active = [side for side in sides if scores[side][0] < 1. or -scores[side][2] > 3.5]
    limit = np.array([.3, .6, 1.4, 1.4, 1.1, 2., 1.5, 2.2, .75, .3, .6, 1.4, 1.4, 1.1])
    for step in range(rounds):
        jobs = []
        for side in active:
            best = selected[side]
            candidates = rng.normal(0., .67 * .78**step, size=(population, 14)) * limit + best[:14]
            candidates = np.clip(candidates, -limit, limit)
            # Sample stance changes as well as asymmetric head and leg bracing.
            for index, trim in enumerate(candidates):
                timing = (.0, .38) if index % 3 == 0 else (.38, .25) if index % 3 == 1 else (.65, .32)
                candidate = (*map(float, trim), *timing)
                jobs.append((side, candidate, pool.submit(fit_candidate, side, candidate)))
            for timing in ((0., .2), (.35, .22), (.6, .3)):
                candidate = (*best[:14], *timing)
                jobs.append((side, candidate, pool.submit(fit_candidate, side, candidate)))
        for side, candidate, job in jobs:
            score = job.result()
            if score > scores[side]:
                scores[side] = score
                selected[side] = candidate
        for side in active:
            history[side].append(scores[side])
        passes = ', '.join(f'{side} {scores[side][0]*len(FIT):.0f}/{len(FIT)}' for side in sides)
        print(f'Fitting round {step+1}: {passes}', flush=True)
        active = [side for side in active if scores[side][0] < 1.]
        if not active:
            break
    return selected, history


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('design', type=Path)
    parser.add_argument('lean_controller', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--tail-dir', type=Path, default=train.TAIL_DIR)
    parser.add_argument('--seed', type=int, default=814)
    parser.add_argument('--jobs', type=int, choices=range(1, 9), default=4)
    parser.add_argument('--rounds', type=int, choices=range(1, 9), default=4)
    parser.add_argument('--population', type=int, choices=range(8, 65), default=24)
    args = parser.parse_args()
    paths = (args.design, args.lean_controller, args.tail_dir)
    sources = (Path(__file__), Path(lean.__file__), Path(wave.__file__), args.lean_controller,
               triple.ROOT / 'python/walk_sim.py',
               args.design / 'physics.json', args.design / 'mesh.json',
               triple.ROOT / 'python/xgoduck_getup.onnx', triple.ROOT / 'python/xgoduck_roller.onnx',
               *(args.tail_dir / name for name in ('recovery-shapes.py', 'size-study.py', 'tail-physics.json')))
    digests = {str(path): sha256(path.read_bytes()).hexdigest() for path in sources}
    rows = []
    with ProcessPoolExecutor(max_workers=args.jobs, initializer=prepare, initargs=paths) as pool:
        selected, history = train_controllers(pool, args.seed, args.rounds, args.population)
        jobs = []
        for index, values in enumerate((NOMINAL, *RESERVED)):
            for side in triple.FALLS:
                for tag, controller in (('before', KEEP), ('tuned', selected[side])):
                    job = pool.submit(rollout, (side, *values), controller, record=True)
                    jobs.append((index, values, side, tag, controller, job))
        for index, (angle, grip, bend), side, tag, controller, job in jobs:
            result = job.result()
            name = f'{side.capitalize()} fall'
            if index:
                name = f'{name} {angle:g}° · grip {grip:.2f} · bend {bend:+g}°'
            label = f'{name} · {tag}'
            case = dict(build=lean.LAYOUT, move='skate', modules=[], fault={}, terrain='flat',
                        suite='reserved' if index else 'nominal',
                        tail_hinges=3, scenario=dict(kind='skate-getup', variant=side),
                        fall_angle_deg=angle, grip=grip, tail_bend_deg=bend,
                        comparison_id=f'tail-getup-{side}-{index}', comparison_variant=tag)
            key = sha256(json.dumps([case, controller, digests], sort_keys=True).encode()).hexdigest()
            if not triple.valid_result(result):
                raise ValueError(f'Invalid recovery recording for {label}.')
            rows.append(triple.completed_row(dict(case=case, key=key, label=label), result))
            metrics = result['scenario_metrics']
            print(label, result['outcome'], metrics['recovery_s'], round(result['forward_m'], 2),
                  result['mean_forward_lean_deg'], flush=True)
    wave.audit.publish(rows, digests, args.output, args.jobs, dict(
        seed=args.seed, population=args.population, rounds=args.rounds, selected=selected, history=history,
        fitting_cases=FIT, reserved_cases=RESERVED, pass_lean_deg=PASS_LEAN,
        pass_distance_m=PASS_DISTANCE, rise_limit_s=RISE_LIMIT, skate_window_s=SKATE_WINDOW,
        physics_step_s=SLOT / SUBSTEPS, stop_solref=STOP_SOLREF, stop_solimp=STOP_SOLIMP,
        stop_max_overrun_deg=STOP_MAX_OVERRUN_DEG))


if __name__ == '__main__':
    main()
