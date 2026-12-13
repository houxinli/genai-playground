import {button,empty,h,input,linkButton,pageTitle,select} from "./ui.js";

export function feedbackControls(context,item,after=null,conceal=false) {
  const {mastery}=context;
  if (!mastery) return null;
  const current=mastery.get(item) || "normal";
  const promote=current==="focus"?"取消重点":"重点学";
  const known=current==="known"?"重新学习":"已掌握";
  function save(state) {
    return context.perform(async()=>{
      const ok=await mastery.mark(item,state);
      if (!context.active()) return;
      if (mastery.get(item)===state) {
        const label=state==="known"?"已掌握，其他作品中也会隐藏":state==="focus"?"已设为重点，会优先出现":"已恢复普通推荐";
        context.undo?.(item.name+" · "+label+(ok===false?" · 待同步":""),async()=>{
          await mastery.mark(item,current);
          if (context.active()) await after?.();
        });
      }
      if (after) await after();
    });
  }
  return h("div",{class:"feedback-controls"},
    button(known,()=>save(current==="known"?"normal":"known"),"quiet-button",{
      "aria-label":conceal?known:known+" "+item.name,title:current==="known"?"恢复为普通推荐":"太简单了，今后不再推荐"}),
    button(promote,()=>save(current==="focus"?"normal":"focus"),"quiet-button",{
      "aria-label":conceal?promote:promote+" "+item.name,"aria-pressed":String(current==="focus")}));
}

export function showMastery(context) {
  const {mastery,root}=context;
  const view=context.view || {};
  const search=input({type:"search",value:view.search||"",placeholder:"搜原形、读音或句型","aria-label":"搜索学习偏好"});
  const kind=select([["","全部类型"],["word","词汇"],["grammar","语法"]],view.kind||"",{"aria-label":"反馈类型"});
  const state=select([["","全部标记"],["known","已掌握"],["focus","重点学"]],view.state||"",{"aria-label":"反馈状态"});
  const list=h("div",{class:"mastery-list"});
  const count=h("span",{class:"quiet",role:"status"});
  const sync=button("同步",()=>context.perform(()=>mastery.sync()));
  function render() {
    Object.assign(view,{kind:kind.value,state:state.value,search:search.value});
    const needle=search.value.trim().normalize("NFKC").toLowerCase();
    const all=mastery.list();
    const pending=mastery.pending();
    const items=all.filter(row=>(!kind.value||row.kind===kind.value)&&(!state.value||row.state===state.value)&&
      (row.name+" "+row.reading).normalize("NFKC").toLowerCase().includes(needle));
    count.textContent=items.length+" 项"+(pending?" · "+pending+" 项待同步":"");
    const limit=view.limit || 40;
    list.replaceChildren(...items.slice(0,limit).map(row=>h("article",{class:"mastery-row"},
      h("div",{},h("small",{},(row.kind==="word"?"词汇":"语法")+" · "+(row.state==="known"?"已掌握":"重点学")),
        h("strong",{lang:"ja"},row.name), row.reading && h("span",{lang:"ja"},row.reading)),
      feedbackControls(context,row))));
    if (items.length>limit) list.append(button("显示更多",()=>{view.limit=limit+40;render();}));
    if (!items.length) list.append(empty("没有匹配的标记","在精读时点击「已掌握」或「重点学」，之后可以在这里调整。"));
  }
  for (const el of [kind,state,search]) el.addEventListener(el===search?"input":"change",()=>{view.limit=40;render();});
  root.replaceChildren(pageTitle("学习偏好","已掌握的词汇和句型会在所有作品中隐藏。点「重新学习」可恢复。",[
    linkButton("学习本","#/study"),sync]),h("div",{class:"study-filters"},search,kind,state),count,list);
  mastery.subscribe(render,context.signal);
  render();
}
