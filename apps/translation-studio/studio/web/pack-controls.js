import {planSet} from "./pack-download.js";
import {button,h,linkButton,loading,feedback} from "./ui.js";

export function transferStatus(context,offline=false) {
  const slot=h("div",{class:"pack-status",hidden:true});
  const transfers=context.device?.transfers;
  if (!transfers) return slot;
  transfers.subscribe(state=>{
    slot.hidden=!state;
    if (!state) return slot.replaceChildren();
    const finished=!state.active && state.done===state.total && !state.failed;
    const title=state.active?"正在保存":finished?"全文已保存":"保存未完成";
    const labels=h("div",{class:"pack-label"},
      h("strong",{},title+" · "+state.done+" / "+state.total+" 篇"),
      h("small",{},state.name));
    const tools=h("div",{class:"actions"},
      state.active ? button("暂停",transfers.pause,"secondary") : button("收起",transfers.dismiss,"quiet-button"),
      !offline && linkButton("离线书架","#/offline","quiet-button"));
    const bar=h("progress",{max:state.total,value:state.done,"aria-label":"离线保存进度"});
    slot.replaceChildren(labels,tools,bar);
    if (state.message) slot.append(h("small",{role:"status"},state.message));
  },context.signal);
  return slot;
}

export async function offerPack(context,filters,prior=null) {
  const {device,root,signal}=context;
  if (!device?.transfers) {
    context.notify("当前登录方式或浏览器不支持离线保存。请允许站点存储并重新登录。","error");
    return;
  }
  if (device.transfers.status?.active) {
    context.notify("请先暂停正在进行的离线保存。","error");
    return;
  }
  const content=h("div",{class:"stack"},loading());
  const dialog=h("dialog",{class:"dialog pack-dialog","aria-labelledby":"pack-title"},
    h("div",{class:"panel-heading"},h("h2",{id:"pack-title"},"离线保存"),button("取消",()=>dialog.close(),"quiet-button")),
    content);
  dialog.addEventListener("close",()=>dialog.remove(),{once:true});
  root.append(dialog);
  dialog.showModal();
  try {
    const plan=await planSet(context.api,device.books,filters,prior);
    if (!context.active() || !dialog.open) return;
    const {pack,missing,removed}=plan;
    const total=pack.items.length;
    const start=button(missing?"保存到本机":"保存合集",()=>{
      if (!dialog.open || signal?.aborted) return;
      dialog.close();
      device.selected=pack.id;
      context.perform(()=>device.transfers.run(pack,true));
    },"primary");
    const info=[
      h("strong",{class:"pack-name"},pack.name),
      h("div",{class:"pack-summary"},h("strong",{},total+" 篇")," · 包含全部结果页",
        h("p",{}, "本机可复用 "+(total-missing)+" 篇，需下载 "+missing+" 篇。")),
      h("p",{},"保存日文全文和已发布的中文译文，读音保留已加载的页面。合集不占用固定名额。"),
      h("small",{class:"quiet"},"下载时请保持网页打开。可以切换工作台页面，中断后到离线书架继续。退出登录会清空本机副本。"),
    ];
    if (removed) info.push(feedback("本次更新将从合集中移出 "+removed+" 篇。未固定且没有其他引用的副本将从本机移除。"));
    if (missing>=50) info.push(feedback("本次下载篇数较多，建议连接 Wi-Fi。"));
    content.replaceChildren(...info,start);
    if (!await device.shell && dialog.open) {
      content.append(feedback("离线页面尚未就绪。正文可先保存，请联网刷新后再断网。","error"));
    }
  } catch (error) {
    if (context.active() && dialog.open) content.replaceChildren(feedback(error.message,"error"));
  }
}
