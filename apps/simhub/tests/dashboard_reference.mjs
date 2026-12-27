// Reference renderer for compare_dashboard.py. Only synthetic plugin test data is passed in.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';

const html = readFileSync('build/web/RaceDisplay.html', 'utf8');
const wasm = Buffer.from([...html.matchAll(/atob\('([A-Za-z0-9+/=]+)'\)/g)][2][1], 'base64');
const wasi = {
  fd_write: () => 0, fd_close: () => 0, fd_seek: () => 29, fd_fdstat_get: () => 8,
  proc_exit: code => {throw Error('LVGL exit ' + code)}
};
const api = (await WebAssembly.instantiate(wasm, {wasi_snapshot_preview1: wasi})).instance.exports;
api._initialize?.();
api.boot(0);
api.finish_boot();

function copy(line) {
  const data = Buffer.from(line, 'ascii');
  assert(data.length > 0 && data.length <= 3072);
  new Uint8Array(api.memory.buffer, api.packet_buffer(), data.length).set(data);
  return data.length;
}

const frames = [];
for (const [map, frame, theme, page] of JSON.parse(readFileSync(0, 'utf8'))) {
  const now = 1000 + frames.length * 67;
  api.clear_map();
  for (const chunk of map) assert.equal(api.map_packet(copy(chunk)), 1);
  assert.equal(api.receive(copy(frame), now), 1);
  assert.equal(api.set_theme(theme), 1);
  if (api.page() !== page) api.select_page(page);
  api.pump(now, 0);
  const text = Buffer.from(api.memory.buffer, api.screen_text());
  const pixels = Buffer.from(api.memory.buffer, api.framebuffer(), 800*480*2);
  frames.push([createHash('sha256').update(pixels).digest('hex'), text.toString('utf8', 0, text.indexOf(0))]);
}
process.stdout.write(JSON.stringify(frames));
