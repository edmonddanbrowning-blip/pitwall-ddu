// Exercise the actual compiled LVGL framebuffer and the displayed labels.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import {deflateSync,crc32} from 'node:zlib';
const out=new URL('../../../build/tests/web/',import.meta.url);
mkdirSync(out,{recursive:true});
const html=readFileSync(new URL('../../../build/web/RaceDisplay.html',import.meta.url),'utf8');
const [drive,pit,updated]=Array.from(html.matchAll(/atob\('([A-Za-z0-9+\/=]+)'\)/g),m=>m[1]);
const clips={};
for (const [k,data,file] of [['drive',drive,'spa-recording.race'],['pit',pit,'spa-pit.race']]){
 const records=Buffer.from(data,'base64');
 assert(records.equals(readFileSync(new URL('../../../shared/samples/'+file,import.meta.url))));
 clips[k]=records.toString('ascii').trimEnd().split(/\r?\n/).map(r=>{
  const [at,line]=r.split('\t');return [Number(at),line];
 });
}
const script=html.split('<script>')[1].split('</script>')[0];
new Function(script); // syntax-check the offline page, including embedded clips
async function start(data){
 let api;
 const wasi={fd_write:(fd,v,n,out)=>{
  let bytes=0,m=new DataView(api.memory.buffer);
  for(let i=0;i<n;i++)bytes+=m.getUint32(v+i*8+4,true);
  m.setUint32(out,bytes,true);return 0;
 },fd_fdstat_get:()=>8,fd_seek:()=>29,fd_close:()=>0,proc_exit:c=>{throw Error('LVGL '+c)}};
 api=(await WebAssembly.instantiate(Buffer.from(data,'base64'),{wasi_snapshot_preview1:wasi})).instance.exports;
 api._initialize?.();api.boot(0);api.pump(2500,0);
 return api;
}
const api=await start(updated);
assert.equal(api.page_count(),3);
assert.equal(api.page(),0);
assert.deepEqual(Array.from(html.matchAll(/data-page="(\d+)"/g),m=>+m[1]),[0,1,2]);
let t=3000;
function labels(a){
 const p=Buffer.from(a.memory.buffer,a.screen_text());
 return p.toString('utf8',0,p.indexOf(0)).trimEnd().split('\n');
}
function send(a,packet){
 const bytes=Buffer.from(packet,'ascii');
 assert(bytes.length<=3072);
 new Uint8Array(a.memory.buffer,a.packet_buffer(),bytes.length).set(bytes);
 t+=50;
 assert.equal(a.receive(bytes.length,t),1);
 a.pump(t,0);
 return labels(a);
}
function be(i){const b=Buffer.alloc(4);b.writeUInt32BE(i);return b}
function chunk(name,buf){
 const payload=Buffer.concat([Buffer.from(name),buf]);
 return Buffer.concat([be(buf.length),payload,be(crc32(payload))]);
}
function png(a,name){
 panelPng(new Uint16Array(a.memory.buffer,a.framebuffer(),800*480),name);
}
function panelPng(pixels,name){
 const height=pixels.length/800;
 assert(Number.isInteger(height));
 const raw=Buffer.alloc(height*2401);
 let j=0;
 for(let i=0;i<pixels.length;i++){
  if(i%800===0)j++;
  const v=pixels[i],r=v>>>11,g=(v>>>5)&63,b=v&31;
  raw[j++]=(r<<3)|(r>>>2);raw[j++]=(g<<2)|(g>>>4);raw[j++]=(b<<3)|(b>>>2);
 }
 const header=Buffer.concat([be(800),be(height),Buffer.from([8,2,0,0,0])]);
 writeFileSync(new URL(name+'.png',out),Buffer.concat([Buffer.from([137,80,78,71,13,10,26,10]),chunk('IHDR',header),chunk('IDAT',deflateSync(raw)),chunk('IEND',Buffer.alloc(0))]));
}
function base(packet){
 const p=packet.split('|');p.splice(6,1);p[0]='REPLAY4';return p.join('|');
}
function num(s,d=0){
 const x=+s, f=x%1, tie=d?f===.25||f===.75:f===.5;
 return (tie?Math.round(x * 10**d / 2)*2/10**d:x).toFixed(d);
}
function lap(x){
 const ms=Math.round(x*1000);
 return Math.floor(ms/60000)+':'+String(Math.floor(ms/1000)%60).padStart(2,'0')+'.'+String(ms%1000).padStart(3,'0');
}
const rgb565=c=>((c>>8)&0xf800)|((c>>5)&0x7e0)|((c>>3)&31);
const summary={frames:0,labels:0,ledSamples:0,treadScans:0,shift:0,blink:0,absActive:0,pitLane:0,service:0,
               sameFrameComparisons:0,fixedPixelsPerComparison:800*480-256*235,gestures:0,motionFrames:0};
