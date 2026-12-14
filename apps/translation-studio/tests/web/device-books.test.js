import assert from "node:assert/strict";
import { test } from "node:test";
import { openBooks } from "../../studio/web/device-books.js";

const credential = "opaque-test-credential";
const revision_id = "a".repeat(64);
const book = n => ({
  id: n.toString(16).padStart(64, "0"), revision_id, version_id: null,
  title: "Private novel", title_zh: "标题", creator_name: "Author", segment_count: 1,
  reading: {revision_id, seq: 2, index: 0, fraction: 0},
  segments: [{index: 0, source: "本文"}], annotations: {0: ["ほんぶん"]},
});

function browser(t) {
  const rows = new Map();
  const db = {
    close() {},
    transaction() {
      const pending = new Map(rows);
      const tx = {
        objectStore: () => ({
          get(key) {
            const request = {result: structuredClone(rows.get(key))};
            queueMicrotask(() => request.onsuccess());
            return request;
          },
          put(value, key) { pending.set(key, structuredClone(value)); },
          delete(key) {
            if (typeof key === "string") pending.delete(key);
            else for (const id of pending.keys()) if (id >= key.lower && id <= key.upper) pending.delete(id);
          },
        }),
        abort() { tx.aborted = true; },
      };
      setImmediate(() => {
        if (tx.aborted || db.full) return tx.onabort?.();
        if (tx.oncomplete) {
          rows.clear();
          for (const [key, value] of pending) rows.set(key, value);
          tx.oncomplete();
        }
      });
      return tx;
    },
  };
  let tail = Promise.resolve();
  const locks = {request(name, fn) {
    const p = tail.then(fn);
    tail = p.catch(() => {});
    return p;
  }};
  const indexedDB = {open() {
    const request = {result: db};
    queueMicrotask(() => request.onsuccess());
    return request;
  }};
  for (const [name, value] of Object.entries({
    location: new URL("https://example.test/translation/"), navigator: {locks}, indexedDB,
    IDBKeyRange: {bound: (lower, upper) => ({lower, upper})},
  })) {
    const old = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, {configurable: true, value});
    t.after(() => old ? Object.defineProperty(globalThis, name, old) : delete globalThis[name]);
  }
  return {rows, db};
}

test("only the same session can reopen a book, with independently encrypted list and text", async t => {
  const {rows} = browser(t);
  await assert.rejects(openBooks("token", " "));
  const shelf = await openBooks("token", credential);
  assert.match(shelf.scope, /^[a-f0-9]{64}$/);
  const doc = book(1);
  await shelf.put(doc);
  shelf.close();
  await assert.rejects(shelf.get(doc.id));
  const again = await openBooks("token", credential);
  assert.equal(again.scope, shelf.scope);
  assert.deepEqual(await again.get(doc.id), doc);
  assert.equal(rows.size, 2);
  for (const [key, packet] of rows) {
    assert.doesNotMatch(key + JSON.stringify(packet), /opaque-test-credential|Private novel|本文/);
  }
  for (const other of [await openBooks("token", "other"), await openBooks("paperbridge", credential)]) {
    assert.notEqual(other.scope, shelf.scope);
    assert.equal(await other.get(doc.id), null);
    await other.put(doc);
    await other.clear();
  }
  location.pathname = "/other/";
  assert.notEqual((await openBooks("token", credential)).scope, shelf.scope);
  for (const [key, packet] of rows) {
    if (key !== shelf.scope) new Uint8Array(packet.data)[0] ^= 1;
  }
  assert.equal((await again.list())[0].title, doc.title);
  await assert.rejects(again.get(doc.id));
  await again.clear();
  assert.equal(rows.size, 0);
});

test("progress survives refresh but never crosses revisions", async t => {
  browser(t);
  const shelf = await openBooks("token", credential);
  const doc = book(1);
  await shelf.put(doc);
  await shelf.pin(doc.id, true);
  await shelf.annotate(doc.id,doc.revision_id,{revision_id:doc.revision_id,offset:0,segments:[]});
  assert.ok((await shelf.get(doc.id)).annotations[0]);
  await shelf.put(book(2));
  const reading = {...doc.reading, seq: 3, fraction: 0.5};
  await shelf.touch(doc.id, reading);
  assert.equal((await shelf.list())[0].id, doc.id);
  await shelf.put(doc);
  await shelf.touch(doc.id, doc.reading);
  assert.deepEqual((await shelf.get(doc.id)).reading, reading);
  const next = "b".repeat(64);
  await shelf.put({...doc, revision_id: next, reading: {...doc.reading, revision_id: next}});
  await shelf.touch(doc.id, reading);
  const [first] = await shelf.list();
  await shelf.annotate(doc.id,doc.revision_id,{revision_id:doc.revision_id,offset:60});
  assert.deepEqual((await shelf.get(doc.id)).annotations,doc.annotations);
  assert.equal(first.reading.revision_id, next);
  assert.equal(first.pinned, true);
  assert.ok(first.savedAt > 0);
  assert.equal(first.segments, undefined);
  await shelf.remove(doc.id);
  assert.equal(await shelf.get(doc.id), null);
  await assert.rejects(shelf.pin(doc.id, true));
});

