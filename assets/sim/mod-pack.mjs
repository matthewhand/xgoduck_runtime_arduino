import {backs, defaults, presets, configuration, query, makePlan, describe, stockURL, checklist} from './mod-plan.mjs';
import {selectedArchive, verify} from './mod-archive.mjs';

const $ = id => document.getElementById(id);
const form = $('config');
let settings = configuration(new URLSearchParams(location.search));
let stock, source, library, preview, plan;
let generation = 0, busy = false;
const put = (id, value, error = false) => {
  $(id).textContent = value;
  $(id).classList.toggle('error', error);
};

function save(blob, name) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

function list(id, entries) {
  $(id).replaceChildren(...entries.map(text => {
    const li = document.createElement('li');
    li.textContent = text;
    return li;
  }));
}

function updateButton() {
  $('download').disabled = busy || !plan;
  $('download').textContent = busy ? 'Preparing files…' : source ? 'Download build + filtered beds'
    : plan?.files.length ? 'Download selected mods' : 'Download stock guide';
}

function render() {
  if (!stock) return;
  plan = makePlan(settings, stock);
  if (settings.back === 'stock' && !plan.files.length) plan.notes.push('Use the stock V1.1 enclosure.');
  const c = plan.config;
  for (const [key, value] of Object.entries(c)) {
    const control = form.elements.namedItem(key);
    if (typeof value === 'boolean') control.checked = value;
    else control.value = value;
  }
  for (const key of ['tip','cover']) $(key).hidden = c.back !== 'tail';
  $('second').hidden = c.back !== 'stack';
  form.elements.mask.disabled = c.mouth === 'tusks';
  $('constraint').hidden = c.mouth !== 'tusks';
  for (const button of $('presets').children) {
    const preset = {...defaults, ...presets[button.textContent]};
    button.setAttribute('aria-pressed', String(String(query(preset)) === String(query(c))));
  }
  put('title', backs[c.back]);
  put('policy', plan.policy);
  put('total', plan.files.length + ' mod files ↓');
  put('result','');
  const view = c.back === 'camera' ? 'duckling' : c.back === 'stack' ? 'stack' :
    c.mouth === 'teeth' ? (c.back === 'guard' ? 'teeth-guard' : 'coprint') :
    c.mask || c.beard ? 'face' : c.arms ? 'claws' : c.back === 'guard' ? 'guard' : 'rear';
  const selection = query(c);
  $('study').href = 'attachments.html?view=' + view + '&' + selection;
  $('lab').href = 'simulate.html?mods=1&' + new URLSearchParams({
    pack:Number(c.back === 'contact'), tail:Number(['curve','tail'].includes(c.back)), skates:Number(c.skates),
    teeth:Number(c.mouth === 'teeth'), tusks:Number(c.mouth === 'tusks'), skin:c.skin, kit:selection.toString(),
  });
  history.replaceState(null, '', '?' + selection + location.hash);
  $('beds').replaceChildren(...plan.plates.map(p => {
    const row = document.createElement('tr');
    row.className = p.omit.length ? 'omit' : '';
    for (const value of [p.n, p.keep.length + ' / ' + p.all.length, describe(p)]) {
      const cell = document.createElement('td');
      cell.textContent = value;
      row.append(cell);
    }
    return row;
  }));
  list('files', plan.files.map(f => f.count + ' × ' + f.file.split('/')[1] + ' · ' + f.material));
  list('notes', plan.notes);
  $('parts').hidden = !plan.files.length;
  put('part-summary', 'View ' + plan.files.length + ' files and quantities');
  $('save').disabled = false;
  updateButton();
  preview?.(plan);
}

async function request(name, type) {
  const response = await fetch(new URL(name, import.meta.url));
  if (!response.ok) throw new Error('Unavailable · ' + name);
  return response[type]();
}

async function loadLibrary() {
  const [map, raw] = await Promise.all([request('v5-mod-pack.json', 'json'), request('v5-mod-pack.zip', 'blob')]);
  try {
    return {map, blob:await verify(raw, map)};
  } catch {
    throw new Error('The library and index differ. Reload the page before printing.');
  }
}

$('vendor').href = stockURL;
$('vendor').download = 'xgoduckV5.3mf';
$('save').disabled = true;
$('save').onclick = () => save(new Blob([checklist(plan, false, true)], {type:'text/markdown'}), 'PRINT-PLAN.md');
for (const [value, label] of Object.entries(backs)) $('back').add(new Option(label,value));
for (const [name, preset] of Object.entries(presets)) {
  const button = document.createElement('button');
  button.textContent = name;
  button.onclick = () => { settings = {...defaults, ...preset}; render(); };
  $('presets').append(button);
}
$('reset').onclick = () => {
  settings = {...defaults};
  $('stock').value = '';
  source = null;
  generation++;
  if (!$('stock').disabled) busy = false;
  put('stock-status','');
  render();
};
form.onchange = event => {
  const input = event.target;
  const value = input.type === 'checkbox' ? input.checked : input.value;
  settings = configuration(query({...settings, [input.name]:value}));
  render();
};

$('stock').onchange = async event => {
  const id = ++generation;
  source = null;
  const file = event.target.files[0];
  busy = Boolean(file);
  updateButton();
  put('result','');
  put('stock-status', file ? 'Checking the vendor revision…' : '');
  if (!file) return;
  try {
    const checked = await verify(file, stock);
    if (id !== generation) return;
    source = checked;
    put('stock-status', 'V5 matched · 9 beds. Only retained pieces will be exported.');
  } catch (error) {
    if (id === generation) {
      $('stock').value = '';
      put('stock-status', error.message, true);
    }
  } finally {
    if (id === generation) { busy = false; updateButton(); }
  }
};

$('download').onclick = async () => {
  const snapshot = plan;
  const selected = source;
  busy = true;
  $('stock').disabled = true;
  updateButton();
  try {
    put('result','Checking the parts library…');
    library ??= loadLibrary();
    const archive = await selectedArchive(snapshot, await library, selected, message => put('result',message));
    if (plan !== snapshot) {
      put('result','Selection changed. Download again to include your changes.');
      return;
    }
    save(archive, 'v5-' + snapshot.config.back + (selected ? '-build' : '-mods') + '.zip');
    put('result', selected ? 'Build prepared. Start with 00-Stock, bed 4.' : 'Guide included. Stock beds still require the vendor project.');
  } catch (error) {
    library = null;
    put('result', error.message, true);
  } finally {
    busy = false;
    $('stock').disabled = false;
    updateButton();
  }
};

// A GPU error must never prevent selecting the print files.
request('v5-stock-map.json', 'json').then(value => {
  stock = value;
  $('stock').disabled = false;
  render();
  if (preview) $('loading').hidden = true;
}).catch(error => {
  put('policy', error.message, true);
  put('loading','Print plan unavailable. Reload to retry or download the full library below.');
});
$('stock').disabled = true;
import('./mod-turntable.mjs').then(module => module.turntable($('viewport'))).then(draw => {
  preview = draw;
  if (plan) preview(plan);
  if (stock) $('loading').hidden = true;
}).catch(error => {
  put('renderer','');
  put('loading','3D unavailable on this device.');
  for (const button of document.querySelectorAll('.views button')) button.disabled = true;
  console.error(error);
});
