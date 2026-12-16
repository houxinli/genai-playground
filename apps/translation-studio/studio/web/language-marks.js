import {points} from "./reading-focus.js";
import {TouchTap} from "./reader-state.js";
import {button,h} from "./ui.js";

export const labels={grammar:"语法",usage:"用法",syntax:"句法"};
export const languageMark=m=>Object.hasOwn(labels,m.kind);
const cp=t=>Array.from(t);
const limit=(s,n)=>cp(s||"").slice(0,n).join("");
export function pointSpan(source,point) {
  const start=cp(source.slice(0,point.start)).length;
  return {start,end:start+cp(point.match).length};
}

// The parser uses JS string offsets. The server validates positions in Unicode code points.
export function studySpan(source,span,kind,exact=false) {
  const text=cp(source);
  let {start,end}=span;
  const range={start:text.slice(0,start).join("").length,end:text.slice(0,end).join("").length};
  const point=kind==="grammar" && points(source,"bridge",range)[0];
  if(kind==="syntax"&&!exact)({start,end}=TouchTap.sentence(source,start,end));
  if(point&&!exact)({start,end}=pointSpan(source,point));
  const quote=text.slice(start,end).join("");
  const match=point && quote===point.match;
  return {start,end,quote,label:match?point.identity:"",explanation:match?[point.meaning,point.contrast].join("\n"):""};
}

export function recurring(source,marks,docId,index) {
  const forms=new Set(marks.filter(m=>m.kind==="grammar"&&!m.mastered &&
    (m.document_id!==docId||m.index!==index)).map(m=>m.label));
  if(!forms.size)return [];
  return points(source,"all").filter(p=>forms.has(p.identity));
}

export function exercise(item) {
  const start=item.start-(item.context_start||0),end=item.end-(item.context_start||0);
  const text=cp(item.source);
  if(item.kind==="syntax"&&!item.label?.includes("～"))return item.source;
  const parts=item.label?.split("～");
  const middle=parts?.length===2 && item.quote.startsWith(parts[0]) && item.quote.endsWith(parts[1])
    ? item.quote.slice(parts[0].length,-parts[1].length) : "";
  return text.slice(0,start).join("")+"〔　　　〕"+(middle?middle+"〔　　　〕":"")+text.slice(end).join("");
}

export function changed(mark,fields) {
  const changed_ms=Math.max(Date.now(),(mark.changed_ms||0)+1);
  return {...mark,...(mark.automatic?{automatic:false}:{}),...fields,changed_ms,updated_at:new Date(changed_ms).toISOString()};
}

function lessonText(kind,lesson){
  if(!lesson)return "";
  return (kind==="syntax"?[lesson.structure,lesson.sense,lesson.uncertainty]:
    kind==="grammar"?[lesson.grammar,lesson.example,lesson.uncertainty]:
      [lesson.sense,lesson.grammar,lesson.example,lesson.uncertainty]).filter(Boolean).join("\n");
}

export function addLesson(item,lesson){
  const answer=lessonText(item.kind,lesson);
  const attribution="AI 精读 · "+lesson.model;
  const explanation=[item.explanation,attribution,answer].filter(Boolean).join("\n");
  return changed(item,{explanation:limit(explanation,3000)});
}

export async function makeCapture(doc,segment,span,kind,options={}) {
  const {source,index}=segment;
  const value=studySpan(source,span,kind,options.exact);
  if(!value.quote.trim() || cp(value.quote).length>1200)throw Error("请在同一段选择 1 至 1200 个字。");
  const key=JSON.stringify(["sentence-v1",doc.id,doc.revision_id,index,value.start,value.end,kind]);
  const hash=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(key));
  const id=Array.from(new Uint8Array(hash,0,16),n=>n.toString(16).padStart(2,"0")).join("");
  const {lesson}=options;
  const guide=segment.study;
  const relevant=guide && value.start<=guide.start && value.end>=guide.start+cp(guide.term).length;
  const explained=lesson?["AI 精读 · "+lesson.model,lessonText(kind,lesson)].join("\n"):"";
  const caption=kind==="syntax"?"句子结构":value.quote;
  const explanation=[value.explanation,explained || options.explanation ||
    (relevant?[guide.reading,guide.meaning,guide.analysis].filter(Boolean).join(" · "):"")].filter(Boolean).join("\n");
  return changed({id,kind,document_id:doc.id,revision_id:doc.revision_id,title:doc.title,index,source,
    context_start:0,translation:segment.text||"",...value,mastered:false},
    {label:limit(options.label?.trim() || value.label || caption,120),
     ...(options.concept?{concept:limit(options.concept,120)}:{}),
     note:limit(options.note?.trim(),1600),explanation:limit(explanation,3000)});
}

export function saveLanguage(context,doc,segment,span,kind,options={}) {
  return context.perform(async()=>{
    const mark=await makeCapture(doc,segment,span,kind,options);
    if(!context.active())return;
    const old=context.hub.allMarks().find(m=>m.id===mark.id);
    if(old) {
      if(options.lesson && !old.explanation?.includes("AI 精读 · ")){
        await context.hub.edit(addLesson(old,options.lesson));
        options.onSaved?.();
        context.notify("已把精读讲解补进原来的学习卡。");
        return;
      }
      context.notify("这条"+labels[kind]+"已在学习本，可在那里改笔记。");
      return;
    }
    await context.hub.edit(mark);
    if(!context.active())return;
    options.onSaved?.();
    const message="已记"+labels[kind]+(navigator.onLine===false?" · 联网后同步":"");
    if(context.undo)context.undo(message,()=>context.hub.edit(changed(mark,{deleted:true})));
    else context.notify(message);
  });
}

export function captureTools(context,doc,segment,span,getLesson,onSaved){
  const grammar=studySpan(segment.source,span,"grammar");
  const label=h("input",{maxlength:120,placeholder:"如 ～ば～ほど、主语省略","aria-label":"自定义学习点名称"});
  const note=h("textarea",{maxlength:1600,rows:2,placeholder:"记下用法或想弄清的问题","aria-label":"学习点笔记"});
  const exact=h("input",{type:"checkbox"});
  const intro=h("small",{},grammar.label?"识别到「"+grammar.label+"」 · 句法自动取整句":"用法保留选区 · 句法自动取整句");
  const save=kind=>saveLanguage(context,doc,segment,span,kind,{
      lesson:getLesson(),label:label.value,note:note.value,exact:exact.checked,onSaved});
  return h("div",{class:"capture-tools"},intro,
    h("div",{class:"range-tools"},Object.entries(labels).map(([kind,caption])=>
      button("记"+caption,()=>save(kind),"secondary",{"data-kind":kind}))),
    h("details",{},h("summary",{},"自定义名称或写笔记"),
      h("label",{class:"range-exact"},exact,"只记当前选区，不自动扩展"),label,note));
}