test("eight recent books plus up to twenty pinned books, without duplicate slots", async t => {
  const {rows} = browser(t);
  const shelf = await openBooks("token", credential);
  for (let i = 0; i < 20; i++) {
    await shelf.put(book(i));
    await shelf.pin(book(i).id, true);
  }
  await Promise.all(Array.from({length: 10}, (_, i) => shelf.put(book(i + 20))));
  await shelf.put(book(29));
  await assert.rejects(shelf.pin(book(29).id, true));
  assert.equal((await shelf.list()).length, 28);
  assert.equal(await shelf.get(book(21).id), null);
  assert.equal(rows.size, 29);
  await shelf.pin(book(0).id, false);
  assert.equal((await shelf.list()).filter(row => !row.pinned).length, 8);
});

test("quota failure rolls back, invalid and oversized books are refused, clear and close fence writes", async t => {
  const {db} = browser(t);
  const shelf = await openBooks("token", credential);
  const doc = book(1);
  await shelf.put(doc);
  await assert.rejects(shelf.put({...doc, segments: []}));
  await assert.rejects(shelf.put({...doc, annotations: "字".repeat(3_000_000)}));
  db.full = true;
  await assert.rejects(shelf.put({...doc, title: "replaced"}));
  db.full = false;
  assert.deepEqual(await shelf.get(doc.id), doc);
  await Promise.allSettled([shelf.put(book(2)), shelf.clear()]);
  assert.deepEqual(await shelf.list(), []);
  const pending = shelf.put(doc);
  shelf.close();
  await assert.rejects(pending);
  assert.deepEqual(await (await openBooks("token", credential)).list(), []);
});

test("offline sets share encrypted books without consuming recents or pins and reject late writes",async t=>{
  const {rows,db}=browser(t);
  const shelf=await openBooks("token",credential);
  for(let i=0;i<8;i++) await shelf.put(book(i));
  const items=Array.from({length:30},(_,i)=>({id:book(i+8).id,revision_id,version_id:null,segment_count:1}));
  const pack={id:"summer",name:"Private search",filters:{search:"private query"},items};
  await shelf.setPack(pack);
  for(let i=8;i<38;i++) await shelf.put(book(i),pack.id);
  assert.equal((await shelf.list()).length,38);
  const second={...pack,id:"winter",items:items.slice(0,2)};
  await shelf.setPack(second);
  await shelf.pin(book(10).id,true);
  assert.equal((await shelf.list()).length,38);
  for(const [key,value] of rows) assert.doesNotMatch(key+JSON.stringify(value),/Private search|private query|summer/);
  shelf.close();
  const reopened=await openBooks("token",credential);
  assert.equal((await reopened.packs()).length,2);
  db.full=true;
  await assert.rejects(reopened.dropPack(pack.id));
  db.full=false;
  assert.equal((await reopened.list()).length,38);
  await reopened.dropPack(pack.id);
  assert.equal((await reopened.list()).length,11);
  await assert.rejects(reopened.put(book(11),pack.id));
  await reopened.dropPack(second.id);
  assert.equal((await reopened.list()).length,9);
  await reopened.clear();
  assert.equal(rows.size,0);
  await assert.rejects(reopened.put(book(8),pack.id));
});

import {createTransfers,planSet,remaining} from "../../studio/web/pack-download.js";
import {makeClient} from "../../studio/web/client.js";

test("private filter text goes to POST, only allowlisted facets enter the manifest",async t=>{
  browser(t);
  const books=await openBooks("token",credential);
  const {id,segment_count}=book(1);
  const items=[{id,revision_id,version_id:null,segment_count}];
  t.mock.method(globalThis,"fetch",async(url,request)=>{
    const params=new URL(url,location.href).searchParams;
    assert.equal(params.get("tag"),"star");
    assert.equal(params.get("manifest"),"true");
    assert.equal(params.has("offset"),false);
    assert.equal(params.has("search"),false);
    assert.equal(request.method,"POST");
    assert.deepEqual(JSON.parse(request.body),{search:"private query"});
    return {ok:true,json:async()=>({items,active:{tag:"星"}})};
  });
  const filters={search:"private query",tag:"star",offset:40};
  const first=await planSet(makeClient({token:credential}),books,filters);
  assert.equal(first.missing,1);
  assert.match(first.pack.name,/星/);
  await books.setPack(first.pack);
  await books.put(book(1),first.pack.id);
  const next=await planSet(makeClient({token:credential}),books,filters);
  assert.equal(next.pack.id,first.pack.id);
  assert.equal(next.missing,0);
  await assert.rejects(planSet(async()=>({items:[]}),books,filters));
});

