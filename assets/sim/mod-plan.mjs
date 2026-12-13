// One source of truth for the preview, stock omissions and selected ZIP.
export const backs = {
  stock: 'Stock V1.1', rails: 'Recessed receiver', plain: 'Plain guard', guard: 'Rounded guard',
  contact: 'Contact shell', tail: 'Short articulated tail', curve: 'Curved tail · 167 mm',
  camera: 'Duckling camera', stack: 'Stackable deck',
};
export const defaults = {back:'guard', cover:'scales', tip:'96', mouth:'plain', skin:'plain',
  mask:false, beard:false, arms:false, skates:false, second:false};
export const presets = {
  Stock: {back:'stock'}, Everyday: {}, Raptor: {back:'curve', arms:true, mouth:'teeth', skin:'feather'},
  Duckling: {back:'camera'}, Masquerade: {mask:true, beard:true, mouth:'teeth'},
};
export const stockURL = 'https://raw.githubusercontent.com/LuwuDynamics/xgoduck_hardware/71f294bdab26a8165b1837bdd7ae1d5ef75745ba/3DManufacturingFormat/xgoduckV5.3mf';

export function configuration(params) {
  const config = {...defaults};
  for (const [key, value] of Object.entries(defaults)) {
    const raw = params.get(key);
    if (raw == null) continue;
    if (typeof value === 'boolean') config[key] = raw === '1';
    else if (({back:Object.keys(backs), cover:['scales','runners','bare'], tip:['81','96'],
      mouth:['plain','teeth','tusks'], skin:['plain','feather','orbit','chevron']})[key].includes(raw)) config[key] = raw;
  }
  if (config.mouth === 'tusks') config.mask = false;
  if (config.back !== 'stack') config.second = false;
  if (config.back !== 'tail') {
    config.cover = defaults.cover;
    config.tip = defaults.tip;
  }
  return config;
}

export function query(config) {
  return new URLSearchParams(Object.entries(config).filter(([key, value]) => key === 'back' || value !== defaults[key])
    .map(([key, value]) => [key, value === true ? '1' : String(value)]));
}