const pix=a=>new Uint16Array(a.memory.buffer,a.framebuffer(),800*480);
const snapshot=a=>pix(a).slice();
const ref=clips.drive[1500][1];
function sameOutside(a,b,note){
 // Compare every pixel except the only switchable viewport.
 const left=Buffer.from(a.buffer,a.byteOffset,a.byteLength),right=Buffer.from(b.buffer,b.byteOffset,b.byteLength);
 const eq=(start,end)=>left.compare(right,start*2,end*2,start*2,end*2)===0;
 if(!eq(0,106*800)||!eq(341*800,480*800))assert.fail('Header/tyres moved '+note);
 for(let y=106;y<341;y++)if(!eq(y*800,y*800+544))assert.fail('Instruments moved at row '+y+' '+note);
}
function sameAll(a,b,note){
 if(Buffer.from(a.buffer,a.byteOffset,a.byteLength).equals(Buffer.from(b.buffer,b.byteOffset,b.byteLength)))return;
 let changed=0, first=-1;
 for(let i=0;i<a.length;i++)if(a[i]!==b[i]){changed++;if(first<0)first=i;}
 assert.fail(note+' '+changed+' changed pixels, first '+first%800+','+Math.floor(first/800)+' got '+a[first]+' wanted '+b[first]);
}
function select(a,p){
 a.select_page(p);
 a.pump(++t,0);
 assert.equal(a.page(),p);
 return labels(a);
}
for(const [key,rows] of Object.entries(clips)){
 for(const [at,line] of rows){
  const label=send(api,line);
  const [, , , , pit,wheel,extra,driver]=line.split('|');
  const v=pit.split(','),w=wheel.split(','),d=extra.split(','),r=driver.split(',');
  const shift=+w[1]>0 && +w[2]>=+w[3], high=+w[1]>0 && +w[2]>=+w[4];
  const entering=+v[3]>0 || d[6]==='1';
  const alert=v[3]==='3'?'IN SERVICE':v[3]==='2'?'PIT BOX':v[3]==='1'?'PIT LANE  /  '+d[5]+' km/h':
    entering?'LIMITER ON  /  '+d[5]+' km/h':shift?'SHIFT':'GEAR';
  const tyres=['LF','RF','LR','RR'].flatMap((name,i)=>[name,i<2?'FRONT':'REAR',v[4+i*3],'PRESSURE kPa','TEMP °C','TREAD %',
              num(v[5+i*3]),v[6+i*3]]);
  const fixed=['Spa-Francorchamps','GRAND PRIX    /    REPLAY','POS','P'+r[1].padStart(2,'0'),'LAP',d[9].padStart(2,'0'),
    'TIME LEFT','00:00',alert,w[1]==='0'?'N':w[1],'km/h',num(w[0]),'RPM',w[2],'TC',d[3]==='1'?'ABS ACT':'ABS',
    w[8],w[9],'BRAKE BIAS',d[2]+'%',...tyres];
  const expected=[...fixed,entering?'LIMITER ON   /   km/h':'DELTA TO BEST   /   s',
    entering?d[5]:(+d[4]>=0?'+':'')+d[4],'LAP',lap(w[5]),'LAST',lap(w[6]),'BEST',lap(w[7])];
  assert.deepEqual(label,expected,key+' '+at);
  summary.frames++;summary.labels+=expected.length;
  summary.shift+=+shift;summary.blink+=+high;summary.absActive+=+d[3];
  summary.pitLane+=+(v[3]==='1');summary.service+=+(v[3]==='3');
  const pixels=snapshot(api);
  for(let i=0;i<16;i++){
   const lit=(+w[2]-d[8])*15>=i*(w[3]-d[8]);
   const color=high?0x60cfff:lit?(i<6?0x42e6a1:i<12?0xfcd700:0xea1d2d):0x1b2c47;
   assert.equal(pixels[91*800+32+i*49],rgb565(color),'LED '+i+' at '+at);
   summary.ledSamples++;
  }
  for(let i=0;i<4;i++){
   const width=Math.round(96*Number(v[6+i*3])/100), start=(401+69*(i>>1))*800+287+400*(i%2);
   for(let dx=0;dx<96;dx++)assert.equal(pixels[start+dx],rgb565(dx<width?0xfcd700:0x334767));
   summary.treadScans++;
  }
  const rel=select(api,1);
  const expectedR=[...fixed,'POS','CAR','DRIVER','GAP / s',r[1].padStart(2,'0'),r[2],r[3],'0.000',
                   'No other cars','-   AHEAD','+   BEHIND'];
  assert.deepEqual(rel,expectedR,'relative '+at);
  sameOutside(pix(api),pixels,'relative '+at);
  const map=select(api,2);
  assert.deepEqual(map.slice(0,53),[...fixed,'YOU  #'+r[2]],'map '+at);
  if(+r[5]<0){
    assert.deepEqual(map.slice(53),['--']); // One pit sample has no progress; hide its marker.
    summary.missingProgress=(summary.missingProgress||0)+1;
  }else{
    assert.equal(map.at(-1),r[2]);
    assert(Math.abs(parseFloat(map[53]) - 100*r[5])<=.0500001);
  }
  sameOutside(pix(api),pixels,'map '+at);
  summary.labels+=rel.length+map.length;
  summary.sameFrameComparisons+=2;
  api.select_page(0);
 }
}
assert.equal(summary.frames,2599);
for(const [clip,i,name] of [['drive',1500,'驾驶'],['drive',492,'制动'],['drive',644,'换挡'],['pit',60,'进站'],['pit',250,'服务']]){
 send(api,clips[clip][i][1]);png(api,name);
}
// Only the header may change from 1.8. Compare every pixel in rows 76-479.
if(process.argv.includes('--baseline')){
 const previous=readFileSync(process.argv[process.argv.indexOf('--baseline')+1],'utf8');
 const old=await start([...previous.matchAll(/atob\('([A-Za-z0-9+\/=]+)'\)/g)].at(-1)[1]);
 assert.equal(old.page_count(),3);
 for(const [,line] of [...clips.drive,...clips.pit]){
  send(api,line);send(old,line);
  sameAll(pix(api).subarray(76*800),pix(old).subarray(76*800),'1.8 dashboard below header');
 }
 summary.originalFrames=clips.drive.length+clips.pit.length;
}
const v4=send(api,base(ref));
assert.equal(v4[53],'--');assert.equal(v4[19],'--');assert.equal(v4[13],'6707');
const wait='RACE1|523|0|-1';
assert.equal(send(api,wait)[1],'WAITING FOR SESSION');
for(const i of [5,7,9,11,13,16,17,19,22,26,27,30,34,35,38,42,43,46,50,51,53])assert.equal(labels(api)[i],'--');
send(api,ref);api.pump(t+=2001,0);assert.equal(labels(api)[1],'WAITING FOR SESSION');
assert.equal(send(api,ref)[53],'-0.108');
const overspeed=clips.pit[60][1].replace('|72.0,1,','|75.0,1,');
assert.equal(send(api,overspeed)[8],'PIT OVERSPEED  /  72 km/h');
const missing=ref.replace('69,0,51.0,0,-0.108,72,0,268697602,6000,7,0','0,0,?,0,?,72,0,264,6000,7,288');
const m=send(api,missing);
assert.equal(m[53],'--');assert.equal(m[19],'--');assert.deepEqual(m.slice(6,8),['TIME LEFT','04:48']);
assert(!m.some(x=>['YELLOW','THROTTLE','BRAKE','FUEL','WATER','OIL','TRACK FLAG'].includes(x)));
function alter(line,part,changes){
 const fields=line.split('|'), group=fields[part].split(',');
 for(const [k,v] of Object.entries(changes))group[+k]=v;
 fields[part]=group.join(',');return fields.join('|');
}
assert.equal(send(api,alter(ref,5,{1:-1}))[9],'R');
assert.equal(send(api,alter(ref,5,{1:0}))[9],'N');
assert.equal(send(api,alter(ref,5,{1:'?'}))[9],'--');
const zero=send(api,alter(ref,4,{4:'?',5:'0',6:'0',7:0,8:-1,9:100}));
assert.deepEqual([22,26,27,30,34,35].map(i=>zero[i]),['--','0','0.0','0.0','-1','100.0']);
// Switch race types, finish, lose telemetry and resume. A lap count wins
// only when provided by the session, never by extrapolating a lap time.
function limitFrame({laps,lap=5,time='?',flags=0,live=true}){
 const parts=alter(ref,6,{7:flags,9:lap,10:time}).split('|');
 parts[0]=(live?'RACE':'REPLAY')+(laps==null?5:6);
 if(laps!=null)parts[6]+=','+laps;
 return parts.join('|');
}
summary.limitCases=0;
for(const [input,title,reading] of [
 [{laps:7,time:840},'LAPS LEFT','07'],[{laps:6,lap:6},'LAPS LEFT','06'],
 [{laps:0,lap:12},'LAPS LEFT','00'],[{laps:1234,lap:1234},'LAPS LEFT','1234'],
 [{laps:32766,lap:100000},'LAPS LEFT','32766'],[{laps:7,flags:1},'LAPS LEFT','00'],
 [{time:0},'TIME LEFT','00:00'],[{time:0.3},'TIME LEFT','00:01'],[{time:59},'TIME LEFT','00:59'],
 [{time:60},'TIME LEFT','01:00'],[{time:3599},'TIME LEFT','59:59'],[{time:3600},'TIME LEFT','1:00:00'],
 [{time:41275,live:false},'TIME LEFT','11:27:55'],[{time:604799},'TIME LEFT','167:59:59'],
 [{time:500,flags:1},'TIME LEFT','00:00'],[{laps:'?',time:555},'TIME LEFT','09:15'],
 [{laps:'?'},'REMAINING','--'],[{},'REMAINING','--']
]){
 api.select_page(0);
 const frame=limitFrame(input);
 const vals=send(api,frame);
 assert.deepEqual(vals.slice(4,8),['LAP',String(input.lap??5).padStart(2,'0'),title,reading]);
 assert.equal(vals[1],'GRAND PRIX    /    '+(input.live===false?'REPLAY':'LIVE'));
 const keep=snapshot(api);
 for(const p of [1,2,0]){
  assert.deepEqual(select(api,p).slice(0,8),vals.slice(0,8));
  sameOutside(keep,pix(api),'race limit page '+p);
 }
 summary.limitCases++;
}
for(const value of [-1,32767,'1.5','1,2','']){
 const b=Buffer.from(limitFrame({laps:value}));
 new Uint8Array(api.memory.buffer,api.packet_buffer(),b.length).set(b);
 assert.equal(api.validate(b.length),0);
}
send(api,limitFrame({laps:8}));api.pump(t+=2001,0);
assert.deepEqual(labels(api).slice(4,8),['LAP','--','REMAINING','--']);
assert.deepEqual(send(api,limitFrame({time:65})).slice(6,8),['TIME LEFT','01:05']);
const prefix=ref.split('|').slice(0,7).join('|');
const grid=[
 '1,1,01,Smith,8,0.09,0,0.000,140,139',
 '2,2,26,Reyes,8,0.02,0,7.500,141,140',
 '0,3,64,Driver,7,0.99,0,9.125,142,140',
 '3,4,08,J. Ito,7,0.97,0,10.400,141,140',
 '4,5,32,Moreau,6,0.98,1,155.400,145,142',
 '5,6,19,Tan,6,-1,-1,-1,143,142'];
