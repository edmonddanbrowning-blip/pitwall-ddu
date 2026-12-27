// node apps/simhub/tests/check_circuits.mjs all-layouts.txt [--cache race-cached.wasm]
// Exercise actual compiled LVGL in-memory, including on-screen yellow car placement.
import assert from 'node:assert/strict';
import {readFileSync, writeFileSync} from 'node:fs';
import {gunzipSync,deflateSync,crc32} from 'node:zlib';
const args=process.argv.slice(2);
const lib=JSON.parse(gunzipSync(readFileSync(new URL('../../../shared/tracks/pitwall-iracing.json.gz',import.meta.url))));
const source=readFileSync(new URL('../../../build/web/RaceDisplay.html',import.meta.url),'utf8');
const wasm=Buffer.from([...source.matchAll(/atob\('([A-Za-z0-9+/=]+)'\)/g)][2][1],'base64');
const modules=[wasm];
if(args.includes('--cache')) modules.push(readFileSync(args[args.indexOf('--cache')+1]));
const fixture=readFileSync(args[0],'ascii').trim().split(/\r?\n/);
assert.equal(fixture.length,lib.length*5);
const all=new Map(lib.map(item=>[item.id,item]));
const displays=[];
const yellow=0xfea0;
const samples=[0.142,0.591,0.993];
let now=2400,markers=0,matches=0;
for (const bytes of modules) {
  const wasi={fd_write:()=>0,fd_close:()=>0,fd_seek:()=>29,fd_fdstat_get:()=>8,proc_exit:c=>{throw Error('LVGL '+c)}};
  const a=(await WebAssembly.instantiate(bytes,{wasi_snapshot_preview1:wasi})).instance.exports;
  a._initialize?.();a.boot(0);a.pump(now,0);a.select_page(2);
  displays.push(a);
}
function copy(a,line){
  const data=Buffer.from(line,'ascii');
  new Uint8Array(a.memory.buffer,a.packet_buffer(),data.length).set(data);return data.length;
}
function render(a,line){
  assert.equal(a.receive(copy(a,line),now),1);
  a.pump(now,0);assert.equal(a.page(),2);
  return new Uint16Array(a.memory.buffer,a.framebuffer(),800*480);
}
function checkMarker(id,pixels,xy,p){
  const index=p*(all.get(id).open?255:256),k=Math.floor(index),t=index-k;
  function axis(ax){
    const n=xy[k][ax]+(xy[(k+1)%256][ax]-xy[k][ax])*t;
    return Math.floor(228*Math.round(n)/1000);
  }
  const cx=544+14+axis(0),cy=136+17+axis(1);
  let left=800,top=480,right=0,bottom=0,count=0;
  for(let y=136;y<315;y++) for(let x=544;x<800;x++){
    if(pixels[y*800+x]!==yellow)continue;
    left=Math.min(left,x);right=Math.max(right,x);top=Math.min(top,y);bottom=Math.max(bottom,y);count++;
  }
  assert(count>85 && Math.abs((left+right+1)/2-cx)<=1 && Math.abs((top+bottom+1)/2-cy)<=1,
    'Track #'+id+' p='+p+' yellow pixels='+count+' bounds='+[left,top,right,bottom]+' expected='+[cx,cy]);
  markers++;
}
let clipped=0,changed=0,max=0,maxChannel=0;
const ids=new Set(),gallery=[];
for(let i=0;i<fixture.length;i+=5){
  const batch=fixture.slice(i,i+5),row=batch[4].split('|');
  const id=Number(batch[0].split('|')[1]);
  assert(!ids.has(id) && all.has(id));ids.add(id);
  const coords=batch.slice(0,4).flatMap(line=>line.split('|')[4].split(';').map(pair=>pair.split(',').map(Number)));
  assert.equal(coords.length,256);
  for(const a of displays){
    const old=a.map_version();
    for(let s=0;s<4;s++){
      assert.equal(a.map_packet(copy(a,batch[s])),1);
      assert.equal(a.map_version(),old+(s===3?1:0));
    }
    assert.equal(a.map_id(),id);
  }
  const car=row[7].split(',');
  for (const p of samples){
    now+=42;
    car[5]=p.toFixed(6);row[7]=car.join(',');
    let original;
    for (const a of displays){
      const pixels=render(a,row.join('|'));
      checkMarker(id,pixels,coords,p);
      const rgb=Buffer.from(pixels.buffer,pixels.byteOffset,pixels.byteLength);
      if(original){
        if (!original.equals(rgb)){
          // Small dirty rectangles may round anti-aliasing differently at the edge of a road.
          let n=0;
          for(let i=0;i<800*480;i++){
            const l=original.readUInt16LE(i*2),r=rgb.readUInt16LE(i*2);
            if(l===r)continue;
            const x=i%800,y=Math.floor(i/800);
            assert(x>=544 && y>=136 && y<315,'Unexpected change outside map on '+id);
            maxChannel=Math.max(maxChannel,Math.abs((l>>>11)-(r>>>11)),Math.abs((l&31)-(r&31)),Math.abs(((l>>5)&63)-((r>>5)&63)));
            n++;clipped++;
          }
          max=Math.max(max,n);changed++;
          assert(n<=2 && maxChannel<=2,'Large repaint difference on '+id);
          // A full page redraw must restore byte-for-byte agreement.
          for(const context of displays){
            context.select_page(0);context.pump(now+1,0);
            context.select_page(2);context.pump(now+2,0);
          }
          assert(original.equals(rgb),'Full redraw mismatch #'+id+' at '+p);
        }
        matches++;
      } else original=rgb;
      if (a===displays[0] && p===samples[0] && args.includes('--gallery')){
        const item=all.get(id);
        const area=new Uint16Array(256*179);
        for(let y=0;y<179;y++)area.set(pixels.subarray(800*(136+y)+544,800*(137+y)),256*y);
        gallery.push({id,venue:item.venue,layout:item.layout,path:item.path,meters:item.meters,open:item.open,
            pic:png(area,256,179).toString('base64')});
      }
    }
  }
}
for(const a of displays){a.clear_map();assert.equal(a.map_id(),0);}
console.log(JSON.stringify({layouts:ids.size,passes:displays.length,progress:samples,markers,matches,dirtyRects:{clipped,changed,max,maxChannel}}));
function be(i){const b=Buffer.alloc(4);b.writeUInt32BE(i);return b}
function chunk(name,buf){
 const payload=Buffer.concat([Buffer.from(name),buf]);
 return Buffer.concat([be(buf.length),payload,be(crc32(payload))]);
}
function png(pixels,width,height){
  const raw=Buffer.alloc((width*3+1)*height);
  let k=0;
  for(let i=0;i<pixels.length;i++){
    if(i%width===0)k++;
    const v=pixels[i],r=v>>>11,g=(v>>>5)&63,b=v&31;
    raw[k++]=(r<<3)|(r>>>2);raw[k++]=(g<<2)|(g>>>4);raw[k++]=(b<<3)|(b>>>2);
  }
  return Buffer.concat([Buffer.from([137,80,78,71,13,10,26,10]),
      chunk('IHDR',Buffer.concat([be(width),be(height),Buffer.from([8,2,0,0,0])])),chunk('IDAT',deflateSync(raw)),chunk('IEND',Buffer.alloc(0))]);
}
if(gallery.length) {
  const dest=args[args.indexOf('--gallery')+1];
  if(dest.toLowerCase().endsWith('.html')){
    const index=readFileSync(new URL('../src/CircuitLibrary.cs',import.meta.url),'utf8');
    const shortcuts=Object.fromEntries([...index.matchAll(/\{"([^"]+)","([a-z0-9]+)"\}/g)].map(m=>[m[1],m[2]]));
    assert.equal(shortcuts['铃鹿'],'suzuka');
    const template=readFileSync(new URL('circuit-gallery.html.in',import.meta.url),'utf8');
    const encode=v=>JSON.stringify(v).replace(/</g,'\\u003c');
    const html=template.replace('/*LAYOUTS*/',()=>encode(gallery)).replace('/*SHORTCUTS*/',()=>encode(shortcuts));
    new Function(html.split('<script>')[1].split('</script>')[0]);
    writeFileSync(dest,html);
  } else writeFileSync(dest,JSON.stringify(gallery));
}