export function makePlan(c, stock) {
  const {back, mouth, skin} = c;
  const art = skin !== 'plain';
  const teeth = mouth === 'teeth';
  const short = back === 'tail', curved = back === 'curve';
  const notes = [], files = [], skipped = new Set(['ENCLOSURE_FOR_V1']);
  const groups = new Set(['body', c.skates ? 'skates' : 'feet']);
  const add = (file, material = 'Rigid', count = 1) => files.push({file, material, count});
  const skip = name => skipped.add(name);
  const tail = file => '03-Tail/' + file + '.stl';
  const deck = file => '04-Deck/' + file + '.stl';
  const face = file => '06-Face/' + file + '.stl';

  groups.add(back === 'stock' ? 'stock' : 'receiver');
  if (back !== 'stock') {
    groups.add('rails');
    for (const name of ['ENCLOSURE_FOR_V1P1','BODY','BATTERY']) skip(name);
    add('01-Fit/v5-receiver-rail-fit-u1.3mf', 'PLA');
    add(back === 'contact' ? '01-Fit/v5-torso-backpack-fit-u1.3mf' : '01-Fit/v5-torso-only-u1.3mf', 'PLA');
    notes.push('Test the two rail cartridges before printing the torso plate.' +
      (back === 'contact' ? ' Use the contact shell unpowered.' : ' The torso plate omits the contact shell.'));
  }
  if (['plain','guard','contact'].includes(back)) groups.add(back);
  if (back === 'guard') add('02-Rear/rounded-guard-5p92.stl');
  if (back === 'plain') add('02-Rear/plain-protective-cover.stl');
  if (short || curved || ['camera','stack'].includes(back)) {
    groups.add('tail-base');
    const profile = curved ? 'scales' : short ? c.cover : 'bare';
    if (profile !== 'bare') groups.add(profile);
    add('02-Rear/' + {scales:'low-scales-tail-cover', runners:'tail-cover-with-runners', bare:'tail-cover'}[profile] + '.stl');
  }
  if (short || curved) {
    groups.add('bolts');
    const count = curved ? 3 : 2;
    add(tail('root-pin'), 'Rigid', count);
    add(tail('root-cap'), 'TPU', count);
    notes.push('Use two M3 × 8 screw/nut pairs. Test one pin and cap before printing the links.');
    if (curved) {
      groups.add('curve');
      ['0-base','1-pitch','2-wave','3-tip'].forEach(n => add(tail('curve-167-' + n)));
      notes.push('Insert knuckles from the side. The printed 167 mm centreline has narrower links than the simulation.');
    } else {
      groups.add('short-tail');
      groups.add('yoke');
      groups.add(c.tip === '81' ? 'short-tip' : 'long-tip');
      ['root-yoke','proximal-link',c.tip === '81' ? 'distal-short' : 'distal-link'].forEach(n => add(tail(n)));
    }
  }
  if (back === 'camera' || back === 'stack') {
    groups.add('m3');
    groups.add('lock');
    add(deck('side-pin'));
    notes.push('Two M3 × 12 screw/nut pairs. Check screw projection and support under the deck beam.');
    if (back === 'camera') {
      groups.add('deck');
      groups.add('camera');
      notes.push('Centre the head for fitting. Remove Duckling before neck movement or recovery. The head can hit the camera housing.');
      add(deck('camera-deck'));
      add('04-Deck/duckling-u1-fit-test.3mf', 'Rigid + TPU');
      add('04-Deck/duckling-u1-head-only.3mf', '4 colours');
      notes.push('Test the lens and plug on the frame. Remove side supports from the USB-C opening. Reuse the cap on the four-colour head. No tail yoke.');
    } else {
      groups.add('stack');
      groups.add('yoke');
      add(tail('root-yoke'));
      add(deck('upper-deck'));
      add(deck('stack-cartridge'), 'Rigid', c.second ? 2 : 1);
      if (c.second) {
        groups.add('second');
        add(deck('cartridge-pin'));
      }
    }
  }

  if (c.skates) notes.push('Print the ten placements on bed 8 once. The 2× supports and 4× axles are already repeated alongside four wheels.');
  if (art) notes.push('Inlays · Keep both colours together. Assign two colours of the same material.');
  if (art) for (const name of ['BODY_SHELL_LEFT','BODY_SHELL_RIGHT','THIGH_LEFT_SHELL','THIGH_RIGHT_SHELL']) {
    skip(name);
    add('08-Art/' + name.toLowerCase() + '-' + skin + '-flush.3mf', '2 colours');
  }
  if (teeth || art) {
    skip('HEAD_BOTTOM');
    const prefix = art ? '08-Art/' : '05-Mouth/';
    add(prefix + 'head_bottom' + (teeth ? '-keyed-teeth' : '') + (art ? '-' + skin + '-flush' : '') + '.3mf',
        teeth ? (art ? '2 colours + TPU' : 'Rigid + TPU') : '2 colours');
  }
  if (teeth) {
    groups.add('teeth');
    add('05-Mouth/one-tooth-cheek-coupon.3mf','Rigid + TPU');
    add('05-Mouth/jaw-keyed-teeth' + (c.beard ? '-magnetic-hatch' : '') + '.3mf', 'Rigid + TPU');
    notes.push('Test the one-tooth coupon first. Keep each jaw together as a multipart assembly.');
  }
  if (mouth === 'tusks') {
    groups.add('tusks');
    for (const id of ['fit-0.00','fit-0.10','fit-0.20','tusks']) add('05-Mouth/upper-' + id + '.stl','TPU');
    notes.push('Try the three fit samples. The cuff is an earlier prototype. Check retention and camera clearance.');
  }
  if (teeth || c.beard) skip('JAW');
  if (c.beard) {
    groups.add('beard');
    if (!teeth) add(face('jaw-interior-steel-hatch'));
    for (const name of ['chin-hatch-coupon','chin-hatch-lid','scalloped-magnetic-beard']) add(face(name));
    notes.push('Display only · The beard can touch the neck or collar when the head tilts down. Remove before motion.');
    notes.push('Beard · 2 steel discs Ø8 × 0.6 and 2 magnets Ø8 × 2. Plan the insert pause in Orca.');
  }
  if (c.mask) {
    groups.add('mask');
    skip('FACE');
    for (const name of ['inside-target-coupon','magnetic-foot-coupon','face-blind-steel-pockets','magnetic-mask-wide']) add(face(name));
    add(face('inside-target-keeper'), 'TPU', 4);
    notes.push('Mask · 4 steel discs Ø4 × 0.5 and 4 magnets Ø4 × 2 plus one for the foot coupon. Plan the insert pause and verify both sensors.');
  }
  if (c.arms) {
    groups.add('arms');
    add('07-Arms/three-claw-necklace.stl', 'TPU');
    notes.push('Check neck travel and cables. Remove the collar before rolling.');
  }
  const colours = ['', 'white', 'black', 'orange', ''];
  const plates = [4,1,2,3,5,6,7,8,9].map(n => {
    const all = stock.plates[n-1];
    const keep = all.filter(p => (n !== 8 || c.skates) && !skipped.has(p.name));
    return {n, all, keep, colour:colours[all[0].slot], omit:all.filter(p => !keep.includes(p)), material:n === 4 ? '90A TPU' : 'PLA'};
  });
  const changed = back !== 'stock' || c.skates || c.mask || c.beard || c.arms || mouth !== 'plain';
  const policy = changed ? 'Modified layout · No qualified motion and get-up pair registered. Dry-fit only.'
    : art ? 'Same-density flush inlays assume stock mass. Weigh the finished shells.' : 'Stock layout · Check loaded models and calibration in Duck Lab before motion.';
  return {config:c, files, notes, plates, groups, policy};
}

