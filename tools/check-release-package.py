"""Check a committed Duck Lab release and its rollback on a temporary offline app."""

import argparse
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile


deploy = import_module('deploy-duck-lab')
POLICY_BACKEND = ('python/policy.py', 'python/walk_sim.py')


def check(base):
    base = deploy.revision(base)
    with TemporaryDirectory() as directory:
        root = Path(directory)
        app = root / 'app'
        bundle = root / 'release.zip'
        release = deploy.package(bundle, 'HEAD', base)
        with ZipFile(bundle) as archive:
            for name in POLICY_BACKEND:
                assert archive.read('files/' + name) == deploy.git('show', f'{release}:{name}'), name
                assert archive.read('base/' + name) == deploy.git('show', f'{base}:{name}'), name

        for name in deploy.EXPERIMENT_BASE:
            path = app / 'assets' / 'experiments' / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        for name in deploy.FILES:
            (app / name).parent.mkdir(parents=True, exist_ok=True)

        local_note = b'\n# Site-specific adjustment retained across releases.\n'
        for name in deploy.BACKEND:
            original = deploy.git('show', f'{base}:{name}')
            if name in POLICY_BACKEND:
                original += local_note
            (app / name).write_bytes(original)
        original_files = {path: path.read_bytes() for path in app.rglob('*') if path.is_file()}

        deploy.install(bundle, app)
        for name in POLICY_BACKEND:
            assert (app / name).read_bytes() == deploy.git('show', f'{release}:{name}') + local_note, name

        deploy.restore(root / 'backup', app)
        restored_files = {path: path.read_bytes() for path in app.rglob('*') if path.is_file()}
        assert restored_files == original_files, 'Rollback did not restore the original file set and contents'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default='HEAD', help='Committed backend revision before the update')
    check(parser.parse_args().base)
    print('PASS: release includes, merges and restores the policy and simulation backends')
