// Compare the same in-memory LVGL screen across live switches and fresh boots.
// node apps/simulator/tests/check_liveries.mjs [--cache path/to/race-cached.wasm] [--write]
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import {deflateSync,inflateSync,crc32} from 'node:zlib';
const dir=new URL('../../simhub/assets/',import.meta.url);
const out=new URL('../../../build/tests/web/',import.meta.url);
const list=JSON.parse(readFileSync(new URL('../../../shared/themes/themes.json',import.meta.url)));
const html=readFileSync(new URL('../../../build/web/RaceDisplay.html',import.meta.url),'utf8');
const wasm=Buffer.from([...html.matchAll(/atob\('([A-Za-z0-9+/=]+)'\)/g)][2][1],'base64');
const write=process.argv.includes('--write');
const cache=process.argv.includes('--cache')?readFileSync(process.argv[process.argv.indexOf('--cache')+1]):null;
const roles=['timing','gaps','positions'];
let checked=0, fresh=0;
if(write){mkdirSync(dir,{recursive:true});mkdirSync(out,{recursive:true});}
function be(i){const b=Buffer.alloc(4);b.writeUInt32BE(i);return b}
function chunk(name,buf){
 const payload=Buffer.concat([Buffer.from(name),buf]);
 return Buffer.concat([be(buf.length),payload,be(crc32(payload))]);
}
function scanlines(pixels,width,height){
  const raw=Buffer.alloc((width*3+1)*height);
  let k=0;
  for(let i=0;i<pixels.length;i++){
    if(i%width===0)k++;
    const v=pixels[i],r=v>>>11,g=(v>>>5)&63,b=v&31;
    raw[k++]=(r<<3)|(r>>>2);raw[k++]=(g<<2)|(g>>>4);raw[k++]=(b<<3)|(b>>>2);
  }
  return raw;
}
function png(pixels,width,height){
  const raw=scanlines(pixels,width,height);
  return Buffer.concat([Buffer.from([137,80,78,71,13,10,26,10]),
      chunk('IHDR',Buffer.concat([be(width),be(height),Buffer.from([8,2,0,0,0])])),chunk('IDAT',deflateSync(raw)),chunk('IEND',Buffer.alloc(0))]);
}
async function open(bytes,id) {
  const wasi={fd_write:()=>0,fd_fdstat_get:()=>8,fd_seek:()=>29,fd_close:()=>0,proc_exit:c=>{throw Error('LVGL '+c)}};
  const api=(await WebAssembly.instantiate(bytes,{wasi_snapshot_preview1:wasi})).instance.exports;
  api._initialize?.();
  assert.equal(api.theme_count(),list.length);
  assert.equal(api.set_theme(id),1);
  api.boot(0);api.grid_size(20);api.pump(750,17);
  assert.equal(api.splash_active(),1);
  assert.equal(text(api),list[id].team);
  api.pump(2100,17);
  api.pump(2200,17);
  return api;
}
function pix(api){return new Uint16Array(api.memory.buffer,api.framebuffer(),800*480).slice();}
function text(api){const s=Buffer.from(api.memory.buffer,api.screen_text());return s.toString('utf8',0,s.indexOf(0));}
function command(api,key){
  const b=Buffer.from('THEME1|'+key);
  new Uint8Array(api.memory.buffer,api.packet_buffer(),b.length).set(b);
  return api.theme_packet(b.length);
}
function equal(a,b,where){
  const index=a.findIndex((v,i)=>v!==b[i]);
  if(index>=0)throw Error(where+' mismatch '+(index%800)+','+Math.floor(index/800)+' '+a[index].toString(16)+' vs '+b[index].toString(16)+' pixels='+a.reduce((n,v,i)=>n+(v!==b[i]),0));
}
const reference=[], sheets=new Uint16Array(1600*2400);
const labels=[], fingerprints=new Set();
for(const [index,theme] of list.entries()){
  const a=await open(wasm,index);
  reference[index]=[];
  for(let page=0;page<3;page++){
    a.select_page(page);a.pump(2300+100*page,17);
    assert.equal(a.page(),page);
    if(!index)labels[page]=text(a);
    assert.equal(text(a),labels[page],theme.id+' changed telemetry');
    const pixels=pix(a);
    reference[index][page]=pixels;
    fresh++;
    const filename=(index?theme.id+'-':'')+roles[page]+'.png';
    const preview=new URL(filename,dir);
    if(write)writeFileSync(preview,png(pixels,800,480));
    // The local encoder writes unfiltered rows in one IDAT. Compare raw rows
    // so zlib version differences across operating systems do not matter.
    const bitmap=readFileSync(preview);
    assert.equal(bitmap.toString('ascii',37,41),'IDAT',filename);
    const rows=inflateSync(bitmap.subarray(41,41+bitmap.readUInt32BE(33)));
    assert(rows.equals(scanlines(pixels,800,480)),filename+' is stale. Regenerate previews with --write.');
    if(!page){
      fingerprints.add(crc32(Buffer.from(pixels.buffer,0,800*74*2)));
      for(let y=0;y<480;y++)sheets.set(pixels.subarray(y*800,y*800+800),1600*(480*Math.floor(index/2)+y)+index%2*800);
    }
    for(let i=0;i<pixels.length;i++){
      const x=i%800,y=Math.floor(i/800);
      if(page && (x<544 || y<106 || y>=341) && pixels[i]!==reference[index][0][i])
        throw Error('Moved fixed info '+theme.id+' '+x+','+y);
      if(index && y>=82 && y<99 && reference[0][page][i]!==pixels[i] &&
         reference[0][page][i]===reference[0][page][800*87+15]) throw Error('Shift LEDs changed');
    }
  }
}
assert.equal(fingerprints.size,list.length);
for(const bytes of [wasm,cache].filter(Boolean)){
  const a=await open(bytes,0);
  let time=2800;
  for(const bad of [-1,10,2000])assert.equal(a.set_theme(bad),0);
  for(const bad of ['','bad','BMW','bmw\0','bmw|1','bmw\nNAV1|NEXT','redbul','redbull '])assert.equal(command(a,bad),0);
  assert.equal(a.theme_index(),0);
  for(let page=0;page<3;page++){
    a.select_page(page);a.pump(time+=50,17);
    for(let src=0;src<list.length;src++)for(let dst=0;dst<list.length;dst++){
      assert.equal(a.set_theme(src),1);
      a.pump(time+=50,17);
      assert.equal(command(a,list[dst].id),1);
      assert.equal(a.theme_index(),dst);
      a.pump(time+=50,17);
      assert.equal(a.page(),page);
      assert.equal(text(a),labels[page]);
      equal(pix(a),reference[dst][page],(bytes===wasm?'normal':'cached')+' '+src+' -> '+dst+' page '+page);
      checked++;
    }
  }
}
if(write)writeFileSync(new URL('Pitwall-十套主题.png',out),png(sheets,1600,2400));
console.log(JSON.stringify({themes:list.length,freshFrames:fresh,liveSwitches:checked,cache:!!cache,matchingPixelsPerFrame:800*480}));