export function describe(plate) {
  if (!plate.keep.length) return plate.n === 5 ? 'Skip · V1 only' : plate.n === 8 ? 'Skip · no skates' : 'Replaced by fit plate 01';
  if (plate.omit.length) return 'Omit ' + plate.omit.map(p => p.name).join(', ');
  return ['','Shells and brackets','Hips and neck','Feet and jaws','Foot and mouth pads','','V1.1 enclosure','Torso and face','Skate kit','Sensor covers'][plate.n];
}

export function checklist(plan, withStock, standalone = false) {
  const list = ['# V5 · ' + backs[plan.config.back], '', plan.policy, '',
    standalone ? 'Checklist only. Download the build separately for files and PRINT.md.' : 'Open PRINT.md before slicing.',
    'Start with bed 4 in 90A TPU. Inspect all supports.',
    'Bed 3 rigid feet · 5 wall loops, 25% infill/wall overlap, inner-outer-inner wall sequence.',
    withStock && !standalone ? 'Filtered stock geometry is included. Assign the U1 printer, material and supports again.'
      : 'Stock project required · ' + stockURL,
    '', '## Stock schedule', ...plan.plates.map(p => '- ' + (p.keep.length ? '[ ] ' : '') + 'Bed ' + p.n +
      ' · ' + p.material + (p.colour && p.keep.length ? ' (' + p.colour + ')' : '') + ' · ' + describe(p) + (p.keep.length ? ' · Keep ' + p.keep.map(x => x.name).join(', ') : '')),
    '', '## Assembly notes', ...plan.notes.map(n => '- ' + n), '', '## Mod files',
    ...plan.files.map(p => '- [ ] ' + p.count + ' × ' + p.file + ' · ' + p.material),
    '', 'Duck Lab · mod-pack.html?' + query(plan.config)];
  return list.join('\n') + '\n';
}
