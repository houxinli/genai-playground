import test from "node:test";
import assert from "node:assert/strict";
import * as grid from "../../studio/web/book-grid.js";
import {progressQueue} from "../../studio/web/offline-progress.js";
import {TouchTap} from "../../studio/web/reader-state.js";

const chapters=[1,2].map(i=>({id:"c"+i,title:"夜"+i,segment_count:i*10,revision_id:"r",
  reading:{index:i===2?5:null,seq:2,updated_at:i===2?"2026-06-01":null}}));
const book={id:"b",title:"夜集",chapters};

test("one book resumes the latest chapter and computes its full position",()=>{
 const [row]=grid.wholeBooks([book],[],()=>null,false);
 assert.equal(row.resume,"c2");
 assert.equal(row.percent,50);
 assert.equal(row.available,0);
 const [offline]=grid.wholeBooks([book],[chapters[0]],()=>null,true);
 assert.equal(offline.resume,"c1");
 assert.equal(offline.available,1);
 assert.equal(grid.wholeBooks([book],[],()=>null,true).length,0);
});
test("pending offline read survives grouping and overrides a previous chapter",()=>{
 const [row]=grid.wholeBooks([book],[chapters[0]],id=>id==="c1"?{expected_seq:2,index:3,readAt:1900000000000,revision_id:"r"}:null,false);
 assert.equal(row.resume,"c1");
 assert.ok(row.waiting);
});
test("progress upload uses original read time even after reload",async()=>{
 const map=new Map(),s={get length(){return map.size},key:i=>[...map.keys()][i],getItem:k=>map.get(k),setItem:(k,v)=>map.set(k,v),removeItem:k=>map.delete(k)};
 const data={scope:"s",touch:async()=>{}};
 const q=progressQueue(data,async()=>{throw {status:0}},()=>{},s);
 await q.save("x",{index:3,expected_seq:0});
 const at=Math.floor(q.pending("x").readAt);
 let sent;
 await progressQueue(data,async(p,{body})=>{sent=body;return {seq:1}},()=>{},s).drain();
 assert.equal(sent.read_at,at);
});
test("selection uses code points and expands to a sentence, not an entire paragraph",()=>{
 const text="🌿猫。瞠目結舌した！犬。";
 const span=TouchTap.sentence(text,5,7);
 assert.deepEqual(span,{start:3,end:10});
});
