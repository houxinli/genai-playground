import {h,button,input,feedback,pager,loading} from "./ui.js";

export function passageSearch(context, doc, jump) {
  const search=input({type:"search",maxlength:100,required:true,placeholder:"搜索日文或中文","aria-label":"全文查找"});
  const results=h("div",{class:"passage-hits","aria-live":"polite"});
  let generation=0;
  async function find(offset){
    const q=search.value.trim(), ticket=++generation;
    if(!q){results.replaceChildren();return;}
    results.replaceChildren(loading());
    try{
      const data=await context.api("documents/"+doc.id+"/find",{method:"POST",body:{
        revision_id:doc.revision_id,version_id:doc.version_id,q,offset
      }});
      if(!context.active()||ticket!==generation)return;
      results.replaceChildren(...[h("small",{},data.total?"匹配 "+data.total+" 段":"未找到匹配的句子"),
        ...data.items.map(row=>button("第 "+(row.index+1)+" 段 · "+row.excerpt,()=>jump(row.index),"quiet-button passage-hit")),
        pager(offset,8,data.total,find)].filter(Boolean));
    }catch(error){
      if(context.active()&&ticket===generation)results.replaceChildren(feedback(error.message,"error"));
    }
  }
  const form=h("form",{class:"passage-form"},search,h("button",{type:"submit",class:"button secondary"},"查找"));
  form.addEventListener("submit",event=>{event.preventDefault();find(0);});
  search.addEventListener("input",()=>{++generation;results.replaceChildren();});
  return h("div",{class:"passage-search"},form,results,!doc.offline&&h("a",{href:"#/study/"+doc.id},"本篇书签和生词"));
}
