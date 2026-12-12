import assert from "node:assert/strict";
import {test} from "node:test";
import {validSpans, ReadingPages, renderJapanese, readingMessage, headingIsJapanese, mouseDoubleClick} from "../../studio/web/reader-aids.js";
const spans=[{text:"😀 ",reading:null},{text:"東京",reading:"とうきょう"},{text:"。",reading:null}];
test("reading spans preserve Unicode and cannot inject markup or wrong text",()=>{
 assert.equal(validSpans(spans,"😀 東京。"),true);
 assert.equal(validSpans(spans,"大阪。"),false);
 assert.equal(validSpans([{text:"東京",reading:"<script>"}],"東京"),false);
});
const expected={title:"東京",offset:0,limit:1,segments:[{index:0,source:"😀 東京。"}]};
const reply={revision_id:"r",offset:0,limit:1,title:{spans:[{text:"東京",reading:"とうきょう"}]},segments:[{index:0,spans}]};
test("late page responses cannot replace a newer page; cache is bounded",()=>{
 const pages=new ReadingPages("r");const old=pages.begin(0);pages.begin(1);
 assert.equal(pages.accept(old,0,reply,expected),null);
 for(let page=0;page<4;page++){
  const ticket=pages.begin(page);
  assert.ok(pages.accept(ticket,page,reply,expected));
 }
 assert.equal(pages.get(0),undefined);assert.ok(pages.get(3));assert.equal(pages.cache.size,3);
 const ticket=pages.begin(5);assert.equal(pages.accept(ticket,5,{...reply,revision_id:"different"},expected),null);
});
test("ruby toggling preserves base text, punctuation and whitespace",t=>{
 class E {
  constructor(tag){this.tag=tag;this.children=[];}
  setAttribute(){}
  append(...c){this.children.push(...c);}
  replaceChildren(...c){this.children=[...c];}
  set textContent(value){this.children=[value];}
 }
 const previous=globalThis.document;globalThis.document={createElement:tag=>new E(tag)};
 t.after(()=>globalThis.document=previous);
 const p=new E("p");
 const base=n=>typeof n==="string"?n:n.tag==="rt"||n.tag==="rp"?"":n.children.map(base).join("");
 renderJapanese(p,"😀 東京。",spans,true);
 assert.equal(base(p),"😀 東京。");assert.ok(p.children.some(n=>n?.tag==="ruby"));
 renderJapanese(p,"😀 東京。",spans,false);
 assert.equal(base(p),"😀 東京。");assert.equal(p.children.length,1);
});

test("cached partial readings and Japanese fallback titles retain their meaning",()=>{
 assert.match(readingMessage({title:{spans:[]},segments:[{spans:null}]}),/部分/);
 assert.equal(headingIsJapanese("both",{title:"東京"}),true);
 assert.equal(headingIsJapanese("both",{title:"東京",title_zh:"东京"}),false);
 assert.equal(mouseDoubleClick({pointerType:"touch"}),false);
 assert.equal(mouseDoubleClick({sourceCapabilities:{firesTouchEvents:true}}),false);
 assert.equal(mouseDoubleClick({pointerType:"mouse"}),true);
});
