"""Check a committed Duck Lab release and its rollback on a temporary offline app."""

import argparse
import re
from importlib import import_module
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile


deploy = import_module('deploy-duck-lab')
POLICY_BACKEND = ('python/policy.py', 'python/walk_sim.py')


def snapshot(app):
    return {p.relative_to(app): deploy.digest(p.read_bytes()) for p in app.rglob('*') if p.is_file()}


def check(base):
    base = deploy.revision(base)
    with TemporaryDirectory() as directory:
        root = Path(directory)
        app = root / 'app'
        bundle = root / 'release.zip'
        release = deploy.package(bundle, 'HEAD', base)
        with ZipFile(bundle) as archive:
            lab = 'files/assets/experiments/'
            studio = archive.read(lab + 'simulate.html').decode()
            assert 'sim/motion-studio.css' in studio and archive.read(lab + 'sim/motion-studio.css')
            assert 'href="build-test.html"' in studio
            assert archive.read(lab + 'sim/motion-recording.json')
            gallery = archive.read(lab + 'attachments.html').decode()
            for asset in re.findall(r'"([\w.-]+\.(?:gif|webp|png|jpg|zip|3mf|json))"', gallery):
                assert archive.read(lab + 'sim/' + asset), asset
            for name in deploy.MOD_ASSETS:
                assert archive.read(lab + name), name
            assert 'mod-pack.html' in studio
            assert b'location.hash' in archive.read('files/assets/mod-pack.html')
            assert archive.read(lab + 'sim/course-views.mjs')
            for name in POLICY_BACKEND:
                assert archive.read('files/' + name) == deploy.git('show', f'{release}:{name}'), name
                assert archive.read('base/' + name) == deploy.git('show', f'{base}:{name}'), name
            pinned = dict(deploy.pinned_runtime_files(archive.read('files/assets/experiments/sim/vendor-lock.json')))

        for name in (*deploy.EXPERIMENT_BASE, *pinned):
            path = app / 'assets' / 'experiments' / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(deploy.git('cat-file', 'blob', f'{release}:assets/{name}'))
        for name in deploy.FILES:
            (app / name).parent.mkdir(parents=True, exist_ok=True)

        local_note = b'\n# Site-specific adjustment retained across releases.\n'
        for name in deploy.BACKEND:
            original = deploy.git('show', f'{base}:{name}')
            if name in POLICY_BACKEND:
                original += local_note
            (app / name).write_bytes(original)
        original_files = snapshot(app)
        for name, damaged in (('sim/sim-core.mjs', None), ('sim/vendor/three/three.webgpu.js', b''),
                              ('sim/vendor/mujoco/mujoco.wasm', b'wrong version')):
            target = app / 'assets' / 'experiments' / name
            good = target.read_bytes()
            if damaged is None:
                target.unlink()
            else:
                target.write_bytes(damaged)
            before = snapshot(app)
            try:
                deploy.install(bundle, app)
            except ValueError as error:
                assert name in str(error), error
            else:
                raise AssertionError(f'Accepted damaged prerequisite {name}')
            assert snapshot(app) == before and not (root / 'backup').exists()
            target.write_bytes(good)

        interrupted = root / 'interrupted' / 'release.zip'
        interrupted.parent.mkdir()
        copyfile(bundle, interrupted)
        real_replace = Path.replace
        page = 'assets/experiments/build-test.html'

        def interrupt_after_replace(source, target):
            result = real_replace(source, target)
            if source == interrupted.parent / 'stage' / page:
                raise KeyboardInterrupt('fixture interrupt immediately after replacement')
            return result

        try:
            with patch.object(Path, 'replace', interrupt_after_replace):
                deploy.install(interrupted, app)
        except KeyboardInterrupt:
            pass
        else:
            raise AssertionError('Interrupted replacement was not exercised')
        assert snapshot(app) == original_files, 'Automatic rollback missed a replaced file'

        deploy.install(bundle, app)
        for name in POLICY_BACKEND:
            assert (app / name).read_bytes() == deploy.git('show', f'{release}:{name}') + local_note, name

        target = app / page
        installed_page = target.read_bytes()
        target.write_bytes(installed_page + b'<!-- local edit -->')
        customized = snapshot(app)
        try:
            deploy.restore(root / 'backup', app)
        except ValueError as error:
            assert page in str(error), error
        else:
            raise AssertionError('Rollback overwrote a later local edit')
        assert snapshot(app) == customized
        target.write_bytes(installed_page)
        deploy.restore(root / 'backup', app)
        deploy.restore(root / 'backup', app)
        assert snapshot(app) == original_files, 'Rollback did not restore the original file set and contents'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default='HEAD', help='Committed backend revision before the update')
    check(parser.parse_args().base)
    print('PASS: replay prerequisites, backend merge, interrupted install and repeatable rollback')
