import assert from "node:assert/strict";
import { test } from "node:test";
import { setImmediate } from "node:timers/promises";
import { showReader } from "../../studio/web/reader.js";

class Element extends EventTarget {
  constructor(tag) {
    super();
    this.tag = tag;
    this.attrs = {};
    this.children = [];
    this.style = {setProperty: (name, value) => this.style[name] = value};
    this.classList = {toggle: (name, value) => this.attrs[name] = value};
  }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  set textContent(value) { this.children = [value]; }
  get textContent() { return this.children.map(node => node.textContent ?? node).join(""); }
  focus() {}
  find(test) {
    if (test(this)) return this;
    for (const child of this.children) {
      const found = child.find?.(test);
      if (found) return found;
    }
  }
  click() { this.dispatchEvent(new Event("click")); }
  getBoundingClientRect() {
    const index = this.attrs["data-index"];
    if (index === undefined) return {top:0, bottom:80, height:80};
    const height = window.rowHeight;
    const top = 240 + (index % 60) * height - window.scrollY;
    return {top, bottom:top + height, height};
  }
}

function setup(t, {index = 75, fraction = 0.25, targetIndex = null, save, hidden = false} = {}) {
  const browser = Object.assign(new EventTarget(), {
    rowHeight:100, scrollY:0, matchMedia:() => ({matches:false}),
    scrollBy(x,y) { this.scrollY += y; },
    scrollTo(x,y) { this.scrollY = y; },
    scroll(y) { this.scrollY = y; this.dispatchEvent(new Event("scroll")); },
  });
  const dom = Object.assign(new EventTarget(), {
    hidden, createElement:tag => new Element(tag), querySelector:() => null,
  });
  for (const [key,value] of Object.entries({
    window:browser, document:dom, localStorage:{getItem:() => "off"},
  })) {
    const old = Object.getOwnPropertyDescriptor(globalThis,key);
    Object.defineProperty(globalThis,key,{value,configurable:true});
    t.after(() => old ? Object.defineProperty(globalThis,key,old) : delete globalThis[key]);
  }
  const route = new AbortController();
  const gets = [], writes = [], notices = [];
  const root = new Element("main");
  const context = {
    targetIndex, root, signal:route.signal, active:() => !route.signal.aborted,
    notify:msg => notices.push(msg),
    studyActions:(doc,s) => Object.assign(new Element("span"),{textContent:"精读 " + s.index}),
    async api(path,options) {
      if (options) {
        writes.push({path,...options});
        if (save) return save(options.body);
        return {...options.body,seq:options.body.expected_seq + 1};
      }
      gets.push(path);
      const query = new URL(path,"https://test.invalid").searchParams;
      const offset = query.has("resume") ? index >= 60 ? 59 : 0 : Number(query.get("offset"));
      const segments = Array.from({length:Math.min(Number(query.get("limit")),125 - offset)},(_,i) =>
        ({index:i+offset,source:"日文",text:"中文"}));
      return {id:"book",revision_id:"src",version_id:"pin",versions:[],title:"本",creator_id:"test",
        segments_total:125,segment_count:125,segments,reading:{index,fraction,finished:false,seq:9}};
    },
  };
  const button = label => root.find(node => node.tag === "button" && node.textContent === label);
  return {context,browser,dom,route,gets,writes,notices,button,root};
}

test("resume directly at a paragraph fraction, preserving it across reflow and route reset", async t => {
  const {context,browser,route,gets,writes,button,root} = setup(t);
  await showReader(context,"book");
  assert.deepEqual(gets,["documents/book?resume=true&limit=62"]);
  assert.match(root.textContent,/精读 75/);
  assert.equal(browser.scrollY,1685);
  browser.scroll(1920);
  const paragraph = root.find(node => node.attrs["data-index"] === "77");
  const original = paragraph.getBoundingClientRect.bind(paragraph);
  const old = paragraph.children[0];
  paragraph.getBoundingClientRect = () => {
    browser.rowHeight = old.hidden ? 200 : 100;
    return original();
  };
  button("中文").click();
  assert.equal(browser.scrollY,3680);
  browser.scrollTo(0,0);
  route.abort();
  await setImmediate();
  assert.match(writes[0].body.writer,/^[a-f0-9]{32}$/);
  assert.equal(writes[0].body.order,1);
  delete writes[0].body.writer;delete writes[0].body.order;
  assert.deepEqual(writes,[{path:"documents/book/reading",method:"PUT",keepalive:true,
    body:{index:77,fraction:0.6,revision_id:"src",finished:false,expected_seq:9}}]);
});

test("reviewing a study example does not change reading progress or claim recency", async t => {
  const {context,route,writes,browser} = setup(t,{targetIndex:121});
  context.preview=true;
  context.back=()=>{};
  await showReader(context,"book");
  browser.scroll(315);
  browser.dispatchEvent(new Event("pagehide"));
  route.abort();
  assert.equal(writes.length,0);
});

test("a bookmark opens the correct page with context, even when resume points elsewhere", async t => {
  const {context,browser,gets,writes,route,root} = setup(t,{targetIndex:121});
  await showReader(context,"book");
  assert.deepEqual(gets,["documents/book?offset=119&limit=62"]);
  assert.equal(browser.scrollY,260);
  assert.ok(root.find(node => node.attrs["data-index"] === "121"));
  assert.ok(!root.find(node => node.attrs["data-index"] === "119"));
  route.abort();
  assert.equal(writes[0].body.index,121);
  assert.equal(writes[0].body.fraction,0);
});

