// Display only. All offsets refer to the unchanged source paragraph.
function boundaries(text, clauses) {
  const ends=[];
  const marks=clauses ? /[、，,；;：:]+[ \t　]*/gu : /[。！？!?]+[」』）】”’》)]*[ \t　]*/gu;
  for (const hit of text.matchAll(marks)) {
    const end=hit.index+hit[0].length;
    if (end===text.length || !text.slice(end).trim()) continue;
    if (clauses && /\d/.test(text[hit.index-1]) && /\d/.test(text[end])) continue;
    if (!clauses && /[」』”]/.test(hit[0]) && /^(?:と|って|など|的|地|とい)/.test(text.slice(end))) continue;
    if (text.slice(ends.at(-1)||0,end).trim().length>1) ends.push(end);
  }
  return ends;
}

function alignedCuts(ja,zh,clauses) {
  const a=boundaries(ja,clauses), b=boundaries(zh,clauses);
  if (!a.length || !b.length || a.length>100 || b.length>100) return [];
  // On merged or omitted sentences, keep uncertain spans together. Never drop text.
  const cuts=[];
  let left=0,right=0;
  for (let i=0;i<a.length;i++) {
    const x=a[i];
    const candidates=a.length===b.length ? [b[i]] : b.filter(y=>y>right);
    const deviation=y=>Math.abs(x/ja.length-y/zh.length);
    candidates.sort((u,v)=>deviation(u)-deviation(v));
    const y=candidates[0];
    if (!y || deviation(y)>(clauses ? .09 : a.length===b.length ? .19 : .08)) continue;
    if (clauses && (x-left<22 || y-right<10 || ja.length-x<16 || zh.length-y<8)) continue;
    const ratio=((x-left)/ja.length)/((y-right)/zh.length);
    if (ratio<.42 || ratio>2.4) continue;
    cuts.push([x,y]);
    left=x;right=y;
  }
  return cuts;
}

export function sentencePairs(ja,zh,enabled=true) {
  const single=[{source:ja,text:zh,at:0,cp:0}];
  if (!enabled || !zh || Math.max(ja.length,zh.length)<54) return single;
  const pairs=[];
  let start=0,translated=0,cp=0;
  const append=(x,y)=>{
    const source=ja.slice(start,x);
    pairs.push({source,text:zh.slice(translated,y),at:start,cp});
    start=x;translated=y;cp+=Array.from(source).length;
  };
  for(const [x,y] of [...alignedCuts(ja,zh,false),[ja.length,zh.length]]) {
    if (Math.max(x-start,y-translated)>96) {
      const a=start,b=translated;
      for (const [u,v] of alignedCuts(ja.slice(a,x),zh.slice(b,y),true)) append(a+u,b+v);
    }
    append(x,y);
  }
  return pairs;
}

export function pieceReadings(row,piece,source) {
  if (!row || piece.source===source) return row;
  const lo=piece.cp,hi=lo+Array.from(piece.source).length;
  const words=row.words?.filter(w=>w.start>=lo && w.start<hi);
  let cursor=0;
  const spans=[];
  for(const span of row.spans||[]) {
    const chars=Array.from(span.text);
    const end=cursor+chars.length;
    if (cursor<hi && end>lo) spans.push(cursor>=lo && end<=hi ? span :
      {text:chars.slice(Math.max(0,lo-cursor),hi-cursor).join(""),reading:null});
    cursor=end;
  }
  return {words,spans:row.spans?spans:null};
}
