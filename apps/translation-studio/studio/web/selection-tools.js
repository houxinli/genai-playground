import {revealPoint} from "./auto-point.js";
import {discover,masteredForms,concept} from "./discovery.js";
import {relatedN3} from "./jlpt-links.js";
import {captureTools,languageMark,labels} from "./language-marks.js";
import {button,h} from "./ui.js";
import {TouchTap} from "./reader-state.js";
import {listen} from "./study.js";

const chars=text=>Array.from(text);
const clip=(text,start,end)=>chars(text).slice(start,end).join("");
const skip="rt,rp,.tap-panel";
const uid=()=>crypto.randomUUID().replaceAll("-","");

function textNodes(node){
  const walker=document.createTreeWalker(node,NodeFilter.SHOW_TEXT);
  const values=[];
  while(walker.nextNode()){
    const text=walker.currentNode;
    if(!text.parentElement.closest(skip))values.push(text);
  }
  return values;
}

function sourceOffset(node,container,offset) {
  const range=document.createRange();
  range.selectNodeContents(node);
  range.setEnd(container,offset);
  const fragment=range.cloneContents();
  for(const rt of fragment.querySelectorAll(skip))rt.remove();
  return chars(fragment.textContent).length;
}

export function selectionTools(context,doc,views,quick,taps) {
  const {hub,signal}=context;
  let timer,press,active,block=0,selectedAt=0;
  const panel=h("aside",{class:"phrase-menu",lang:"zh-Hans","aria-label":"选句工具"});
  function close(){
    panel.remove();
    active=null;
  }
  function stop(){
    clearTimeout(timer);press=null;
  }
  function reset(){stop();close();}
  function redraw() {
    if(!context.active())return;
    const all=hub.allMarks();
    const known=masteredForms(all);
    const marks=all.filter(m=>m.document_id===doc.id && m.revision_id===doc.revision_id);
    for(const [index,view] of views) {
      const saved=marks.filter(m=>m.index===index);
      view.element.classList.toggle("chapter-flag",saved.some(m=>m.kind==="bookmark"));
      const cues=discover(view.segment,known,context.cueMode||"bridge",
        label=>relatedN3({label},context.practice?.topics)?.weak);
      const lines=[...cues.map(cue=>({...cue,cue})),...saved.filter(m=>m.kind==="line" ||
          (languageMark(m)&&!known.has(concept(m)) && !m.automatic))];
      for(const p of view.parts) {
        for(const old of p.ja.querySelectorAll("mark.reader-line"))old.replaceWith(old.textContent);
        if(!lines.length)continue;
        let at=p.cp;
        for(const node of textNodes(p.ja)) {
          const text=chars(node.data);
          const runs=[];
          let under=null;
          for(const ch of text){
            const hit=lines.find(m=>m.start<=at && at<m.end);
            if(hit!==under || !runs.length)runs.push({text:"",hit});
            runs.at(-1).text+=ch;
            at++;under=hit;
          }
          if(runs.some(r=>r.hit))node.replaceWith(...runs.map(r=>{
            if(!r.hit)return r.text;
            const cue=r.hit.cue;
            const mark=h("mark",{class:"reader-line"+(cue?" study-hit":""),"data-kind":r.hit.kind},r.text);
            if(cue){
              mark.hint={cue,part:p,index};
              if(!node.parentElement.closest(".tap-word")){
                mark.setAttribute("tabindex","0");
                mark.setAttribute("role","button");
              }
              mark.title=labels[cue.kind]+" · "+cue.label;
            }
            return mark;
          }));
        }
      }
    }
  }
  function explain({cue,part,index},word){
    if(!context.active() || !part.ja.isConnected)return;
    const view=views.get(index);
    if(!view)return;
    if(active===cue){close();return;}
    reset();
    quick.close(false);
    active=cue;
    revealPoint(context,doc,view,part,cue,panel,close,word && word.isConnected?
      ()=>{close();quick.open(word,view.segment);}:null);
  }
  function open({index,start,end},focus=false) {
    const view=views.get(index);
    const source=view?.source;
    if(!source || end<=start || start<0 || end>chars(source).length)return;
    quick.cancel();taps.cancel();
    quick.close(false);
    const quote=clip(source,start,end);
    const part=view.parts.find(p=>p.cp<=start && start<p.cp+chars(p.source).length);
    if(!part)return;
    const span=active={index,start,end};
    const preview=h("blockquote",{lang:"ja"},quote);
    const memory=hub.allMarks().filter(m=>languageMark(m)&&m.document_id===doc.id &&
      m.revision_id===doc.revision_id && m.index===index && m.start<end && start<m.end);
    const saved=memory.map(m=>h("details",{class:"pattern-translation"},
      h("summary",{},labels[m.kind]+" · "+m.label),h("p",{},m.explanation||m.quote),m.note&&h("p",{},m.note)));
    const lesson=h("div",{class:"phrase-result",role:"status"});
    let result;
    const capture=captureTools(context,doc,view.segment,span,()=>result,close);
    const line=hub.allMarks().find(m=>m.document_id===doc.id && m.revision_id===doc.revision_id &&
        m.index===index && m.start===start && m.end===end && m.kind==="line");
    async function add(kind){
      const value=kind==="line"&&line?{...line,deleted:true}:{...span,document_id:doc.id,
        revision_id:doc.revision_id,kind,id:uid(),updated_at:new Date().toISOString(),quote};
      if(quote.length>0 && end-start>1200)throw Error("请缩小范围到 1200 字以内。");
      await hub.edit(value);
      if(active===span) {
        context.notify((value.deleted?"已移除划线":kind==="line"?"已划线":"已加书签")+(hub.waiting?" · 待同步":""));
        close();
      }
    }
    const edit=(label,a,b)=>button(label,()=>open({index,start:a,end:b}),"quiet-button",
      {disabled:a<0 || b>chars(source).length || a>=b});
    const extend=h("div",{class:"range-tools"},
        edit("左扩",start-1,end),edit("左缩",start+1,end),
        button("整句",()=>open({index,...TouchTap.sentence(source,start,end)}),"secondary"),
        edit("右缩",start,end-1),edit("右扩",start,end+1));
    const explain=button("AI 精读",async()=>{
      explain.disabled=true;
      lesson.textContent="Mac 正在核对读音和语法…";
      try {
        result=await hub.explain(doc,span);
        if(active!==span)return;
        lesson.replaceChildren(h("small",{},result.model+" · "+(result.cached?"已缓存 · ":"")+"AI 讲解，读音供核对"),
          ...[["读音",result.kana],["句意",result.sense],["拆解",result.structure],["用法",result.grammar],
              ["辨析",result.uncertainty],["例句",result.example]].filter(([,v])=>v).map(([k,v])=>
                h("div",{},h("strong",{},k),h("span",{lang:k==="读音"?"ja":"zh-Hans"},v))),
          button("继续阅读",close,"secondary"));
        lesson.before(capture);
      }catch(e){lesson.textContent=e.message;}
      finally{explain.disabled=false;}
    },"primary");
    panel.replaceChildren(h("div",{class:"book-sheet-title"},h("strong",{},"选读"),listen(quote,"听所选日语"),
      button("收起",close,"quiet-button")),preview,extend,
      h("div",{class:"range-tools"},button(line?"取消划线":"划线",()=>context.perform(()=>add("line")),"secondary"),
        button("书签",()=>context.perform(()=>add("bookmark")),"secondary"),explain),
      ...saved,capture,h("a",{class:"pattern-link",href:"#/study/patterns/"+doc.id},"本章学习本 ↗"),h("small",{},"首次精读需要 Mac 在线。仅点精读时将选区及同段前后各最多 120 字交给 OpenAI，可能消耗 API 额度。"),lesson);
    part.zh.after(panel);
    if(focus)panel.scrollIntoView({block:"nearest"});
  }
  function bind(node,part,segment){
    const index=segment.index;
    function start(e){
      stop();
      if(!e.isPrimary || e.pointerType==="mouse" || e.target.closest(skip))return;
      const target=e.target.closest(".tap-word");
      press={x:e.clientX,y:e.clientY};
      timer=setTimeout(()=>{
        if(!press)return;
        block=Date.now()+850;
        const start=target?chars(segment.source.slice(0,Number(target.dataset.at))).length:part.cp;
        const end=start+chars(target?.tapToken?.text||part.source).length;
        open({index,start,end},true);
        stop();
      },480);
    }
    node.addEventListener("pointerdown",start,{passive:true});
    node.addEventListener("pointermove",e=>{
      if(press && Math.hypot(press.x-e.clientX,press.y-e.clientY)>9)stop();
    },{passive:true});
    node.addEventListener("pointercancel",stop);
    node.addEventListener("pointerup",e=>{
      stop();
      if(e.pointerType!=="mouse" || Date.now()-selectedAt<450)return;
      const selection=window.getSelection();
      if(!selection?.rangeCount || selection.isCollapsed)return;
      const range=selection.getRangeAt(0);
      if(!node.contains(range.startContainer) || !node.contains(range.endContainer))return;
      const start=part.cp+sourceOffset(node,range.startContainer,range.startOffset);
      const end=part.cp+sourceOffset(node,range.endContainer,range.endOffset);
      if(start<end){block=Date.now()+440;open({index,start,end},true);}
    });
    node.addEventListener("click",e=>{
      if(Date.now()<block){e.stopImmediatePropagation();e.preventDefault();}
    },true);
    node.addEventListener("dblclick",()=>{selectedAt=Date.now();});
    node.addEventListener("contextmenu",e=>{if(press || Date.now()<block)e.preventDefault();});
  }
  signal.addEventListener("abort",reset,{once:true});
  hub.observe(redraw,signal);
  return {open,bind,reset,redraw,explain};
}
