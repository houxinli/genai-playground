import test from "node:test";
import assert from "node:assert/strict";
import {createNavigation,parentRoute} from "../../studio/web/navigation.js";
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
  assert.equal(parentRoute("#/study/"+("a".repeat(64))),"study");
  assert.equal(parentRoute("#/overview"),"");
});
