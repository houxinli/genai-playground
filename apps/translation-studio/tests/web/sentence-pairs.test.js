import test from "node:test";
import assert from "node:assert/strict";
import {sentencePairs, pieceReadings} from "../../studio/web/sentence-pairs.js";
import {wordRuns} from "../../studio/web/tap-study.js";

test("bilingual display preserves quotations, punctuation and every source offset",()=>{
  const one="「どこへ行くの！？」と彼女はもう一度聞いた。";
  const ja="🌙　"+one+"長い夜だった。".repeat(6)+"それでも彼は断った。";
  const zh="🌙“去哪儿！？”她又问了一遍。"+"漫漫长夜。".repeat(6)+"他还是拒绝了。";
  const pairs=sentencePairs(ja,zh);
  assert.ok(pairs.length>3);
  assert.equal(pairs.map(p=>p.source).join(""),ja);
  assert.equal(pairs.map(p=>p.text).join(""),zh);
  assert.ok(pairs[0].source.includes(one));
  const final=pairs.at(-1);
  const start=Array.from(ja.slice(0,ja.indexOf("断った"))).length;
  const row={words:[{start,text:"断った",lemma:"断る"}],spans:[{text:ja,reading:null}]};
  const sub=pieceReadings(row,final,ja);
  const part=wordRuns(final.source,sub.words,final.cp).find(r=>r.token);
  assert.equal(part.at+final.at,ja.indexOf("断った"));
  assert.equal(part.token.start,start);
  assert.equal(sub.spans.map(s=>s.text).join(""),final.source);
  assert.equal(sentencePairs(ja,zh,false).length,1);
  assert.equal(sentencePairs(ja,null).length,1);
});

test("misaligned punctuation groups clauses without fabricating missing translations",()=>{
  const ja="花が咲いた。".repeat(13);
  for (const zh of ["雨".repeat(57)+"。","花开了。".repeat(6),"花开了。".repeat(16)]) {
    const pairs=sentencePairs(ja,zh);
    assert.ok(pairs.every(x=>x.source.trim()&&x.text.trim()));
    assert.equal(pairs.map(x=>x.source).join(""),ja);
    assert.equal(pairs.map(x=>x.text).join(""),zh);
  }
});
