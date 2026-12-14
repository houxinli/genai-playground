import {autoCollect} from "../../studio/web/wordbook.js";
import {test} from "node:test";
import assert from "node:assert/strict";
import {wordRuns,pointAt,shouldRead,quickStudy} from "../../studio/web/tap-study.js";
import {focusWords} from "../../studio/web/reading-focus.js";

const run={text:"走った",lemma:"走る",reading:"はしる",spoken:"はしった",pos:"动词",start:2};

test("tap alignment survives emoji, keeps repeated forms and rejects stale tokens",()=>{
  const source="🌸　走った。走る。";
  const rows=wordRuns(source,[run,{...run,start:6,text:"走る"}]);
  assert.equal(rows.map(r=>r.text).join(""),source);
  assert.deepEqual(rows.filter(r=>r.token).map(r=>r.at),[3,7]);
  assert.equal(wordRuns(source,[{...run,start:1}]),null);
  assert.equal(wordRuns(source,[run,run]),null);
  const sentence="🌸嫌なわけではない。怒ったわけではない。";
  const offset=sentence.lastIndexOf("では");
  assert.equal(pointAt(sentence,offset,{text:"で"}).start,sentence.lastIndexOf("わけ"));
  assert.equal(pointAt(sentence,0,{text:"🌸"}),undefined);
});

test("common words and functional words stay out of auto-capture; explicit reads remain available",()=>{
  const words=["高校","男の子","生活","始まる","夏服","分かる"].map(lemma=>({text:lemma,lemma,reading:"ご",meaning:"测试",exam:{}}));
  assert.deepEqual(focusWords(words).main,[]);
  assert.equal(focusWords(words,"all").main.length,words.length);
  assert.equal(shouldRead(words[0],"smart",new Set()),false);
  assert.equal(shouldRead(words[0],"all",new Set()),true);
  assert.ok(words.every(w=>!autoCollect(w)));
  assert.equal(autoCollect({...run,pos:"助动词"}),false);
  assert.equal(autoCollect({...run,lemma:"断る"}),true);
  assert.equal(shouldRead(words[0],"off",new Set()),false);
});

test("double tap, scrolling and changing pages discard delayed lookups",t=>{
  const win=globalThis.window;
  globalThis.window={};
  t.after(()=>{globalThis.window=win;});
  t.mock.timers.enable({apis:["setTimeout"]});
  const quick=quickStudy({active:()=>true},{},()=>0,()=>{});
  const anchor={isConnected:true,dataset:{at:"0"}};
  const event={target:{closest:key=>key===".tap-word"?anchor:null},detail:1};
  for(const cancel of [quick.cancel,quick.scrolling,quick.double]) {
    assert.equal(quick.click(event,{}),true);
    cancel();
    t.mock.timers.tick(600);
    assert.equal(quick.anchor,undefined);
  }
});
