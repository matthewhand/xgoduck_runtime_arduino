import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const page = readFileSync(new URL('../assets/build-test.html', import.meta.url), 'utf8');
const rows = new Map([...page.matchAll(/<tr data-metric="([^"]+)">/g)].map(([,metric]) =>
  [metric, {dataset: {metric}, cells: [{}, {}, {}]}]));
const elements = new Map([...page.matchAll(/\bid="([^"]+)"/g)].map(([,id]) =>
  [id, {hidden: true, addEventListener() {}}]));
const comparison = elements.get('trial-comparison');
comparison.querySelectorAll = () => [...rows.values()];
globalThis.document = {
  hidden: true,
  getElementById: id => elements.get(id),
  querySelectorAll: () => [],
};
globalThis.location = new URL('http://localhost/build-test.html');

const responses = new Map();
globalThis.fetch = async path => ({
  ok: responses.has(path),
  json: async () => responses.get(path),
});
let poll;
globalThis.setInterval = callback => { poll = callback; };
globalThis.setTimeout = () => {};
await import('../assets/sim/build-test.mjs');
document.hidden = false;

let run = 0;
async function compare(simFields, physicalFields) {
  run++;
  const sim = {run_key: 'sim-' + run, state: 'complete', ...simFields};
  const physical = {run_key: 'duck-' + run, state: 'complete', ...physicalFields};
  responses.set('/api/lab/walk', {report_run_key: sim.run_key});
  responses.set('/api/lab/physical', {report_run_key: physical.run_key});
  responses.set('/api/lab/walk/report', sim);
  responses.set('/api/lab/physical/report', physical);
  await poll();
}
const values = metric => rows.get(metric).cells.slice(1).map(cell => cell.textContent);

await compare({time_s: 20, board_missed_slots: 0, load_peaks: {cpu_percent: 12.5}, recoveries: [
  {fall_to_walk_s: 2.125},
]}, {time_s: 18.4, board_missed_slots: 2, load_peaks: {gpu_percent: 0}, recoveries: [
  {fall_to_walk_s: null}, {fall_to_walk_s: 2.4},
]});
assert.equal(comparison.hidden, false);
assert.deepEqual(values('recovery'), ['2.13 s', '—']);
assert.deepEqual(values('status'), ['Complete', 'Complete']);
assert.deepEqual(values('missed'), ['0', '2']);
assert.deepEqual(values('cpu'), ['12.5%', '—']);
assert.deepEqual(values('gpu'), ['—', '0.0%']);
assert.deepEqual(values('duration'), ['20.0 s', '18.4 s']);

for (const [state, label] of [['error', 'Error'], ['stopped', 'Stopped early'], ['fallen', 'Ended in a fall']]) {
  await compare({state}, {state: 'interrupted'});
  assert.equal(comparison.hidden, false);
  assert.deepEqual(values('status'), [label, 'Interrupted']);
  assert.deepEqual(values('recovery'), ['—', '—']);
}
await compare({}, {state: 'no_motion'});
assert.deepEqual(values('status'), ['Complete', 'No policy motion']);
await compare({arena: 'courtyard'}, {});
assert.equal(comparison.hidden, true);
console.log('PASS: Build & Test displays stock trial outcomes, partial measurements and the first recorded fall');

const fixtureFetch = globalThis.fetch;
const reportStarted = Promise.withResolvers();
const reportReady = Promise.withResolvers();
let statusRequests = 0;
globalThis.fetch = async path => {
  if (path === '/api/status') statusRequests++;
  if (path === '/api/lab/physical/report') {
    reportStarted.resolve();
    await reportReady.promise;
  }
  return fixtureFetch(path);
};
const active = compare({time_s: 7}, {time_s: 8});
await reportStarted.promise;
const overlapping = poll();
assert.equal(statusRequests, 1, 'The timer must skip an in-flight report refresh');
reportReady.resolve();
await Promise.all([active, overlapping]);
assert.deepEqual(values('duration'), ['7.0 s', '8.0 s']);
await compare({time_s: 9}, {time_s: 10});
assert.equal(statusRequests, 2, 'The next tick must refresh after the reports arrive');
assert.deepEqual(values('duration'), ['9.0 s', '10.0 s']);
console.log('PASS: overlapping timer ticks reuse the active refresh and later ticks read the next trial');
