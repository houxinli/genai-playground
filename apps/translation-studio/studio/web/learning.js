import {h,button,linkButton,select,empty} from "./ui.js";
import {labels} from "./language-marks.js";
import {annotated,quoteRange} from "./study-ruby.js";
import {makeQuestion,planRound} from "./drills.js";
import {setKnown} from "./auto-point.js";
import {external,practiceLinks} from "./jlpt-links.js";
import {notebookTabs} from "./patterns.js";

const kinds={word:"单词",...labels};
function answer(item,context) {
  const word=item.kind==="word";
  return h("div",{class:"flip-answer"},
    word?h("div",{class:"flip-heading"},h("ruby",{lang:"ja"},item.token.lemma,
      h("rt",{},item.token.reading)),item.token.pos&&h("small",{},item.token.pos)):
      h("strong",{class:"flip-heading",lang:"ja"},item.label===item.quote?annotated(item,{text:item.quote,start:quoteRange(item)[0]}):item.label||item.quote),
    h("p",{class:"flip-context"},annotated(item,{highlight:word?null:quoteRange(item)})),
    h("p",{class:"flip-explain"},word?item.token.meaning||"回原句核对语境义":item.explanation||"试着说出这句话的主干和语气。"),
    item.note&&h("p",{class:"study-note"},item.note),
    item.translation&&h("p",{class:"flip-meaning"},item.translation),
    practiceLinks(context,item),
    item.credit?.source && h("small",{},item.credit.source),
    h("a",{class:"pattern-link",href:"#/review/"+item.document_id+"/"+item.index+"/"+item.revision_id},"回原句 · 不改变阅读进度"));
}

