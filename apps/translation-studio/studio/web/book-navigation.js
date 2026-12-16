import {labels,languageMark,changed} from "./language-marks.js";
import {button,h,input} from "./ui.js";
import {offerPack,transferStatus} from "./pack-controls.js";
import {formatDate} from "./state.js";

export async function cachedFind(books,chapters,q,offset=0) {
  const items=[],key=q.toLowerCase();
  let total=0;
  for(const chapter of chapters) {
    const copy=await books.get(chapter.id);
    if(!copy)continue;
    for(const segment of copy.segments) {
      for(const line of [segment.source,segment.text||""]){
        const at=line.toLowerCase().indexOf(key);
        if(at<0)continue;
        if(total++>=offset && items.length<20)items.push({id:copy.id,revision_id:copy.revision_id,
          index:segment.index,excerpt:line.slice(Math.max(0,at-18),at+key.length+28)});
        break;
      }
    }
  }
  return {items,total};
}

export function bookNavigation(context,doc,position,jump,openSelection) {
  const {hub,device,signal}=context;
  const badge=h("span",{class:"chapter-badge"});
  const across=h("nav",{class:"book-next","aria-label":"章节导航"});
  const trigger=button("目录",()=>show("目录"),"quiet-button toc-open",{"aria-label":"目录、标注与书内搜索"});
  const top=h("div",{class:"book-toc-head"});
  const list=h("div",{class:"book-toc-list"});
  const sheet=h("dialog",{class:"book-sheet","aria-label":"书内导航"},top,list);
  const remote=h("div",{class:"resume-hint",hidden:true});
  let book,at=-1,tab,lastRemote=0,searchTicket=0;
  const saved=id=>hub.saved.some(r=>r.id===id);
  function go(ch,index,rev,fraction=0) {
    if(!ch || (hub.offline&&!saved(ch.id)&&ch.id!==doc.id))return context.notify("这一章尚未下载。","error");
    if(sheet.open)sheet.close();
    if(ch.id===doc.id){
      if(rev && rev!==doc.revision_id)return context.notify("该位置来自旧版原文。","error");
      if(index!=null)jump(index,fraction);
      return;
    }
    if(fraction)context.libraryState.jump={id:ch.id,index,fraction};
    context.navigate("read/"+ch.id+(index!=null?"/"+index+"/"+(rev||ch.revision_id):""));
  }
  const nav=(label,ch)=>button(label,()=>go(ch),"secondary",{disabled:!ch || (hub.offline&&!saved(ch.id))});
  function refresh(){
    if(!context.active())return;
    book=hub.book(doc.id);
    if(!book)return;
    at=book.chapters.findIndex(ch=>ch.id===doc.id);
    const chapter=book.chapters[at];
    badge.textContent=book.chapters.length>1?book.title+"　·　第 "+(at+1)+" / "+book.chapters.length+" 章":"";
    across.hidden=book.chapters.length<2;
    across.replaceChildren(nav("上一章",book.chapters[at-1]),button("目录 · "+(at+1)+" / "+book.chapters.length,()=>show("目录"),"quiet-button"),nav("下一章",book.chapters[at+1]));
    const recent=book.chapters.filter(c=>c.reading?.updated_at).sort((a,b)=>b.reading.updated_at.localeCompare(a.reading.updated_at))[0];
    const time=Date.parse(recent?.reading.updated_at);
    const p=position();
    if(time>Math.max(lastRemote,p.changedAt) && !hub.offline && !device?.queue.pending(doc.id)
       && (recent.id!==doc.id || recent.reading.index!==p.index || Math.abs(recent.reading.fraction-p.fraction)>.12)) {
      lastRemote=time;
      remote.hidden=false;
      remote.replaceChildren(h("span",{},"云端更新至第 "+(book.chapters.indexOf(recent)+1)+" 章 · 第 "+(recent.reading.index+1)+" 段"),
        button("跳转",()=>{remote.hidden=true;go(recent,recent.reading.index,recent.revision_id,recent.reading.fraction);},"quiet-button"),
        button("留在这里",()=>remote.hidden=true,"quiet-button"));
    }
    if(sheet.open && tab!=="搜索"){const y=list.scrollTop;render();list.scrollTop=y;}
  }
  function show(name){
    if(!book){context.notify("正在载入整书目录…");hub.sync();return;}
    tab=name;
    if(!sheet.open)sheet.showModal();
    render();
    if(tab==="搜索")list.querySelector("input").focus();
    else list.querySelector('[aria-current="true"]')?.scrollIntoView({block:"center"});
  }
  function render(){
    const choices=["目录","标注","搜索"];
    top.replaceChildren(h("div",{class:"book-sheet-title"},h("strong",{},book.title),
      button("关闭",()=>sheet.close(),"quiet-button")),
      h("div",{class:"book-nav-tabs"},choices.map(k=>button(k,()=>show(k),"quiet-button",{"aria-pressed":String(k===tab)}))));
    list.replaceChildren();
    const chapters=book.chapters;
    const byId=new Map(chapters.map(c=>[c.id,c]));
    if(tab==="目录"){
      const count=chapters.filter(ch=>saved(ch.id)).length;
      list.append(h("div",{class:"book-sheet-title"},h("small",{},(book.order==="number"?"按章节号":"按发布时间")+" · 已下载 "+count+"/"+chapters.length+" 章"),
        device && book.filters && !hub.offline && button("下载整本",()=>{sheet.close();offerPack(context,book.filters);},"secondary")),
        ...chapters.map((ch,i)=>{
          const here=ch.id===doc.id;
          const row=button("",()=>go(ch),"chapter-row",{"aria-current":String(here),disabled:!here && hub.offline && !saved(ch.id)});
          row.append(h("span",{},String(i+1).padStart(2,"0")),h("span",{},ch.title),
            h("small",{},here?"本章":saved(ch.id)?"已下载":ch.reading?.finished?"已读完":hub.offline?"未下载":ch.reading?.index!=null?"在读":""));
          return row;
        }));
    }else if(tab==="标注"){
      const marks=hub.allMarks().filter(m=>byId.has(m.document_id));
      if(hub.waiting)list.append(h("small",{},hub.waiting+" 条标注待同步"));
      if(!marks.length)list.append(h("p",{class:"quiet"},"长按日文划线或加书签。进度冲突时，另一端的位置也会保留在这里。"));
      for(const [kind,label] of [...Object.entries(labels),["bookmark","书签"],["line","划线"],["position","其他设备的历史位置"]]){
        const rows=marks.filter(m=>m.kind===kind).sort((a,b)=>b.updated_at.localeCompare(a.updated_at));
        if(!rows.length)continue;
        list.append(h("h3",{},label+" · "+rows.length));
        for(const m of rows){
          const ch=byId.get(m.document_id);
          const mark=button("",()=>go(ch,m.index,m.revision_id,m.fraction),"mark-jump");
          mark.append(h("small",{},"第 "+(chapters.indexOf(ch)+1)+" 章 · 第 "+(m.index+1)+" 段 · "+formatDate(m.updated_at)),h("span",{},m.quote||ch.title),m.label&&h("small",{},m.label+(m.mastered?" · 已掌握":"")));
          const remove=kind!=="position" && button("移除",()=>context.perform(async()=>{
            if(m.legacy){
              await context.api("study/"+m.id+"/remove",{method:"POST",body:{expected_seq:m.seq}});
              await hub.sync();
            }else await hub.edit(languageMark(m)?changed(m,{deleted:true}):{...m,deleted:true});
          }),"quiet-button");
          list.append(h("div",{class:"mark-row"},mark,
            languageMark(m)&&h("a",{href:"#/study/patterns/"+ch.id},"复习"),
            ch.id===doc.id && kind==="line" && button("精读",async()=>{
              sheet.close();await jump(m.index);openSelection(m);
            },"quiet-button"),remove));
        }
      }
    }else{
      const q=input({type:"search",placeholder:"搜索全书日文或中文",maxlength:100,"aria-label":"书内搜索"});
      const output=h("div",{class:"book-matches","aria-live":"polite"});
      const form=h("form",{class:"book-query"},q,h("button",{class:"button primary",type:"submit"},"查找"));
      async function find(text,offset=0) {
        const ticket=++searchTicket;
        if(!text)return;
        output.textContent="查找中…";
        try{
          const results=hub.offline || !book.filters
            ? await cachedFind(device.books,chapters.filter(ch=>saved(ch.id)),text,offset)
            : await context.api("books/"+book.id+"/find",{method:"POST",body:{q:text,offset},timeout:55000});
          if(ticket!==searchTicket || !context.active())return;
          output.replaceChildren(h("p",{class:"quiet"},(hub.offline?"仅本机章节 · ":"")+"共 "+results.total+" 处"));
          for(const hit of results.items){
            const ch=byId.get(hit.id);
            if(!ch)continue;
            const row=button("",()=>go(ch,hit.index,hit.revision_id),"mark-jump");
            row.append(h("small",{},ch.title+" · 第 "+(hit.index+1)+" 段"),h("span",{},hit.excerpt));
            output.append(row);
          }
          output.append(h("div",{class:"actions"},
            offset>0 && button("上一页",()=>find(text,offset-20),"secondary"),
            offset+20<results.total && button("下一页",()=>find(text,offset+20),"secondary")));
        }catch(error){if(ticket===searchTicket)output.textContent=error.message;}
      }
      form.addEventListener("submit",e=>{e.preventDefault();find(q.value.trim());});
      list.append(form,output);
    }
  }
  hub.observe(refresh,signal);
  hub.ready.then(refresh);
  hub.sync();
  return {trigger,badge,across,sheet,remote,transfer:transferStatus(context)};
}
