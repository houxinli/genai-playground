import {button,h} from "./ui.js";
import {makeCapture,changed,labels} from "./language-marks.js";
import {concept,masteredForms,normalizeForm} from "./discovery.js";
import {captureRuby,annotated} from "./study-ruby.js";
import {practiceLinks} from "./jlpt-links.js";

export async function setKnown(hub,item,mastered) {
  const key=concept(item);
  const matches=hub.allMarks().filter(m=>concept(m)===key);
  for(const m of matches.length?matches:[item]){
    if(Boolean(m.mastered)!==mastered)await hub.edit(changed({...m,automatic:false},{mastered}));
  }
}

export async function rememberPoint(context,doc,view,cue){
  await context.hub.ready;
  const all=context.hub.allMarks();
  if(masteredForms(all).has(normalizeForm(cue.label)))return null;
  const row=await makeCapture(doc,view.segment,cue,cue.kind,{
    exact:true,label:cue.label,concept:cue.label
  });
  const found=context.hub.allMarks().find(m=>m.id===row.id);
  if(found)return {item:found,created:false};
  const item={...row,automatic:true,ruby:captureRuby(view),
    explanation:[cue.reading,cue.meaning,cue.contrast].filter(Boolean).join("\n")};
  await context.hub.edit(item);
  return {item,created:true};
}

export function revealPoint(context,doc,view,part,cue,panel,close,lookup) {
  const status=h("small",{role:"status"},"正在收录…");
  const master=button("已掌握",()=>context.perform(async()=>{
    master.disabled=true;
    try {
      const result=await save;
      if(!result)return;
      await setKnown(context.hub,result.item,true);
      close();
      context.undo?.("以后不再提示「"+cue.label+"」",()=>setKnown(context.hub,result.item,false));
    }finally{master.disabled=false;}
  }),"secondary");
  const undo=button("撤销收录",()=>context.perform(async()=>{
    const result=await save;
    if(!result?.created)return;
    await context.hub.edit(changed({...result.item,automatic:false},{deleted:true}));
    close();
  }),"quiet-button",{hidden:true});
  const save=rememberPoint(context,doc,view,cue).then(result=>{
    if(!result){close();return null;}
    status.textContent=(result.created?"已加入学习":"已在学习中")+(navigator.onLine===false?" · 待同步":"");
    undo.hidden=!result.created;
    return result;
  }).catch(()=>{status.textContent="未保存，请重新点开重试";master.disabled=true;return null;});
  const ruby=captureRuby(view);
  panel.replaceChildren(...[h("div",{class:"cue-head"},h("strong",{},labels[cue.kind]),h("small",{},cue.tier),
    button("继续阅读",close,"quiet-button")),
    h("div",{class:"cue-title"},cue.label===cue.match?
      annotated({source:view.source,ruby},{text:cue.match,start:cue.start}):h("strong",{lang:"ja"},cue.label)),
    cue.reading&&h("small",{lang:"ja"},cue.reading),
    h("p",{},cue.meaning),h("p",{class:"cue-tip"},cue.contrast),
    practiceLinks(context,cue),
    h("div",{class:"cue-buttons"},status,undo,lookup&&button("查这个词",lookup,"quiet-button"),master)].filter(Boolean));
  part.zh.after(panel);
  panel.scrollIntoView({block:"nearest"});
}
