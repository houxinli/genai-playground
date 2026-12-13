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
