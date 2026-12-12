import {h} from "./ui.js";
export function validSpans(spans, source) {
 return Array.isArray(spans) && spans.every(s=>s && typeof s.text==="string" && s.text.length>0 &&
   (s.reading===null || typeof s.reading==="string" && /^[ぁ-ゖーゝゞ]+$/u.test(s.reading))) &&
   spans.map(s=>s.text).join("")===source;
}
export function renderJapanese(node, source, spans, enabled) {
 if(!enabled || !validSpans(spans,source)){node.textContent=source;return;}
 node.replaceChildren(...spans.map(s=>s.reading
   ? h("ruby",{},s.text,h("rp",{},"("),h("rt",{},s.reading),h("rp",{},")")) : s.text));
}
export class ReadingPages {
 constructor(revision){this.revision=revision;this.cache=new Map();this.serial=0;this.page=null;}
 begin(page){this.page=page;return ++this.serial;}
 get(page){const value=this.cache.get(page);if(value){this.cache.delete(page);this.cache.set(page,value);}return value;}
 accept(ticket,page,data,expected){
  if(ticket!==this.serial||page!==this.page||data?.revision_id!==this.revision||
     data.offset!==expected.offset||data.limit!==expected.limit||!data.title||
     !Array.isArray(data.segments)||data.segments.length!==expected.segments.length)return null;
  const title=data.title.spans;
  if(title!==null&&!validSpans(title,expected.title))return null;
  for(let i=0;i<data.segments.length;i++){
   const row=data.segments[i],source=expected.segments[i];
   if(row.index!==source.index||row.spans!==null&&!validSpans(row.spans,source.source))return null;
  }
  if(!data.segments.some(s=>s.status==="unavailable")){
   this.cache.delete(page);this.cache.set(page,data);
   while(this.cache.size>3)this.cache.delete(this.cache.keys().next().value);
  }
  return data;
 }
}
