import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {pathToFileURL} from "node:url";
import {resolve} from "node:path";
// The CI runner extracts the exact JS from the Python module, no hand-written duplicate.
const nativeTimeout=globalThis.setTimeout;
globalThis.setTimeout=(fn,ms,...a)=>{
  const t=nativeTimeout(fn,ms,...a);
  if(ms>10000)t.unref();
  return t;
};
const pause=ms=>new Promise(r=>nativeTimeout(r,ms));
let clicks=0;
let count=0, stored=null, access="granted", requestedName=null, chosenName="Files";
const file={
  async createWritable(){
    let tmp=null;
    return {async write(data){tmp=Uint8Array.from(data);},
      async close(){stored=tmp;count++;}, async abort(){tmp=null;}};
  },
  async getFile(){const b=stored;return {size:b.length,arrayBuffer:async()=>b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength)};}
};
const handle={
  kind:"directory",get name(){return chosenName;},
  async requestPermission(){return access;},async queryPermission(){return access;},
  async getFileHandle(name){requestedName=name;return file;}
};
globalThis.window={isSecureContext:true,showDirectoryPicker:async()=>handle};
window.top=window.self=window;
const {default:render}=await import(pathToFileURL(resolve("mt4_local_component.mjs")));
const nodes={};
for(const name of ["auto","configure","send","download","cancel","folder","status","download-link"])
  nodes[name]={dataset:{},removeAttribute(k){delete this[k];},click(){clicks++;}};
const parentElement={querySelector:id=>nodes[id.slice(1)]};
const requests=[];
const trigger=(name,value)=>{assert.equal(name,"request");requests.push(JSON.parse(value));};
const mount=(scope="a",response=null)=>render({parentElement,data:{scope,response},setTriggerValue:trigger});
const wait=async(pred)=>{for(let i=0;i<100;i++){if(pred())return;await pause(5);}assert.fail("timed out")};
const csv=Buffer.from("schema,serafini_mt4_v4\n"+"0DTE,1,1,1,1\n".repeat(220));
const resp=(request, overrides={})=>({...request,b64:csv.toString("base64"),
  size:csv.length,sha256:createHash("sha256").update(csv).digest("hex"),detail:"Basis ESH27 verificato",...overrides});
mount(); await pause(5);
assert.equal(nodes.send.disabled,true);
chosenName="Downloads";
await nodes.configure.onclick();
assert.equal(count,0);
assert.equal(nodes.send.disabled,true);
chosenName="Files";
await nodes.configure.onclick();
assert.equal(nodes.send.disabled,false);
await nodes.send.onclick();
assert.equal(count,0);
const first=requests.at(-1);
mount("a",resp(first));
await wait(()=>count===1 && nodes.status.dataset.kind==="ok");
assert.equal(requestedName,"Serafini_Manual100.csv");
assert.deepEqual(Buffer.from(stored),csv);
assert.match(nodes.status.textContent,/salvato e verificato/);
mount("a",resp(first));await pause(10);assert.equal(count,1,"no auto replay");

await nodes.send.onclick();const canceled=requests.at(-1);nodes.cancel.onclick();
mount("a",resp(canceled));await pause(10);assert.equal(count,1);

await nodes.send.onclick();const changed=requests.at(-1);
mount("b",resp(changed));await pause(10);assert.equal(count,1);

await nodes.send.onclick();const corrupt=requests.at(-1);
mount("b",resp(corrupt,{sha256:"0".repeat(64)}));
await wait(()=>nodes.status.dataset.kind==="error");
assert.equal(count,1);assert.deepEqual(Buffer.from(stored),csv);

access="denied";const before=requests.length;
await nodes.send.onclick();await pause(5);
assert.equal(requests.length,before);assert.equal(count,1);
access="granted";

await nodes.download.onclick();const manual=requests.at(-1);
mount("b",resp(manual));await wait(()=>!nodes["download-link"].hidden);
assert.equal(count,1);assert.equal(nodes["download-link"].href.startsWith("blob:"),true);
assert.equal(manual.kind,"download");
assert.equal(nodes.status.dataset.kind,"ok");
// Brave-like browser: direct filesystem API absent, auto still works.
window.showDirectoryPicker=undefined;
mount("c");
assert.equal(nodes.auto.disabled,false);
await nodes.auto.onclick();const auto=requests.at(-1);
assert.equal(auto.kind,"auto");
mount("c",resp(auto));await wait(()=>clicks===1);
assert.match(nodes["download-link"].download,/^Serafini_MT4_[a-f0-9]{64}_[a-f0-9]{32}\.csv$/);
assert.equal(nodes["download-link"].download,"Serafini_MT4_"+resp(auto).sha256+"_"+auto.nonce+".csv");
mount("c",resp(auto));await pause(10);assert.equal(clicks,1);
assert.equal(count,1);
console.log("PASS: folder restriction, permission, fixed filename, exact bytes, readback, duplicate, cancel, stale scope, SHA failure, manual fallback.");
