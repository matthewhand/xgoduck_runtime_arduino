"""Refresh Duck Lab print bundles and rendered previews from the adjacent V5 hardware checkout."""
from pathlib import Path
import shutil
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT=Path(__file__).resolve().parents[1]
HARDWARE=ROOT.parent/'xgoduck_hardware'/'accessories'
ASSETS=ROOT/'assets'/'sim'
TEETH=HARDWARE/'v5-dino-beak'/'screw-teeth'
FACE=HARDWARE/'v5-face-plates'/'magnetic'
TAIL=HARDWARE/'v5-raptor-tail'
ARMS=TAIL/'necklace'
RUNNERS=TAIL/'roll-shoe-cover'
REAR=HARDWARE/'v5-slide-on-backpack'/'removable-rails'


def bundle(name,root,patterns):
    paths=sorted({path for pattern in patterns for path in root.glob(pattern) if path.is_file()})
    if not paths:
        raise ValueError(f'Missing sources under {root}')
    included = {path.resolve() for path in paths}
    with ZipFile(ASSETS/name,'w') as archive:
        for path in paths:
            raw = path.read_bytes()
            if path.suffix == '.md':
                # Source links outside a kit would point at nonexistent local
                # paths after extraction. Keep bundled links usable offline.
                def repair(match):
                    target = match[1]
                    if target.startswith(('https://','http://','#')):
                        return match[0]
                    file, _, fragment = target.partition('#')
                    source = (path.parent/file).resolve()
                    if source in included:
                        return match[0]
                    if not source.exists():
                        raise FileNotFoundError(source)
                    mode = 'tree' if source.is_dir() else 'blob'
                    ref = source.relative_to(HARDWARE.parent.resolve()).as_posix()
                    suffix = '#' + fragment if fragment else ''
                    return f'](https://github.com/matthewhand/xgoduck_hardware/{mode}/master/{ref}{suffix})'
                raw = re.sub(r'\]\(([^)]+)\)', repair, path.read_text(encoding='utf8')).encode()
            elif path.suffix in ('.json','.py'):
                raw = raw.replace(b'\r\n',b'\n')
            archive.writestr(ZipInfo(path.relative_to(root).as_posix()),raw,ZIP_DEFLATED)


def refresh_guard_and_teeth():
    guard=HARDWARE/'v5-slide-on-backpack'/'rounded-guard'
    teeth=HARDWARE/'v5-dino-beak'/'coprint'
    for name in ['guard-recovery.webp','guard-front-left.webp','guard-roulade.webp']:
        shutil.copyfile(guard/'media'/name,ASSETS/name)
    shutil.copyfile(guard/'before-after.png',ASSETS/'guard-cad.png')
    shutil.copyfile(teeth/'figures/coprint-teeth.png',ASSETS/'coprint-teeth.png')
    bundle('rounded-guard-kit.zip',guard,['README.md','rounded-protective-cover.stl','fit.json','trials.json','release-angles.json','launch-times.json','before-after.png'])
    bundle('coprint-teeth-kit.zip',teeth,['README.md','print/*.3mf','fit.json','figures/*.png'])


def refresh_combined_guard():
    combined = HARDWARE / 'v5-slide-on-backpack' / 'rounded-guard' / 'combined'
    shutil.copyfile(combined / 'media' / 'teeth-guard.webp', ASSETS / 'teeth-guard.webp')
    shutil.copyfile(combined / 'qualification-results.json', ASSETS / 'teeth-guard-results.json')
    shutil.copyfile(combined / 'neighbors.json', ASSETS / 'teeth-guard-neighbors.json')
    bundle('teeth-guard-kit.zip', combined, ['rounded-protective-cover.stl', 'fit.json'])


def main():
    refresh_grove_shoulder()
    refresh_duckling()
    refresh_guard_and_teeth()
    refresh_combined_guard()
    bundle('stack-deck-fit.zip', HARDWARE/'v5-slide-on-backpack'/'stack',
           ['README.md', 'stack.png', 'stack-fit.json', 'stack.py', 'print/*.stl'])
    bundle('mouth-tools-fit.zip', HARDWARE/'v5-mouth-tools',
           ['README.md', 'figures/*.png', '*.json', 'print/*.stl'])
    copies={
        FACE/'off-and-on.png':'magnetic-face.png', FACE/'chin-hatch.png':'beard-hatch.png',
        FACE/'magnetic-section.png':'mask-magnetic-section.png', TEETH/'figures/screw-teeth.png':'screw-teeth.png',
        REAR/'rear-configurations.png':'rear-configurations.png',
        ARMS/'bare-and-worn.png':'claws-on-duck.png', ARMS/'three-claw-necklace.png':'necklace-claws.png', ARMS/'three-claw-turntable.webp':'necklace-claws.webp',
    }
    for source,destination in copies.items():
        shutil.copyfile(source,ASSETS/destination)
    bundle('mask-beard-fit.zip',FACE.parent,['*.md','*.json','*.py','*.png','print/*.stl'])
    bundle('magnetic-face-kit.zip',FACE,['*.md','*.json','*.png','print/*.stl'])
    bundle('screw-cheek-teeth.zip',TEETH,['*.md','fit.json','figures/*.png','print/*.stl'])
    bundle('three-claw-necklace.zip',ARMS,['*.md','*.stl','*.json','*.png'])
    prefixes=[REAR.relative_to(HARDWARE).as_posix()+'/',RUNNERS.relative_to(HARDWARE).as_posix()+'/']
    patterns=[prefixes[0]+p for p in ['README.md','print/*.stl','rear-configurations.png','plain-guard-roll.json']]
    patterns.extend(prefixes[1]+p for p in ['README.md','*.stl','fit.json','right-recovery.json'])
    bundle('removable-rear-kit.zip',HARDWARE,patterns)


def refresh_grove_shoulder():
    shoulder = HARDWARE / 'v5-slide-on-backpack' / 'grove-shoulder'
    shutil.copyfile(shoulder / 'grove-shoulder.png', ASSETS / 'grove-shoulder.png')
    bundle('grove-shoulder-kit.zip', shoulder, ['README.md', 'grove-shoulder.png', 'grove-shoulder-cassette.stl'])


def refresh_duckling():
    shoulder = HARDWARE / 'v5-slide-on-backpack' / 'grove-shoulder'
    for name in ('duckling-pocket.png', 'duckling-assembly.gif', 'duckling-fit-test.gif',
                 'duckling-fit-overview.gif', 'duckling-u1-fit-test.3mf',
                 'duckling-u1-four-colour.3mf', 'duckling-u1-four-colour.gif'):
        shutil.copyfile(shoulder / name, ASSETS / name)
    bundle('duckling-fit-test-kit.zip', shoulder, ['FIT-TEST.md', 'duckling-fit-frame.stl',
                                                  'duckling-rear-cap.stl', 'duckling-tpu-shim*.stl',
                                                  'duckling-u1-fit-test.3mf'])
    bundle('duckling-pocket-kit.zip', shoulder, ['DUCKLING.md', 'duckling-pocket.stl', 'duckling-pocket.png',
                                                 'duckling-rear-cap.stl', 'duckling-assembly.gif',
                                                 'duckling-colours/*.stl', 'FIT-TEST.md', 'duckling-fit-frame.stl',
                                                 'duckling-tpu-shim*.stl', 'duckling-u1-fit-test.3mf',
                                                 'duckling-u1-four-colour.3mf'])


if __name__=='__main__':main()
