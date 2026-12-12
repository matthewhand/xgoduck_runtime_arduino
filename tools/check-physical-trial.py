#!/usr/bin/env python3
"""Check the stock recovery event journal without a connected Duck."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'python'))

import controller
import physical_trial
from wire import ALL_MASK, ARM, COMMAND


class CaptureBridge:
    def __init__(self):
        self.commands = []

    def notify(self, topic, command):
        if topic == 'duck_command':
            self.commands.append(bytes(command))


def run_trial(enable_slot, toggle_slot=None):
    started = 100.
    clock = SimpleNamespace(now=started)
    with TemporaryDirectory() as directory:
        location = Path(directory)
        with patch.object(controller.time, 'monotonic', lambda: clock.now):
            runtime = controller.Controller(CaptureBridge(), imu_calibration_path=location / 'imu.json')

            def sample(slot):
                clock.now = started + slot * controller.CONTROL_PERIOD
                timestamp = slot * 20_000
                gravity = [0., 1., 0.] if slot < 75 else [0., 0., -1.]
                runtime.feedback = SimpleNamespace(imu_ok=True, enabled=slot >= enable_slot,
                                                  angles=[0.] * 15, mask=ALL_MASK,
                                                  sample_us=timestamp, imu_us=timestamp)
                runtime.filtered = dict(imu_fusion_ready=True, grav=gravity, gyro_rad=[0.] * 3,
                                        angles_deg=[0.] * 15, vels_deg=[0.] * 15)
                runtime.rx_time = clock.now

            sample(0)
            first = runtime.trial_snapshot()
            assert physical_trial.start_blocker(first) is None
            runtime.set_mode('policy')
            snapshots = []
            for slot in range(140):
                sample(slot)
                if slot == toggle_slot:
                    runtime.set_heading_hold(not runtime.heading.enabled)
                runtime.step()
                if slot == 0:
                    assert COMMAND.unpack(runtime.bridge.commands[0])[4] == ARM
                snapshots.append(runtime.trial_snapshot())
            runtime.set_mode('off')
            runtime.feedback.enabled = False
            snapshots.append(runtime.trial_snapshot())

        saved_report = location / 'trial.json'
        pending = iter(snapshots)
        with patch.object(physical_trial, 'REPORT', saved_report):
            recorder = physical_trial.PhysicalTrial(
                lambda: next(pending), lambda: dict(cpu_percent=0, busiest_core_percent=0, gpu_percent=0))
            stop = SimpleNamespace(is_set=lambda: False, wait=lambda _: None)
            recorder._record(first, dict(began=started, run_key='side-lying-test', stop=stop))
            report = recorder.report()
            assert physical_trial.read_record(saved_report) == report
            assert report['state'] == 'complete'
        return [shot['phase'] for shot in snapshots], report['recoveries'], runtime.bridge.commands


def main():
    normal_phases, normal, _ = run_trial(2)
    delayed_phases, delayed, commands = run_trial(10)
    late_phases, late, _ = run_trial(65)
    assert normal_phases == delayed_phases == late_phases
    assert len(normal) == len(delayed) == 1, (normal, delayed)
    assert normal[0]['fall_at_s'] == .14, normal
    assert delayed[0]['fall_at_s'] == .20, delayed
    assert normal[0]['getup_at_s'] == delayed[0]['getup_at_s'] == 1.14, (normal, delayed)
    assert normal[0]['resumed_at_s'] == delayed[0]['resumed_at_s'] == 2.48, (normal, delayed)
    assert normal[0]['fall_to_walk_s'] == 2.34 and delayed[0]['fall_to_walk_s'] == 2.28
    assert not late, late
    for slot in (20, 70):
        phases, events, toggled_commands = run_trial(10, toggle_slot=slot)
        assert toggled_commands == commands
        assert phases == delayed_phases and events == delayed, (slot, events)
    print('Stock capture records a delayed torque acknowledgement once, without changing control phases.')


if __name__ == '__main__':
    main()