const racing=[prefix,...grid].join('|');
api.select_page(1);
function gapRows(line){
 const fields=send(api,line).slice(56);
 return fields.filter((_,i)=>i%4===3);
}
assert.deepEqual(gapRows(racing),['-9.125','-1.625','0.000','+1.275','+1L','--']);
const lapped=racing.replace('|0|22.38','|4|22.38');
assert.deepEqual(gapRows(lapped),['-1L','-1L','-1L','-145.0','0.000','--']);
assert.deepEqual(gapRows(racing.replace('|0|22.38','|20|22.38')),Array(6).fill('--'));
const practice=[prefix,...grid.map(x=>{const r=x.split(',');r[6]=r[7]='-1';return r.join(',')})].join('|');
assert.deepEqual(gapRows(practice),['--','--','0.000','--','--','--']);
const other=racing.replace('|523|','|123:Another circuit|');
api.select_page(2);
assert(send(api,other).includes('#26'));
assert(!labels(api).includes('26'));
assert(!send(api,racing).includes('#26'));
const packed=[prefix,...Array.from({length:8},(_,i)=>[i,i+1,100+i,'Test '+i,9,0.50,0,i*2,140,139].join(','))].join('|');
const badges=send(api,packed).slice(54);
assert.equal(badges.length,8);assert.equal(new Set(badges).size,8);
const longIDs=packed.replace('0,1,100,Test 0','0,1,0007,Long Driver Name').replace('2,3,102,Test 2','2,3,P123456,Another Long Driver');
assert.deepEqual(new Set(send(api,longIDs).slice(54)),new Set(['0007','101','P123456','103','104','105','106','107']));
api.select_page(1);
const longNames=send(api,longIDs);
assert.equal(longNames[57],'0007');assert.equal(longNames[65],'P123456');assert.equal(longNames[59],'0.000');
api.select_page(2);send(api,packed);
const validator=Buffer.from('REPLAY5|523|10|1|broken');
new Uint8Array(api.memory.buffer,api.packet_buffer(),validator.length).set(validator);
assert.equal(api.validate(validator.length),0);api.pump(++t,0);
assert.deepEqual(labels(api).slice(54),badges);assert.equal(api.validate(3073),0);
api.select_page(0);
summary.additionalChecks=['v4 fallback','WAIT and recovery','missing delta and bias','0%, 100% and missing tyres','reverse/neutral',
 'pit limit and overspeed','relative signs, lap boundary, lapped and unavailable gaps','non-Spa fallback','8 packed badges','long car numbers and names'];
