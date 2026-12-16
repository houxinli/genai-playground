import {saveLanguage} from "./language-marks.js";
import {bookNavigation} from "./book-navigation.js";
import {selectionTools} from "./selection-tools.js";
import {sentencePairs,pieceReadings} from "./sentence-pairs.js";
import {quickStudy,renderWords} from "./tap-study.js";
import { openReader } from "./offline-reader.js";
import { provenancePanel } from "./provenance-panel.js";
import { readerWindow, readingMode, TouchTap } from "./reader-state.js";
import { lessonPart, ReadingPages, renderJapanese, readingMessage, headingIsJapanese, mouseDoubleClick } from "./reader-aids.js";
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
 const jump=context.libraryState?.jump;
 if(jump?.id===identity && jump.index===index){position.fraction=jump.fraction;delete context.libraryState.jump;}
 let changedAt=Date.now();
 let doc=initial,page=Math.floor(index/60),mode=readingMode(preference(PREF,"ja"),Boolean(pin)),busy=false,opened=null;
 let rubyMode=preference(RUBY_PREF,"smart");
 if(!["off","all"].includes(rubyMode)) rubyMode="smart";
 let readingsOn=rubyMode!=="off",pageReadings=null,pending=null,readingsMessage="";
 let shortPairs=preference("translation-studio.short-pairs","on")!=="off";
 let tapEnabled=preference("translation-studio.tap-study","on")!=="off";
 context.cueMode=preference("translation-studio.auto-points","bridge");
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
 options.panel.append(h("label",{class:"tap-option"},tapCheck,"点词速查 · 双击正文展开或收起段落工具"));
 if(context.hub) {
   const modeChoice=h("select",{"aria-label":"自动学习提示"},
     [["bridge","N3 → N2"],["review","N3 巩固"],["all","全部匹配"],["off","关闭提示"]].map(
       ([value,title])=>h("option",{value},title)));
   modeChoice.value=context.cueMode;
   modeChoice.addEventListener("change",()=>{
     context.cueMode=modeChoice.value;
     remember("translation-studio.auto-points",context.cueMode);
     tools?.reset();tools?.redraw();
   });
   options.panel.append(h("label",{class:"tap-option"},"自动学习提示",modeChoice));
 }
 if (pin) {
  const split=h("input",{type:"checkbox",checked:shortPairs});
  split.addEventListener("change",()=>preservePosition(()=>{
    shortPairs=split.checked;
    remember("translation-studio.short-pairs",shortPairs?"on":"off");
    draw();
  }));
  options.panel.append(h("label",{class:"tap-option"},split,"长段按短句对照（按标点估配）"));
 }
 if(initial.reading)options.panel.append(passageSearch(context, initial, i=>loadPage(Math.floor(i/60),i)));
 const syncError=h("span",{class:"reader-sync-error",role:"alert",hidden:true});
 const progress=readingProgress(context,initial,message=>{syncError.hidden=!message;syncError.textContent=message;});
 if(!context.preview)context.registerReader?.(()=>progress.flush(true),initial);
 const toolbar=h("div",{class:"reader-toolbar"},
  h("div",{class:"reader-languages",role:"group","aria-label":"阅读语言"},controls),rubyToggle,
  options.trigger,options.focusToggle,
  context.back&&button("← 返回",context.back,"quiet-button focus-back"),
  h("div",{class:"reader-hints"},options.progress,instruction,readingStatus),
  syncError,context.pendingProgress,options.panel);
 const indices=initial.guide?.indices||[];
 let focusIndex=null;
 const lessonStatus=h("small",{class:"quiet"});
 const changeLesson=async direction=>{
   if(busy || !indices.length)return;
   const base=focusIndex??position.index;
   const first=focusIndex==null;
   const goal=direction>0?(indices.find(i=>first?i>=base:i>base)??indices[0]):
     ([...indices].reverse().find(i=>i<base)??indices.at(-1));
   await loadPage(Math.floor(goal/60),goal);
   const part=views.get(goal)?.focusPart;
   if(!part || !context.active())return;
   setOpen(part);
   focusIndex=goal;
   lessonStatus.textContent="精读 "+(indices.indexOf(goal)+1)+" / "+indices.length;
   const node=mode==="zh"?part.zh:part.ja;
   window.scrollBy(0,node.getBoundingClientRect().top-line()-6);
 };
 const lessons=indices.length?h("div",{class:"edition-nav"},
   lessonStatus,button("上一个",()=>changeLesson(-1),"quiet-button",{"aria-label":"上一个精读点"}),
   button("下一个",()=>changeLesson(1),"quiet-button",{"aria-label":"下一个精读点"})):null;
 if(lessons) {
   lessonStatus.textContent="精读 · "+indices.length;
   options.progress.after(lessons);
 }
 if(context.preview)toolbar.append(h("div",{class:"preview-mode"},
   button("回学习本",context.back,"quiet-button"),h("span",{},"回看不改进度"),
   button("从这里读",()=>context.navigate("read/"+identity+"/"+position.index+"/"+revision),"secondary")));
 const finish=button("",toggleFinished,"secondary",{hidden:!initial.reading||context.preview});
 const sequence=(initial.offline?context.device?.sequence:context.libraryState?.sequence) || [];
 const sequencePath=initial.offline?"#/offline/":"#/read/";
 const at=sequence.indexOf(identity);
 const across=at<0?null:h("nav",{class:"jump-pages","aria-label":initial.offline?"合集阅读":"系列阅读"},
  at>0&&linkButton("上一篇",sequencePath+sequence[at-1]),
  h("a",{href:initial.offline?"#/books":"#/library"},(initial.offline?"离线合集":"系列筛选")+" · "+(at+1)+" / "+sequence.length+" 篇"),
  at+1<sequence.length&&linkButton("下一篇",sequencePath+sequence[at+1]));
 const footer=h("div",{class:"reader-end"},linkButton("返回书架","#/books","quiet-button"),finish);
 const previous=button("上一页",()=>loadPage(page-1)),next=button("下一页",()=>loadPage(page+1));
 const pagination=h("nav",{class:"reader-pagination","aria-label":"文章分页"},previous,pageLabel,next);
 const translated=()=>Boolean(doc.version_id)&&doc.segments.every(s=>typeof s.text==="string"&&s.text.trim());
 let stickyTop=0,alignedY=null,started=false;
 const line=()=>stickyTop+toolbar.getBoundingClientRect().height;
 const quick=quickStudy(context,initial,line,applyMode);
 const tools=context.hub && selectionTools(context,initial,views,quick,taps);
 context.openCue=tools?.explain;
 if(tools)context.practice?.subscribe(()=>{if(context.active()&&views.size)preservePosition(applyMode);},context.signal);
 const bookNav=context.hub && bookNavigation(context,initial,()=>({...position,changedAt}),
   (i,fraction=0)=>loadPage(Math.floor(i/60),i,false,fraction),m=>tools.open(m,true));
 if(bookNav){options.trigger.before(bookNav.trigger);toolbar.append(bookNav.remote);}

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
  changedAt=Date.now();
  options.display(position);
  finish.textContent=position.finished?"从头重读":"标记读完";
  if(context.preview)return;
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
 function setOpen(part) {
  for (const view of views.values()) {
   const active=view.parts.includes(part);
   view.actions.hidden=!active;
   if (view.lesson) {
     view.lesson.hidden=!(active && part===view.focusPart);
     if(active && part===view.focusPart){
       focusIndex=view.lessonIndex;
       lessonStatus.textContent="精读 "+(indices.indexOf(focusIndex)+1)+" / "+indices.length;
     }
   }
   view.element.classList.toggle("show-actions",active);
   for (const piece of view.parts) {
    const selected=piece===part;
    if(piece.choose)piece.choose.hidden=!selected;
    piece.ja.setAttribute("aria-expanded",String(selected));
    piece.zh.setAttribute("aria-expanded",String(selected));
    piece.zh.hidden=mode==="ja" && !(selected && pin);
    piece.zh.classList.toggle("inline-translation",mode==="ja" && selected);
    piece.ja.classList.toggle("selected-sentence",selected);
   }
   if (active) {
     part.zh.after?.(view.actions);
     if(view.lesson)view.actions.before(view.lesson);
   }
  }
  opened=part;
 }
 function togglePart(part) {
  tools?.reset();
  const anchor=mode==="zh"?part.zh:part.ja;
  preservePosition(()=>setOpen(opened===part?null:part),anchor);
 }
 function setMode(value){
  tools?.reset();quick.close();
  preservePosition(()=>{taps.cancel();setOpen(null);mode=readingMode(value,translated());remember(PREF,mode);applyMode();loadReadings();});
 }
 function applyMode(){
  const japaneseTitle=headingIsJapanese(mode,doc);
  heading.setAttribute("lang",japaneseTitle?"ja":"zh-Hans");
  if(japaneseTitle)renderJapanese(heading,doc.title,pageReadings?.title.spans,readingsOn&&mode!=="zh");
  else heading.textContent=doc.title_zh||doc.metadata?.title_zh||doc.title;
  heading.classList.toggle("has-readings",readingsOn&&mode!=="zh"&&japaneseTitle&&Boolean(pageReadings?.title.spans));
  document.title=(mode==="ja"?doc.title:doc.title_zh||doc.title)+" · 阅读 · Paperbridge";
  choices.forEach(([value],i)=>controls[i].setAttribute("aria-pressed",String(value===mode)));
  rubyToggle.hidden=mode==="zh";rubyToggle.setAttribute("aria-pressed",String(readingsOn));
  shell.classList.toggle("tap-reading",tapEnabled && mode!=="zh");
  rubyToggle.textContent=({smart:"重点读音",all:"全部读音",off:"不注音"})[rubyMode];
  rubyToggle.title="切换重点读音、全部读音或不注音。自动假名仅供参考";
  shell.setAttribute("data-language",mode);
  instruction.textContent=(tapEnabled && mode!=="zh"?"点下划线看讲解 · 长按标记 · ":"")+
    (pin && mode==="ja"?"双击看中文":"双击展开工具");
  readingStatus.hidden=mode==="zh"||!readingsOn;
  readingStatus.textContent=pending?"加载中…":readingsMessage==="自动读音"?"":readingsMessage;
  const readings=new Map((pageReadings?.segments||[]).map(s=>[s.index,s]));
  const mastered=new Set((context.practice?.words()||[]).filter(w=>w.mastered)
    .map(w=>JSON.stringify([w.token.lemma,w.token.reading])));
  for(const [index,view] of views){
   for(const part of view.parts) {
    part.ja.hidden=mode==="zh";
    part.zh.hidden=mode==="ja" && !(opened===part && pin);
    if(quick.anchor?.parentElement===part.ja)continue;
    const row=pieceReadings(readings.get(index),part,view.source);
    if(tapEnabled && mode!=="zh") {
      renderWords(part.ja,part.source,row,rubyMode,quick.seen,mastered,part);
    } else {
      renderJapanese(part.ja,part.source,row?.spans,readingsOn&&mode!=="zh");
      part.ja.classList.toggle("has-readings",readingsOn&&mode!=="zh"&&Boolean(row?.spans));
    }
   }
  }
  tools?.redraw();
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
  const win=readerWindow(doc.segments_total,page);page=win.page;taps.cancel();quick.close(false);tools?.reset();opened=null;views.clear();
  pages.begin(page);pending=null;pageReadings=pages.get(page)||null;readingsMessage="";
  article.replaceChildren(...doc.segments.filter(s=>s.index>=win.start&&s.index<win.end).map(s=>{
   const actions=h("div",{class:"reader-actions",hidden:true},context.studyActions?.(doc,s));
   const element=h("section",{class:"reader-paragraph","data-index":s.index});
   const parts=sentencePairs(s.source,s.text,shortPairs);
   const view={element,actions,parts,source:s.source,segment:s};
   views.set(s.index,view);
   if(s.study && initial.guide) {
     const note=s.study;
     view.focusPart=lessonPart(parts,note);
     view.lessonIndex=s.index;
     if(view.focusPart){view.focusPart.note=note;view.focusPart.auto=Boolean(context.hub);}
     const savePoint=kind=>saveLanguage(context,initial,s,
       {start:note.start,end:note.start+Array.from(note.term).length},kind,
       {explanation:note.reading+" · "+note.meaning+"\n"+note.analysis});
     view.lesson=h("aside",{class:"edition-note",hidden:true,"aria-label":"随文精读"},
       h("div",{class:"edition-term"},h("strong",{lang:"ja"},note.term),h("span",{lang:"ja"},note.reading)),
       h("strong",{},note.meaning),h("p",{},note.analysis),
       h("small",{},"随文精读 · "+initial.guide.model+" · AI 讲解供参考"),
       context.hub&&h("div",{class:"memory-actions"},button("记用法",()=>savePoint("usage"),"quiet-button"),
         button("记语法",()=>savePoint("grammar"),"quiet-button"),button("记句法",()=>savePoint("syntax"),"quiet-button")));
   }
   for(const part of parts) {
    const ja=part.ja=h("p",{class:"reader-ja",lang:"ja",tabindex:"0","aria-expanded":"false"},part.source);
    const zh=part.zh=h("p",{class:"reader-zh",lang:"zh-Hans",tabindex:"0","aria-expanded":"false"},part.text||"此段尚无译文");
    const segment=parts.length===1?s:{...s,text:part.text};
    if(tools){
      tools.bind(ja,part,segment);
      const choose=button("选句标记",()=>tools.open({index:s.index,start:part.cp,end:part.cp+Array.from(part.source).length},true),"quiet-button");
      part.choose=choose;
      actions.append(choose);
    }
    ja.addEventListener("click",event=>{if(tapEnabled || event.target.closest?.(".study-hit"))quick.click(event,segment);});
    ja.addEventListener("keydown",event=>quick.keydown(event,segment));
    for(const node of [ja,zh]) {
      const inside=event=>event.target.closest?.(".tap-panel");
      node.addEventListener("keydown",event=>{
        if(event.target===node && (event.key==="Enter"||event.key===" ")) {
          event.preventDefault();quick.close();togglePart(part);
        }
      });
      node.addEventListener("dblclick",event=>{
        if(!inside(event) && mouseDoubleClick(event) && quick.double())togglePart(part);
      });
      node.addEventListener("pointerdown",e=>{
        if(inside(e))taps.cancel();
        else taps.start(e,part);
      },{passive:true});
      node.addEventListener("pointermove",e=>taps.move(e),{passive:true});
      node.addEventListener("pointercancel",()=>{quick.cancel();taps.cancel();},{passive:true});
      node.addEventListener("pointerup",e=>{
        if(taps.end(e,part) && quick.double())togglePart(part);
      },{passive:true});
    }
    element.append(ja,zh);
   }
   if(view.lesson)element.append(view.lesson);
   element.append(actions);
   if(context.view?.expandedStudy===s.index) setOpen(parts[0]);
   return element;
  }));
  pageLabel.textContent="第 "+(page+1)+" / "+win.pages+" 页 · "+(win.start+1)+"–"+win.end+" 段";
  previous.disabled=busy||page===0;next.disabled=busy||page+1>=win.pages;pagination.hidden=win.pages===1;
  applyMode();loadReadings();
 }
 async function loadPage(requested,targetIndex,restart=false,fraction=0){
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
   position={index:targetIndex??win.start,fraction,finished:!restart&&position.finished};
   options.close();
   if(initial.reading)align(position);
   else shell.scrollIntoView?.({block:"start"});
   record(restart);
  }catch(error){if(context.active()&&error.name!=="AbortError")context.notify(error.message,"error");}
  finally{busy=false;if(context.active()){const w=readerWindow(total,page);previous.disabled=page===0;next.disabled=page+1>=w.pages;}}
 }
 function escape(event){
  if(event.key!=="Escape")return;
  tools?.reset();
  if(quick.close())return;
  if(!options.panel.hidden){options.close();options.trigger.focus({preventScroll:true});return;}
  if(opened===null)return;
  const anchor=mode==="zh"?opened.zh:opened.ja;
  preservePosition(()=>setOpen(null),anchor);
  anchor.focus({preventScroll:true});
 }
 const multiTouch=e=>{if(e.pointerType==="touch"&&!e.isPrimary)taps.cancel();};
 document.addEventListener("keydown",escape);document.addEventListener("pointerdown",multiTouch,{passive:true});
 shell.append(...[h("header",{class:"reader-heading"},
  h("div",{class:"reader-back"},h("a",{href:"#/books"},"← 书架"),
   !initial.offline&&!context.preview&&h("div",{class:"actions"},pin&&button("重新翻译",()=>openTranslation(context,{works:[initial]}),"quiet-button"),linkButton("审校译文","#/library/"+identity))),
  bookNav?.badge,heading,h("p",{class:"quiet"},(doc.metadata?.creator_name||doc.creator_id)+" · "+doc.segment_count+" 段"+(context.hub?" · 点下划线看讲解并收录":"")),context.deviceControls||
    (context.device===null&&h("a",{href:"#/books",class:"quiet"},"此浏览器暂不能离线保存"))),
  toolbar,context.hub&&context.cueMode!=="off"&&h("div",{class:"reading-key"},
    h("span",{},"点下划线学日语"),h("span",{"data-kind":"grammar"},"语法"),
    h("span",{"data-kind":"usage"},"用法"),h("span",{"data-kind":"syntax"},"句法")),
  bookNav?.transfer,!initial.offline&&!context.preview&&provenancePanel(context,doc),
  !initial.offline&&!context.preview&&!pin&&h("div",{class:"reader-translate"},
   h("p",{},doc.stale?"原文已更新，可重新翻译。":"此篇还没有已发布的中文译文。"),
   button("翻译这篇",()=>openTranslation(context,{works:[initial]}),"primary")),
  article,pagination,bookNav?.across||across,footer,bookNav?.sheet].filter(Boolean));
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
  if(target!=null && !context.preview) {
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
