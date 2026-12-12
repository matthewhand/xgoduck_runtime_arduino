"""Run the low-scale Duck continuously over a mixed course using simulated terrain sensors."""

import argparse
from hashlib import sha256
from importlib import import_module
import json
import math
from pathlib import Path
from statistics import mean

import mujoco as mj
import numpy as np


push = import_module('train-low-scale-push')
lean, train, triple = push.lean, push.train, push.triple
LANE = train.skate.LANE_HALF_WIDTH
SLOT = train.skate.SLOT_S
MAX_TIME = 32.
HALF_WIDTH = .60
COLORS = {'flat': (.36, .55, .55), 'carpet': (.24, .17, .33),
          'uphill': (.65, .47, .26), 'downhill': (.48, .49, .63)}
LABELS = {'flat': 'Flat lean', 'carpet': 'Carpet push', 'uphill': 'Uphill push', 'downhill': 'Downhill roll'}
COURSE = (('flat', 1.35, 0.), ('carpet', .58, 0.), ('flat', .62, 0.),
          ('uphill', 1.12, 3.), ('flat', .76, 0.), ('downhill', 1.20, -3.), ('flat', 1.30, 0.))


def sections(*, carpet_color=COLORS['carpet'], ramp_angle=3., dark_tiles=False):
    result = []
    x, h = 0., 0.
    for i, (mode, length, grade) in enumerate(COURSE):
        if grade:
            grade = math.copysign(ramp_angle, grade)
        rise = length * math.tan(math.radians(grade))
        part = dict(kind=mode, from_x=x, to_x=x+length, from_z=h, to_z=h+rise,
                    grade_deg=grade, color=carpet_color if mode == 'carpet' else COLORS[mode])
        if i == 2 and dark_tiles:
            part.update(color=(.11, .12, .15), tile_m=.30, gap_m=.005, grout_depth_m=.003)
        result.append(part)
        x, h = x + length, h + rise
    return result


def ground_at(course, x):
    index = next((i for i, part in enumerate(course) if x < part['to_x']), len(course)-1)
    part = course[index]
    return index, part['from_z'] + (x - part['from_x']) * math.tan(math.radians(part['grade_deg']))


def environment(course, attachment=None):
    def configure(spec):
        floor = spec.geom('floor')
        floor.pos = [0., 0., -.45]
        (attachment or train.CURVES[lean.LAYOUT])(spec)
        for index, part in enumerate(course):
            x0 = -2. if index == 0 else part['from_x']
            x1 = part['to_x'] + (2. if index == len(course)-1 else 0.)
            pitch = math.radians(part['grade_deg'])
            sin, cos = math.sin(pitch), math.cos(pitch)
            depth = .035
            x = (x0+x1)/2.
            z = part['from_z'] + (x-part['from_x']) * math.tan(pitch)
            material = part['kind']
            spec.worldbody.add_geom(name=f'course_{index}', type=mj.mjtGeom.mjGEOM_BOX, group=5,
                pos=[x + depth*sin, 0., z - depth*cos - part.get('grout_depth_m', 0.)],
                quat=[math.cos(pitch/2), 0., -math.sin(pitch/2), 0.],
                size=[(x1-x0)/(2*cos), HALF_WIDTH, depth], rgba=[*part['color'], 1.],
                contype=1, conaffinity=1, condim=3, friction=[.72, .005, .0001],
                priority=2 if material == 'carpet' else 0,
                solref=[.040 if material == 'carpet' else .020, 1.])
            if 'tile_m' in part:
                tile, gap, grout_depth = (part[key] for key in ('tile_m', 'gap_m', 'grout_depth_m'))
                x_edges = np.linspace(x0, x1, round((x1-x0)/tile)+1)
                y_edges = np.linspace(-HALF_WIDTH, HALF_WIDTH, round(2*HALF_WIDTH/tile)+1)
                for col, (a, b) in enumerate(zip(x_edges, x_edges[1:])):
                    for row, (lo, hi) in enumerate(zip(y_edges, y_edges[1:])):
                        scale = 1. if (row+col) % 2 else .86
                        spec.worldbody.add_geom(name=f'course_tile_{index}_{col}_{row}',
                            type=mj.mjtGeom.mjGEOM_BOX, group=5,
                            pos=[(a+b)/2, (lo+hi)/2, z-grout_depth/2],
                            size=[(b-a-gap)/2, (hi-lo-gap)/2, grout_depth/2],
                            rgba=[*(value*scale for value in part['color']), 1.],
                            contype=1, conaffinity=1, condim=3, friction=[.72, .005, .0001])

    sim = train.skate.WalkSimulation(0., 0., skates=True, configure=configure)
    policy_path = triple.ROOT / 'python/xgoduck_roller.onnx'
    policy = train.skate.load_roller_policy(pinned=(policy_path, sha256(policy_path.read_bytes()).hexdigest()))
    mj.mj_resetDataKeyframe(sim.model, sim.data, sim.model.key('home').id)
    sim.model.geom_friction[list(sim.feet), 0] = .72
    mj.mj_forward(sim.model, sim.data)
    return sim, policy