const cachedModule=process.argv.includes('--cache')?readFileSync(process.argv[process.argv.indexOf('--cache')+1]):null;
const normal=await start(updated);
const buffered=cachedModule?await start(cachedModule):null;
const targets=buffered?[normal,buffered]:[normal];
if(buffered)assert.equal(typeof buffered.cache_active,'function');
function input(a,line,now){
 const bytes=Buffer.from(line,'ascii');
 new Uint8Array(a.memory.buffer,a.packet_buffer(),bytes.length).set(bytes);
 assert.equal(a.receive(bytes.length,now),1);
}
function nav(a,d){
 const msg=Buffer.from('NAV1|'+d+'\n');
 new Uint8Array(a.memory.buffer,a.packet_buffer(),msg.length).set(msg);
 return a.navigate_packet(msg.length);
}
const driver=await start(updated);
let cachedFrames=0,fullMatches=0,edgeDifferences=0,anchor=0,pressed=false;
const referencePanels=[];
for(let p=0;p<3;p++){
 driver.select_page(p);send(driver,racing);
 referencePanels.push(snapshot(driver));
}
driver.select_page(0);
// Build the expected cached image from stationary frames. Rasterizing a
// partially clipped vector map can round antialiasing at the outer edge
// differently, so verify the actual cache independently at every pixel.
function projected(){
 const offset=normal.drag_offset();
 if(!offset)return referencePanels[normal.page()];
 const shift=Math.sign(offset)*Math.max(1,Math.round(Math.abs(offset)*256/800));
 const next=(anchor-Math.sign(offset)+3)%3;
 const a=referencePanels[anchor], b=referencePanels[next], out=a.slice();
 for(let y=106;y<341;y++){
  const row=y*800+544;
  for(let dx=0;dx<256;dx++){
   const x=dx-shift;
   out[row+dx]=(x>=0&&x<256)?a[row+x]:b[row+(x+256)%256];
  }
 }
 return out;
}
function renderAll(line,advance=25,still=false){
 t+=advance;
 for(const a of [driver,...targets]){
  input(a,line,t);a.pump(t,0);
 }
 for(const a of targets){
  sameOutside(pix(a),pix(driver),'motion '+t);
  assert.equal(a.page(),normal.page());assert.equal(a.drag_offset(),normal.drag_offset());
 }
 if(normal.drag_active()){
  summary.motionFrames++;
  if(buffered && buffered.cache_active())cachedFrames++;
 }
 if(buffered && (still||!normal.drag_active())){
  const expected=still?projected():pix(normal);
  sameAll(pix(buffered),expected,'cached vs composed panel at offset '+normal.drag_offset()+' time '+t);
  if(still&&normal.drag_active()){
   const drawn=pix(normal);
   for(let y=106;y<341;y++)for(let x=544;x<800;x++){
    const i=y*800+x;
    if(drawn[i]===expected[i])continue;
    assert(x===544||x===799,'clipped raster deviation outside the panel boundary');
    for(const mask of [0xf800,0x07e0,0x001f])
     assert(Math.abs((drawn[i]&mask)-(expected[i]&mask))<=2*(mask&-mask),'large antialiasing deviation');
    edgeDifferences++;
   }
  }
  fullMatches++;
 }
}
function touch(x,contact,now=t+1,y=230){
 if(contact===1&&!pressed)anchor=normal.page();
 pressed=contact===1;
 for(const a of targets)a.pointer_sample(x,y,contact,now);
}
function settle(line,still){
 for(let i=0;i<17;i++)renderAll(line,18,still);
 assert.equal(normal.drag_active(),0);
 if(buffered)assert.equal(buffered.cache_active(),0);
}
// Warm all three snapshots on a consistent roster, then check both directions
// during long holds, interrupted swipes and resumed settling animations.
for(let i=0;i<6;i++)renderAll(racing,525,true);
for(const d of [1,-1]){
 for(let i=0;i<3;i++){
  const p=normal.page();
  touch(400,1);renderAll(racing,22,true);
  for(const travel of [9,33,61,150,195,299,397]){
   touch(400-d*travel,1);renderAll(racing,26,true);
   assert.equal(normal.drag_offset(),-d*travel);
  }
  renderAll(racing,220,true);touch(400-d*397,0);
  settle(racing,true);
  assert.equal(normal.page(),(p+d+3)%3);summary.gestures++;
 }
}
touch(400,1);renderAll(racing,22,true);
for(const x of [100,190,399,400,410,505,704,399,380]){
 touch(x,1);renderAll(racing,24,true);
}
touch(380,-1);settle(racing,true);assert.equal(normal.page(),0);
touch(660,1);renderAll(racing,30,true);touch(230,1);renderAll(racing,33,true);
touch(230,0);renderAll(racing,38,true);assert.equal(normal.page(),1);
touch(300,1);renderAll(racing,18,true);touch(550,1);renderAll(racing,22,true);
touch(600,0);settle(racing,true);assert.equal(normal.page(),0);
touch(400,1);renderAll(racing,20,true);touch(350,1,t+1,365);renderAll(racing,50,true);
touch(300,0,t+1,410);settle(racing,true);assert.equal(normal.page(),0);
summary.gestures+=3;
// Fresh telemetry, no telemetry, pit overspeed, true shift blink, ABS and tyre
// changes must reach the static portion, even in the middle of a cached pan.
const varying=[ref,clips.drive[644][1],clips.drive[492][1],clips.pit[60][1],overspeed,wait,missing,ref];
for(const d of [1,-1]){
 for(let i=0;i<3;i++){
  const p=normal.page(),x=d===1?710:90;
  touch(x,1);renderAll(ref);
  for(const [j,line] of varying.entries()){
   touch(x-d*(j+1)*62,1);renderAll(line,50);
  }
  renderAll(varying[2],260);
  touch(x-d*500,0);settle(varying[2],false);
  assert.equal(normal.page(),(p+d+3)%3);summary.gestures++;
 }
}
for(const a of targets){
 assert.equal(a.page(),0);assert.equal(nav(a,'NEXT'),1);assert.equal(a.page(),1);
 assert.equal(nav(a,'NEXT'),1);assert.equal(a.page(),2);
 assert.equal(nav(a,'NEXT'),1);assert.equal(a.page(),0);
 assert.equal(nav(a,'PREV'),1);assert.equal(a.page(),2);
 assert.equal(nav(a,'BAD'),0);assert.equal(a.page(),2);
 a.select_page(0);a.select_page(3);assert.equal(a.page(),0);
}
if(buffered){
 assert(cachedFrames>80);
 summary.cachedMotionFrames=cachedFrames;
 summary.doubleBufferFullFrameComparisons=fullMatches;
 summary.clippedVectorEdgePixels=edgeDifferences;
}
api.demo();
for(let p=0;p<3;p++){
 api.select_page(p);api.pump(t+=50,17);
 if(p===1){
  assert.deepEqual(labels(api).slice(4,8),['LAP','05','TIME LEFT','12:43']);
  const rows=labels(api).slice(56);
  assert.deepEqual(rows.slice(12,20),['04','46','K. Lin','0.000','05','88','L. Moreau','+0.498']);
 }
 png(api,['八车圈速','车手差距','赛道位置'][p]);
}
const headerRows=76*800, headers=new Uint16Array(headerRows*2);
headers.set(pix(api).subarray(0,headerRows),headerRows);
api.grid_size(20);
let gridFixed;
for(let p=0;p<3;p++){
 api.select_page(p);api.pump(t+=50,17);
 const values=labels(api);
 assert.deepEqual(values.slice(4,8),['LAP','05','LAPS LEFT','07']);
 if(!p)gridFixed=snapshot(api);
 else sameOutside(pix(api),gridFixed,'20-car demo');
 if(p===1) {
  const table=values.slice(56);
  assert.equal(table.length,32);
  assert.deepEqual(table.slice(16,20),['10','46','K. Lin','0.000']);
  assert.deepEqual(table.filter((_,i)=>i%4===0),['01','07','08','09','10','11','12','13']);
 }else if(p===2)assert.equal(new Set(values.slice(54)).size,20);
 png(api,['20车圈速','20车差距','20车位置'][p]);
}
headers.set(gridFixed.subarray(0,headerRows));
panelPng(headers,'赛制对照');
summary.demoCars=20;
function loadMap(a,line){
 const bytes=Buffer.from(line,'ascii');
 new Uint8Array(a.memory.buffer,a.packet_buffer(),bytes.length).set(bytes);
 return a.map_packet(bytes.length);
}
function makeMap(id,x0){
 const xy=Array.from({length:256},(_,i)=>{
  const theta=i*Math.PI/128;
  return Math.round(500+(380+x0)*Math.cos(theta))+','+Math.round(320+238*Math.sin(theta));
 });
 return [0,64,128,192].map(o=>'MAP1|'+id+'|256|'+o+'|'+xy.slice(o,o+64).join(';'));
}
for (const a of targets){
 a.select_page(2);
 const outline=makeMap(123,0), changed=makeMap(123,110);
 send(a,other);const beforeMap=snapshot(a);
 assert(labels(a).includes('#26'));
 for(const part of outline.slice(0,3))assert.equal(loadMap(a,part),1);
 assert.equal(a.map_id(),0);
 assert.equal(loadMap(a,outline[3]+';999,999'),0);
 assert.equal(loadMap(a,outline[3]),1);
 assert.equal(a.map_id(),123);
 const version=a.map_version();
 assert(send(a,other).includes('26'));
 const mapped=snapshot(a);
 sameOutside(mapped,beforeMap,'map only');
 for(const part of changed.slice(0,3))assert.equal(loadMap(a,part),1);
 assert.equal(a.map_version(),version);
 send(a,other);sameAll(pix(a),mapped,'no half-built map');
 assert.equal(loadMap(a,changed[3]),1);
 assert.equal(a.map_version(),version+1);
 send(a,other);assert(!Buffer.from(mapped.buffer).equals(Buffer.from(snapshot(a).buffer)));
 assert(send(a,other.replace('123:','124:')).includes('#26'));
 assert(send(a,other).includes('26'));
 a.clear_map();
 assert.equal(a.map_id(),0);
 assert(send(a,other).includes('#26'));
 for(const malformed of ['MAP1|2147483648|32|0|1,1','MAP1|123|32|0|1001,1','MAP1|1|32|0|1,629','MAP1|1|32|0|3,4;'])
     assert.equal(loadMap(a,malformed),0);
}
summary.additionalChecks.push('20-car demo and nearby rows','dynamic map chunks, delayed commit, switch and clear');
api.select_page(0);
if(process.argv.includes('--simhub')){
 const path=process.argv[process.argv.indexOf('--simhub')+1];
 assert(path,'Add the generated_packets.txt path after --simhub');
 const {checkPlugin}=await import('../../simhub/tests/check_lvgl.mjs');
 const stats=checkPlugin(path,{api,select,send,snapshot,sameOutside,loadMap,num});
 console.log('SimHub -> LVGL',stats);
 writeFileSync(new URL('simhub-display.json',out),JSON.stringify(stats,null,2)+'\n');
}
console.log(summary);
writeFileSync(new URL('preview.json',out),JSON.stringify(summary,null,2)+'\n');
// Optional integration check while the manager is streaming the player's pit stall.
// The report contains only counters and timing. Never log or retain the roster.
if(process.argv.includes('--live-pit')){
 const read=async path=>{
  const r=await fetch('http://127.0.0.1:47685/'+path,{signal:AbortSignal.timeout(1200)});
  assert(r.ok);
  return path==='frame'?r.text():r.json();
 };
 const before=await read('status');
 assert.equal(before.feed,'LIVE');
 const startMs=performance.now();
 let prev=null,count=0,checks=0,wait=0,maxInterval=0;
 api.select_page(0);
 while(performance.now()-startMs<20000){
  const packet=await read('frame');
  if(packet==='RACE1|523|0|-1')wait++;
  else {
   const [source,,at,,vehicle,wheel,drive]=packet.split('|',7);
   assert(['RACE5','RACE6'].includes(source));
   if(at!==prev){
    if(prev!==null)maxInterval=Math.max(maxInterval,Number(at)-Number(prev));
    const v=vehicle.split(','),w=wheel.split(','),d=drive.split(',');
    assert.equal(v[3],'2');
    const visible=send(api,packet);
    assert(visible[1].endsWith('/    LIVE'));
    const expected={8:'PIT BOX',9:w[1]==='0'?'N':w[1],11:num(w[0]),13:w[2],
     16:w[8],17:w[9],19:d[2]+'%',53:d[5]};
    for(let wheel=0;wheel<4;wheel++){
      const i=4+3*wheel, j=22+8*wheel;
      expected[j]=v[i]==='?'?'--':num(v[i],1);
      expected[j+4]=v[i+1]==='?'?'--':num(v[i+1]);
      expected[j+5]=v[i+2]==='?'?'--':num(v[i+2],1);
    }
    for(const [i,x] of Object.entries(expected)){
      assert.equal(visible[i],x);checks++;
    }
    prev=at;count++;
   }
  }
  await new Promise(done=>setTimeout(done,15));
 }
 const after=await read('status');
 const result={source:'iRacing SDK > manager HTTP > LVGL WASM, stationary pit stall',wall_s:+((performance.now()-startMs)/1000).toFixed(3),
  published:after.frames-before.frames,distinctRendered:count,labelsChecked:checks,waitPolls:wait,maxSessionIntervalMs:Math.round(maxInterval*1000)};
 console.log(result);
 assert(count>250);assert.equal(wait,0);
 png(api,'实况驾驶');
 writeFileSync(new URL('live-display.json',out),JSON.stringify(result,null,2)+'\n');
}
