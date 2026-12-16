import test from "node:test";
test("a later explanation fills the saved grammar or structure without losing the note",async()=>{
 const {addLesson}=await import("../../studio/web/language-marks.js");
 const item={kind:"syntax",label:"转折",note:"我写的",changed_ms:2,quote:"彼が来る。"};
 const lesson={model:"model",structure:"主语是彼。",grammar:"语法",sense:"他来。"};
 const result=addLesson(item,lesson);
 assert.equal(result.note,"我写的");
 assert.equal(result.label,"转折");
 assert.ok(result.explanation.includes("主语是彼。"));
 assert.ok(result.explanation.includes("model"));
 assert.ok(addLesson({...item,kind:"grammar"},lesson).explanation.includes("语法"));
});
test("recognizes an active pattern across passages without prompting after mastery",async()=>{
 const {recurring}=await import("../../studio/web/language-marks.js");
 const src="知らないわけではない。";
 const marks=[{kind:"grammar",label:"わけではない",document_id:"a",index:0,mastered:false}];
 assert.equal(recurring(src,marks,"b",3)[0].match,"わけではない");
 assert.deepEqual(recurring(src,marks,"a",0),[]);
 assert.deepEqual(recurring(src,[{...marks[0],mastered:true}],"b",3),[]);
});
test("grammar expands to both anchors while usage preserves the exact selection",async()=>{
 const {studySpan,exercise,makeCapture}=await import("../../studio/web/language-marks.js");
 const source="🌱雨だからといって、寒いわけではない。次です。";
 const start=Array.from(source.split("わけ")[0]).length;
 const span={index:2,start,end:start+2};
 const grammar=studySpan(source,span,"grammar");
 assert.equal(grammar.quote,"からといって、寒いわけではない");
 assert.equal(grammar.label,"からといって～わけではない");
 assert.equal(studySpan(source,span,"usage").quote,"わけ");
 assert.equal(studySpan(source,span,"syntax").quote,"🌱雨だからといって、寒いわけではない。");
 const doc={id:"abc",title:"雨",revision_id:"rev"};
 const capture=await makeCapture(doc,{source,index:2},span,"grammar");
 assert.equal(capture.id,(await makeCapture(doc,{source,index:2},span,"grammar")).id);
 assert.equal(capture.id.length,32);
 assert.ok(exercise(capture).includes("寒い"));
 assert.ok(!exercise(capture).includes("わけ"));
 assert.equal(exercise({...capture,source:"あめあめ",start:2,end:4,quote:"あめ",label:"雨",kind:"usage"}),"あめ〔　　　〕");
});
test("grammar annotations keep generated explanations and user notes separately",async()=>{
 const {makeCapture}=await import("../../studio/web/language-marks.js");
 const doc={id:"a",revision_id:"b",title:"本"};
 const data=await makeCapture(doc,{index:7,source:"本を読んだ。次の話。",text:"读了书。"},{start:2,end:5},"syntax",
   {lesson:{model:"fixture",structure:"宾语是本",grammar:"过去时"},note:"注意省略",label:"宾语"});
 assert.ok(data.explanation.includes("宾语是本"));
 assert.equal(data.note,"注意省略");
 assert.equal(data.label,"宾语");
 assert.equal(data.quote,"本を読んだ。");
});

import assert from "node:assert/strict";
import {wholeBooks,shelfRows} from "../../studio/web/book-grid.js";
import {readingHub} from "../../studio/web/reading-hub.js";
import {points} from "../../studio/web/reading-focus.js";

test("same sequence uses the cloud reading time, not a later cache touch",()=>{
 const ch={id:"b",revision_id:"r",title:"旧章",segment_count:4,reading:{seq:1,index:1,updated_at:"2026-01-02T00:00:00Z"}};
 const later={...ch,id:"c",title:"新章",reading:{seq:2,index:2,fraction:.5,updated_at:"2026-01-03T00:00:00Z"}};
 const [row]=wholeBooks([{id:"x",title:"本",chapters:[ch,later]}],[{...ch,lastReadAt:2000000000000}],()=>null);
 assert.equal(row.resume,"c");
 assert.equal(row.chapterTitle,"新章");
 assert.equal(row.chapterNumber,2);
 assert.equal(row.chapterIndex,2);
 assert.equal(shelfRows([row])[0].percent,81);
});
test("online recent order ignores stale pending positions, keeps newer offline readings",()=>{
 const c={id:"a",revision_id:"r",segment_count:12,reading:{seq:3,index:8,updated_at:"2026-01-01T00:00:00Z"}};
 const d=[{id:"x",title:"本",chapters:[c]}];
 const run=readAt=>wholeBooks(d,[],()=>({expected_seq:2,readAt,index:3,revision_id:"r"}))[0];
 assert.equal(run(1000).reading.index,8);
 assert.equal(run(1900000000000).reading.index,3);
});
test("a paired grammar form survives a long gap and does not cross sentences",()=>{
 const text="🌿雨が降ったからといって、試合をやめるわけではない。";
 const found=points(text,"bridge",{start:text.indexOf("わけ"),end:text.indexOf("わけ")+2})[0];
 assert.equal(found.form,"からといって～わけではない");
 assert.equal(found.match,"からといって、試合をやめるわけではない");
 assert.ok(!points(text.replace("、","。")).some(p=>p.form===found.form));
});
test("synchronization includes marks and positions and recovers from an interrupted upload",async()=>{
 let fail=true, body=null, cloud=[];
 const data=new Map();
 const b={privateData:async(k,fn)=>{if(fn)data.set(k,fn(data.get(k)||[]));return data.get(k)||[];},
   list:async()=>[],mergeReadings:async()=>{}};
 const api=async(path,options={})=>{
   if(path==="books")return {items:[]};
   if(options.method==="POST"){
    if(fail)throw {status:0};
    body=options.body;cloud=[{...body,quote:"友",source:"友達",title:"題"}];
    return {item:cloud[0]};
   }
   return {items:cloud};
 };
 const hub=readingHub(api,{books:b,queue:{drain:async()=>{},pending:()=>null}},()=>{});
 await hub.ready;
 await hub.edit({kind:"grammar",quote:"友",id:"a",source:"友達",title:"題",changed_ms:1});
 await hub.sync();
 assert.equal(hub.waiting,1);
 fail=false;
 await hub.sync();
 assert.equal(hub.waiting,0);
 assert.equal(hub.allMarks()[0].quote,"友");
 assert.ok(!("source" in body || "title" in body || "quote" in body));
 assert.ok(hub.lastSync>0);
});
