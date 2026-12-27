// Run the shipped page's own script, WASM and event handlers with a tiny test DOM.
// Simulate both the standalone file and the SimHub host. No browser or hardware needed.
import {readFileSync} from 'node:fs';
import {createContext,runInContext} from 'node:vm';
import {crc32} from 'node:zlib';
import assert from 'node:assert/strict';
const html=readFileSync(new URL('../../../build/web/RaceDisplay.html',import.meta.url),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
const themes=JSON.parse(readFileSync(new URL('../../../shared/themes/themes.json',import.meta.url)));
const memory=new Map();
async function page(hosted=false,search='',hash='#grid'){
  const nodes={},requests=[],vars={},now={ms:10};
  const style={setProperty:(k,v)=>{vars[k]=v}};
  const ctx={
    createImageData:(w,h)=>({data:new Uint8ClampedArray(w*h*4)}),
    putImageData:img=>{ctx.hash=crc32(img.data)}
  };
  class El {
    constructor(text='',value=''){
      Object.assign(this,{textContent:text,value,style,options:[],dataset:{}});
    }
    setAttribute(k,v){this[k]=v}
    add(el){this.options.push(el)}
    prepend(el){this.options.unshift(el)}
    querySelector(k){return nodes[k.substring(1)]}
    getContext(){return ctx}
  }
  for(const m of html.matchAll(/\bid="([^"]+)"/g))nodes[m[1]]=new El();
  nodes.source.value='sample';
  const tabs=[0,1,2].map(i=>{const b=new El();b.dataset.page=String(i);return b});
  const header=new El();
  const host={id:'bmw'};
  const sandbox=createContext({
    performance:{now:()=>now.ms+=55},requestAnimationFrame:()=>{},setInterval:()=>{},
    location:{hostname:hosted?'127.0.0.1':'',port:hosted?'47684':'',search,hash},
    Option:El,localStorage:{getItem:k=>memory.get(k),setItem:(k,v)=>memory.set(k,v)},
    document:{getElementById:id=>nodes[id],documentElement:{style},
      querySelector:q=>q==='h1'?header:hosted,querySelectorAll:q=>q==='[data-page]'?tabs:[],
      createElement:()=>new El()},
    window:{addEventListener:()=>{}},
    atob,URLSearchParams,AbortSignal,TextDecoder,TextEncoder,console,
    fetch:async(path,opts)=>{
      requests.push([path,opts?.method||'GET']);
      const id=host.id;
      return {ok:true,headers:{get:key=>key==='X-Pitwall-Theme'?id:null},
        arrayBuffer:async()=>new TextEncoder().encode('RACE1|523|0|-1').buffer};
    }
  });
  await runInContext(script,sandbox);
  // Allow reset()'s asynchronous initial frame to complete before the next polling interval.
  await new Promise(setImmediate);
  assert.equal(nodes.error.textContent,'');
  assert.equal(nodes.theme.options.length,themes.length+Number(hosted));
  function check(id){
    const index=themes.findIndex(t=>t.id===id);
    assert.equal(nodes.team.textContent,themes[index].team);
    assert.equal(vars['--accent'],'#'+themes[index].colors[6]);
    assert.equal(runInContext('api.theme_index()',sandbox),index);
  }
  const pick=id=>{nodes.theme.value=id;nodes.theme.onchange()};
  const receive=async id=>{
    host.id=id;
    await runInContext('readBridge();',sandbox);
    runInContext('draw(performance.now())',sandbox);
  };
  return {nodes,tabs,requests,check,pick,receive,ctx,header};
}
const file=await page();
file.check('redbull');
for(const tab of file.tabs){
  tab.onclick();
  const base=file.nodes.display['aria-label'];
  assert.ok(base.includes('km/h'));
  const hashes=new Set();
  for(const {id} of themes){
    file.pick(id);file.check(id);
    assert.equal(file.nodes.display['aria-label'],base);
    assert.equal(tab['aria-pressed'],'true');
    hashes.add(file.ctx.hash);
  }
  assert.equal(hashes.size,themes.length);
}
assert.equal(file.requests.length,0);
(await page()).check('mclaren');
(await page(false,'?theme=ferrari')).check('ferrari');
(await page(false,'?theme=invalid')).check('mclaren');
const hosted=await page(true,'','');
assert.equal(hosted.header.textContent,'Pitwall · SimHub');
assert.equal(hosted.nodes.theme.value,'auto');
hosted.check('bmw');
for(const {id} of themes){await hosted.receive(id);hosted.check(id)}
hosted.pick('mazda');
await hosted.receive('toyota');hosted.check('mazda');
hosted.pick('auto');hosted.check('toyota');
await hosted.receive('invalid');hosted.check('toyota');
assert.equal(memory.get('pitwall.theme'),'mclaren');
assert.ok(hosted.requests.every(([p,m])=>p==='/frame'&&m==='GET'));
console.log('PASS web themes: 30 local views, persistence and URL override, 10 host switches, preview isolation and resume, no writes.');
