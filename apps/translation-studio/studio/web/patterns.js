import {setKnown} from "./auto-point.js";
import {practiceLinks} from "./jlpt-links.js";
import {annotated,quoteRange} from "./study-ruby.js";
import {h,button,linkButton,input,select,pageTitle,empty} from "./ui.js";
import {addLesson,changed,exercise,languageMark,labels} from "./language-marks.js";

const normalize=t=>String(t||"").trim().normalize("NFKC").toLowerCase();

export function notebookTabs(docId,patterns) {
  const suffix=docId?"/"+docId:"";
  return h("nav",{class:"notebook-tabs","aria-label":"学习本分类"},
    h("a",{href:"#/study","aria-current":patterns===null?"page":null},"练习"),
    h("a",{href:"#/study/patterns"+suffix,"aria-current":patterns===true?"page":null},"句型与用法"),
    h("a",{href:docId?"#/study"+suffix:"#/study/words","aria-current":patterns===false?"page":null},"生词与书签"));
}

export function notebookRows(all,view,docId) {
  const term=normalize(view.query);
  return all.filter(item=>languageMark(item)&&(!docId || item.document_id===docId)
    &&(!view.category || item.kind===view.category)
    &&(!view.state || (view.state==="mastered")===Boolean(item.mastered))
    &&(!term || normalize([item.label,item.quote,item.title,item.note,item.source,item.explanation,item.translation].join(" ")).includes(term)))
    .sort((a,b)=>b.changed_ms-a.changed_ms || a.id.localeCompare(b.id));
}

function contextLine(m) {
  return h("p",{lang:"ja",class:"example-line"},annotated(m,{highlight:quoteRange(m)}));
}

