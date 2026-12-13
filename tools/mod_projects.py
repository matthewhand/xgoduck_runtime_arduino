"""Build unsliced U1 fit plates and a four-tool, rear-opening-up Duckling.

Keep the supplied meshes and identifiers intact. The two Snapmaker Orca 2.4.2
profiles live beside this module so rebuilding requires no local printer state.
"""

from io import BytesIO
import json
from pathlib import Path
import re
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

MODEL = '3D/3dmodel.model'
SETTINGS = 'Metadata/model_settings.config'
PROFILE = 'Metadata/project_settings.config'
SHELL = '3D/Objects/06-charging-backpack_1_3.model'
PROFILES = Path(__file__).parent / 'u1'


def omit(xml, pattern, count=1):
    """Excise whole records without rounding coordinates or losing namespaces."""
    result, found = re.subn(pattern, b'', xml, flags=re.DOTALL)
    if found != count:
        raise ValueError(f'Unexpected U1 project layout for {pattern!r}')
    return result


def metadata(node, **attrs):
    for key, value in attrs.items():
        ET.SubElement(node, 'metadata', key=key, value=str(value))


def head_only(source):
    """The cap already ships on the small fit plate. Rotate the whole assembly together."""
    model = source.read(MODEL)
    for key in (b'5', b'7'):  # rear cap mesh and the object referencing it
        model = omit(model, b'<object id="' + key + b'".*?</object>')
    model = omit(model, b'<item objectid="7"[^>]*/>')
    settings = omit(source.read(SETTINGS), b'<object id="7".*?</object>')
    if b'cap' in model.lower() or b'cap' in settings.lower():
        raise ValueError('Unexpected cap reference')

    # +Y in the source is the open back of the camera pocket. Place that
    # surface upward, away from the bed, so supports can be reached.
    points = re.findall(rb'<vertex x="([^"]+)" y="([^"]+)" z="([^"]+)"', model)
    x, y, z = (list(map(float, axis)) for axis in zip(*points))
    offset = (135 - (min(x)+max(x))/2, 135 + (min(z)+max(z))/2, -min(y))
    transform = '1 0 0 0 0 1 0 -1 0 ' + ' '.join(f'{v:.9f}' for v in offset)
    item = f'<item objectid="6" transform="{transform}" printable="1" />'
    model, count = re.subn(rb'<item objectid="6"[^>]*/>', item.encode(), model)
    if count != 1:
        raise ValueError('Expected one Duckling assembly')
    config = ET.fromstring(settings)
    plate = ET.SubElement(config, 'plate')
    metadata(plate, plater_id=1, plater_name='Duckling head, pocket up', locked='false',
             filament_map_mode='Auto For Flush', filament_maps='1 2 3 4')
    metadata(ET.SubElement(plate, 'model_instance'), object_id=6, instance_id=0, identify_id=63)
    ET.SubElement(config, 'assemble')
    return model, config, {}


def fit_plate(source, *, body_only):
    """Discard the stored toolpaths and references to thumbnails the source lacks."""
    model = omit(source.read(MODEL), b'<metadata name="Thumbnail_[^"]*">[^<]*</metadata>', 2)
    model = re.sub(rb'<metadata name="OrcaSlicer">[^<]*</metadata>', b'', model)
    config = ET.fromstring(source.read(SETTINGS))
    plate = config.find('plate')
    plate.remove(plate.find("metadata[@key='gcode_file']"))
    refs = '3D/_rels/3dmodel.model.rels'
    links = source.read(refs)
    if body_only:
        model = omit(model, b'<object id="6".*?</object>')
        model = omit(model, b'<item objectid="6"[^>]*/>')
        config.remove(config.find("object[@id='6']"))
        plate.find("metadata[@key='plater_name']").set('value', 'V5 torso and battery holder')
        for part in plate.findall('model_instance'):
            if part.find("metadata[@key='object_id']").get('value') == '6':
                plate.remove(part)
        links = omit(links, b'<Relationship Target="/' + re.escape(SHELL.encode()) + b'"[^>]*/>')
    extras = {
        refs: links,
        '_rels/.rels': omit(source.read('_rels/.rels'), b'<Relationship Target="/Metadata/[^>]*/>', 3),
        '[Content_Types].xml': omit(source.read('[Content_Types].xml'), b'<Default Extension="gcode"[^>]*/>'),
    }
    return model, config, extras


def u1_project(data, *, camera=False, body_only=False):
    out = BytesIO()
    with ZipFile(BytesIO(data)) as source, ZipFile(out, 'w') as target:
        model, config, updates = head_only(source) if camera else fit_plate(source, body_only=body_only)
        profile = PROFILES / ('duckling-pla.json' if camera else 'fit-pla.json')
        settings = json.loads(profile.read_bytes())
        version = settings['version']
        updates[PROFILE] = (json.dumps(settings, indent=2, sort_keys=True)+'\n').encode()
        updates[MODEL] = re.sub(rb'<metadata name="Application">[^<]*</metadata>',
                                f'<metadata name="Application">Snapmaker_Orca-{version}</metadata>'.encode(), model)
        updates[SETTINGS] = ET.tostring(config, encoding='utf-8', xml_declaration=True)
        for name in source.namelist():
            if name in updates:
                raw = updates[name]
                if name != PROFILE:
                    ET.fromstring(raw)
            elif name in ('[Content_Types].xml', '_rels/.rels') or (
                    name.startswith('3D/Objects/') and not (body_only and name == SHELL)):
                raw = source.read(name)
            else:
                continue
            target.writestr(ZipInfo(name), raw, ZIP_DEFLATED)
    return out.getvalue()
