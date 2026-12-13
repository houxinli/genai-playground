import test from "node:test";
import assert from "node:assert/strict";
import {createNavigation,parentRoute} from "../../studio/web/navigation.js";
import {createMastery,grammarItem,wordItem} from "../../studio/web/mastery.js";
import {focusWords,points,recall} from "../../studio/web/reading-focus.js";

function memory() {
  let records=[];
  return {mastery:async edit=>{
    if(edit) records=structuredClone(edit(records));
    return structuredClone(records);
  }};
}

test("whole library feedback hides inflections and grammar before ranking and cloze",async()=>{
  const store=memory(),offline=async()=>{throw {status:0};};
  const profile=await createMastery(offline,store,()=>{});
  const t={lemma:"読む",reading:"よむ",text:"読んだ"};
  const hint=points("上手なわけじゃない。")[0];
  await profile.mark(wordItem(t),"known");
  await profile.mark(grammarItem(hint),"known");
  profile.close();
  const reopened=await createMastery(offline,store,()=>{});
  assert.equal(reopened.pending(),2);
  const other={...t,text:"読みました"};
  for (const mode of ["bridge","review","all"]) {
    const filtered=focusWords([other],mode,reopened);
    assert.deepEqual([...filtered.main,...filtered.rest],[]);
    assert.equal(points("嫌なわけではなかった。",mode,reopened).length,0);
    assert.equal(recall("嫌なわけではなかった。",null,mode,reopened).answer,null);
  }
  assert.equal(focusWords([{...t,reading:"べつ"}],"all",reopened).main.length,1);
  assert.equal(points("嫌なわけがない。","bridge",reopened).length,1);
  await reopened.mark(wordItem(other),"normal");
  assert.deepEqual(focusWords([other],"bridge",reopened).main,[other]);
  const basic={lemma:"する",text:"して",reading:"する"};
  await reopened.mark(wordItem(basic),"focus");
  assert.equal(focusWords([other,basic],"bridge",reopened).main[0],basic);
  await reopened.mark(grammarItem(hint),"focus");
  assert.equal(points("行くたびに驚くわけではない。","review",reopened)[0].identity,hint.identity);
});

test("offline preferences sync with revision fencing, preserving newer cloud decisions", async()=>{
  let offline=true,remote=[], conflict=false;
  const api=async(path,options)=>{
    assert.equal(path,"mastery");
    if(offline) throw {status:0};
    if(!options.body) return {items:remote};
    if(conflict) throw {status:409};
    const {expected_seq,...fields}=options.body;
    remote=[{...fields,seq:expected_seq+1}];
    return remote[0];
  };
  const messages=[];
  const profile=await createMastery(api,memory(),text=>messages.push(text));
  const item=grammarItem({form:"かもしれない"});
  assert.equal(await profile.mark(item,"known"),false);
  offline=false;
  await profile.sync();
  assert.equal(profile.pending(),0);
  assert.equal(remote[0].state,"known");
  offline=true;
  await profile.mark(item,"focus");
  remote=[{...item,state:"normal",seq:2}];
  offline=false;conflict=true;
  await profile.sync();
  assert.equal(profile.get(item),"normal");
  assert.equal(profile.pending(),0);
  assert.equal(messages.length,1);
});

test("back/forward restores directory filters, study views and reader anchors without leaking history data",()=>{
  const location=new URL("https://example.test/translation/#/library");
  const stack=[null];
  let at=0,y=0;
  const history={
    get state(){return stack[at]?.state;},
    replaceState(state,_,href){location.href=new URL(href,location);stack[at]={state,href:location.href};},
    pushState(state,_,href){stack.splice(++at);this.replaceState(state,"",href);},
    back(){assert.ok(at>0);location.href=stack[--at].href;},
  };
  const nav=createNavigation(history,location,()=>y);
  nav.view.shelf={offset:60,filters:{search:"私密"}};
  nav.checkpoint();
  nav.view.directory={key:"tag",query:"好き"};
  y=770;
  nav.checkpoint();
  nav.view.directory=null;
  nav.view.shelf.offset=0;
  history.pushState(null,"","#/read/"+"a".repeat(64));
  assert.equal(nav.arrive(),true);
  assert.equal(nav.arrive(),false);
  nav.view.anchor={index:89,fraction:.4};
  history.pushState(null,"","#/study");
  nav.arrive();
  nav.view.search="例句";
  assert.ok(!JSON.stringify(stack).includes("私密"));
  nav.back();nav.arrive();
  assert.equal(nav.view.anchor.index,89);
  nav.back();nav.arrive();
  assert.equal(nav.view.directory,null);
  nav.back();nav.arrive();
  assert.equal(nav.view.directory.query,"好き");
  assert.equal(nav.scroll,770);
  nav.back();nav.arrive();
  assert.equal(nav.view.shelf.offset,60);
  location.href=stack[++at].href;
  nav.arrive();
  assert.equal(nav.view.directory.key,"tag");
  assert.equal(parentRoute("#/read/xyz"),"library");
  assert.equal(parentRoute("#/jobs/new"),"jobs");
  assert.equal(parentRoute("#/mastery"),"study");
  assert.equal(parentRoute("#/overview"),"");
});