export async function showPatterns(context,docId) {
  const {view,hub,root,signal,perform}=context;
  await hub.ready;
  if(!context.active())return;
  view.limit??=16;
  view.state??="learning";
  const header=h("small",{class:"quiet",role:"status"});
  const list=h("div",{class:"study-list"});
  const revealed=new Set();
  const picker=select([["learning","学习中"],["mastered","已掌握"],["","全部状态"]],view.state,{"aria-label":"学习状态"});
  const search=input({type:"search",placeholder:"查句型、用法、原句或笔记",value:view.query||"",maxlength:240,"aria-label":"查句型和用法"});
  const choices=[["","全部"],...Object.entries(labels)];
  const filters=choices.map(([key,name])=>button(name,()=>{view.category=key;reset();},"quiet-button"));
  const quiz=button("",()=>{view.quiz=!view.quiz;reset();},"primary");
  const more=button("显示更多",()=>{view.limit+=16;render();},"secondary");
  const clear=button("清除筛选",()=>{
    view.query=search.value=view.category="";
    view.state=picker.value="";
    reset();
  },"secondary");
  const resume=docId?linkButton("回到本章","#/read/"+docId):linkButton("去书架","#/books");
  const top=pageTitle(docId?"本章学习":"学习",null,[resume,quiz]);
  root.replaceChildren(top,notebookTabs(docId,true),
    h("div",{class:"pattern-search"},search,picker),
    h("div",{class:"book-tabs pattern-tabs"},h("div",{role:"group","aria-label":"标注类型"},filters),header),
    list,more);
  let editing;
  const explaining=new Set();
  function reset(){view.limit=16;editing=null;revealed.clear();render();}
  function editMark(item,values) {
    return perform(async()=>{
      editing=null;
      await hub.edit(changed(item,values));
      if(context.active())render();
    });
  }
  function card(item,related) {
    const quizMode=view.quiz;
    const hidden=quizMode&&!revealed.has(item.id);
    const location="#/review/"+item.document_id+"/"+item.index+"/"+item.revision_id;
    const generate=button(explaining.has(item.id)?"正在生成…":"AI 补讲解",()=>perform(async()=>{
      if(explaining.has(item.id))return;
      explaining.add(item.id);
      generate.disabled=true;
      generate.textContent="正在生成…";
      try {
        const result=await hub.explain({id:item.document_id,revision_id:item.revision_id},item);
        const current=hub.allMarks().find(m=>m.id===item.id);
        if(!current || current.explanation?.includes("AI 精读 · "))return;
        await hub.edit(addLesson(current,result));
        if(context.active())context.notify("讲解已存入学习本。");
      } finally {
        explaining.delete(item.id);
        if(context.active())render();
      }
    }),"quiet-button",{disabled:explaining.has(item.id)});
    const answer=h("div",{hidden,class:"study-answer"},
      h("h2",{lang:"ja"},item.label===item.quote?annotated(item,{text:item.quote,start:quoteRange(item)[0]}):item.label||item.quote),contextLine(item),
      item.explanation&&h("p",{class:"pattern-explanation"},item.explanation),
      item.translation&&h("details",{class:"pattern-translation"},h("summary",{},"查看该段译文"),h("p",{},item.translation)),
      practiceLinks(context,item),item.note&&h("p",{class:"study-note"},item.note),
      !item.explanation?.includes("AI 精读 · ")&&h("div",{class:"supplement"},generate,
        h("small",{},"未缓存时需 Mac 在线，会将选区及同段上下文交给 OpenAI，可能消耗额度。")));
    const flip=button(hidden?"看答案":"隐藏答案",()=>{
      answer.hidden=!answer.hidden;
      if(answer.hidden)revealed.delete(item.id);else revealed.add(item.id);
      flip.textContent=answer.hidden?"看答案":"隐藏答案";
    },"secondary");
    const master=button(item.mastered?"再学一次":"已掌握",()=>perform(()=>setKnown(hub,item,!item.mastered)),"secondary");
    const note=h("textarea",{rows:3,maxlength:1600,"aria-label":"学习点笔记",placeholder:"写下你自己的理解…"});
    const label=input({value:item.label, maxlength:120,"aria-label":"句型名称"});
    note.value=item.note||"";
    const form=h("div",{class:"study-edit",hidden:true},label,note,h("div",{class:"actions"},
      button("保存修改",()=>editMark(item,{note:note.value.trim(),label:label.value.trim()||item.label}),"primary"),
      button("取消",()=>{editing=null;render();},"secondary")));
    const edit=button("改笔记",()=>{editing=item.id;form.hidden=false;note.focus();},"quiet-button");
    const remove=button("移除",()=>perform(async()=>{
      await hub.edit(changed(item,{deleted:true}));
      context.undo?.("已移除学习点",()=>hub.edit(changed(item,{deleted:false})));
    }),"quiet-button");
    const same=related>1 && button("同一表达 · "+related,()=>{
      view.query=search.value=item.label;
      view.category=picker.value=view.state="";
      reset();
      search.scrollIntoView({block:"center"});
    },"quiet-button");
    const canOpen=!hub.offline || hub.saved.some(ch=>ch.id===item.document_id);
    return h("article",{class:"panel study-card pattern-card","data-kind":item.kind},
      h("div",{class:"study-cap"},h("small",{},h("strong",{},labels[item.kind])," · "+item.title+" · 第 "+(item.index+1)+" 段"),
        canOpen?h("a",{href:location},"回原句"):h("small",{},"本章未下载")),
      quizMode&&h("div",{class:"recall-prompt"},h("strong",{},item.kind==="syntax"?"找主干，再说明修饰关系":item.kind==="grammar"?"补全句型，说说它的作用":"回想这里的表达和语气"),
        h("p",{lang:"ja"},exercise(item))),
      answer,form,h("div",{class:"actions"},quizMode&&flip,master,!quizMode&&same,!quizMode&&edit,!quizMode&&remove));
  }
  function render(){
    if(!context.active())return;
    const marks=hub.allMarks().filter(languageMark);
    const data=notebookRows(marks,view,docId);
    const totals=new Map();
    for(const m of marks)if(!docId||m.document_id===docId)totals.set(m.label,(totals.get(m.label)||0)+1);
    quiz.disabled=!data.length&&!view.quiz;
    quiz.textContent=view.quiz?"结束自测":"原句自测";
    quiz.setAttribute("aria-pressed",String(Boolean(view.quiz)));
    filters.forEach((f,i)=>f.setAttribute("aria-pressed",String(choices[i][0]===(view.category||""))));
    header.textContent=data.length+" 条"+(hub.waiting?" · "+hub.waiting+" 待同步":hub.offline?" · 本机":"");
    more.hidden=view.limit>=data.length;
    if(editing)return;
    if(!data.length){
      const filtered=marks.some(m=>!docId||m.document_id===docId);
      list.replaceChildren(filtered?empty("没有符合条件的标注","切换学习状态或修改关键词。",clear):
        empty("从一句读不懂的日文开始","长按原文，选「记语法」「记用法」或「记句法」。以后可以遮住表达，用读过的例句自测。",linkButton("回书架","#/books","primary")));
      return;
    }
    list.replaceChildren(...data.slice(0,view.limit).map(m=>card(m,totals.get(m.label))));
  }
  search.addEventListener("input",()=>{view.query=search.value;reset();});
  picker.addEventListener("change",()=>{view.state=picker.value;reset();});
  hub.observe(render,signal);
  render();
  hub.sync(true);
}