test("hidden opens do not claim recency, visible first reads save once on pagehide", async t => {
  const {context,dom,browser,writes,route} = setup(t,{hidden:true,index:null,fraction:0});
  await showReader(context,"book");
  browser.dispatchEvent(new Event("pagehide"));
  assert.equal(writes.length,0);
  dom.hidden = false;
  dom.dispatchEvent(new Event("visibilitychange"));
  browser.dispatchEvent(new Event("pagehide"));
  await setImmediate();
  route.abort();
  assert.deepEqual(writes.map(x => x.body.index),[0]);
});

test("saves serialize across page changes, retaining only the latest pending position", async t => {
  const pending = Promise.withResolvers();
  const {context,dom,browser,writes,route,button,gets} = setup(t,{save:() => pending.promise});
  await showReader(context,"book");
  dom.hidden = true;
  dom.dispatchEvent(new Event("visibilitychange"));
  dom.hidden = false;
  dom.dispatchEvent(new Event("visibilitychange"));
  button("下一页").click();
  await setImmediate();
  assert.equal(gets[1],"documents/book/versions/pin?offset=119&limit=6");
  browser.scroll(270);
  browser.scroll(390);
  route.abort();
  assert.equal(writes.length,1);
  pending.resolve({seq:13});
  await setImmediate();
  assert.deepEqual(writes.map(x => [x.body.index,x.body.expected_seq]),[[75,9],[122,13]]);
});

test("a stale write warns once and never retries over newer progress", async t => {
  const {context,browser,writes,notices,route} = setup(t,{save:() => {throw Object.assign(Error(),{status:409});}});
  await showReader(context,"book");
  browser.dispatchEvent(new Event("pagehide"));
  await setImmediate();
  browser.scroll(400);
  route.abort();
  assert.equal(writes.length,1);
  assert.match(notices[0],/进度/);
});

test("jump accepts human paragraph numbers and restart resets a finished work to its beginning", async t => {
  const {context,button,gets,writes,root,route} = setup(t);
  await showReader(context,"book");
  const input = root.find(node => node.attrs.type === "number");
  assert.ok(input);
  input.value = "61";
  root.find(node => node.tag === "form").dispatchEvent(new Event("submit"));
  await setImmediate();
  assert.equal(gets.length,1);
  button("标记读完").click();
  await setImmediate();
  assert.deepEqual([writes.at(-1).body.index,writes.at(-1).body.finished],[60,true]);
  button("从头重读").click();
  await setImmediate();
  assert.equal(gets[1],"documents/book/versions/pin?offset=0&limit=61");
  route.abort();
  await setImmediate();
  assert.deepEqual([writes.at(-1).body.index,writes.at(-1).body.finished],[0,false]);
});

test("repeated formatting changes do not accumulate pixel rounding into the saved anchor", async t => {
  const {context,browser,button,route} = setup(t,{fraction:0.305});
  browser.scrollBy = function(x,y) { this.scrollY += Math.floor(y); };
  await showReader(context,"book");
  for(const height of [123, 172, 141, 110, 100]) {
    const control = button("对照");
    control.setAttribute = function(name, value) {
      this.attrs[name] = value;
      if (name === "aria-pressed") browser.rowHeight = height;
    };
    control.click();
    const rect = context.root.find(node => node.attrs["data-index"] === "75").getBoundingClientRect();
    assert.ok(Math.abs(rect.top + rect.height * .305 - 80) < 1);
  }
  route.abort();
});

test("pagehide sends the newest anchor even when the previous fetch is in flight",async t=>{
  const pending=Promise.withResolvers();
  const {context,browser,writes,route}=setup(t,{save:()=>pending.promise});
  await showReader(context,"book");
  browser.dispatchEvent(new Event("pagehide"));
  browser.scroll(1960);
  browser.dispatchEvent(new Event("pagehide"));
  assert.equal(writes.length,2);
  assert.equal(writes[1].body.index,78);
  assert.ok(writes[1].body.order>writes[0].body.order);
  pending.resolve({seq:11});route.abort();
});

test("the final save carries the newest position even after the older request failed",async t=>{
 const first=Promise.withResolvers();
 const {context,browser,route,writes}=setup(t,{save:body=>body.order===1?first.promise:{seq:10}});
 context.registerReader=fn=>context.leave=fn;
 await showReader(context,"book");
 browser.dispatchEvent(new Event("pagehide"));
 browser.scroll(1960);
 const leaving=context.leave();
 route.abort();first.reject(new Error("network"));
 await leaving;
 assert.deepEqual(writes.map(r=>r.body.index),[75,78]);
});

test("no paragraph menus, double-click toggles the translation and tools without a word save",async t=>{
  const {context,root,route,writes}=setup(t);
  await showReader(context,"book");
  const paragraph=root.find(node=>node.attrs["data-index"]==="75");
  assert.doesNotMatch(paragraph.textContent,/···/);
  const ja=paragraph.find(node=>node.attrs.class==="reader-ja");
  const zh=paragraph.find(node=>node.attrs.class==="reader-zh");
  const actions=paragraph.find(node=>node.attrs.class==="reader-actions");
  assert.equal(zh.hidden,true);
  ja.dispatchEvent(new Event("dblclick"));
  assert.equal(zh.hidden,false);
  assert.equal(actions.hidden,false);
  const now=Date.now();
  t.mock.method(Date,"now",()=>now+600);
  ja.dispatchEvent(new Event("dblclick"));
  assert.equal(zh.hidden,true);
  assert.equal(actions.hidden,true);
  assert.ok(writes.every(row=>row.path.endsWith("/reading")));
  route.abort();
});