class TerrainSensor:
    """Convert downward range and reflected light samples to terrain classes."""
    OFFSETS = (-.145, .035, .145, .255)
    GROUND_GROUP = np.array([0, 0, 0, 0, 0, 1], dtype=np.uint8)
    DOWN = np.array([0., 0., -1.])
    PHOTODIODE = np.array([.22, .70, .08])

    def __init__(self):
        self.mode = self.pending = 'flat'
        self.count = 0
        self.grade = self.reflectance = None

    def update(self, sim, heading):
        axes = np.array([math.cos(heading), math.sin(heading), 0.])
        origin = sim.data.qpos[sim.root:sim.root+3].copy()
        origin[2] += .12
        hit = np.zeros(1, dtype=np.int32)
        ranges, light = [], []
        for offset in self.OFFSETS:
            distance = mj.mj_ray(sim.model, sim.data, origin + axes*offset, self.DOWN,
                                 self.GROUND_GROUP, True, -1, hit)
            if distance < 0.:
                return self.mode
            ranges.append(distance)
            light.append(float(sim.model.geom_rgba[hit[0], :3] @ self.PHOTODIODE))
        self.grade = math.degrees(math.atan2(ranges[1] - ranges[-1], self.OFFSETS[-1] - self.OFFSETS[1]))
        self.reflectance = float(np.mean(light[1:3]))
        if (self.mode == 'carpet' and light[0] < .29) or self.reflectance < .29:
            candidate = 'carpet'
        elif self.grade >= 1.35:
            candidate = 'uphill'
        elif self.grade <= -1.35:
            candidate = 'downhill'
        else:
            candidate = 'flat'
        self.count = self.count + 1 if candidate == self.pending else 1
        self.pending = candidate
        if self.count >= 5:
            self.mode = candidate
        return self.mode


class CourseController:
    def __init__(self, weights, gate, fitted):
        self.sensor = TerrainSensor()
        self.lean = lean.ForwardLean(weights, gate)
        self.strokes = {mode: push.PushStroke(values) for mode, values in fitted.items()}
        self.speed = {mode: values[0] for mode, values in fitted.items()}
        self.mode = 'flat'
        self.changed_at = 0.
        self.previous = self.targets = None

    def update(self, sim, policy, t):
        data = sim.data
        w, x, y, z = data.qpos[sim.root+3:sim.root+7]
        heading = math.atan2(2*(w*z + x*y), 1-2*(y*y+z*z))
        mode = self.sensor.update(sim, heading)
        switched = mode != self.mode
        if switched:
            self.mode, self.changed_at, self.previous = mode, t, self.targets
        yaw = max(-.45, min(.45, 2.2*math.remainder(math.atan2(-data.qpos[sim.root+1], .35) - heading, math.tau)))
        age = t - self.changed_at
        progress = min(1., max(0., age / .38))
        easing = progress**2 * (3 - 2*progress)
        speed = lean.CONTROL[0] + easing * (self.speed.get(mode, lean.CONTROL[0]) - lean.CONTROL[0])
        command = [speed, 0., yaw]
        actor = self.strokes.get(mode)
        desired = actor(sim, policy, command, age) if actor is not None else self.lean(sim, policy, command, t)
        self.targets = self.previous*(1.-easing) + desired*easing if self.previous is not None else desired
        return self.targets, switched


