import {h} from "./ui.js";
import {validSpans} from "./reader-aids.js";

export function annotated(item,{text=item.source,start=0,highlight=null,show=true}={}){
  const whole=item.source||"";
  const ruby=item.ruby;
  const end=start+Array.from(text||"").length;
  const nodes=[];
  let offset=0;
  const source=Array.from(whole);
  const rows=show && validSpans(ruby,whole) ? ruby : [{text:whole}];
  for(const span of rows){
    const next=offset+Array.from(span.text).length;
    const lo=Math.max(offset,start),hi=Math.min(next,end);
    if(hi>lo){
      const splits=[lo,hi];
      if(highlight)for(const n of highlight)if(lo<n&&n<hi)splits.push(n);
      splits.sort((a,b)=>a-b);
      for(let i=1;i<splits.length;i++){
        const a=splits[i-1],b=splits[i],value=source.slice(a,b).join("");
        const select=highlight&&a>=highlight[0]&&b<=highlight[1];
        const content=span.reading && a===offset && b===next
          ? h("ruby",{},value,h("rt",{},span.reading)) : value;
        nodes.push(select?h("mark",{"data-kind":item.kind},content):content);
      }
    }
    offset=next;
  }
  return h("span",{class:"learning-ruby",lang:"ja"},nodes);
}

export function quoteRange(m){
  const start=m.start-(m.context_start||0);
  return [start,start+m.end-m.start];
}

export function captureRuby(view){
  const spans=[];
  for(const p of view.parts){
    for(const el of p.ja.querySelectorAll(".tap-word")){
      const token=el.tapToken;
      if(token?.text && token.spoken && /[一-鿿々]/u.test(token.text) && Number.isInteger(token.start))
        spans.push({start:token.start,text:token.text,reading:token.spoken});
    }
  }
  let at=0;
  const text=Array.from(view.source),out=[];
  for(const s of spans){
    if(s.start<at)continue;
    if(s.start>at)out.push({text:text.slice(at,s.start).join(""),reading:null});
    out.push({text:s.text,reading:s.reading});at=s.start+Array.from(s.text).length;
  }
  if(at<text.length)out.push({text:text.slice(at).join(""),reading:null});
  return out;
}