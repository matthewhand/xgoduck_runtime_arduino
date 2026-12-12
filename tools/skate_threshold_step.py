"""Stagger the two skates over a mapped threshold at the recovery handoff."""

from typing import NamedTuple

import numpy as np


class StepSettings(NamedTuple):
    speed: float
    lean: float
    stagger: float
    fold: float
    transfer: float = 0.
    support: float = 0.
    feedback: bool = False
    toe: float = 0.


def ease(value):
    blend = min(1., max(0., value))
    return blend * blend * (3. - 2. * blend)


def window(x, start, full, release, end):
    return ease((x - start) / (full - start)) * ease((end - x) / (end - release))


class Threshold:
    def __init__(self, sim, name):
        fixture = sim.model.geom(name).id
        x, _, z = sim.model.geom_pos[fixture]
        dx, _, dz = sim.model.geom_size[fixture]
        self.name, self.x, self.face, self.height = name, x, x - dx, z + dz
        self.lead = None
        self.axles = [[None, None], [None, None]]
        self.swing = 0
        self.switch_s = None

    def summary(self):
        if self.lead is None:
            return dict(threshold=self.name, staggered=False)
        first = self.axles[self.lead]
        second = self.axles[1 - self.lead]
        crossed = all(axle is not None for axle in (*first, *second))
        return dict(threshold=self.name, leading_skate=('left', 'right')[self.lead],
                    staggered=bool(crossed and max(item['time_s'] for item in first)
                                   < min(item['time_s'] for item in second)),
                    axles=dict(zip(('left', 'right'), self.axles)))


class SkateStep:
    """Use mirrored sagittal offsets while the roller policy controls balance."""

    def __init__(self, settings, level):
        self.settings = settings
        self.names = ('threshold_high', 'threshold_final') if level == 2 else ('threshold_high',)
        self.thresholds = None
        self.tires = None
        self.active = None

    def command(self, sim, speed):
        if self.thresholds is None:
            self.thresholds = [Threshold(sim, name) for name in self.names]
            self.tires = [[sim.model.geom(f'{side}_{end}_tire_collision').id for end in ('front', 'rear')]
                          for side in ('left', 'right')]
        x = float(sim.data.qpos[sim.root])
        self.active = next((bar for bar in self.thresholds if -.34 < x - bar.x < .22), None)
        trim = np.zeros(len(sim.actuators))
        if self.active is None:
            return speed, 1., trim, None

        bar = self.active
        if bar.lead is None:
            bar.lead = int(np.argmax(sim.data.geom_xpos[[skate[0] for skate in self.tires], 0]))
        relative = x - bar.x
        scale = window(relative, -.34, -.22, .12, .22)
        split = window(relative, -.31, -.17, .10, .21) * self.settings.stagger
        if self.settings.feedback:
            lead, trail = self.feedback_trim(sim, bar, split)
        else:
            transfer = self.settings.transfer
            lift_first = window(relative, -.29, -.16, -.095 + transfer, -.028 + transfer)
            lift_second = window(relative, -.075 + transfer, -.005 + transfer, .075, .15)
            lead, trail = (-split, lift_first, 0.), (split, lift_second, 0.)
        for side, (reach, swing, toe), support in ((bar.lead, lead, trail[1]), (1 - bar.lead, trail, lead[1])):
            offset = 9 * side
            mirror = 1 - 2 * side
            knee = self.settings.fold * swing
            hip = .46 * knee + reach
            trim[offset + 1] = -mirror * self.settings.support * support
            trim[offset + 2:offset + 5] = mirror * np.array([hip, knee, knee - hip - toe])
        phase = None
        if max(lead[1], trail[1]) > .1:
            side = bar.lead if lead[1] >= trail[1] else 1 - bar.lead
            phase = f'Stepping over with {("left", "right")[side]} skate'
        return speed * (1. + scale * (self.settings.speed - 1.)), 1. + scale * (self.settings.lean - 1.), trim, phase

    def feedback_trim(self, sim, bar, split):
        data = sim.data
        first, second = data.geom_xpos[self.tires[bar.lead], 0], data.geom_xpos[self.tires[1-bar.lead], 0]
        now = float(data.time)
        clearance = .004 + self.settings.transfer
        if bar.swing == 0 and first[1] >= bar.face + clearance:
            bar.swing, bar.switch_s = 1, now
        elif bar.swing == 1 and second[1] >= bar.face + clearance:
            bar.swing, bar.switch_s = 2, now

        if bar.swing == 0:
            swing = ease((first[0] - (bar.face - .13)) / .074)
            toe = self.settings.toe * swing * (1. - ease((first[0] - bar.face) / .028))
            return (-split, swing, toe), (split, 0., 0.)

        age = now - bar.switch_s
        if bar.swing == 1:
            lower = ease(age / .085)
            swing = ease((age - .045) / .1)
            reach = split * (1. - 1.75 * ease((age - .08) / .16))
            toe = self.settings.toe * swing * (1. - ease((second[0] - bar.face) / .028))
            return (-split * (1. - lower), 1. - lower, 0.), (reach, swing, toe)

        fade = 1. - ease(age / .12)
        return (0., 0., 0.), (-.75 * split * fade, fade, 0.)

    def observe(self, sim):
        bar = self.active
        if bar is None:
            return
        for side, skate in enumerate(self.tires):
            for end, tire in enumerate(skate):
                if bar.axles[side][end] is not None:
                    continue
                x, _, z = sim.data.geom_xpos[tire]
                if x >= bar.face:
                    model = sim.model
                    mesh = model.geom_dataid[tire]
                    start = model.mesh_vertadr[mesh]
                    vertices = model.mesh_vert[start:start + model.mesh_vertnum[mesh]]
                    underside = z + min(vertices @ sim.data.geom_xmat[tire, 6:9])
                    bar.axles[side][end] = dict(time_s=round(float(sim.data.time), 5),
                                               top_clearance_mm=round(1000 * (underside - bar.height), 2))

    def crossings(self):
        return [bar.summary() for bar in self.thresholds or ()]