def course_run(mesh, weights, gate, fitted, *, course=None, attachment=None):
    if course is None:
        course = sections()
    sim, policy = environment(course, attachment)
    model, data = sim.model, sim.data
    controller = CourseController(weights, gate, fitted)
    ground = [model.geom(f'course_{i}').id for i in range(len(course))]
    all_ground = {sim.floor, *ground,
                  *(i for i in range(model.ngeom) if model.geom(i).name.startswith('course_tile_'))}
    carpet = {geom for geom, part in zip(ground, course) if part['kind'] == 'carpet'}
    wheel_joints = [model.joint(name) for name in train.skate.WHEEL_NAMES]
    wheel_slots = [int(joint.qposadr[0]) for joint in wheel_joints]
    wheel_dofs = {model.geom(f'{side}_{end}_tire_collision').id: int(joint.dofadr[0])
                  for (side, end), joint in zip((('left','front'), ('left','rear'),
                         ('right','front'), ('right','rear')), wheel_joints)}
    nominal_damping = {index: float(model.dof_damping[index]) for index in wheel_dofs.values()}
    attachments = [(index, part) for index, part in train.meshes_for_replay(sim) if not part.get('guard_collider')]
    tail_hinges = {model.joint(i).name: int(model.jnt_qposadr[i]) for i in range(model.njnt)
                   if model.joint(i).name.startswith(('study_pitch_', 'study_yaw_'))}
    rotation = np.empty(4)
    trace, events = [], []
    flat_angles = [[] for _ in course]
    max_side = 0.
    failure = None

    def pair_on_floor(contact, floor):
        a, b = contact.geom
        return b if a in floor else a if b in floor else None

    def sample():
        mj.mj_kinematics(model, data)
        poses = []
        for index, _ in attachments:
            mj.mju_mat2Quat(rotation, data.geom_xmat[index])
            poses.append(np.r_[data.geom_xpos[index], rotation].round(7).tolist())
        index, _ = ground_at(course, float(data.qpos[sim.root]))
        frame = triple.capture(sim, {'modules': []}, wheels=wheel_slots)
        frame.update(attachment_poses=poses, course_segment=index, detected=controller.mode,
                     scenario_phase=LABELS[controller.mode],
                     sensed_grade_deg=controller.sensor.grade, reflectance=controller.sensor.reflectance)
        if tail_hinges:
            frame['tail_hinge_deg'] = {name: round(math.degrees(float(data.qpos[adr])), 3)
                                       for name, adr in tail_hinges.items()}
        trace.append(frame)

    sample()
    finish = course[-1]['to_x']
    for slot in range(round(MAX_TIME / SLOT)):
        time = slot*SLOT
        targets, switched = controller.update(sim, policy, time)
        if switched:
            events.append(dict(id=f'switch-{len(events)}', time_s=round(time, 2),
                               label=LABELS[controller.mode], detected=controller.mode,
                               x_m=round(float(data.qpos[sim.root]), 3)))
        data.ctrl[sim.actuators] = targets
        for _ in range(train.skate.SUBSTEPS):
            # A wheel gets the additional carpet drag only at a carpet contact.
            loaded = {pair_on_floor(contact, carpet) for contact in data.contact if contact.dist <= 0.}
            for geom, dof in wheel_dofs.items():
                model.dof_damping[dof] = .0015 if geom in loaded else nominal_damping[dof]
            mj.mj_step(model, data)
            if not np.isfinite(data.qpos).all():
                raise ValueError('Mixed-course simulation produced a non-finite pose.')
            x, y, z = data.qpos[sim.root:sim.root+3]
            index, height = ground_at(course, x)
            max_side = max(max_side, abs(float(y)))
            if any((other := pair_on_floor(contact, all_ground)) is not None and other not in sim.feet
                   and contact.dist < -.00015 for contact in data.contact):
                failure = 'Body or guard touched the course'
            elif z < height + .085 or triple.tilt(sim) > 45.:
                failure = 'Lost balance'
            elif max_side > LANE:
                failure = 'Left lane'
            if failure:
                break
        part = course[index]
        if part['kind'] == 'flat' and controller.mode == 'flat' and time >= 2.5:
            if part['from_x'] + .14 <= x <= part['to_x'] - .20:
                w, a, b, c = data.qpos[sim.root+3:sim.root+7]
                pitch = math.degrees(math.asin(max(-1., min(1., 2*(w*b - a*c)))))
                flat_angles[index].append(pitch)
        if slot % 2 == 1 or failure or x >= finish:
            sample()
        if failure or x >= finish:
            break

    if x < finish and failure is None:
        failure = 'Did not finish the course'
        if trace[-1]['time_s'] < round(data.time, 3):
            sample()
    elapsed = round(float(data.time), 3)
    if failure:
        events.append(dict(id='first-failure', time_s=elapsed, label=failure))
    else:
        events.append(dict(id='course-finish', time_s=elapsed, label='Course complete'))
    lean_by_flat = {str(i+1): round(mean(values), 2) for i, values in enumerate(flat_angles) if values}
    result = dict(trace=trace, events=events, passed=failure is None,
                  outcome='Course complete' if failure is None else failure, failure=failure,
                  failed_at_s=elapsed if failure else None, elapsed_s=elapsed, forward_m=float(x),
                  max_side_m=max_side, flat_lean_deg=lean_by_flat, mass_g=round(float(model.body_mass.sum())*1000, 2),
                  attachments=[part for _, part in attachments], guard_mesh=mesh, guard_finish='clear',
                  skate=dict(profile='Automatic terrain sensing', terrain=dict(label='Mixed course',
                             course=course, half_width_m=HALF_WIDTH), average_m_s=float(x)/elapsed))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('design', type=Path)
    parser.add_argument('lean_controller', type=Path)
    parser.add_argument('push_controller', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--tail-dir', type=Path, default=train.TAIL_DIR)
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    profile_path = args.design / 'physics.json'
    profile_hash = sha256(profile_path.read_bytes()).hexdigest()
    saved_lean, saved_push = [triple.read_json(path) for path in (args.lean_controller, args.push_controller)]
    if any(saved['profile_sha256'] != profile_hash for saved in (saved_lean, saved_push)):
        parser.error('The controller files must match the low-scale guard.')
    lean.configure(args.tail_dir.resolve(), triple.read_json(profile_path))
    weights = [saved_lean['weights'][key] for key in lean.WEIGHTS]
    fitted = {kind: [saved_push['fitted'][kind][key] for key in push.NAMES] for kind in push.FITTING}
    result = course_run(triple.read_json(args.design / 'mesh.json'), weights, saved_lean['speed_gate'], fitted)
    training = dict(profile_sha256=profile_hash, course_code_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                    lean_sha256=sha256(args.lean_controller.read_bytes()).hexdigest(),
                    push_sha256=sha256(args.push_controller.read_bytes()).hexdigest())
    case = dict(build=lean.LAYOUT, move='skate', modules=[], fault={}, terrain='mixed')
    key = sha256(json.dumps([case, training, COURSE], sort_keys=True).encode()).hexdigest()
    if not triple.valid_result(result):
        raise ValueError('Invalid course recording')
    identity = dict(case=case, key=key, label='Mixed course · Clear low scales')
    row = triple.completed_row(identity, result)
    report = dict(schema=triple.REPLAY_SCHEMA, runner=triple.runner_identity(), settings={}, training=training,
                  cases=[row], created_at=triple.timestamp())
    if args.publish:
        batch = triple.BatchStore.create(triple.CACHE, dict(report, cases=[identity]))
        batch.save(row)
        batch.save_compute(dict(workers=1, reused=0, ran=1))
        report = batch.report()
    triple.atomic_json(args.output, report)
    print('Replay', report.get('id'), 'pass', result['passed'], result['failure'], result['elapsed_s'], result['forward_m'])
    print('Switches', [(event['label'], event.get('x_m')) for event in result['events']])
    print('Flat lean', result['flat_lean_deg'], 'max drift', result['max_side_m'])


if __name__ == '__main__':
    main()
