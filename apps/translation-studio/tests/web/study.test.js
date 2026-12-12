import {test} from "node:test";
import assert from "node:assert/strict";
import {studyLink, entries, localVoice} from "../../studio/web/study.js";
import {makeClient} from "../../studio/web/client.js";

test("saved examples return to the same work and revision; stale ones cannot open an unrelated paragraph",()=>{
 const card={document_id:"a".repeat(64),revision_id:"b".repeat(64),index:65};
 assert.equal(studyLink(card),"#/read/"+card.document_id+"/65/"+card.revision_id);
 assert.equal(studyLink({...card,stale:true}),null);
});

test("export traverses all pages with the same filters and does not silently accept a partial page",async()=>{
 const urls=[];
 const result=await entries(async path=>{
  urls.push(path);return {items:[{id:String(urls.length)}],total:2};
 },new URLSearchParams({kind:"word",search:"東京"}));
 assert.equal(result.length,2);
 assert.equal(new URLSearchParams(urls[1].split("?")[1]).get("offset"),"1");
 assert.equal(new URLSearchParams(urls[1].split("?")[1]).get("search"),"東京");
 await assert.rejects(entries(async()=>({items:[],total:1}),new URLSearchParams()));
});

test("word playback only uses installed Japanese voices",()=>{
 const jp={lang:"ja-JP",localService:true};
 assert.equal(localVoice([{lang:"zh-TW",localService:true},{lang:"ja-JP",localService:false},jp]),jp);
 assert.equal(localVoice([{lang:"ja-JP",localService:false}]),undefined);
});

test("leaving the reader does not cancel the final save",async t=>{
 const controller=new AbortController();controller.abort();
 t.mock.method(globalThis,"fetch",async (url,opts)=>{
   assert.equal(opts.keepalive,true);assert.equal(opts.signal,undefined);
   assert.equal(opts.headers.Authorization,"Bearer fixture");
   return {ok:true,json:async()=>({seq:2})};
 });
 const api=makeClient({token:"fixture",signal:controller.signal});
 assert.deepEqual(await api("documents/a/reading",{method:"PUT",keepalive:true,body:{index:17}}),{seq:2});
});
test("private title and notebook queries stay out of request URLs",async t=>{
 const urls=[];
 t.mock.method(globalThis,"fetch",async(url,opts)=>{
  urls.push(url);assert.equal(opts.method,"POST");
  assert.deepEqual(JSON.parse(opts.body),{search:"私密笔记"});
  return {ok:true,json:async()=>({items:[]})};
 });
 const api=makeClient({token:"fixture"});
 for(const path of ["shelf","study"])await api(path+"?offset=20&search=私密笔记");
 assert.deepEqual(urls,["./api/v1/shelf?offset=20","./api/v1/study?offset=20"]);
});
