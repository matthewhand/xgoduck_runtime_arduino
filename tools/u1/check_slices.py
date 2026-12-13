"""Audit Snapmaker Orca 2.4.2 exports without connecting to a printer.

Each <project stem>/ directory contains an input.3mf, the CLI result.json
and plate_1.gcode. Coordinates assume the shipped placements, without auto
arrange, and the slicer's relative E, absolute XY and ;TYPE layer comments.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from math import atan2, ceil, cos, hypot, sin, tau
from pathlib import Path
import re
from zipfile import ZipFile

PROJECTS = ('v5-receiver-rail-fit-u1', 'v5-torso-only-u1', 'v5-torso-backpack-fit-u1',
            'duckling-u1-head-only')
MOTION = re.compile(r'^(G[0123])\s')
PARAMS = re.compile(r'([XYIJE])(-?(?:\d+\.?\d*|\.\d+))')
SUPPORT = {'Support', 'Support interface'}


def digest(project):
    """Ignore ZIP compressor and timestamp differences across build hosts."""
    with ZipFile(project) as z:
        return sha256(b''.join(n.encode() + b'\0' + sha256(z.read(n)).digest()
                              for n in sorted(z.namelist()))).hexdigest()


def rail_pockets():
    # Receiver centred at (115, 135). Test each T-slot as two steps plus
    # the enlarged insertion mouth. Include the two latch pockets.
    for side, sign in (('left', -1), ('right', 1)):
        def box(x1, x2, y1, y2, z1, z2):
            xs = sorted((115 + sign*x1, 115 + sign*x2))
            return (*xs, 135+y1, 135+y2, z1, z2)
        for name, y in (('lower', -22), ('upper', -6.5)):
            end = y + 5.8
            yield f'{side}_{name}', [box(28.48, 29.22, y-1.8, end+1.8, 12.75, 18.65),
                                     box(29.12, 30, y-1.8, end+1.8, 14.08, 17.32),
                                     box(28.48, 30, end-1.82, end+1.82, 12.75, 18.65)]
        yield side+'_detent', [box(29, 30, -12.5, -8.8, 20, 23.3)]


def camera_pockets():
    # Local origin of the front of the socket after the V5 seated transform
    # and rotation to put the rear opening up. Positive Y now points down
    # the camera. USB is open on the left and accessible from outside.
    x, y, z = 110.528138, 144.34744, 7.55
    yield 'case', [(x-25.7, x+25.2, y-30.95, y+.45, z-.18, z+33.45)]
    yield 'cap_a', [(x-12.2, x-1.8, y-32.97, y-31.13, z+27.15, z+33.45)]
    yield 'cap_b', [(x+4.8, x+15.2, y+.73, y+2.57, z+27.15, z+33.45)]
    yield 'usb_side', [(x-29.04, x-25.7, y-20.75, y-9.75, z+7.75, z+23.75)]


def crosses(a, b, box, padding):
    """Clip the move to a rectangle expanded by half the bead width."""
    begin, end = 0, 1
    for start, stop, lo, hi in zip(a, b, box[:4:2], box[1:4:2]):
        lo, hi = lo-padding, hi+padding
        if start == stop:
            if not lo <= start <= hi:
                return False
            continue
        t0, t1 = sorted(((lo-start)/(stop-start), (hi-start)/(stop-start)))
        begin, end = max(begin, t0), min(end, t1)
        if begin > end:
            return False
    return True


def segments(a, b, command, params):
    if command not in ('G2', 'G3'):
        return [(a, b)]
    i, j = params.get('I', 0), params.get('J', 0)
    radius = hypot(i, j)
    assert radius > 0, 'Unexpected arc encoding'
    cx, cy = a[0]+i, a[1]+j
    start, target = atan2(-j, -i), atan2(b[1]-cy, b[0]-cx)
    delta = ((target-start) % tau or tau) if command == 'G3' else -((start-target) % tau or tau)
    count = ceil(abs(delta)/.025)
    angles = (start + delta*k/count for k in range(1, count))
    points = [a] + [(cx+radius*cos(t), cy+radius*sin(t)) for t in angles] + [b]
    return list(zip(points, points[1:]))


def intrusion(gcode, pockets):
    hits = {name: 0 for name in pockets}
    feature = None
    point = (0, 0)
    layer = {'Z': 0, 'HEIGHT': .2, 'WIDTH': .42}
    support = 0
    for line in gcode.splitlines():
        if line.startswith(';TYPE:'):
            feature = line[6:]
        elif line.startswith((';Z:', ';HEIGHT:', ';WIDTH:')):
            key, value = line[1:].split(':')
            layer[key] = float(value)
        match = MOTION.match(line)
        if not match:
            continue
        params = {k:float(v) for k, v in PARAMS.findall(line.split(';', 1)[0])}
        start = point
        point = params.get('X', start[0]), params.get('Y', start[1])
        # A closed arc has identical endpoints and still deposits a complete ring.
        if feature not in SUPPORT or params.get('E', 0) <= 0:
            continue
        if start == point and match[1] not in ('G2', 'G3'):
            continue
        support += 1
        path = segments(start, point, match[1], params)
        for name, boxes in pockets.items():
            for box in boxes:
                if box[4] < layer['Z'] < box[5]+layer['HEIGHT'] and any(
                        crosses(a, b, box, layer['WIDTH']/2+.005) for a, b in path):
                    hits[name] += 1
                    break
    assert support and layer['Z'] > 25
    assert all(count == 0 for name, count in hits.items() if name != 'usb_side'), hits
    return hits


def check(directory):
    result = json.loads((directory / 'result.json').read_text())
    assert result['return_code'] == 0 and len(result['sliced_plates']) == 1
    raw = (directory / 'plate_1.gcode').read_text()
    assert 'generated by Snapmaker Orca 2.4.2' in raw and 'M83' in raw
    camera = directory.name.startswith('duckling')
    tools = Counter(re.findall(r'^T([0-3])\s*$', raw, re.M))
    assert len(tools) == (4 if camera else 1)
    report = dict(project_digest=digest(directory/'input.3mf'),
                  tool_ids=sorted(map(int, tools)),
                  grams=float(re.search(r'; total filament used \[g\] = (.+)', raw)[1]),
                  estimated_time=re.search(r'; estimated printing time \(normal mode\) = (.+)', raw)[1])
    if camera or 'receiver' in directory.name:
        report['support_moves'] = intrusion(raw, dict(camera_pockets() if camera else rail_pockets()))
    return report


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('root', type=Path)
    args = cli.parse_args()
    print(json.dumps({name: check(args.root/name) for name in PROJECTS}, indent=2))
