import { provenancePanel } from "./provenance-panel.js";
import { readingContext, readerWindow, readingMode, TouchTap } from "./reader-state.js";
import { button, feedback, h, linkButton } from "./ui.js";

const PREF="translation-studio.reader-language";
function preference(){try{return localStorage.getItem(PREF)||"ja";}catch{return "ja";}}
function remember(mode){try{localStorage.setItem(PREF,mode);}catch{}}

export async function showReader(context, identity) {
  const initial=await context.api("documents/"+identity+"?offset=0&limit=62");
  if(!context.active())return;
  const pin=initial.version_id, revision=initial.revision_id;
  let doc=initial, page=0, mode=readingMode(preference(),Boolean(pin)), busy=false, origin=null, highlighted=null;
  const taps=new TouchTap();
  const heading=h("h1",{}),article=h("div",{class:"reader-text"}),pageLabel=h("span",{class:"quiet","aria-live":"polite"});
  const shell=h("section",{class:"reader-shell"});
  const close=button("关闭中文参考",()=>dialog.close(),"quiet-button");
  const noteContent=h("div",{class:"reader-peek-content"});
  const dialog=h("dialog",{class:"reader-peek","aria-labelledby":"reader-note-title"},
    h("header",{class:"reader-peek-head"},h("h2",{id:"reader-note-title"},"中文参考"),close),noteContent);
  dialog.addEventListener("close",()=>{
    document.body.classList.remove("reader-has-peek");
    highlighted?.classList.remove("is-peek");
    if(context.active()&&origin?.isConnected)origin.focus({preventScroll:true});
  });
  dialog.addEventListener("click",e=>{
    if(e.target!==dialog)return;
    const r=dialog.getBoundingClientRect();
    if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close();
  });
  context.signal?.addEventListener("abort",()=>{dialog.close();dialog.remove();document.body.classList.remove("reader-has-peek");},{once:true});
  const choices=[["ja","日语"],["zh","中文"],["both","对照"]];
  const controls=choices.map(([value,label])=>button(label,()=>setMode(value),"quiet-button",{"aria-pressed":"false",disabled:value!=="ja"&&!pin}));
  const toolbar=h("div",{class:"reader-toolbar"},h("div",{class:"reader-languages",role:"group","aria-label":"阅读语言"},controls),
    h("span",{class:"reader-instruction"},pin?"日语段落双击或点“查看中文”":"此版本暂无匹配的中文译文"));
  const previous=button("上一页",()=>loadPage(page-1)),next=button("下一页",()=>loadPage(page+1));
  const pagination=h("nav",{class:"reader-pagination","aria-label":"文章分页"},previous,pageLabel,next);
  const sourceTitle=()=>doc.title;
  const chineseTitle=()=>doc.title_zh||doc.metadata?.title_zh||doc.title;
  const translated=()=>Boolean(doc.version_id)&&doc.segments.every(s=>typeof s.text==="string"&&s.text.trim());
  function openNote(index,trigger,element){
    if(mode!=="ja"||!translated())return;
    const rows=readingContext(doc.segments,index);
    if(!rows.some(s=>s.current))return;
    origin=trigger;highlighted?.classList.remove("is-peek");highlighted=element;highlighted?.classList.add("is-peek");
    noteContent.replaceChildren(...rows.map(s=>h("section",{class:"reader-note "+(s.current?"current":"")},
      h("h3",{},"第 "+(s.index+1)+" 段"+(s.current?" · 当前":"")),
      s.current&&h("blockquote",{lang:"ja"},s.source),
      h("p",{lang:"zh-Hans"},s.text||"此段尚无译文"))));
    if(!dialog.open){document.body.classList.add("reader-has-peek");dialog.showModal();}
    close.focus({preventScroll:true});
  }
  function setMode(value){
    const anchor=[...article.children].find(n=>n.getBoundingClientRect().bottom>toolbar.getBoundingClientRect().bottom+4);
    const top=anchor?.getBoundingClientRect().top;
    mode=readingMode(value,translated());remember(mode);applyMode();
    if(anchor)requestAnimationFrame(()=>{if(context.active())window.scrollBy(0,anchor.getBoundingClientRect().top-top);});
  }
  function applyMode(){
    heading.textContent=mode==="ja"?sourceTitle():chineseTitle();
    document.title=heading.textContent+" · 阅读 · 翻译工作台";
    choices.forEach(([value],i)=>controls[i].setAttribute("aria-pressed",String(value===mode)));
    for(const para of article.children){
      para.querySelector(".reader-ja").hidden=mode==="zh";
      para.querySelector(".reader-zh").hidden=mode==="ja";
      para.querySelector(".reader-peek-trigger").hidden=mode!=="ja"||!translated();
    }
  }
  function draw(){
    const win=readerWindow(doc.segments_total,page);
    page=win.page;taps.cancel();
    article.replaceChildren(...doc.segments.filter(s=>s.index>=win.start&&s.index<win.end).map(s=>{
      const reveal=button("查看中文",null,"quiet-button reader-peek-trigger",{"aria-label":"查看第 "+(s.index+1)+" 段中文"});
      const para=h("section",{class:"reader-paragraph","data-index":s.index},
        h("p",{class:"reader-ja",lang:"ja"},s.source),h("p",{class:"reader-zh",lang:"zh-Hans"},s.text||"此段尚无译文"),reveal);
      reveal.addEventListener("click",()=>openNote(s.index,reveal,para));
      para.addEventListener("dblclick",()=>openNote(s.index,reveal,para));
      para.addEventListener("pointerdown",e=>taps.start(e,s.index),{passive:true});
      para.addEventListener("pointermove",e=>taps.move(e),{passive:true});
      para.addEventListener("pointercancel",()=>taps.cancel(),{passive:true});
      para.addEventListener("pointerup",e=>{if(taps.end(e,s.index))openNote(s.index,reveal,para);},{passive:true});
      return para;
    }));
    pageLabel.textContent="第 "+(page+1)+" / "+win.pages+" 页 · "+(win.start+1)+"–"+win.end+" 段";
    previous.disabled=busy||page===0;next.disabled=busy||page+1>=win.pages;
    pagination.hidden=win.pages===1;
    applyMode();
  }
  async function loadPage(requested){
    if(busy)return;
    const win=readerWindow(doc.segments_total,requested);busy=true;previous.disabled=true;next.disabled=true;
    try{
      const endpoint="documents/"+identity+(pin?"/versions/"+pin:"");
      const value=await context.api(endpoint+"?offset="+win.offset+"&limit="+win.limit);
      if(!context.active())return;
      if(value.revision_id!==revision||value.version_id!==pin)throw new Error("原文或译文已更新，请重新打开文章。");
      doc=value;page=win.page;busy=false;draw();shell.scrollIntoView({block:"start"});
    }catch(error){if(context.active()&&error.name!=="AbortError")context.notify(error.message,"error");}
    finally{busy=false;if(context.active()){const w=readerWindow(doc.segments_total,page);previous.disabled=page===0;next.disabled=page+1>=w.pages;}}
  }
  shell.append(...[h("header",{class:"reader-heading"},
    h("div",{class:"reader-back"},h("a",{href:"#/library"},"← 作品库"),linkButton("审校译文","#/library/"+identity)),
    heading,h("p",{class:"quiet"},(doc.metadata?.creator_name||doc.creator_id)+" · "+doc.segment_count+" 段")),
    toolbar,provenancePanel(context, doc),!pin&&feedback(doc.stale?"原文已经更新，当前页面不混用旧译文。":"此篇还没有已发布的中文译文。"),article,pagination].filter(Boolean));
  context.root.replaceChildren(shell,dialog);
  const sidebar=document.querySelector(".sidebar");
  const updateTop=()=>shell.style.setProperty("--reader-top",window.matchMedia("(max-width:730px)").matches?(sidebar?.getBoundingClientRect().height||0)+"px":"0px");
  const observer=typeof ResizeObserver!=="undefined"?new ResizeObserver(updateTop):null;
  if(sidebar)observer?.observe(sidebar);
  window.addEventListener("resize",updateTop);updateTop();
  context.signal?.addEventListener("abort",()=>{observer?.disconnect();window.removeEventListener("resize",updateTop);},{once:true});
  draw();
}
