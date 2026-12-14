import {quickStudy,renderWords} from "./tap-study.js";
import { openReader } from "./offline-reader.js";
import { provenancePanel } from "./provenance-panel.js";
import { readingContext, readerWindow, readingMode, TouchTap } from "./reader-state.js";
import { ReadingPages, renderJapanese, readingMessage, headingIsJapanese, mouseDoubleClick } from "./reader-aids.js";
import { passageSearch } from "./passage-search.js";
import { openTranslation } from "./translation-picker.js";
import { button, h, linkButton } from "./ui.js";
import { readingProgress, currentParagraph } from "./reader-progress.js";
import { preference, remember, readerOptions } from "./reader-options.js";

const PREF="translation-studio.reader-language", RUBY_PREF="translation-studio.reader-readings";

export async function showReader(context, identity) {
 const target=context.targetIndex;
 const query=target==null?"resume=true":"offset="+Math.max(0,Math.floor(target/60)*60-1);
 const initial=await openReader(context,identity,query);
 if(!context.active())return;
 if(context.targetRevision && context.targetRevision!==initial.revision_id)
  throw new Error("这条书签来自旧版原文，请在学习本查看保存的例句。");
 const pin=initial.version_id,revision=initial.revision_id,pages=new ReadingPages(revision),taps=new TouchTap();
 const total=initial.segments_total,index=target??initial.reading?.index??0;
 if(index<0||index>=total)throw new Error("找不到此段，请从作品库重新打开。");
 let position={index,fraction:target==null?initial.reading?.fraction||0:context.view?.anchor?.fraction||0,finished:initial.reading?.finished||false};
 let doc=initial,page=Math.floor(index/60),mode=readingMode(preference(PREF,"ja"),Boolean(pin)),busy=false,opened=null;
 let rubyMode=preference(RUBY_PREF,"smart");
 if(!["off","all"].includes(rubyMode)) rubyMode="smart";
 let readingsOn=rubyMode!=="off",pageReadings=null,pending=null,readingsMessage="";
 let tapEnabled=preference("translation-studio.tap-study","on")!=="off";
 const views=new Map();
 const heading=h("h1",{}),article=h("div",{class:"reader-text"}),pageLabel=h("span",{class:"quiet","aria-live":"polite"});
 const shell=h("section",{class:"reader-shell"});
 const choices=[["ja","日语"],["zh","中文"],["both","对照"]];
 const controls=choices.map(([value,label])=>button(label,()=>setMode(value),"quiet-button",{"aria-pressed":"false",disabled:value!=="ja"&&!pin}));
 const readingStatus=h("span",{class:"reader-reading-status",role:"status"});
 const rubyToggle=button("显示读音",()=>preservePosition(()=>{
  taps.cancel();quick.close();
  rubyMode=({smart:"all",all:"off",off:"smart"})[rubyMode];
  readingsOn=rubyMode!=="off";remember(RUBY_PREF,rubyMode);applyMode();loadReadings();
 }),"quiet-button reader-ruby-toggle",{"aria-pressed":String(readingsOn),title:"自动假名仅供参考，人名和多音词可能误读"});
 const instruction=h("span",{class:"reader-instruction"});
 const options=readerOptions(shell,total,preservePosition,i=>loadPage(Math.floor(i/60),i),()=>updateTop());
 const tapCheck=h("input",{type:"checkbox",checked:tapEnabled});
 tapCheck.addEventListener("change",()=>preservePosition(()=>{
  quick.close();tapEnabled=tapCheck.checked;
  remember("translation-studio.tap-study",tapEnabled?"on":"off");
  applyMode();loadReadings();
 }));
 options.panel.append(h("label",{class:"tap-option"},tapCheck,"点词速查 · 点词看释义，点「···」展开段落工具"));
 if(initial.reading)options.panel.append(passageSearch(context, initial, i=>loadPage(Math.floor(i/60),i)));
 const syncError=h("span",{class:"reader-sync-error",role:"alert",hidden:true});
 const progress=readingProgress(context,initial,message=>{syncError.hidden=!message;syncError.textContent=message;});
 context.registerReader?.(()=>progress.flush(true),initial);
 const toolbar=h("div",{class:"reader-toolbar"},
  h("div",{class:"reader-languages",role:"group","aria-label":"阅读语言"},controls),rubyToggle,
  options.trigger,options.focusToggle,
  context.back&&button("← 返回",context.back,"quiet-button focus-back"),
  h("div",{class:"reader-hints"},options.progress,instruction,readingStatus),
  syncError,context.pendingProgress,options.panel);
 const finish=button("",toggleFinished,"secondary",{hidden:!initial.reading});
 const sequence=(initial.offline?context.device?.sequence:context.libraryState?.sequence) || [];
 const sequencePath=initial.offline?"#/offline/":"#/read/";
 const at=sequence.indexOf(identity);
 const across=at<0?null:h("nav",{class:"jump-pages","aria-label":initial.offline?"合集阅读":"系列阅读"},
  at>0&&linkButton("上一篇",sequencePath+sequence[at-1]),
  h("a",{href:initial.offline?"#/offline":"#/library"},(initial.offline?"离线合集":"系列筛选")+" · "+(at+1)+" / "+sequence.length+" 篇"),
  at+1<sequence.length&&linkButton("下一篇",sequencePath+sequence[at+1]));
 const footer=h("div",{class:"reader-end"},linkButton(initial.offline?"返回离线书架":"返回作品库",initial.offline?"#/offline":"#/library","quiet-button"),finish);
 const previous=button("上一页",()=>loadPage(page-1)),next=button("下一页",()=>loadPage(page+1));
 const pagination=h("nav",{class:"reader-pagination","aria-label":"文章分页"},previous,pageLabel,next);
 const translated=()=>Boolean(doc.version_id)&&doc.segments.every(s=>typeof s.text==="string"&&s.text.trim());
 let stickyTop=0,alignedY=null,started=false;
 const line=()=>stickyTop+toolbar.getBoundingClientRect().height;
 const quick=quickStudy(context,initial,line,applyMode);

 function align({index,fraction}){
  const rect=views.get(index).element.getBoundingClientRect();
  window.scrollBy(0,rect.top+rect.height*fraction-line());
  alignedY=window.scrollY;
 }
 function preservePosition(action,element=null){
  const reading=window.scrollY>0 && article.getBoundingClientRect().top<=line();
  // Do not feed pixel-rounded scroll offsets back into the saved fraction on every reflow.
  const anchor=reading&&!element?(alignedY===window.scrollY?position:currentParagraph(views,line())):null;
  const top=reading&&element?.getBoundingClientRect().top;
  action();
  if(anchor)align(anchor);
  else if(reading&&element)window.scrollBy(0,element.getBoundingClientRect().top-top);
 }
 function record(immediate=false){
  if (context.view) context.view.anchor={index:position.index,fraction:position.fraction,revision};
  options.display(position);
  finish.textContent=position.finished?"从头重读":"标记读完";
  if(!document.hidden){started=true;progress.update(position,immediate);}else started=false;
 }
 function onScroll(){
  if(!context.active()||document.hidden||alignedY===window.scrollY||quick.scrolling())return;
  alignedY=null;
  const anchor=currentParagraph(views,line());
  if(anchor.index===position.index&&anchor.fraction===position.fraction)return;
  position={...anchor,finished:position.finished};
  record();
 }
 function visibility(){
  if(document.hidden)progress.flush(true);
  else if(!started)record();
 }
 function toggleFinished(){
  if(position.finished){loadPage(0,0,true);return;}
  position={...position,finished:true};
  record(true);
 }
 function setOpen(index){
  for(const [key,view] of views){
   const open=key===index;
   view.note.hidden=!open;view.element.classList.toggle("is-peek",open);
   view.trigger.textContent=open?"收起中文":"查看中文";
   view.trigger.setAttribute("aria-expanded",String(open));
   view.trigger.setAttribute("aria-label",(open?"收起":"查看")+"第 "+(key+1)+" 段中文");
  }
  opened=index;
 }
 function openNote(index){
  if(mode!=="ja"||!translated()||!views.has(index))return;
  quick.double();
  preservePosition(()=>setOpen(index),views.get(index).element);
 }
 function setMode(value){
  quick.close();
  preservePosition(()=>{taps.cancel();setOpen(null);mode=readingMode(value,translated());remember(PREF,mode);applyMode();loadReadings();});
 }
 function applyMode(){
  const japaneseTitle=headingIsJapanese(mode,doc);
  heading.setAttribute("lang",japaneseTitle?"ja":"zh-Hans");
  if(japaneseTitle)renderJapanese(heading,doc.title,pageReadings?.title.spans,readingsOn&&mode!=="zh");
  else heading.textContent=doc.title_zh||doc.metadata?.title_zh||doc.title;
  heading.classList.toggle("has-readings",readingsOn&&mode!=="zh"&&japaneseTitle&&Boolean(pageReadings?.title.spans));
  document.title=(mode==="ja"?doc.title:doc.title_zh||doc.title)+" · 阅读 · 翻译工作台";
  choices.forEach(([value],i)=>controls[i].setAttribute("aria-pressed",String(value===mode)));
  rubyToggle.hidden=mode==="zh";rubyToggle.setAttribute("aria-pressed",String(readingsOn));
  shell.classList.toggle("tap-reading",tapEnabled && mode!=="zh");
  rubyToggle.textContent=({smart:"重点读音",all:"全部读音",off:"不注音"})[rubyMode];
  rubyToggle.title="切换重点读音、全部读音或不注音。自动假名仅供参考";
  instruction.textContent=mode==="zh"?"中文阅读":
    (tapEnabled?"点词查义":"日文原文")+(pin && mode==="ja"?" · 双击看中文":"");
  readingStatus.hidden=mode==="zh"||!readingsOn;
  readingStatus.textContent=pending?"加载中…":readingsMessage==="自动读音"?"":readingsMessage;
  const readings=new Map((pageReadings?.segments||[]).map(s=>[s.index,s]));
  const suggested=new Set();
  for(const [index,view] of views){
   view.ja.hidden=mode==="zh";view.zh.hidden=mode==="ja";
   view.trigger.hidden=mode!=="ja"||!translated();
   if(quick.anchor?.parentElement===view.ja)continue;
   const row=readings.get(index);
   if(tapEnabled && mode!=="zh") {
    renderWords(view.ja,view.source,row,rubyMode,context.mastery,quick.seen,suggested);
    view.ja.append(view.menu);
   } else {
    renderJapanese(view.ja,view.source,row?.spans,readingsOn&&mode!=="zh");
    view.ja.classList.toggle("has-readings",readingsOn&&mode!=="zh"&&Boolean(row?.spans));
   }
  }
 }
 async function loadReadings(){
  if((!readingsOn&&!tapEnabled)||mode==="zh")return;
  const cached=pages.get(page);
  if(cached){pageReadings=cached;readingsMessage=readingMessage(cached);applyMode();return;}
  if(pending?.page===page)return;
  const target=page,win=readerWindow(doc.segments_total,page),ticket=pages.begin(page);
  const expected={title:doc.title,offset:win.start,limit:Math.max(1,win.end-win.start),
   segments:doc.segments.filter(s=>s.index>=win.start&&s.index<win.end)};
  pending={page,ticket};readingsMessage="";applyMode();
  try{
   const query=new URLSearchParams({revision_id:revision,offset:expected.offset,limit:expected.limit,with_words:true});
   const response=await context.api("documents/"+identity+"/readings?"+query);
   if(!context.active()||target!==page||pending?.ticket!==ticket)return;
   const accepted=pages.accept(ticket,target,response,expected);
   if(!accepted)throw new Error("Reading alignment mismatch");
   pageReadings=accepted;
   readingsMessage=readingMessage(response);
  }catch(error){
   if(context.active()&&pending?.ticket===ticket&&error.name!=="AbortError")readingsMessage="读音暂不可用，原文可继续阅读";
  }finally{
   if(context.active()&&pending?.ticket===ticket){pending=null;preservePosition(applyMode);}
  }
 }
 function draw(){
  const win=readerWindow(doc.segments_total,page);page=win.page;taps.cancel();quick.close(false);opened=null;views.clear();
  pages.begin(page);pending=null;pageReadings=pages.get(page)||null;readingsMessage="";
  article.replaceChildren(...doc.segments.filter(s=>s.index>=win.start&&s.index<win.end).map(s=>{
   const ja=h("p",{class:"reader-ja",lang:"ja"},s.source),zh=h("p",{class:"reader-zh",lang:"zh-Hans"},s.text||"此段尚无译文");
   const reveal=button("查看中文",null,"quiet-button reader-peek-trigger",{"aria-expanded":"false","aria-controls":"reader-inline-"+s.index,"aria-label":"查看第 "+(s.index+1)+" 段中文"});
   const neighbors=readingContext(doc.segments,s.index).filter(row=>!row.current);
   const note=h("aside",{id:"reader-inline-"+s.index,class:"reader-inline-note",role:"note",hidden:true,"aria-label":"第 "+(s.index+1)+" 段中文参考"},
    h("p",{class:"reader-inline-label"},"中文参考 · 第 "+(s.index+1)+" 段"),
    h("p",{lang:"zh-Hans"},s.text||"此段尚无译文"),
    neighbors.length?h("details",{class:"reader-neighbors"},h("summary",{},"前后段中文"),
     neighbors.map(row=>h("section",{},h("h3",{},"第 "+(row.index+1)+" 段"),h("p",{lang:"zh-Hans"},row.text||"此段尚无译文")))):null);
   const actions=h("div",{class:"reader-actions"},reveal,context.studyActions?.(doc,s));
   const element=h("section",{class:"reader-paragraph","data-index":s.index},ja,zh,note,actions);
   const revealActions=()=>preservePosition(()=>{
    const open=!element.classList.contains?.("show-actions");
    for(const view of views.values()) {
     const visible=view.element===element && open;
     view.element.classList.toggle("show-actions",visible);
     view.menu.setAttribute("aria-expanded",String(visible));
    }
   },element);
   const menu=button("···",e=>{e.stopPropagation();quick.close();revealActions();},"paragraph-tools",
    {"aria-label":"第 "+(s.index+1)+" 段工具","aria-expanded":"false"});
   ja.addEventListener("click",event=>{
    if(tapEnabled && quick.click(event,s,mode==="ja" && translated()))return;
    revealActions();
   });
   ja.addEventListener("keydown",event=>quick.keydown(event,s));
   zh.addEventListener("click",revealActions);
   views.set(s.index,{element,ja,zh,menu,trigger:reveal,note,source:s.source});
   reveal.addEventListener("click",()=>{taps.cancel();preservePosition(()=>setOpen(opened===s.index?null:s.index),element);});
   ja.addEventListener("dblclick",event=>{
    if(!event.target.closest?.(".tap-panel,.paragraph-tools") && mouseDoubleClick(event))openNote(s.index);
   });
   ja.addEventListener("pointerdown",e=>{
    if(e.target.closest?.(".tap-panel,.paragraph-tools"))taps.cancel();
    else taps.start(e,s.index);
   },{passive:true});
   ja.addEventListener("pointermove",e=>taps.move(e),{passive:true});
   ja.addEventListener("pointercancel",()=>taps.cancel(),{passive:true});
   ja.addEventListener("pointerup",e=>{if(taps.end(e,s.index))openNote(s.index);},{passive:true});
   return element;
  }));
  pageLabel.textContent="第 "+(page+1)+" / "+win.pages+" 页 · "+(win.start+1)+"–"+win.end+" 段";
  previous.disabled=busy||page===0;next.disabled=busy||page+1>=win.pages;pagination.hidden=win.pages===1;
  applyMode();loadReadings();
 }
 async function loadPage(requested,targetIndex,restart=false){
  if(busy)return;
  quick.close();
  const win=readerWindow(total,requested);busy=true;previous.disabled=true;next.disabled=true;
  try{
   if(win.page!==page){
    const endpoint="documents/"+identity+(pin?"/versions/"+pin:"");
    const value=await context.api(endpoint+"?offset="+win.offset+"&limit="+win.limit);
    if(!context.active())return;
    if(value.revision_id!==revision||value.version_id!==pin)throw new Error("原文或译文已更新，请重新打开文章。");
    doc=value;page=win.page;draw();
   }
   position={index:targetIndex??win.start,fraction:0,finished:!restart&&position.finished};
   options.close();
   if(initial.reading)align(position);
   else shell.scrollIntoView?.({block:"start"});
   record(restart);
  }catch(error){if(context.active()&&error.name!=="AbortError")context.notify(error.message,"error");}
  finally{busy=false;if(context.active()){const w=readerWindow(total,page);previous.disabled=page===0;next.disabled=page+1>=w.pages;}}
 }
 function escape(event){
  if(event.key!=="Escape")return;
  if(quick.close())return;
  if(!options.panel.hidden){options.close();options.trigger.focus({preventScroll:true});return;}
  if(opened===null)return;
  const view=views.get(opened),focused=view?.note.contains(document.activeElement);
  preservePosition(()=>setOpen(null),view?.element);
  if(focused)view.trigger.focus({preventScroll:true});
 }
 const multiTouch=e=>{if(e.pointerType==="touch"&&!e.isPrimary)taps.cancel();};
 document.addEventListener("keydown",escape);document.addEventListener("pointerdown",multiTouch,{passive:true});
 shell.append(...[h("header",{class:"reader-heading"},
  h("div",{class:"reader-back"},initial.offline?h("a",{href:"#/offline"},"← 离线书架"):h("a",{href:"#/library"},"← 作品库"),
   !initial.offline&&h("div",{class:"actions"},pin&&button("重新翻译",()=>openTranslation(context,{works:[initial]}),"quiet-button"),linkButton("审校译文","#/library/"+identity))),
  heading,h("p",{class:"quiet"},(doc.metadata?.creator_name||doc.creator_id)+" · "+doc.segment_count+" 段"),context.deviceControls||
    (context.device===null&&h("a",{href:"#/offline",class:"quiet"},"此浏览器暂不能离线保存"))),
  toolbar,!initial.offline&&provenancePanel(context,doc),
  !initial.offline&&!pin&&h("div",{class:"reader-translate"},
   h("p",{},doc.stale?"原文已更新，可重新翻译。":"此篇还没有已发布的中文译文。"),
   button("翻译这篇",()=>openTranslation(context,{works:[initial]}),"primary")),
  article,pagination,across,footer].filter(Boolean));
 context.root.replaceChildren(shell);
 const sidebar=document.querySelector(".sidebar");
 const updateTop=()=>{
  stickyTop=window.matchMedia("(max-width:730px)").matches?sidebar?.getBoundingClientRect().height||0:0;
  shell.style.setProperty("--reader-top",stickyTop+"px");
 };
 const observer=typeof ResizeObserver!=="undefined"?new ResizeObserver(updateTop):null;
 if(sidebar)observer?.observe(sidebar);
 let width=window.innerWidth;
 function resize(){
  updateTop();
  if(width===window.innerWidth)return;
  width=window.innerWidth;
  if(initial.reading && window.scrollY>0)align(position);
 }
 window.addEventListener("resize",resize);updateTop();
 context.signal?.addEventListener("abort",()=>{
  // The router may have already reset scrollY. Flush the last observed position without measuring again.
  progress.flush();
  window.removeEventListener("scroll",onScroll);
  window.removeEventListener("pagehide",progress.flush);
  window.removeEventListener("online",progress.flush);
  document.removeEventListener("visibilitychange",visibility);
  pages.begin(-1);pages.cache.clear();observer?.disconnect();
  window.removeEventListener("resize",resize);document.removeEventListener("keydown",escape);document.removeEventListener("pointerdown",multiTouch);},{once:true});
 draw();
 if(initial.reading){
  if(target!=null||index>0||position.fraction>0)align(position);
  if(target!=null) {
   const hash=(context.localOnly?"#/offline/":"#/read/")+identity;
   if(context.cleanRoute)context.cleanRoute(hash);
   else if(globalThis.history?.replaceState)history.replaceState(history.state,"",hash);
  }
  window.addEventListener("scroll",onScroll,{passive:true});
  window.addEventListener("pagehide",progress.flush);
  window.addEventListener("online",progress.flush);
  document.addEventListener("visibilitychange",visibility);
 }
 record();
}
