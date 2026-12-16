import test from "node:test";
test("the learning home and the word list return after sign-in",async()=>{
 const {loginTarget}=await import("../../studio/web/integration.js");
 for(const path of ["#/study","#/study/words","#/study/patterns"]){
  assert.equal(new URL(loginTarget(path),"https://site.test").searchParams.get("next"),"/translation/"+path);
 }
});
test("smart ruby hides a mastered word and still allows all readings",()=>{
 const t={lemma:"躊躇",reading:"ちゅうちょ",text:"躊躇",spoken:"ちゅうちょ"};
 const mastered=new Set([JSON.stringify([t.lemma,t.reading])]);
 assert.equal(shouldRead(t,"smart",new Set(),mastered),false);
 assert.equal(shouldRead(t,"all",new Set(),mastered),true);
});
test("clause anchors explain attribution, timing and contrast, and skip fragments",async()=>{
 const {discover}=await import("../../studio/web/discovery.js");
 for(const source of ["「ここで待って」と彼女は言った。","窓を開けると、雪が舞い込んだ。","何度も考えたけれど、答えが出なかった。","人が集まる前に、準備を終えた。","彼女が来たことを知った。"]){
   const cues=discover({source},[]);
   assert.ok(cues.some(c=>c.kind==="syntax"&&source.includes(c.match)),source);
 }
 assert.equal(discover({source:"行くと、"},[]).length,0);
 assert.equal(discover({source:"電車と、バス。"},[]).length,0);
});
test("exact public option and N3 topic select only verified routes",async()=>{
 const {relatedN3,grammarLink}=await import("../../studio/web/jlpt-links.js");
 assert.ok(grammarLink("わけではない").url.endsWith("paper=2010-12&q=grammar-37#practice"));
 assert.equal(grammarLink("推测内容"),null);
 assert.equal(relatedN3({label:"気になる"},[]),null);
 assert.equal(relatedN3({label:"気になる"},[{name:"固定搭配",wrong:2,unsure:1}]).weak,true);
});
import assert from "node:assert/strict";
import {shouldRead,renderWords} from "../../studio/web/tap-study.js";
import {points} from "../../studio/web/reading-focus.js";

test("difficult readings do not require a dictionary gloss or a prior tap",()=>{
 assert.equal(shouldRead({lemma:"躊躇",spoken:"ちゅうちょ",uncommon:true},"smart",new Set()),true);
 assert.equal(shouldRead({lemma:"齟齬",spoken:"そご"},"smart",new Set()),true);
 assert.equal(shouldRead({lemma:"毎日",spoken:"まいにち"},"off",new Set()),false);
 assert.equal(shouldRead({lemma:"学校",spoken:"がっこう"},"smart",new Set()),false);
});
test("grammar, phrase and paired syntax discovery preserve the original Japanese offsets",async()=>{
 const {discover}=await import("../../studio/web/discovery.js");
 const source="🌿彼の発言が気になる。晴れたからといって、暖かいわけではない。急がざるを得ない。";
 const hits=discover({source,index:1},[],"bridge");
 assert.deepEqual(hits.map(h=>h.kind).sort(),["grammar","syntax","usage"]);
 for(const h of hits)assert.equal(Array.from(source).slice(h.start,h.end).join(""),h.match);
 const mastered=[{kind:"syntax",label:"からといって～わけではない",mastered:true}];
 const again=discover({source,index:1},mastered,"bridge");
 assert.ok(!again.some(h=>h.match.includes("わけではない")));
 assert.ok(again.some(h=>h.kind==="usage"));
 assert.equal(discover({source,index:1},[],"off").length,0);
});
test("multiple occurrences, mastered inflections and custom labels are handled by concept",async()=>{
 const {discover}=await import("../../studio/web/discovery.js");
 const seg={index:1,source:"行くわけではない。来たわけじゃなかった。"};
 const once=discover(seg,[],"bridge");
 assert.equal(once.length,1);
 assert.equal(discover(seg,[{kind:"grammar",concept:"わけではない",label:"我的名字",mastered:true}],"bridge").length,0);
 assert.equal(discover({index:2,source:"雨が降るとは限らない。"},[{kind:"syntax",label:"句子结构",mastered:true}],"bridge")[0].label,"とは限らない");
});
test("reviews prioritize errors, grade without duplicates and hide known items",async()=>{
 const {planRound,applyGrade,makeQuestion}=await import("../../studio/web/drills.js");
 const words=["東京","京都","大阪","熊本"].map((word,i)=>({word,id:String(i),kind:"word",source:word+"に行く",token:{text:word,lemma:word,reading:["とうきょう","きょうと","おおさか","くまもと"][i]}}));
 const tick=1700000000000;
 let stats=applyGrade({}, {event:"a",at:tick,rating:"again",mode:"quiz"});
 stats=applyGrade(stats,{event:"a",at:tick,rating:"again",mode:"quiz"});
 assert.equal(stats.mistakes,1);
 assert.equal(stats.due,tick+600000);
 const state={2:stats};
 assert.equal(planRound(words,state,"wrong",tick)[0].id,"2");
 assert.equal(planRound(words,state,"due",tick).length,3);
 assert.equal(planRound(words,state,"due",tick+700000)[0].id,"2");
 const question=makeQuestion(words[0],words);
 assert.equal(new Set(question.options).size,4);
 assert.equal(question.answer,"とうきょう");
 assert.ok(!question.prompt.includes(question.answer));
 assert.equal(planRound([{...words[0],mastered:true}],{},"all",tick).length,0);
});