test("two downloads at most, pause, resume, share, and update only a changed translation",async t=>{
  browser(t);
  const books=await openBooks("token",credential);
  const items=Array.from({length:27},(_,n)=>({id:book(n).id,revision_id,version_id:null,segment_count:1}));
  const pack={id:"one",generation:"one",name:"庭",items};
  let inFlight=0,max=0,calls=0;
  const api=async path=>{
    calls++;
    inFlight++;
    max=Math.max(max,inFlight);
    await new Promise(resolve=>setImmediate(resolve));
    inFlight--;
    const id=path.split("/")[1];
    const version_id=new URL(path,location.href).searchParams.get("version_id");
    return {...book(parseInt(id,16)),version_id,segments:[{index:0,source:"庭",text:version_id?"庭院":null}]};
  };
  const downloads=createTransfers(books,api);
  downloads.subscribe(s=>{if(s?.done===3&&s.active) downloads.pause();});
  await downloads.run(pack,true);
  const saved=(await books.list()).length;
  assert.ok(saved>=3 && saved<27);
  assert.equal(max,2);
  const resumed=createTransfers(books,api);
  calls=0;
  await resumed.run((await books.packs())[0]);
  assert.equal(calls,27-saved);
  assert.equal(resumed.status.done,27);
  await resumed.run({...pack,id:"two"},true);
  assert.equal(calls,27-saved);
  const updated=structuredClone(pack);
  updated.generation="new";
  updated.items[0].version_id="c".repeat(64);
  await resumed.run(updated,true);
  assert.equal(calls,28-saved);
  assert.equal((await books.get(book(0).id)).segments[0].text,"庭院");
  assert.equal(remaining(updated,await books.list()).length,0);
  await assert.rejects(books.put(book(0),pack.id,pack.generation));
});

test("conflicts and interruption do not replace valid text or acknowledge a partial result",async t=>{
  browser(t);
  const books=await openBooks("token",credential);
  await books.put(book(1));
  const pack={id:"test",items:[1,2,3,4].map(n=>({id:book(n).id,revision_id,version_id:"e".repeat(64),segment_count:1}))};
  let count=0;
  const downloads=createTransfers(books,async()=>{
    if (++count===1) throw {status:409};
    throw {status:0};
  });
  await downloads.run(pack,true);
  assert.ok(downloads.status.failed>=2);
  assert.equal(downloads.status.done,0);
  assert.equal((await books.get(book(1).id)).version_id,null);
  assert.equal((await books.packs()).length,1);
});

test("a cookie-only home screen can save, reopen offline and sign out without Web Locks",async t=>{
  browser(t);
  const {deviceCredential,bindDevice,forgetDevice,hostedToken}=await import("../../studio/web/integration.js");
  const map=new Map();
  const storage={getItem:key=>map.get(key),setItem:(k,v)=>map.set(k,v),removeItem:k=>map.delete(k)};
  delete navigator.locks;
  assert.equal(hostedToken(storage),null);
  assert.equal(deviceCredential(storage),null);
  bindDevice("a".repeat(64),storage);
  assert.equal(hostedToken(storage),null);
  const open=()=>openBooks("paperbridge",deviceCredential(storage));
  const first=await open();
  await first.put(book(1));
  first.close();
  const next=await open();
  assert.equal((await next.get(book(1).id)).title,book(1).title);
  bindDevice("b".repeat(64),storage);
  assert.deepEqual(await (await open()).list(),[]);
  await next.clear();
  forgetDevice(storage);
  assert.equal(deviceCredential(storage),null);
  await assert.rejects(open());
});

test("offline explanations exclude notes and survive a translation-only update",async t=>{
  browser(t);
  const {studyCopy}=await import("../../studio/web/offline-reader.js");
  const books=await openBooks("token",credential);
  const doc=book(1);
  await books.put(doc);
  const study=studyCopy({tokens:[{lemma:"忘れる",text:"忘れた",reading:"わすれる",meaning:"忘记",
    saved:{note:"private note"},exam:{paper:"2025-12",number:18}}]});
  await books.annotate(doc.id,revision_id,{revision_id,index:0,study});
  await books.put({...doc,version_id:"d".repeat(64)});
  const saved=(await books.get(doc.id)).explanations[0];
  assert.equal(saved.tokens[0].exam.number,18);
  assert.ok(!JSON.stringify(saved).includes("private note"));
  const revision="b".repeat(64);
  await books.put({...doc,revision_id:revision,reading:{...doc.reading,revision_id:revision}});
  assert.equal((await books.get(doc.id)).explanations,undefined);
});