export async function showLearning(context) {
  const {root,practice,view,signal,hub}=context;
  const container=h("section",{class:"learning-room"});
  const pause=h("small",{class:"quiet",role:"status"});
  root.replaceChildren(h("div",{class:"learn-heading"},h("h1",{},"学习"),pause),notebookTabs(null,null),container);
  await Promise.all([practice.ready,hub.ready]);
  if(!context.active())return;
  let round=view.round||null;
  let totalItems=[],stats={};
  const choose=select([["","全部类型"],...Object.entries(kinds)],view.category||"",{"aria-label":"练习内容"});
  choose.addEventListener("change",()=>{view.category=choose.value;home();});
  function syncStatus(){
    const count=practice.waiting+hub.waiting;
    pause.textContent=(hub.offline?"离线复习":"阅读积累")+(count?" · "+count+" 条待同步":"");
  }
  function refresh(){
    if(!context.active())return;
    syncStatus();
    if(!round)home();
  }
  function home(){
    round=view.round=null;
    totalItems=practice.items();stats=practice.reviews();
    const pool=totalItems.filter(item=>!view.category||view.category===item.kind);
    const get=filter=>planRound(pool,stats,filter,Date.now(),practice.topics);
    const due=get("due"),wrong=get("wrong"),all=get("all");
    const scope=due.length?due:all;
    const quiz=all.filter(item=>makeQuestion(item,totalItems));
    const start=(items,mode)=>{
      if(!items.length)return;
      round=view.round={ids:items.slice(0,10).map(m=>m.id),mode,at:0,correct:0,missed:[]};
      round.cards=items.slice(0,10);
      run();
    };
    const selected=practice.topics.filter(c=>c.wrong+c.unsure>0)
      .sort((a,b)=>b.wrong+b.unsure-a.wrong-a.unsure).slice(0,3);
    const intro=h("div",{class:"lesson-overview"},
      h("div",{class:"learn-row"},h("strong",{},due.length?"今天待复习":"自由练习"),choose),
      h("div",{class:"learn-number"},h("strong",{},String(due.length||all.length)),due.length?" 张到期或新卡":" 张学习卡"),
      h("p",{},"每轮最多 10 张，先复习错题和不确定的内容。"),
      h("div",{class:"study-launch"},
        button("翻闪卡",()=>start(scope,"card"),"primary",{disabled:!scope.length}),
        button("做题 · "+quiz.length,()=>start(quiz,"quiz"),"secondary",{disabled:!quiz.length})),
      h("div",{class:"learn-row"},
        button("错题回练 · "+wrong.length,()=>start(wrong,"wrong"),"quiet-button",{disabled:!wrong.length}),
        button("全部练习 · "+all.length,()=>start(all,"card"),"quiet-button",{disabled:!all.length})));
    const exam=context.hosted&&h("section",{class:"exam-bridge"},
      h("h2",{},"JLPT 自习室"),
      selected.length>0&&h("p",{class:"quiet"},"根据 N3 最近的错题和不确定题"),
      h("div",{class:"review-refs"},selected.map(c=>external(c.name+" · "+(c.wrong+c.unsure)+" 题",
        "/jlpt/?level=N3#drill/concept/"+encodeURIComponent(c.name)))),
      h("div",{class:"exam-grid"},[
        ["N3 薄弱项","N3#drill/weak"],["N3 回忆卡","N3#cards"],["N2 语法","N2&section=grammar#practice"],
        ["N2 词汇","N2&section=vocabulary#practice"],["N2 错题","N2#review"],["N3 考点地图","N3#map"]]
        .map(([text,url])=>external(text,"/jlpt/?level="+url))),
      h("small",{},"原句题只计入这里的练习。真题进度留在自习室。"));
    const info=h("details",{class:"study-plan"},h("summary",{},"收录与复习规则"),
      h("p",{},"点原文中的下划线，看解释时自动收录。标为已掌握后，不再主动提醒。可以在分类页点「再学一次」恢复。"),
      h("p",{},"没记住的 10 分钟后再练，模糊的 4 小时后复习。连续记住后间隔为 1、3、7、14、30 天。答题时按书中原句和收录的读音核对。资料不足的内容只出闪卡。"));
    container.replaceChildren(...[intro,!scope.length&&empty("从阅读开始","点开一个带下划线的表达，就能在这里复习。",linkButton("去书架","#/books","primary")),info,exam].filter(Boolean));
  }
  function run(){
    if(!context.active()||!round)return;
    const session=round;
    if(session.at>=session.cards.length){
      const count=session.cards.length;
      const repeat=button("再练错题",()=>{
        session.cards=session.missed;session.at=0;session.correct=0;session.missed=[];run();
      },"secondary");
      container.replaceChildren(h("section",{class:"lesson-overview"},h("h2",{},"本轮完成"),
        h("p",{},"共 "+count+" 张 · "+session.correct+" 张已记住 · "+session.missed.length+" 张待巩固"),
        h("div",{class:"actions"},session.missed.length>0&&repeat,button("回学习页",home,"primary"),linkButton("继续阅读","#/books"))));
      return;
    }
    const item=session.cards[session.at];
    const q=session.mode==="card"?null:makeQuestion(item,practice.items());
    const result=h("div",{class:"flip-back",hidden:true});
    const actions=h("div",{class:"grade-row"});
    const front=h("div",{class:"flip-front"});
    let done=false,waiting=false;
    const message=h("small",{role:"status"});
    const progress=h("progress",{value:session.at+1,max:session.cards.length});
    const top=h("div",{class:"learn-row"},h("strong",{},(q?(item.kind==="word"?"读音题":"原句题"):"闪卡")+" · "+kinds[item.kind]+"　"+(session.at+1)+" / "+session.cards.length),button("结束",home,"quiet-button"));
    const card=h("article",{class:"flip-card"},top,progress,h("small",{class:"quiet"},item.title),front,result,message,actions);
    function next(){session.at++;run();}
    async function grade(rating,immediate){
      if(waiting||done)return;
      waiting=true;
      try{
        if(rating==="master" && item.kind!=="word")await setKnown(hub,item,true);
        else await practice.rate(item,rating,q?"quiz":"card");
        done=true;
        if(rating==="again"||rating==="unsure")session.missed.push(item);else session.correct++;
        if(!context.active()||session!==round)return;
        if(immediate)next();
        else actions.replaceChildren(button("下一张",next,"primary"));
      }catch(error){message.textContent=error.message;}
      finally{waiting=false;}
    }
    function reveal(){
      result.hidden=false;
      result.replaceChildren(answer(item,context));
    }
    if(q){
      const options=h("div",{class:"choice-grid"});
      const buttons=q.options.map((value,i)=>button(value,async()=>{
        if(done||waiting)return;
        for(const [idx,b] of buttons.entries()){
          b.disabled=true;
          if(q.options[idx]===q.answer)b.classList.add("option-correct");
          else if(idx===i)b.classList.add("option-wrong");
        }
        reveal();
        message.textContent=value===q.answer?"答对了":"原文答案是「"+q.answer+"」，已列入错题。";
        await grade(value===q.answer?"good":"again",false);
        if(!done)buttons.forEach(b=>b.disabled=false);
      },"secondary",{lang:"ja"}));
      options.append(...buttons);
      front.append(h("p",{},q.title),h("p",{lang:"ja",class:"flip-prompt"},q.prompt),options);
    }else{
      const text=item.kind==="word"?item.token.lemma:item.kind==="syntax"?item.source:item.quote;
      front.append(h("p",{},item.kind==="word"?"回想读音和语境义":item.kind==="syntax"?"找出主干和修饰关系":"回想表达的接续与语气"),
        h("p",{class:"flip-prompt",lang:"ja"},text));
      const flip=button("翻面看答案",()=>{
        reveal();
        actions.replaceChildren(...[["again","没记住"],["unsure","模糊"],["good","记住了"],["master","已掌握"]].map(([key,name])=>
          button(name,()=>grade(key,true),key==="good"?"primary":"secondary")));
      },"primary");
      actions.append(flip);
    }
    container.replaceChildren(card);
    card.scrollIntoView?.({block:"start"});
  }
  if(round)run();else home();
  syncStatus();
  hub.observe(refresh,signal);
  practice.subscribe(refresh,signal);
  await context.wordbook?.sync();
  await hub.sync(true);
  await practice.sync(true);
  refresh();
}
