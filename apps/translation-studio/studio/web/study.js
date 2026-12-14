import {h, input, button, feedback, select, pageTitle, loading, pager, empty, linkButton} from "./ui.js";
import {wordItem,grammarItem} from "./mastery.js";
import {feedbackControls} from "./mastery-ui.js";
import {saveJSON} from "./client.js";
import {preference,remember} from "./reader-options.js";
import {examURL,focusWords,points,recall} from "./reading-focus.js";

export function studyLink(item) {
  return item.stale ? null : "#/read/" + item.document_id + "/" + item.index + "/" + item.revision_id;
}

export async function entries(api, params) {
  const out = [], seen = new Set(), query = new URLSearchParams(params);
  let total;
  do {
    query.set("offset", String(out.length));
    query.set("limit", "100");
    const data = await api("study?" + query);
    total ??= data.total;
    for (const item of data.items) {
      if (seen.has(item.id)) throw Error("学习本已变化，请重新导出。");
      seen.add(item.id);
      out.push(item);
    }
    if (data.total !== total || (!data.items.length && out.length < total)) throw Error("学习本已变化，请重新导出。");
  } while (out.length < total);
  return out;
}

export const localVoice = voices => voices.find(v => v.localService && /^ja(?:-|$)/i.test(v.lang));
export function listen(text, label) {
  const synth = window.speechSynthesis;
  const voice = synth && localVoice(synth.getVoices());
  if (!voice) return null;
  return button("听读", () => {
    synth.cancel();
    const phrase = new SpeechSynthesisUtterance(text);
    phrase.voice = voice;
    phrase.lang = voice.lang;
    phrase.rate = .88;
    synth.speak(phrase);
  }, "quiet-button study-action", {"aria-label":label});
}

function credits(data) {
  if (!data?.source) return null;
  const ref = (text, href) => h("a", {href, target:"_blank", rel:"noreferrer noopener"}, text);
  return h("small", {class:"study-credit"}, ref(data.source, data.source_url), " · ", ref("CC BY-SA 4.0",data.license_url));
}

function term(token) {
  return h("div", {class:"study-term"}, h("strong",{lang:"ja"},token.lemma),
    h("span",{lang:"ja"},token.reading),h("small",{},token.pos),
    token.lemma!==token.text && h("small",{}, "文中 · ",h("span",{lang:"ja"},token.text)));
}

function operation(context, control, fn) {
  if (control.disabled) return;
  control.disabled=true;
  return context.perform(async()=>{
    try { await fn(); } finally { control.disabled=false; }
  });
}

async function remove(context, card) {
  await context.api("study/"+card.id+"/remove",{method:"POST",body:{expected_seq:card.seq}});
}

const FOCUS_KEY="translation-studio.study-focus";
const levels=[["bridge","N3 → N2"],["review","N3 巩固"],["all","全部词条"]];
const focus=()=>preference(FOCUS_KEY,"bridge");
function modePicker(update) {
  const choice=select(levels,focus(),{"aria-label":"精读重点"});
  choice.addEventListener("change",()=>{remember(FOCUS_KEY,choice.value);update(choice.value);});
  return choice;
}

export function examLink(token) {
  const url=examURL(token);
  if(!url) return null;
  return h("a",{href:url,class:"exam-link",target:"_blank",rel:"noopener noreferrer",
    title:"原形出现在词汇题选项中，不代表正确答案或官方词级"},
    "N2 真题选项 · "+token.exam.paper+" 第 "+token.exam.number+" 题 ↗");
}

