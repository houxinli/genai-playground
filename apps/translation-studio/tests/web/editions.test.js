import test from "node:test";
import assert from "node:assert/strict";
import {cacheBook} from "../../studio/web/offline-reader.js";
import * as aid from "../../studio/web/reader-aids.js";

test("an edition caches readings and notes even for a single page",async()=>{
  const doc={id:"id",revision_id:"rev",version_id:"new",segment_count:1,title:"本",guide:{indices:[0]},
    segments:[{source:"本",text:"书",study:{term:"本"},index:0}]};
  let stored;
  await cacheBook({get:async()=>null,put:async b=>{stored=b;}},doc,async()=>({...doc,annotations:{0:{segments:[]}}}));
  assert.equal(stored.segments[0].study.term,"本");
  assert.deepEqual(stored.guide.indices,[0]);
  assert.ok(stored.annotations[0]);
});
test("missing readings are repaired on the next online open of the same edition",async()=>{
  const doc={id:"id",revision_id:"rev",version_id:"new",segment_count:1,title:"雨",guide:{id:"hash",indices:[0]},
    segments:[{source:"雨…",text:"雨…",index:0}]};
  let stored={...doc};
  const storage={get:async()=>stored,put:async data=>{stored=data;},touch:async()=>{}};
  let downloads=0;
  const fetch=async()=>{downloads++;return {...doc,annotations:{0:{segments:[{spans:[{text:"雨…"}]}]}}};};
  await cacheBook(storage,doc,fetch);
  assert.equal(downloads,1);
  stored.annotations[0].segments[0].spans=null;
  await cacheBook(storage,doc,fetch);
  await cacheBook(storage,doc,fetch);
  assert.equal(downloads,2);
});
test("current lesson resolves to the correct half of a split paragraph with emoji",()=>{
  const note={start:2,term:"夏祭り"};
  const a={source:"🌿。",cp:0},b={source:"夏祭りだ。",cp:2};
  assert.equal(aid.lessonPart([a,b],note),b);
});
