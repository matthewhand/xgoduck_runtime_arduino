"""Compare V5 backpack layouts on matched obstacle starts and promote each independently."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import lru_cache, partial
from hashlib import sha256
from importlib import import_module
from itertools import product
import json
from pathlib import Path
import runpy


obstacle = import_module('check-tail-skate-obstacles')
rise, triple = obstacle.rise, obstacle.triple
EXAMPLES_PATH = triple.TOOLS / 'duck-hardware-examples.json'
EXAMPLES = triple.read_json(EXAMPLES_PATH)
GUARDS = rise.lean.guards.DESIGNS
HINGES = {1: (), **rise.wave.HINGES}
JOBS = {}


def layout(label, kind, **options):
    return dict(label=label, kind=kind, **options)


LAYOUTS = {
    'stock': layout('Stock V5', 'stock'),
    'fixed-rails': layout('Fixed rails only', 'fixed-rails'),
    'receiver-empty': layout('Recessed receiver only', 'receiver'),
    'plain-guard': layout('Removable plain guard', 'guard', profile='removable-rails/plain-guard-profile.json'),
    'round-guard': layout('Rounded everyday guard', 'guard', profile='rounded-guard/rounded-profile.json'),
    **{f'charging-{label}': layout(f'Wired charging · {label} ({mass:.1f} g)', 'envelope',
                                    modules=triple.cases_for(dict(triple.DEFAULT, moves=['skate'], builds=['backpack'],
                                                faults=['nominal'], pack_g=mass))[0]['modules'])
       for label, mass in triple.PACK['mass_g'].items()},
    **{key: layout(label, 'envelope', modules=EXAMPLES[key]) for key, label in (
        ('box_guard_control', 'Box guard envelope'), ('rounded_guard', 'Rounded guard envelope'),
        ('rounded_guard_plus_usb_hub', 'Rounded guard + compact hub'),
        ('v5_cushioned_guard_30g', 'Cushioned guard (30 g)'),
        ('retail_hub_square_55g', 'Rounded guard + square hub (55 g)'),
        ('retail_hub_horizontal_60g', 'Rounded guard + wide hub (60 g)'),
        ('retail_hub_horizontal_90g', 'Rounded guard + wide hub (90 g)'))},
    'printable-tail': layout('Printable passive tail', 'printable', hinges=2),
    'prior-skid-tail': layout('Earlier 167 mm tail + roll shoes', 'skid-tail', hinges=1),
    **{f'tail-{count}-{guard}': layout(f'{count}-hinge tail · {GUARDS.get(guard, "no cover")}',
                                      'tail', hinges=count, guard=guard)
       for count, guard in product(HINGES, ('bare', *GUARDS))},
    **{f'tail-stack-{count}': layout(f'Roll-shoe tail + empty stack ({count} cartridges)', 'stack',
                                     hinges=1, cartridges=count) for count in range(3)},
    **{f'shoulder-{pose}-{mount}': layout(f'Shoulder feeler · {pose} · {mount}', 'shoulder',
                                         pose=pose, tail=mount == 'tail', hinges=int(mount == 'tail'))
       for mount, pose in product(('base', 'tail'), ('closed', 'open'))},
    'shoulder-deck': layout('Shoulder deck only', 'shoulder', pose='removed', tail=False),
    'tail-speed-reference': layout('Standard-weight tail · faster command', 'tail',
                                   hinges=3, guard='low-scales', speed=.36),
    **{f'heavy-{percent}-{bias}': layout(f'+{percent}% tail · {"forward tilt" if bias == "tilt" else "standard head"}',
                                        'tail', hinges=3, guard='low-scales', tail_mass_scale=1 + percent/100,
                                        speed=.36, head_bias_deg=(-8., -4.) if bias == 'tilt' else (0., 0.))
       for percent, bias in product((25, 50), ('standard', 'tilt'))},
}


@lru_cache
def cad(path):
    return runpy.run_path(str(path))


def get_model(settings, design, tail_dir):
    pack_dir = tail_dir.parent / 'v5-slide-on-backpack'
    variant = settings['kind']
    if variant == 'envelope':
        return partial(triple.add_modules, modules=settings['modules']), []
    if variant == 'fixed-rails':
        return cad(tail_dir / 'rail_only.py')['configure_rails'], []
    if variant in ('receiver', 'guard'):
        receiver = cad(pack_dir / 'removable-rails/receiver_physics.py')['configure_receiver']
        if variant == 'receiver':
            return receiver, []
        configure = cad(tail_dir / 'rail_only.py')['configure_rails']
        profile = triple.read_json(pack_dir / settings['profile'])

        def guard(spec):
            receiver(spec)
            configure(spec, profile)

        return guard, []
    if variant in ('printable', 'skid-tail'):
        rise.train.prepare(tail_dir)
        return rise.train.CURVES['printable' if variant == 'printable' else 'curved'], []
    if variant == 'tail':
        guard_name = settings['guard']
        wave_hinges = HINGES[settings['hinges']]
        cover_dir = design.parent / guard_name
        if guard_name == 'bare':
            shape = cad(tail_dir / 'recovery-shapes.py')['build']
            rails = cad(pack_dir / 'removable-rails/receiver_physics.py')['exchange_installed_rails']

            def mount(spec):
                shape(spec, length_mm=167, width_factor=.9, wave_hinges=wave_hinges)
                rails(spec)
        else:
            mount = rise.lean.configure(tail_dir, triple.read_json(cover_dir / 'physics.json'),
                                        wave_hinges=wave_hinges)
        factor = settings.get('tail_mass_scale', 1.)

        def weighted_tail(spec):
            mount(spec)
            if factor != 1.:
                for body in spec.bodies:
                    if body.name.startswith('study_link_'):
                        for geom in body.geoms:
                            geom.mass *= factor

        return weighted_tail, [] if guard_name == 'bare' else triple.read_json(cover_dir / 'mesh.json')
    if variant == 'stack':
        return partial(cad(pack_dir / 'stack/check-empty.py')['fit'], count=settings['cartridges']), []
    if variant == 'shoulder':
        return partial(cad(pack_dir / 'check-shoulder-pointer.py')['add_stack'],
                       pose=settings['pose'], tail=settings['tail']), []
    return lambda spec: None, []


def initialize(paths, controllers, retry):
    JOBS.update(paths=paths, controllers=controllers, retry=retry)


def simulate(build, trial, level):
    settings = LAYOUTS[build]
    paths = JOBS['paths']
    attachment, mesh = get_model(settings, paths[0], paths[2])
    result = obstacle.run_drop(trial, paths, JOBS['controllers'], JOBS['retry'], level=level,
                               attachment=attachment, guard_mesh=mesh, speed=settings.get('speed'),
                               head_bias_deg=settings.get('head_bias_deg', (0., 0.)),
                               module_contacts=bool(settings.get('modules')))
    if result['skate']['terrain']['tail_hinges'] != settings.get('hinges', 0):
        raise ValueError('Unexpected tail hinge count.')
    if not triple.valid_result(result):
        raise ValueError('Invalid course trace.')
    return result


def run_level(pool, builds, level, seed, settings, workers, previous=None):
    starts = obstacle.qualification_starts(seed, level)
    identities, arguments = [], {}
    for index, trial in enumerate(starts, 1):
        height, grip, lateral, yaw = trial
        for build in builds:
            config = LAYOUTS[build]
            case = dict(build=build, move='skate', modules=config.get('modules', []), fault={},
                        terrain='ledge', grip=grip, drop_m=height, start_offset_m=lateral,
                        start_heading_deg=yaw, trial_index=index, suite=f'level-{level}', course_level=level,
                        tail_hinges=config.get('hinges', 0), scenario=dict(kind='skate-getup', variant='ledge'))
            key = sha256(json.dumps([case, config, settings], sort_keys=True).encode()).hexdigest()
            identities.append(dict(case=case, key=key, label=f"{config['label']} · Trial {index}"))
            arguments[key] = build, trial, level
    batch = triple.BatchStore.create(triple.CACHE, dict(schema=triple.REPLAY_SCHEMA,
        runner=triple.runner_identity(), settings={}, training=settings, cases=identities))
    print(f"Level {level} replay {batch.manifest['id']} · {len(identities)} runs", flush=True)
    counters = {build: Counter() for build in builds}
    pending = {}
    reused = 0

    def store(row):
        batch.save(row)
        build = row['case']['build']
        counter = counters[build]
        counter[row['state']] += 1
        if sum(counter.values()) == len(starts):
            print(f"{LAYOUTS[build]['label']}: {counter['passed']}/{len(starts)} clean"
                  f" ({counter['error']} errors)", flush=True)

    old = {} if previous is None else {
        (row['case']['build'], row['case']['trial_index']): row for row in previous.manifest['cases']
    }
    old_settings = {} if previous is None else previous.manifest['training']
    for item in identities:
        case = item['case']
        existing = old.get((case['build'], case['trial_index']))
        config = LAYOUTS[case['build']]
        guard = config.get('guard')
        has_profile = not guard or guard == 'bare' or any(
            path.replace('\\', '/').endswith(f'/{guard}/physics.json')
            for path in old_settings.get('source_sha256', {})
        )
        same_build = existing and old_settings['backpack_layouts'][case['build']] == settings['backpack_layouts'][case['build']]
        if same_build and existing['case'] == case and has_profile:
            prior = previous.case(existing['key'])
            if prior['state'] in ('passed', 'failed') and triple.valid_result(prior['result']):
                store(triple.completed_row(item, prior['result']))
                reused += 1
                continue
        pending[pool.submit(simulate, *arguments[item['key']])] = item
    for future in as_completed(pending):
        item = pending[future]
        try:
            row = triple.completed_row(item, future.result())
        except Exception as exc:
            row = triple.error_row(item, exc)
            print(f"{item['label']}: {exc}", flush=True)
        store(row)
    batch.save_compute(dict(workers=workers, reused=reused, ran=len(pending)))
    result = batch.report(include_trace=False)
    if result['state'] == 'complete':
        triple.atomic_json(batch.path / 'summary.json', result)
    promotion = [build for build in builds if counters[build]['passed'] >= obstacle.PROMOTION_PASSES]
    return result, counters, promotion


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('design', type=Path)
    parser.add_argument('lean_controller', type=Path)
    parser.add_argument('reference', type=Path)
    parser.add_argument('retry_report', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--tail-dir', type=Path, default=rise.train.TAIL_DIR)
    parser.add_argument('--seed', type=int, default=814)
    parser.add_argument('--jobs', type=int, default=6, choices=range(1, 9))
    parser.add_argument('--build', action='append', choices=LAYOUTS)
    parser.add_argument('--reuse-level-one', help='Reuse completed cases from a previous Level 1 batch.')
    args = parser.parse_args()
    original, retry = map(triple.read_json, (args.reference, args.retry_report))
    if retry['training']['reference'] != original['id']:
        raise ValueError('The retry and original qualification reports must match.')
    bases = dict.fromkeys(args.build or LAYOUTS)
    sources = (Path(__file__), Path(obstacle.__file__), Path(rise.__file__), Path(rise.lean.__file__),
               EXAMPLES_PATH, args.reference, args.retry_report, args.lean_controller)
    profiles = tuple(path for name in GUARDS for path in (args.design.parent / name).glob('*.json')
                     if path.name in ('mesh.json', 'physics.json'))
    settings = dict(backpack_layouts={key: json.loads(json.dumps(LAYOUTS[key])) for key in bases}, qualification_seed=args.seed,
                    promotion_passes=obstacle.PROMOTION_PASSES, reference=original['id'], retry_report=retry['id'],
                    source_sha256={str(path): sha256(path.read_bytes()).hexdigest() for path in (*sources, *profiles)})
    previous = None
    if args.reuse_level_one:
        previous = triple.BatchStore(triple.CACHE, args.reuse_level_one)
        old = previous.manifest['training']
        unchanged = all(settings[key] == old[key] for key in ('qualification_seed', 'reference', 'retry_report'))
        for path, digest in old['source_sha256'].items():
            # This script publishes the batch. The referenced physics modules must still match.
            if path != str(Path(__file__)) and settings['source_sha256'].get(path) != digest:
                unchanged = False
        if not unchanged:
            raise ValueError('The previous batch used different course inputs or physics.')
    paths = args.design, args.lean_controller, args.tail_dir
    summaries = []
    with ProcessPoolExecutor(max_workers=args.jobs, initializer=initialize,
                             initargs=(paths, original['training']['selected'], retry['training']['retry'])) as pool:
        for level in (1, 2):
            report, counts, promoted = run_level(pool, bases, level, args.seed, settings, args.jobs,
                                                 previous if level == 1 else None)
            triple.atomic_json(args.output / f'level-{level}.json', report)
            summaries.append(dict(level=level, report=report['id'], counts=counts, promoted=promoted))
            triple.atomic_json(args.output / 'results.json', summaries)
            if not promoted:
                break
            bases = promoted


if __name__ == '__main__':
    main()