function languagePanel(context,source,data,line,offline=false) {
  const {mastery}=context;
  function entry(token) {
    const item=line(token);
    if (mastery) item.querySelector("div").append(feedbackControls(context,wordItem(token)));
    return item;
  }
  const body=h("div",{class:"focus-body"});
  function draw(mode) {
    const hints=points(source,mode,mastery);
    const {main,rest}=focusWords(data.tokens,mode,mastery);
    const sections=[];
    if(hints.length) {
      sections.push(h("h3",{},"句型与语气"));
      for(const hint of hints) {
        const before=source.slice(0,hint.start), after=source.slice(hint.start+hint.match.length);
        const exercise=h("details",{class:"focus-recall"},h("summary",{},"回想接续，再看原句"),
          h("strong",{lang:"ja"},hint.form),h("p",{lang:"ja"},before,h("mark",{},hint.match),after),
          h("small",{},hint.contrast));
        sections.push(h("section",{class:"focus-point"},
          h("small",{},hint.label+" · "+hint.meaning),h("p",{lang:"ja"},before.slice(-22),"〔　　　〕",after.slice(0,22)),
          exercise,feedbackControls(context,grammarItem(hint))));
      }
    }
    if(main.length) sections.push(h("h3",{},mode==="all"?"全部词条":"本段重点 · "+main.length),
      h("ul",{class:"study-terms"},main.map(entry)));
    if(rest.length) sections.push(h("details",{class:"focus-more"},
      h("summary",{},"其余词条 · "+rest.length+" 个"),h("ul",{class:"study-terms"},rest.map(entry))));
    if(!data.tokens.length) sections.push(h("small",{class:"quiet"},offline?
      "本段还没保存词条。联网打开原文并点一次精读，即可保存本段词条。":"本段暂无可用词条。"));
    if(!hints.length && !main.length) sections.unshift(h("p",{class:"focus-question"},
      "这段不用逐词过。点正文里拿不准的词就能查。"));
    if([...main,...rest].some(t=>t.exam)) sections.push(h("small",{class:"quiet"},"真题标记表示原形出现在选项里，不代表正确答案或官方词级。"));
    body.replaceChildren(...sections);
  }
  const picker=modePicker(draw);
  let last="";
  function refresh() {
    const signature=JSON.stringify([...data.tokens.map(t=>mastery?.get(wordItem(t))),
      ...points(source,"all").map(h=>mastery?.get(grammarItem(h)))]);
    if (signature!==last) {
      last=signature;
      const more=body.querySelector("details.focus-more")?.open;
      draw(picker.value);
      const next=body.querySelector("details.focus-more");
      if (more && next) next.open=true;
    }
  }
  refresh();
  const stop=mastery?.subscribe(()=>{
    if (body.isConnected===false) stop();
    else refresh();
  },context.signal);
  return h("div",{class:"study-focus"},h("div",{class:"study-cap"},h("strong",{},"精读重点"),picker),
    body,mastery&&h("div",{class:"mastery-hint"},"太简单就点「已掌握」，以后全库隐藏。 ",
      h("a",{href:"#/mastery"},"管理学习偏好")),credits(data));
}

function readOnlyLine(token) {
  return h("li",{},h("div",{},term(token),h("span",{class:"study-gloss"},token.meaning || "暂无释义"),
    examLink(token)),listen(token.lemma,"听读 "+token.lemma));
}

function offlinePanel(context,doc,segment) {
  const box=h("section",{class:"study-detail",hidden:true});
  const toggle=button("精读",()=>{
    box.hidden=!box.hidden;
    if(context.view) context.view.expandedStudy=box.hidden?null:segment.index;
    toggle.setAttribute("aria-expanded",String(!box.hidden));
    toggle.textContent=box.hidden?"精读":"收起精读";
    if(box.hidden) return;
    const data=doc.explanations?.[segment.index] || {tokens:[]};
    box.replaceChildren(h("div",{class:"study-cap"},"离线精读",listen(segment.source,"听读本段")),
      languagePanel(context,segment.source,data,readOnlyLine,true));
  },"quiet-button study-action",{"aria-expanded":"false","aria-label":"离线精读第 "+(segment.index+1)+" 段"});
  if (context.view?.expandedStudy===segment.index) toggle.click();
  return h("div",{class:"study-actions"},toggle,box);
}

