/** Validate the complete selector and export real archives when a pinned stock file is supplied. */
import assert from 'node:assert/strict';
import {readFile, mkdir, writeFile} from 'node:fs/promises';
import {join} from 'node:path';
import {configuration, query, presets, backs, makePlan, defaults, checklist} from '../assets/sim/mod-plan.mjs';
import {crc32, verify, selectedArchive} from '../assets/sim/mod-archive.mjs';

const data = name => readFile(new URL('../assets/sim/' + name, import.meta.url));
const map = JSON.parse(await data('v5-mod-pack.json'));
const stock = JSON.parse(await data('v5-stock-map.json'));
assert.deepEqual(stock.plates.map(p => p.length), [8,11,7,4,1,1,5,10,3]);
assert.equal(crc32(new TextEncoder().encode('123456789')), 0xcbf43926);
const blob = await verify(new Blob([await data('v5-mod-pack.zip')]), map);
await assert.rejects(verify(new Blob([blob.slice(1)]), map), /differs/);
const meta = JSON.parse(await data('v5-parts.json'));
assert.equal((await data('v5-parts.bin')).length, meta.bytes);
const meshGroups = new Set(meta.meshes.map(m => m.group));
const coverage = new Set(), selections = new Set();
for (const back of Object.keys(backs)) for (const skin of ['plain','feather','orbit','chevron'])
for (const mouth of ['teeth','plain','tusks']) for (let i=0; i<32; i++)
for (const cover of back === 'tail' ? ['scales','bare','runners'] : ['scales'])
for (const tip of back === 'tail' ? ['81','96'] : ['96']) {
  const s = configuration(new URLSearchParams({back, mouth, skin, cover, tip, mask:i&1, beard:i>>1&1,
    arms:i>>2&1, skates:i>>3&1, second:i>>4&1}));
  const key = String(query(s));
  if (selections.has(key)) continue;
  selections.add(key);
  assert.deepEqual(configuration(query(s)), s);
  const plan = makePlan(s, stock);
  for (const group of plan.groups) assert(meshGroups.has(group), group);
  const files = plan.files.map(f => f.file);
  assert.equal(files.length, new Set(files).size);
  for (const file of files) {
    assert(map.entries[file], file);
    coverage.add(file);
  }
  const kept = plan.plates.flatMap(p => p.keep.map(o => o.name));
  assert.equal(kept.filter(n => n === 'FOOT_BOTTOM_TPU').length, 2);
  assert(!kept.includes('ENCLOSURE_FOR_V1'));
  assert.equal(kept.includes('ENCLOSURE_FOR_V1P1'), s.back === 'stock');
  assert.equal(kept.includes('BODY'), s.back === 'stock');
  assert.equal(kept.includes('BATTERY'), s.back === 'stock');
  assert.equal(kept.includes('TIRE'), s.skates);
  for (const name of ['HEAD_BOTTOM','JAW','FACE','BODY_SHELL_RIGHT','BODY_SHELL_LEFT','THIGH_LEFT_SHELL','THIGH_RIGHT_SHELL']) {
    const replacement = files.filter(f => f.split('/')[1].startsWith(name.toLowerCase() + '-'));
    assert.equal(Number(kept.includes(name)) + replacement.length, 1, name + ' ' + key);
  }
  assert.equal(files.includes('01-Fit/v5-torso-only-u1.3mf'), !['contact','stock'].includes(back));
  assert.equal(files.includes('01-Fit/v5-torso-backpack-fit-u1.3mf'), back === 'contact');
  assert.equal(plan.groups.has('second'), back === 'stack' && s.second);
  if (back === 'stack') assert.equal(plan.files.find(f => f.file.endsWith('/stack-cartridge.stl')).count, s.second ? 2 : 1);
  if (s.beard) assert(plan.notes.some(n => n.includes('Remove before motion')));
  if (s.mask) assert(plan.notes.some(n => n.includes('plus one for the foot coupon')));
  if (s.skates) assert(plan.notes.some(n => n.includes('ten placements')));
  if (back === 'camera') {
    assert(files.includes('04-Deck/duckling-u1-head-only.3mf'));
    assert(files.includes('04-Deck/duckling-u1-fit-test.3mf'));
    assert(plan.notes.some(n => n.includes('Remove Duckling')));
    assert(files.includes('04-Deck/camera-deck.stl'));
    assert(!files.includes('03-Tail/root-yoke.stl'));
  }
  if (back === 'curve' || back === 'tail') {
    assert.equal(plan.files.find(f => f.file.endsWith('/root-pin.stl')).count, back === 'curve' ? 3 : 2);
  }
}
assert.equal(selections.size, 2400);
const hidden = configuration(new URLSearchParams('back=stock&tip=81&cover=runners&second=1&skin=feather'));
assert.equal(String(query(hidden)), 'back=stock&skin=feather');
const inlay = makePlan(hidden, stock);
assert.equal(inlay.files.length, 5);
assert(inlay.notes.some(note => note.includes('Inlays')));
assert(checklist(inlay, false, true).includes('Checklist only'));
assert(checklist(inlay, true).includes('Filtered stock geometry is included'));
const prints = Object.keys(map.entries).filter(name => /\.(3mf|stl)$/.test(name));
assert.deepEqual(prints.filter(name => !coverage.has(name)), []);
const sample = makePlan({...defaults, ...presets.Raptor}, stock);
assert((await selectedArchive(sample, {blob, map})).size > 1e6);
console.log('PASS', selections.size, 'distinct builds,', coverage.size, 'reachable parts and projects');
if (process.argv[2]) {
  const source = await verify(new Blob([await readFile(process.argv[2])]), stock);
  await mkdir(process.argv[3], {recursive:true});
  for (const [label, config] of Object.entries({...presets, AllTerrain:{...presets.Raptor, skates:true, mask:true, beard:true}})) {
    const plan = makePlan({...defaults, ...config}, stock);
    const file = await selectedArchive(plan, {blob, map}, source);
    await writeFile(join(process.argv[3], label + '.zip'), new Uint8Array(await file.arrayBuffer()));
    console.log(label, file.size);
  }
}
