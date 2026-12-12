import assert from "node:assert/strict";
import { test } from "node:test";
import { readingContext, readerWindow, readingMode, TouchTap } from "../../studio/web/reader-state.js";
import { hostedToken, loginTarget } from "../../studio/web/integration.js";
test("context uses aligned ordinals and handles ends and missing translations", () => {
 const rows=[{index:59,source:"a",text:"甲"},{index:60,source:"b",text:"乙"},{index:61,source:"c",text:null}];
 assert.deepEqual(readingContext(rows,60).map(x=>[x.index,x.current,x.text]),[[59,false,"甲"],[60,true,"乙"],[61,false,null]]);
 assert.equal(readingContext(rows,59).length,2); assert.deepEqual(readingContext(rows,99),[]);
});
test("reader window keeps adjacent context across page boundaries",()=>{
 assert.deepEqual(readerWindow(125,1),{page:1,pages:3,start:60,end:120,offset:59,limit:62});
 assert.deepEqual(readerWindow(125,99),{page:2,pages:3,start:120,end:125,offset:119,limit:6});
 assert.equal(readerWindow(0,0).limit,1);
 assert.equal(readingMode("zh",false),"ja"); assert.equal(readingMode("both",true),"both");
});
const pointer=(timeStamp,x=1,y=1)=>({pointerType:"touch",pointerId:1,isPrimary:true,timeStamp,clientX:x,clientY:y});
test("touch double tap only opens same paragraph without scrolling or pinch",()=>{
 const tap=new TouchTap();tap.start(pointer(10),4);assert.equal(tap.end(pointer(40),4),false);
 tap.start(pointer(200),4);assert.equal(tap.end(pointer(220),4),true);
 tap.start(pointer(400),4);tap.move(pointer(410,1,35));assert.equal(tap.end(pointer(430,1,35),4),false);
 tap.start(pointer(500),4);tap.end(pointer(530),4);tap.start(pointer(600),5);assert.equal(tap.end(pointer(620),5),false);
 tap.start(pointer(700),5);tap.cancel();assert.equal(tap.end(pointer(730),5),false);
 tap.start({...pointer(900),isPrimary:false},5);assert.equal(tap.end(pointer(920),5),false);
});
test("hosted auth uses existing token and local return target",()=>{
 assert.equal(hostedToken({getItem:k=>k==="paperbridge_session_token"?"owner-session":null}),"owner-session");
 assert.equal(hostedToken({getItem(){throw Error("private mode");}}),null);
 assert.equal(loginTarget("#/read/"+"a".repeat(64)),"/novels/?next="+encodeURIComponent("/translation/#/read/"+"a".repeat(64)));
 assert.equal(loginTarget("#//evil.test"),"/novels/?next=%2Ftranslation%2F");
});

test("hosted requests carry the paperbridge session, never the standalone secret",async t=>{
 const {makeClient}=await import("../../studio/web/client.js");
 const old=globalThis.localStorage;globalThis.localStorage={getItem:()=> "paperbridge-fixture"};
 t.after(()=>{globalThis.localStorage=old;});
 let request;
 t.mock.method(globalThis,"fetch",async(url,options)=>{request={url,options};return {ok:true,json:async()=>({ok:true})};});
 await makeClient({token:"internal-service-key",authMode:"paperbridge"})("config");
 assert.equal(request.options.headers.Authorization,"Bearer paperbridge-fixture");
 assert.equal(request.options.credentials,"same-origin");
});

test("a long press followed by a tap is not a double tap",()=>{
 const tap=new TouchTap();tap.start(pointer(0),1);assert.equal(tap.end(pointer(1000),1),false);
 tap.start(pointer(1100),1);assert.equal(tap.end(pointer(1120),1),false);
});