export function studyActions(context, doc, segment) {
  if (doc.offline) return offlinePanel(context,doc,segment);
  const route="documents/"+doc.id;
  const request={revision_id:doc.revision_id,version_id:doc.version_id,index:segment.index};
  const save = extra => context.api(route+"/study",{method:"POST",body:{...request,...extra}});
  const box = h("section",{class:"study-detail",hidden:true,id:"study-"+segment.index});
  const status=h("span",{class:"study-saved",role:"status"});
  const bookmark=button("",()=>operation(context,bookmark,async()=>{
    if(segment.bookmark) {
      if(segment.bookmark.note && !window.confirm("移除书签也会移除这段笔记，确定移除吗？"))return;
      await remove(context,segment.bookmark);
      segment.bookmark=null;
    } else segment.bookmark=await save({});
    renderBookmark();
    if(ready)renderNotes();
  }),"quiet-button study-action");
  function renderBookmark(){
    bookmark.textContent=segment.bookmark?"已标记":"书签";
    bookmark.setAttribute("aria-pressed",String(Boolean(segment.bookmark)));
    bookmark.setAttribute("aria-label",(segment.bookmark?"移除":"添加")+"第 "+(segment.index+1)+" 段书签");
  }
  renderBookmark();
  const notes=h("div",{class:"study-edit"});
  function renderNotes(){
    const note=h("textarea",{rows:2, maxlength:2000,"aria-label":"段落笔记",placeholder:"记下这句的用法或疑问…"});
    note.value=segment.bookmark?.note||"";
    const submit=button("保存笔记",()=>operation(context,submit,async()=>{
      const card=segment.bookmark, submitted=note.value;
      if(!card&&!note.value.trim())return;
      segment.bookmark=card ? await context.api("study/"+card.id,{method:"PATCH",body:{note:note.value,expected_seq:card.seq}})
        : await save({note:note.value});
      renderBookmark();status.textContent=note.value===submitted?"已保存到学习本":"还有新的修改未保存";
    }),"secondary");
    note.addEventListener("input",()=>{status.textContent="";});
    notes.replaceChildren(note,h("div",{class:"actions"},submit,status));
  }
  function tokenLine(token) {
    const add=button("",()=>operation(context,add,async()=>{
      if(token.saved){
        if(token.saved.note&&!window.confirm("这条生词有笔记，确定移除吗？"))return;
        await remove(context,token.saved);
        token.saved=null;
      } else token.saved=await save({word:token.text});
      paint();
    }),"quiet-button study-action");
    function paint(){
      add.textContent=token.saved?"已收藏":"收生词";
      add.setAttribute("aria-pressed",String(Boolean(token.saved)));
      add.setAttribute("aria-label",(token.saved?"移除生词 ":"收藏生词 ")+token.lemma);
    }
    paint();
    return h("li",{},h("div",{},term(token),h("span",{class:"study-gloss"},token.meaning||"暂无释义"),examLink(token)),
      h("div",{class:"actions"},listen(token.lemma,"听读 "+token.lemma),add));
  }
  let ready=false;
  const toggle=button("精读",async()=>{
    box.hidden=!box.hidden;
    if(context.view) context.view.expandedStudy=box.hidden?null:segment.index;
    toggle.setAttribute("aria-expanded",String(!box.hidden));
    toggle.textContent=box.hidden?"精读":"收起精读";
    if(box.hidden||ready)return;
    const result=h("div",{},loading());
    renderNotes();
    box.replaceChildren(h("div",{class:"study-cap"},h("strong",{},"第 "+(segment.index+1)+" 段 · 精读"),
      h("div",{class:"actions"},listen(segment.source,"听读本段"),h("a",{href:"#/study/"+doc.id},"本篇学习本"))),result,
      h("details",{class:"focus-more"},h("summary",{},"段落笔记"),notes));
    ready=true;
    try{
      const data=await context.api(route+"/lookup?"+new URLSearchParams({revision_id:doc.revision_id,index:segment.index}));
      if(!context.active())return;
      if (data.offline) {
        result.replaceChildren(languagePanel(context,segment.source,data,readOnlyLine,true));
      } else result.replaceChildren(languagePanel(context,segment.source,data,tokenLine));
    }catch(error){
      if(!context.active())return;
      ready=false;result.replaceChildren(feedback(error.message,"error"));
    }
  },"quiet-button study-action",{"aria-label":"精读第 "+(segment.index+1)+" 段","aria-controls":box.id,"aria-expanded":"false"});
  if (context.view?.expandedStudy===segment.index) toggle.click();
  return h("div",{class:"study-actions"},bookmark,toggle,box);
}

