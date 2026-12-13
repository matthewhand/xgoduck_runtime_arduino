"""Inspect the shipped mod library and optionally every bed in exported builds."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import posixpath
import struct
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from zlib import crc32

from u1.check_slices import PROJECTS, digest, intrusion

SIM = Path(__file__).resolve().parents[1] / 'assets/sim'
STOCK = json.loads((SIM / 'v5-stock-map.json').read_bytes())
MAP = json.loads((SIM / 'v5-mod-pack.json').read_bytes())
PLATES = [part for plate in STOCK['plates'] for part in plate]
BY_ID = {p['id']: p for p in PLATES}
VERTEX = re.compile(rb'<vertex x="([^"]+)" y="([^"]+)" z="([^"]+)"')


def check_edges(name, triangles):
    """Every shared edge should appear exactly once in each direction."""
    edges = set()
    for a,b,c in triangles:
        assert a != b and b != c and c != a, name
        for u,v in ((a,b), (b,c), (c,a)):
            assert (u, v) not in edges, name
            edges.add((u, v))
    assert edges and all((b, a) in edges for a, b in edges), name


def check_u1(archive, root, name):
    """Compare the new plate and every surviving mesh to the original U1 project."""
    camera = name.endswith('head-only.3mf')
    body_only = name.endswith('torso-only-u1.3mf')
    original = ('duckling-u1-four-colour.3mf' if camera else
                'v5-torso-backpack-fit-u1.3mf' if body_only else Path(name).name)
    ids = ['6'] if camera else ['2', '4'] if body_only else ['2', '4', '6']
    with ZipFile(SIM / original) as source:
        config = json.loads(archive.read('Metadata/project_settings.config'))
        count = 4 if camera else 1
        assert config['printer_model'] == 'Snapmaker U1' and config['nozzle_diameter'] == ['0.4']*4
        assert config['layer_height'] == '0.2' and config['filament_type'] == ['PLA']*count
        assert config['version'] == '2.4.2' and config['curr_bed_type'] == 'Textured PEI Plate'
        for key in ('textured_plate_temp', 'textured_plate_temp_initial_layer'):
            assert config[key] == ['60']*count
        assert config['enable_support'] == '1'
        assert config['support_type'] == ('tree(auto)' if camera else 'normal(auto)')
        assert config['support_on_build_plate_only'] == ('0' if camera else '1')
        assert all('gcode' not in path for path in archive.namelist())
        for path in archive.namelist():
            if path.endswith('.rels'):
                for rel in ET.fromstring(archive.read(path)):
                    assert rel.get('Target').lstrip('/') in archive.namelist()
            if path.startswith('3D/Objects/'):
                assert archive.read(path) == source.read(path)
        source_xml = source.read('3D/3dmodel.model')
        original_root = ET.fromstring(source_xml)
        items = root.findall('.//{*}item')
        assert [item.get('objectid') for item in items] == ids
        settings = ET.fromstring(archive.read('Metadata/model_settings.config'))
        assert sorted(o.get('id') for o in settings.findall('object')) == ids
        assert [p.get('value') for p in settings.findall("plate/model_instance/metadata[@key='object_id']")] == ids
        if camera:
            assert [p.get('value') for p in settings.findall("object/part/metadata[@key='extruder']")] == ['1','2','3','4']
            assert [o.get('objectid') for o in root.findall('.//{*}component')] == ['1','2','3','4']
            original_meshes = re.findall(b'<mesh>.*?</mesh>', source_xml, re.S)
            meshes = re.findall(b'<mesh>.*?</mesh>', archive.read('3D/3dmodel.model'), re.S)
            assert len(meshes) == 4 and meshes == original_meshes[:4]
            transform = list(map(float, items[0].get('transform').split()))
            assert transform[:9] == [1,0,0,0,0,1,0,-1,0]  # Pocket faces up.
            points = [tuple(map(float, vertex)) for mesh in meshes for vertex in VERTEX.findall(mesh)]
            x, y, z = zip(*points)
            assert abs(min(y)+transform[11]) < .001
            assert abs(min(x)+max(x)+2*transform[9]-270) < .001
            assert abs(-max(z)-min(z)+2*transform[10]-270) < .001
        else:
            for item in items:
                original_item = original_root.find(f".//{{*}}item[@objectid='{item.get('objectid')}']")
                assert item.attrib == original_item.attrib
            assert len([p for p in archive.namelist() if p.startswith('3D/Objects/')]) == len(ids)
            if body_only:
                assert b'charging' not in archive.read('3D/3dmodel.model')


def project(raw, name):
    with ZipFile(BytesIO(raw)) as archive:
        assert archive.testzip() is None
        for path in ('[Content_Types].xml', '_rels/.rels'):
            ET.fromstring(archive.read(path))
        xml = archive.read('3D/3dmodel.model')
        root = ET.fromstring(xml)
        assert root.get('unit') == 'millimeter', name
        assert root.findall('.//{*}item'), name
        for mesh in root.findall('.//{*}mesh'):
            check_edges(name, ((t.get('v1'), t.get('v2'), t.get('v3')) for t in mesh.find('{*}triangles')))
        if name.startswith('01-Fit/') or name.endswith('duckling-u1-head-only.3mf'):
            check_u1(archive, root, name)
            return
        if not name.startswith(('05-Mouth/', '08-Art/')):
            assert raw == (SIM / Path(name).name).read_bytes()
            return
        # A material should never become a separate build item. Recheck
        # the actual saved locations, including the rotated tooth coupon.
        item, = root.findall('.//{*}item')
        parent = root.find(f".//{{*}}object[@id='{item.get('objectid')}']")
        children = parent.findall('.//{*}component')
        assert len(children) == (3 if name.startswith('08-Art/head_bottom-keyed') else 2)
        materials = [b.get('name') for b in root.findall('.//{*}base')]
        assert len(materials) == len(children)
        for i, child in enumerate(children):
            obj = root.find(f".//{{*}}object[@id='{child.get('objectid')}']")
            assert obj.get('pindex') == str(i) and obj.get('name') == materials[i], name
            assert obj.find('.//{*}triangle') is not None and not child.get('transform')
        t = list(map(float, item.get('transform').split()))
        assert t[:9] == [1,0,0,0,1,0,0,0,1]
        xyz = [tuple(map(float, p)) for p in VERTEX.findall(xml)]
        assert len(xyz) == xml.count(b'<vertex ') > 0
        for i, axis in enumerate(zip(*xyz)):
            lo, hi = min(axis) + t[9+i], max(axis) + t[9+i]
            if i == 2:
                assert abs(lo) < .001 and hi < 270, (name, lo, hi)
            else:
                assert lo > 5 and hi < 265 and abs(lo+hi-270) < .001, (name, lo, hi)


def check_full_arc():
    # The support ring enters the USB region even though its start and
    # endpoint are identical. Retractions and extruder-only primes do not.
    data = ';Z:30\n;TYPE:Support\nG1 X10 Y10\nG2 X10 Y10 I1 J0 E.2\nG1 E1\n'
    assert intrusion(data, {'usb_side': [(11.8, 12.2, 9.8, 10.2, 29, 31)]}) == {'usb_side': 1}


def check_archive():
    raw = (SIM / 'v5-mod-pack.zip').read_bytes()
    assert (len(raw), sha256(raw).hexdigest(), crc32(raw)) == (MAP['bytes'], MAP['sha256'], MAP['crc'])
    assert len(BY_ID) == 50
    for index, bed in enumerate(STOCK['plates'], 1):
        for part in bed:
            lo, hi = part['bounds']
            assert min(lo) > 5 and max(hi) < 265
            assert (part['slot'] == 4) == (index == 4)
    with ZipFile(BytesIO(raw)) as archive:
        assert archive.testzip() is None
        assert archive.namelist() == list(MAP['entries'])
        sums = dict(reversed(line.split('  ', 1)) for line in archive.read('SHA256SUMS.txt').decode().splitlines())
        assert set(sums) == set(archive.namelist()) - {'SHA256SUMS.txt'}
        reports = json.loads((Path(__file__).parent / 'u1/slice-report.json').read_bytes())
        assert set(reports) == set(PROJECTS)
        for stem, receipt in reports.items():
            key, = [name for name in archive.namelist() if name.endswith('/' + stem + '.3mf')]
            assert archive.read(key) == (SIM / (stem + '-242.3mf')).read_bytes(), stem
            assert digest(BytesIO(archive.read(key))) == receipt['project_digest'], stem
            assert all(value == 0 for field, value in receipt.get('support_moves', {}).items()
                       if field != 'usb_side')
        for name, entry in MAP['entries'].items():
            obj = archive.getinfo(name)
            assert not name.startswith('/') and '..' not in Path(name).parts
            assert obj.CRC == entry['crc'] and obj.file_size == entry['bytes']
            assert obj.compress_size == entry['size'] and obj.compress_type == entry['method']
            assert entry['offset'] == obj.header_offset + 30 + len(name.encode()) + len(obj.extra)
            data = archive.read(name)
            if name in sums:
                assert sha256(data).hexdigest() == sums[name]
            if name.endswith('.3mf'):
                project(data, name)
            if name.endswith('.stl'):
                count, = struct.unpack_from('<I', data, 80)
                assert count > 0 and 84+count*50 == len(data)
                check_edges(name, ((r[3:6], r[6:9], r[9:12]) for r in struct.iter_unpack('<12fH', data[84:])))
        assert json.loads(archive.read('Checks/head-fit.json'))['stock_sha256'] == STOCK['sha256']
        receiver = json.loads(archive.read('Checks/rear-fit.json'))['receiver_sha256']
        assert receiver == sha256((SIM / 'v5-receiver-rail-fit-u1.3mf').read_bytes()).hexdigest()
    print('PASS library hashes, 50 stock placements, centred multipart assemblies and U1 projects')
    return sums


def check_gallery():
    """Keep the study downloads consistent with the current deck and printable guides."""
    bundles = list(SIM.glob('*.zip'))
    with ZipFile(SIM / 'v5-mod-pack.zip') as pack, ZipFile(SIM / 'stack-deck-fit.zip') as stack:
        for name in ('camera-deck.stl', 'upper-deck.stl', 'side-pin.stl', 'cartridge-pin.stl', 'stack-cartridge.stl'):
            assert stack.read('print/' + name) == pack.read('04-Deck/' + name)
        assert json.loads(stack.read('stack-fit.json'))['fastener_length_mm'] == 12
    for path in bundles:
        with ZipFile(path) as archive:
            assert archive.testzip() is None, path.name
            for name in archive.namelist():
                if not name.endswith('.md'):
                    continue
                for link in re.findall(r'\]\(([^)]+)\)', archive.read(name).decode()):
                    if not link.startswith(('http://','https://','#')):
                        relative = posixpath.join(posixpath.dirname(name), link.split('#')[0])
                        assert posixpath.normpath(relative) in archive.namelist(), (path.name, name, link)
    print(f'PASS {len(bundles)} download archives, local guide links and deck consistency')


def check_build(path, sums):
    identifiers, beds = set(), set()
    with ZipFile(path) as archive:
        assert archive.testzip() is None
        assert len(archive.namelist()) == len(set(archive.namelist()))
        checklist = archive.read('PRINT-PLAN.md').decode()
        for name in archive.namelist():
            if name == 'PRINT-PLAN.md':
                continue
            raw = archive.read(name)
            if not name.startswith('00-Stock/'):
                assert sha256(raw).hexdigest() == sums[name], name
                assert name == 'PRINT.md' or name in checklist
                continue
            bed = int(name.split('-')[2])
            assert bed not in beds and bed != 5
            beds.add(bed)
            with ZipFile(BytesIO(raw)) as project_file:
                assert project_file.testzip() is None
                xml = project_file.read('3D/3dmodel.model')
                assert b'gcode' not in xml.lower()
                # Object IDs are those of the source assembly, including repeats.
                items = re.findall(rb'<item objectid="(\d+)" transform="([^"]+)"/>', xml)
                assert len(items) == xml.count(b'<object ') > 0
                for key, transform in items:
                    part = BY_ID[int(key)]
                    assert part in STOCK['plates'][bed-1] and key not in identifiers
                    identifiers.add(key)
                    assert part['transform'] == transform.decode()
                    assert part['name'] in checklist
                assert sum(BY_ID[int(k)]['triangles'] for k, _ in items) == xml.count(b'<triangle ')
        assert {1,2,3,4,7,9} <= beds and (6 in beds) != ('01-Fit/v5-receiver-rail-fit-u1.3mf' in archive.namelist())
    print(f'PASS {path.name}: {len(beds)} stock beds, {len(identifiers)} parts')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exports', type=Path, nargs='*')
    args = parser.parse_args()
    check_full_arc()
    checksums = check_archive()
    check_gallery()
    for item in args.exports:
        for path in (sorted(item.glob('*.zip')) if item.is_dir() else [item]):
            check_build(path, checksums)
