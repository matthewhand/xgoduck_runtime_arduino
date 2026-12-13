"""Build the V5 parts library from the hardware fork, plus a browser slice index."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
import re
from pathlib import Path
from struct import unpack_from
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo
from zlib import crc32

from mod_projects import u1_project

ROOT = Path(__file__).resolve().parents[1]
SIM = ROOT / 'assets/sim'


def sources(acc):
    mod = acc / 'v5-mod-pack'
    fresh = mod / 'print'
    back = acc / 'v5-slide-on-backpack'
    tail = acc / 'v5-raptor-tail'
    beak = acc / 'v5-dino-beak'
    face = acc / 'v5-face-plates/magnetic/print'
    yield 'PRINT.md', mod / 'PRINT.md'
    for record in sorted(fresh.glob('*-fit.json')):
        yield 'Checks/' + record.name, record
    for name in ('v5-receiver-rail-fit-u1', 'v5-torso-backpack-fit-u1'):
        yield f'01-Fit/{name}.3mf', SIM / (name + '.3mf')
    yield '01-Fit/v5-torso-only-u1.3mf', SIM / 'v5-torso-backpack-fit-u1.3mf'
    yield '02-Rear/rounded-guard-5p92.stl', back / 'rounded-guard/combined/rounded-protective-cover.stl'
    yield '02-Rear/plain-protective-cover.stl', back / 'removable-rails/print/plain-protective-cover.stl'
    yield '02-Rear/low-scales-tail-cover.stl', fresh / 'low-scales-tail-cover.stl'
    yield '02-Rear/tail-cover-with-runners.stl', tail / 'roll-shoe-cover/tail-cover-with-runners.stl'
    for path in sorted((tail / 'print').glob('*.stl')):
        yield ('02-Rear/' if path.name == 'tail-cover.stl' else '03-Tail/') + path.name, path
    for path in sorted(fresh.glob('curve-*.stl')):
        yield '03-Tail/' + path.name, path
    for path in sorted((back / 'stack/print').glob('*.stl')):
        yield '04-Deck/' + path.name, path
    yield '04-Deck/duckling-u1-fit-test.3mf', back / 'grove-shoulder/duckling-u1-fit-test.3mf'
    yield '04-Deck/duckling-u1-head-only.3mf', back / 'grove-shoulder/duckling-u1-four-colour.3mf'
    for path in sorted((beak / 'coprint/print').glob('*.3mf')):
        yield '05-Mouth/' + path.name, fresh / path.name if path.name.startswith('head_bottom') else path
    for path in sorted((beak / 'print').glob('upper-*.stl')):
        if path.name.startswith('upper-fit') or path.name == 'upper-tusks.stl':
            yield '05-Mouth/' + path.name, path
    for path in sorted(face.glob('*.stl')):
        if path.name in ('jaw-flush-cheek-pockets-and-chin-hatch.stl', 'magnetic-mask.stl'):
            continue
        yield '06-Face/' + path.name, fresh / path.name if path.name.startswith('face-') else path
    yield '06-Face/magnetic-mask-wide.stl', fresh / 'magnetic-mask-wide.stl'
    yield '07-Arms/three-claw-necklace.stl', tail / 'necklace/three-claw-necklace.stl'
    for path in sorted((acc / 'v5-shell-art/print').glob('*-flush.3mf')):
        yield '08-Art/' + path.name, fresh / path.name if (fresh / path.name).exists() else path
    for path in sorted(fresh.glob('head_bottom-keyed-teeth-*-flush.3mf')):
        yield '08-Art/' + path.name, path


def centre_project(data):
    """Move one multipart object to the U1 centre, keeping child transforms intact."""
    out = BytesIO()
    with ZipFile(BytesIO(data)) as source, ZipFile(out, 'w') as result:
        for name in source.namelist():
            raw = source.read(name)
            if name == '3D/3dmodel.model':
                xy = [(float(x), float(y)) for x, y in re.findall(rb'<vertex x="([^"]+)" y="([^"]+)"', raw)]
                offset = [135 - (min(axis) + max(axis)) / 2 for axis in zip(*xy)]
                prefix = b'1 0 0 0 1 0 0 0 1 0 0 '
                if len(offset) != 2 or raw.count(b'<item ') != 1 or raw.count(b'transform="' + prefix) != 1:
                    raise ValueError('Expected an uncentred, registered assembly')
                updated = f'1 0 0 0 1 0 0 0 1 {offset[0]:.7f} {offset[1]:.7f} '.encode()
                raw = raw.replace(b'transform="' + prefix, b'transform="' + updated)
            result.writestr(ZipInfo(name), raw, ZIP_DEFLATED)
    return out.getvalue()


def package(hardware, output):
    kit = output / 'v5-mod-pack.zip'
    files = {}
    with ZipFile(kit, 'w') as archive:
        for name, path in sources(hardware / 'accessories'):
            if name in files or not path.is_file():
                raise ValueError(f'Duplicate or missing source: {path}')
            data = path.read_bytes()
            if name.startswith('01-Fit/') or name.endswith('duckling-u1-head-only.3mf'):
                data = u1_project(data, camera=name.startswith('04-Deck/'),
                                  body_only=name.endswith('v5-torso-only-u1.3mf'))
                # Keep individual downloads identical to the kit. The original
                # upstream Orca assets remain inputs for the historical checks.
                (output / Path(name).name.replace('.3mf', '-242.3mf')).write_bytes(data)
            if name.startswith(('05-Mouth/', '08-Art/')) and name.endswith('.3mf'):
                data = centre_project(data)
            if path.suffix in ('.md', '.json'):
                data = data.replace(b'\r\n', b'\n')
            files[name] = sha256(data).hexdigest()
            archive.writestr(ZipInfo(name), data, ZIP_STORED if name.endswith('.3mf') else ZIP_DEFLATED)
        archive.writestr(ZipInfo('SHA256SUMS.txt'), ''.join(f'{h}  {n}\n' for n, h in files.items()))
    raw = kit.read_bytes()
    entries = {}
    with ZipFile(kit) as archive:
        if archive.testzip():
            raise ValueError('Unreadable archive')
        for member in archive.infolist():
            start = member.header_offset
            name, extra = unpack_from('<HH', raw, start + 26)
            entries[member.filename] = dict(offset=start+30+name+extra, size=member.compress_size,
                                            bytes=member.file_size, crc=member.CRC, method=member.compress_type)
    index = dict(sha256=sha256(raw).hexdigest(), crc=crc32(raw), bytes=len(raw), entries=entries)
    (output / 'v5-mod-pack.json').write_text(json.dumps(index, indent=2) + '\n', encoding='utf8')
    print(f'{len(entries)} entries, {len(raw)} bytes, SHA-256 {index["sha256"]}')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--hardware', type=Path, default=ROOT.parent / 'xgoduck_hardware')
    cli.add_argument('--output', type=Path, default=SIM)
    args = cli.parse_args()
    package(args.hardware, args.output)