export async function showStudy(context, documentId) {
  const view=context.view || {};
  const search=input({type:"search",value:view.search || "",maxlength:500,placeholder:"搜单词、读音、例句或笔记","aria-label":"搜索学习本"});
  const kind=select([["","全部内容"],["word","生词"],["n2","N2 真题词条"],["bookmark","书签与例句"]],view.kind || "",{"aria-label":"内容类型"});
  const state=select([["","全部状态"],["learning","学习中"],["mastered","已掌握"]],view.state ?? "learning",{"aria-label":"掌握状态"});
  const list=h("div",{class:"study-list"},loading()), count=h("span",{class:"quiet",role:"status"});
  let page=view.offset || 0, generation=0, timer, quiz=view.quiz || false, current=[];
  const size=12;
  const params=()=>new URLSearchParams({search:search.value.trim(),kind:kind.value,filter:state.value,document_id:documentId||""});
  const exportButton=button("导出当前筛选",()=>operation(context,exportButton,async()=>{
    const items=await entries(context.api,params());
    if(context.active())saveJSON({schema_version:1,items},"学习本.json");
  }));
  const mode=button(quiz?"结束自测":"开始自测",()=>{
    quiz=!quiz; view.quiz=quiz; mode.textContent=quiz?"结束自测":"开始自测";
    mode.setAttribute("aria-pressed",String(quiz));
    if(quiz && state.value!=="learning") {
      state.value="learning";
      load(0);
    } else render();
  },"primary",{"aria-pressed":String(quiz)});
  const guidance=h("div",{class:"study-cap focus-guide"},h("span",{},"精读重点"),modePicker(()=>render()),
    context.hosted && h("div",{class:"actions"},
      h("a",{target:"_blank",rel:"noopener noreferrer",href:"/jlpt/?level=N3#drill/weak"},"N3 薄弱项"),h("a",{target:"_blank",rel:"noopener noreferrer",href:"/jlpt/?level=N2&section=vocabulary#practice"},"N2 词汇"),
      h("a",{target:"_blank",rel:"noopener noreferrer",href:"/jlpt/?level=N2&section=grammar#practice"},"N2 语法")));
  context.root.replaceChildren(pageTitle(documentId?"本篇学习本":"学习本","回看日文原句，先回想读音和意思，再揭晓答案。",
      [...(documentId?[linkButton("返回阅读","#/read/"+documentId)]:[]),linkButton("学习偏好","#/mastery"),exportButton,mode]),
    guidance,h("div",{class:"study-filters"},search,kind,state),count,list);
  function card(item){
    const link=studyLink(item), target=link ? h("a",{href:link},"回到第 "+(item.index+1)+" 段") : h("span",{},"原文已更新");
    const prompt=recall(item.source,item.token,focus(),context.mastery);
    const answer=h("div",{class:"study-answer",hidden:quiz},
      quiz && prompt.answer && h("p",{lang:"ja"},item.source),
      prompt.hint && h("div",{},h("strong",{},prompt.hint.form),h("p",{},prompt.hint.meaning),h("small",{},prompt.hint.contrast),
        feedbackControls(context,grammarItem(prompt.hint),render)),
      item.token&&examLink(item.token),
      item.token&&term(item.token),item.token&&h("p",{},item.token.meaning||"暂无释义"),
      h("p",{lang:"zh-Hans"},item.translation||"收藏时暂无译文"),
      item.translation_changed&&h("small",{class:"quiet"},"译文已更新，可回原文查看新版。"),
      item.note&&h("p",{class:"study-note"},item.note),credits(item.credit));
    const reveal=button("看答案",()=>{answer.hidden=!answer.hidden;reveal.textContent=answer.hidden?"看答案":"隐藏答案";reveal.setAttribute("aria-expanded",String(!answer.hidden));},
      "secondary",{"aria-expanded":"false"});
    const master=item.token && context.mastery ?
      feedbackControls(context,wordItem(item.token),()=>load(page),quiz) :
      button(item.mastered?"再学一次":"已掌握",()=>operation(context,master,async()=>{
        await context.api("study/"+item.id,{method:"PATCH",body:{expected_seq:item.seq,mastered:!item.mastered}});
        await load(page);
      }),"secondary");
    const edit=h("div",{hidden:true,class:"study-edit"});
    const note=h("textarea",{rows:3,maxlength:2000,"aria-label":"修改笔记"});
    note.value=item.note;
    const save=button("保存修改",()=>operation(context,save,async()=>{
      await context.api("study/"+item.id,{method:"PATCH",body:{expected_seq:item.seq,note:note.value}});
      await load(page);
    }),"primary");
    edit.append(note,save);
    const del=button("移除",()=>operation(context,del,async()=>{
      if(!window.confirm("确定从学习本移除这条记录及其笔记吗？"))return;
      await remove(context,item); await load(page);
    }),"quiet-button");
    return h("article",{class:"panel study-card"},h("div",{class:"study-cap"},h("small",{},item.title),target),
      !quiz&&item.token&&h("h2",{lang:"ja"},item.token.text),
      quiz&&h("strong",{},item.token?"还原词形，回想原形与读音":prompt.answer?"补出句型，说说人物的语气":"试着用中文复述这句"),
      h("p",{lang:"ja"},quiz?prompt.question:item.source),
      answer,edit,h("div",{class:"actions"},quiz&&reveal,listen(item.word||item.source,"听读例句或生词"),master,
        !quiz&&button("编辑笔记",()=>{edit.hidden=!edit.hidden;if(!edit.hidden)note.focus();},"quiet-button"),!quiz&&del),
      item.mastered && h("small",{class:"quiet"},"已掌握"));
  }
  function render(){
    if(!current.length){
      list.replaceChildren(empty("没有匹配的记录","读小说时，点段落下的「书签」保存例句，或从「精读」收藏生词。",linkButton("去作品库","#/library")));
      return;
    }
    const navigation=pager(page,size,total,next=>load(next,true));
    const visible=current.filter(item=>{
      if(!item.token || (!quiz && state.value!=="learning")) return true;
      return (context.mastery?.get(wordItem(item.token)) || (item.mastered?"known":"normal"))!=="known";
    });
    list.replaceChildren(...visible.map(card),...[navigation].filter(Boolean));
    if(!visible.length) list.append(feedback("这页的词都已掌握。"));
  }
  let total=0;
  async function load(offset,scroll=false){
    Object.assign(view,{search:search.value,kind:kind.value,state:state.value,offset});
    const ticket=++generation,query=params();
    query.set("offset",offset);query.set("limit",size);
    try{
      const data=await context.api("study?"+query);
      if(!context.active()||ticket!==generation)return;
      if(!data.items.length&&offset)return load(Math.max(0,offset-size));
      current=data.items;total=data.total;page=offset;
      count.textContent=total+" 条记录";
      mode.disabled=exportButton.disabled=!total;
      render();
      if(scroll)count.scrollIntoView({block:"center"});
    }catch(error){
      if(context.active()&&ticket===generation)list.replaceChildren(feedback(error.message,"error"),button("重试",()=>load(offset)));
    }
  }
  search.addEventListener("input",()=>{clearTimeout(timer);++generation;timer=setTimeout(()=>load(0),220);});
  for(const control of [kind,state])control.addEventListener("change",()=>{
    if(quiz && state.value!=="learning") {
      view.quiz=quiz=false;
      mode.textContent="开始自测";
      mode.setAttribute("aria-pressed","false");
    }
    clearTimeout(timer);
    load(0);
  });
  context.signal.addEventListener("abort",()=>clearTimeout(timer),{once:true});
  await load(page);
}
