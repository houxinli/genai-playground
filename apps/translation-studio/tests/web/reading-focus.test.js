import {test} from "node:test";
import assert from "node:assert/strict";
import {points,focusWords,recall,examURL} from "../../studio/web/reading-focus.js";

test("review distinguishes basic, familiar and exam words without assigning a level to unknowns",()=>{
  const words=[{lemma:"する"},{lemma:"電車",familiar:true},{lemma:"断る",exam:{paper:"2025-12",number:20}},{lemma:"乗る",text:"乗った"}];
  assert.equal(focusWords(words,"bridge").main[0].lemma,"断る");
  assert.equal(focusWords(words,"review").main[0].lemma,"乗る");
  assert.deepEqual(focusWords(words,"all").main,words);
  assert.match(examURL(words[2]),/paper=2025-12&q=vocabulary-20#practice/);
  assert.equal(examURL(words[0]),null);
});

test("cloze answers come from the source, not an invented level or phrase",()=>{
  const source="電車に乗るたびに、この町を思い出すわけではない。";
  const hints=points(source,"bridge");
  assert.equal(hints[0].match,"わけではない");
  assert.equal(points(source,"review")[0].match,"たびに");
  assert.equal(points("雨。","bridge").length,0);
  assert.equal(recall(source,null,"bridge").answer,"わけではない");
  assert.ok(!recall("断って断った。",{text:"断った"},"bridge").question.includes("断った"));
});