test("a home-screen scope from config never becomes a bearer and is forgotten on logout",async t=>{
  browser(t);
  const {bindDevice,clearHostedToken,deviceCredential}=await import("../../studio/web/integration.js");
  const map=new Map();
  const storage={getItem:key=>map.get(key),setItem:(k,v)=>map.set(k,v),removeItem:k=>map.delete(k)};
  const prop=Object.getOwnPropertyDescriptor(globalThis,"localStorage");
  Object.defineProperty(globalThis,"localStorage",{configurable:true,value:storage});
  t.after(()=>{if(prop)Object.defineProperty(globalThis,"localStorage",prop);else delete globalThis.localStorage;});
  t.mock.method(globalThis,"fetch",async(path,options)=>{
    assert.equal(options.headers.Authorization,undefined);
    assert.equal(options.credentials,"same-origin");
    return Response.json({ok:true},{headers:{"X-Studio-Offline-Scope":"f".repeat(64)}});
  });
  const api=makeClient({authMode:"paperbridge"});
  await api("config",{onDeviceScope:value=>bindDevice(value)});
  assert.equal(deviceCredential(),"cookie:"+"f".repeat(64));
  await api("shelf");
  clearHostedToken(true);
  assert.equal(deviceCredential(),null);
});

test("real reading order survives pin, ruby, background replacement and cloud reconciliation",async t=>{
  browser(t);
  const shelf=await openBooks("token",credential);
  const a=book(41), b=book(42), c=book(43);
  c.reading.index=null;
  const pack={id:"one",items:[a,b,c].map(({id,revision_id,version_id})=>({id,revision_id,version_id}))};
  await shelf.setPack(pack);
  for(const item of [a,b,c]) await shelf.put(item,pack.id);
  await shelf.touch(a.id,a.reading,1000);
  await shelf.touch(b.id,b.reading,2000);
  await shelf.pin(a.id,true);
  await shelf.annotate(a.id,revision_id,{revision_id,offset:0,segments:[]});
  await shelf.put(a,pack.id);
  let rows=new Map((await shelf.list()).map(r=>[r.id,r]));
  assert.equal(rows.get(a.id).lastReadAt,1000);
  assert.equal(rows.get(b.id).lastReadAt,2000);
  assert.equal(rows.get(c.id).lastReadAt,0);
  const cloud={...a.reading,document_id:a.id,index:0,seq:4,updated_at:"2026-01-22T12:30:10Z"};
  assert.equal(await shelf.mergeReadings([{...cloud,revision_id:"c".repeat(64)}],()=>null),false);
  assert.equal(await shelf.mergeReadings([cloud],()=>({})),false);
  assert.equal(await shelf.mergeReadings([cloud],()=>null),true);
  assert.equal(await shelf.mergeReadings([cloud],()=>null),false);
  assert.equal((await shelf.list()).find(r=>r.id===a.id).lastReadAt,Date.parse(cloud.updated_at));
  assert.equal((await shelf.get(a.id)).reading.seq,4);
});

test("offline word capture is encrypted, survives book removal, syncs once and supports safe undo",async t=>{
  const {rows}=browser(t);
  const {createWordbook}=await import("../../studio/web/wordbook.js");
  const first=await openBooks("token",credential);
  const doc=book(1),token={text:"読みました",start:0};
  const offline=createWordbook(async()=>{throw {status:0};},first,()=>{});
  const pending=await offline.add(doc,0,token);
  assert.ok(pending.pending);
  await offline.undo(pending);
  assert.equal((await first.wordQueue()).length,0);
  await offline.add(doc,0,token);
  await first.put(doc);
  await first.clear(false);
  for(const [key,value] of rows) assert.doesNotMatch(key+JSON.stringify(value),/読みました/);
  offline.close();
  first.close();
  const other=await openBooks("token","other");
  assert.deepEqual(await other.wordQueue(),[]);
  const restored=await openBooks("token",credential);
  const requests=[];
  const online=createWordbook(async(path,{body})=>{
    requests.push(path);
    return {id:body.capture_id,seq:1};
  },restored,()=>{});
  await online.sync();
  await online.sync();
  assert.deepEqual(requests,["documents/"+doc.id+"/study"]);
  const added=await online.add(doc,0,token);
  await online.undo(added);
  assert.equal(requests.at(-1),"study/"+added.id+"/remove");
  const already=createWordbook(async(path)=>{requests.push(path);return {id:"existing",seq:1};},restored,()=>{});
  const existing=await already.add(doc,0,token);
  await already.undo(existing);
  assert.ok(!requests.includes("study/existing/remove"));
  await restored.clear();
  assert.equal(rows.size,0);
});
