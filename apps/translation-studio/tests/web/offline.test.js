import assert from "node:assert/strict";
import test from "node:test";
import {localPage, localSearch, cacheBook, transient, resumeCopy} from "../../studio/web/offline-reader.js";
import {progressQueue} from "../../studio/web/offline-progress.js";

const book = {id:"x", title:"庭", revision_id:"r", version_id:"v", segment_count:127,
  reading:{revision_id:"r",seq:2,index:65},
  segments:Array.from({length:127}, (_,index)=>({index,source:"庭"+index,text:"花园"+index,bookmark:"note"}))};

test("resume retains neighbors and find covers unseen pages in both languages",()=>{
  const page=localPage(book);
  assert.equal(page.segments[0].index,59);
  assert.equal(page.segments.at(-1).index,120);
  assert.equal(localPage(book,126).segments.at(-1).index,126);
  assert.equal(localSearch(book,"庭",8).items[0].index,8);
  assert.deepEqual(localSearch(book,"花园126",0),{items:[{index:126,excerpt:"花园126"}],total:1});
  for(const status of [401,403,404,409,422])assert.equal(transient({status}),false);
  for(const status of [0,503])assert.equal(transient({status}),true);
  assert.equal(transient(new Error()),false);
});

test("only a coherent, complete copy replaces a book",async()=>{
  let saved;
  const books={get:async()=>null,put:async doc=>{saved=doc;}};
  const first={...book,segments:book.segments.slice(0,62)};
  for (const broken of [first,{...book,version_id:null},{...book,revision_id:"other"},
    {...book,segments:[book.segments[2],...book.segments.slice(1)]}]) {
    await assert.rejects(cacheBook(books,first,async()=>broken));
    assert.equal(saved,undefined);
  }
  await cacheBook(books,first,async()=>book);
  assert.equal(saved.segments.length,127);
  assert.equal(saved.segments[0].bookmark,undefined);
});

test("position survives close, retries on the original sequence and respects cloud conflicts",async()=>{
  const data=new Map();
  const storage={getItem:k=>data.get(k),setItem:(k,v)=>data.set(k,v),removeItem:k=>data.delete(k),
    get length(){return data.size;},key:i=>[...data.keys()][i]};
  const books={scope:"session",touch:async(_,r)=>{books.last=r;}};
  const body={...book.reading,expected_seq:2,writer:"w",order:1};
  const fail=status=>Promise.reject({status});
  const first=progressQueue(books,()=>fail(0),()=>{},storage);
  await first.save("x",body);
  assert.equal(data.size,1);
  const next=progressQueue(books,async(path,opts)=>{
    assert.equal(opts.body.expected_seq,2);
    return {...book.reading,seq:3};
  },()=>{},storage);
  books.get=async()=>({...book,reading:books.last});
  const restored=await resumeCopy({books,queue:next},"x",false);
  assert.equal(restored.reading.seq,3);
  assert.equal(data.size,0);
  assert.equal(books.last.seq,3);
  await first.save("x",body);
  let notified=false;
  const conflict=progressQueue(books,async path=>path.endsWith("/reading")?fail(409):
    {reading:{...book.reading,seq:4,index:33}},()=>{notified=true;},storage);
  await conflict.drain();
  assert.ok(notified);
  assert.equal(books.last.index,33);
  assert.equal(data.size,0);
});

import {shelfRows} from "../../studio/web/book-grid.js";
import {coverArt} from "../../studio/web/book-art.js";

test("older summaries, pending reads and unread works rank by reading only",()=>{
  const old={id:"o",title:"旧书",savedAt:9999999999999,revision_id:"r",
    reading:{index:1,seq:5,updated_at:"2026-01-04T11:02:01Z"}};
  const recent={...old,id:"r",title:"新书",savedAt:1,reading:{...old.reading,updated_at:"2026-02-01T00:00:00Z"}};
  const unseen={...old,id:"x",title:"未读",pinned:true,reading:{index:null,seq:0}};
  const list=[unseen,old,recent];
  assert.deepEqual(shelfRows(list).map(row=>row.id),["r","o","x"]);
  assert.deepEqual(shelfRows(list,{order:"earliest"}).map(row=>row.id),["o","r","x"]);
  assert.deepEqual(shelfRows(list,{filter:"pinned"}).map(row=>row.id),["x"]);
  assert.equal(shelfRows(list,{},id=>id==="o"?{revision_id:"r",expected_seq:5,index:9,readAt:1900000000000}:null)[0].reading.index,9);
  assert.equal(shelfRows(list,{},()=>({revision_id:"stale",expected_seq:7,readAt:1900000000000}))[0].id,"r");
  assert.equal(coverArt(old.id).src,coverArt(old.id).src);
  assert.match(coverArt(old.id).src,/^data:image\/svg\+xml/);
});

test("replaying a pending progress save uses original reading time and only sends the server timestamp field",async()=>{
  const data=new Map();
  const storage={getItem:k=>data.get(k),setItem:(k,v)=>data.set(k,v),removeItem:k=>data.delete(k),
    get length(){return data.size;},key:i=>[...data.keys()][i]};
  let when;
  const books={scope:"id",touch:async(id,saved,t)=>{when=t;}};
  const body={revision_id:"r",index:3,expected_seq:1};
  const q=progressQueue(books,async()=>{throw {status:0};},()=>{},storage);
  await q.save("x",body);
  const at=q.pending("x").readAt;
  assert.ok(at>0);
  when=0;
  await progressQueue(books,async(_,options)=>{
    assert.deepEqual(options.body,{...body,read_at:Math.floor(at)});
    return {...body,seq:2};
  },()=>{},storage).drain();
  assert.equal(when,at);
});
