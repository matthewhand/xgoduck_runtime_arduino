// Only the two published byte maps are used. No user-provided paths, ZIP
// headers, project settings, machine commands or printer profiles are imported.
import {checklist} from './mod-plan.mjs';

const encoder = new TextEncoder();
const crcTable = Uint32Array.from({length:256}, (_, i) => {
  for (let j=0; j<8; j++) i = (i >>> 1) ^ (i & 1 ? 0xedb88320 : 0);
  return i;
});

export function crc32(data) {
  let value = 0xffffffff;
  for (let i=0; i<data.length; i++) value = (value >>> 8) ^ crcTable[(value ^ data[i]) & 255];
  return (value ^ 0xffffffff) >>> 0;
}

export async function verify(source, map) {
  const wrong = 'File differs from the pinned V5 project. Use the original, unsaved download.';
  if (source.size !== map.bytes) throw new Error(wrong);
  const raw = new Uint8Array(await source.arrayBuffer());
  if (crc32(raw) !== map.crc) throw new Error(wrong);
  // Web Crypto requires a secure context. At the plain Wi-Fi URL check
  // archive and per-member CRCs for accidental mismatches.
  if (globalThis.crypto?.subtle) {
    const digest = await crypto.subtle.digest('SHA-256', raw);
    const hex = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('');
    if (hex !== map.sha256) throw new Error(wrong);
  }
  return source;
}

// Write small single-disk ZIPs. Preserve each existing member's compressed
// bytes so a phone need not inflate a complete parts library to select a kit.
function zip(entries) {
  const local = [], directory = [];
  let offset = 0, directorySize = 0;
  for (const entry of entries) {
    const name = encoder.encode(entry.name);
    const body = entry.data;
    const size = body.size ?? body.byteLength;
    const common = new DataView(new ArrayBuffer(26));
    common.setUint16(0, 20, true);
    common.setUint16(2, 0x800, true);
    common.setUint16(4, entry.method ?? 0, true);
    common.setUint16(8, 33, true); // 1980-01-01, reproducible DOS date
    common.setUint32(10, entry.crc ?? crc32(body), true);
    common.setUint32(14, size, true);
    common.setUint32(18, entry.bytes ?? size, true);
    common.setUint16(22, name.length, true);
    const header = new Uint8Array(30);
    header.set([80,75,3,4]);
    header.set(new Uint8Array(common.buffer), 4);
    local.push(header, name, body);
    const record = new Uint8Array(46);
    record.set([80,75,1,2,20,0]);
    record.set(new Uint8Array(common.buffer), 6);
    new DataView(record.buffer).setUint32(42, offset, true);
    directory.push(record, name);
    offset += 30 + name.length + size;
    directorySize += 46 + name.length;
  }
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true);
  end.setUint16(8, entries.length, true);
  end.setUint16(10, entries.length, true);
  end.setUint32(12, directorySize, true);
  end.setUint32(16, offset, true);
  return new Blob([...local, ...directory, end], {type:'application/zip'});
}

function member(archive, index, name) {
  if (!index || ![0,8].includes(index.method) || index.offset < 0 || index.offset + index.size > archive.size) {
    throw new Error('Part unavailable · ' + name);
  }
  return {name, crc:index.crc, method:index.method, bytes:index.bytes,
    data:archive.slice(index.offset, index.offset + index.size)};
}

async function meshXML(source, part) {
  const file = member(source, part, part.name);
  const stream = file.method === 8 ? file.data.stream().pipeThrough(new DecompressionStream('deflate-raw')) : file.data.stream();
  const bytes = new Uint8Array(await new Response(stream).arrayBuffer());
  if (bytes.length !== part.bytes || crc32(bytes) !== part.crc) throw new Error('Geometry mismatch · ' + part.name);
  const xml = new TextDecoder().decode(bytes);
  const start = xml.indexOf('<mesh>'), end = xml.indexOf('</mesh>');
  if (start < 0 || end <= start) throw new Error('Missing mesh · ' + part.name);
  return xml.slice(start, end + 7);
}

async function stockPlate(plate, source) {
  const chunks = ['<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources>'];
  for (const p of plate.keep) {
    chunks.push('<object type="model" id="' + p.id + '" name="' + p.name + '">', await meshXML(source, p), '</object>');
  }
  chunks.push('</resources><build>');
  for (const p of plate.keep) chunks.push('<item objectid="' + p.id + '" transform="' + p.transform + '"/>');
  chunks.push('</build></model>');
  const model = encoder.encode(chunks.join(''));
  const stream = new Blob([model]).stream().pipeThrough(new CompressionStream('deflate-raw'));
  const geometry = await new Response(stream).blob();
  return zip([
    {name:'[Content_Types].xml', data:encoder.encode('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')},
    {name:'_rels/.rels', data:encoder.encode('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="model" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')},
    {name:'3D/3dmodel.model', method:8, data:geometry, crc:crc32(model), bytes:model.length},
  ]);
}

export async function selectedArchive(plan, library, stock, progress = () => {}) {
  const entries = [{name:'PRINT-PLAN.md', data:encoder.encode(checklist(plan, Boolean(stock)))}];
  for (const name of ['PRINT.md', ...plan.files.map(f => f.file)]) {
    entries.push(member(library.blob, library.map.entries[name], name));
  }
  if (stock) for (const plate of plan.plates) {
    if (!plate.keep.length) continue;
    progress('Preparing stock bed ' + plate.n + '…');
    const data = new Uint8Array(await (await stockPlate(plate, stock)).arrayBuffer());
    entries.push({name:'00-Stock/bed-' + plate.n + '-' + plate.material.replace(' ', '-') + '.3mf', data});
  }
  return zip(entries);
}
