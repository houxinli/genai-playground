import {createTransfers,remaining} from "./pack-download.js";
import {offerPack,transferStatus} from "./pack-controls.js";
import {openBooks} from "./device-books.js";
import {progressQueue} from "./offline-progress.js";
import {readingProgress} from "./state.js";
import {button,empty,feedback,h,input,linkButton,pageTitle,select} from "./ui.js";

async function install() {
  if (!globalThis.navigator?.serviceWorker) return false;
  try {
    const registration = navigator.serviceWorker.register("./sw.js",{scope:"./",updateViaCache:"none"});
    if (navigator.serviceWorker.controller) {
      registration.catch(()=>{});
      return true;
    }
    await registration;
    await navigator.serviceWorker.ready;
    return true;
  } catch {
    return Boolean(navigator.serviceWorker.controller);
  }
}

export const shell = Promise.race([install(),new Promise(resolve=>setTimeout(()=>resolve(false),30000))]);

export async function startDevice(mode, credential, api, notify, onError=()=>{}) {
  try {
    const storage = localStorage;
    const books = await openBooks(mode,credential);
    const queue = progressQueue(books,api,notify,storage);
    const transfers=createTransfers(books,api);
    return {books,queue,shell,transfers,async signOut(){
      transfers.close();
      try { queue.close(); await books.clear(); }
      finally { books.close(); }
    }};
  } catch (error) {
    onError(error.name==="Error" ? error.message : "浏览器未能打开本机数据库。请检查站点存储权限和可用空间。");
    return null;
  }
}

export async function showOffline(context, fallback=false) {
  const {device,root,perform}=context;
  const title=pageTitle("离线书架","合集按筛选结果整批保留。另可固定 20 篇，最近阅读自动保留 8 篇。退出登录会清空本机副本。");
  if (!device) {
    root.replaceChildren(title,feedback(context.storageIssue || "离线会话尚未就绪，请联网后重试。","error"),
      button("重新连接",()=>location.reload(),"primary"));
    return;
  }
  const {books,queue,transfers}=device;
  const view=context.view || {};
  if (view.selected!==undefined) device.selected=view.selected;
  const search=input({type:"search",value:view.search||"",placeholder:"搜索书名或作者","aria-label":"搜索本机作品"});
  const results=h("div",{class:"device-list"});
  const choices=h("div",{class:"pack-choices"});
  const count=h("strong");
  const sync=h("small",{class:"quiet",role:"status"});
  let packs=[], rows=[], generation=0, visible=view.visible || 40;

  async function load() {
    const request=++generation;
    const data=await Promise.all([books.list(),books.packs()]);
    if (!context.active() || generation!==request) return;
    [rows,packs]=data;
    draw();
  }

  function remove(row) {
    return perform(async()=>{
      if (!confirm("移除《"+row.title+"》的本机副本和待同步进度？引用它的合集将需要重新下载该篇。云端不受影响。")) return;
      await books.remove(row.id);
      queue.remove(row.id);
      await load();
    });
  }

  function packPanel() {
    const options=[["","全部本机作品 · "+rows.length],...packs.map(pack=>[pack.id,pack.name+" · "+pack.items.length+" 篇"])];
    const selected=packs.find(pack=>pack.id===device.selected);
    const picker=select(options,selected?.id || "",{"aria-label":"切换离线合集"});
    picker.addEventListener("change",()=>{
      context.checkpoint?.();
      device.selected=picker.value;
      search.value="";
      visible=40;
      draw();
    });
    choices.replaceChildren(h("div",{class:"pack-bar"},h("h2",{},"离线合集"),linkButton("去作品库添加","#/library","quiet-button")),picker);
    device.sequence=[];
    if (!selected) {
      choices.append(h("small",{class:"quiet"},packs.length?"选择合集可继续下载、更新或移除。":"在作品库搜索或选择作者、系列、标签，再点「离线保存」。"));
      return rows;
    }
    const byId=new Map(rows.map(row=>[row.id,row]));
    const saved=selected.items.map(item=>byId.get(item.id)).filter(Boolean);
    device.sequence=saved.map(row=>row.id);
    const missing=remaining(selected,rows).length;
    const busy=transfers.status?.active;
    const actions=h("div",{class:"actions"},
      missing>0 && button("继续下载",()=>perform(()=>transfers.run(selected)),"primary",{disabled:busy}),
      button("更新合集",()=>offerPack(context,selected.filters,selected),"secondary",{disabled:busy}),
      button("移除合集",()=>perform(async()=>{
        if (!confirm("移除「"+selected.name+"」？仅该合集使用的本机副本会被删除，其他合集、固定、最近阅读和云端数据不受影响。")) return;
        await books.dropPack(selected.id);
        if (transfers.status?.id===selected.id) transfers.dismiss();
        device.selected="";
        visible=40;
        await load();
      }),"quiet-button",{disabled:busy}));
    choices.append(h("strong",{class:"pack-name"},selected.name),
      h("small",{},saved.length+" / "+selected.items.length+" 篇可读"+(missing?" · "+missing+" 篇缺失或版本不同":" · 已全部保存")),
      actions);
    return saved;
  }

  function draw() {
    if (!context.active()) return;
    Object.assign(view,{search:search.value,selected:device.selected||"",visible});
    const available=packPanel();
    const q=search.value.trim().normalize("NFKC").toLowerCase();
    const shown=available.filter(row=>[row.title,row.title_zh,row.creator_name].join(" ").normalize("NFKC").toLowerCase().includes(q));
    count.textContent="共 "+shown.length+" 篇 · 已固定 "+shown.filter(row=>row.pinned).length+" 篇";
    clear.hidden=!rows.length && !packs.length;
    clear.disabled=Boolean(transfers.status?.active);
    const covered=new Set(packs.flatMap(pack=>pack.items.map(item=>item.id)));
    results.replaceChildren(...shown.slice(0,visible).map(row=>{
      const label=row.pinned?"取消固定":"固定";
      const pending=queue.pending(row.id);
      return h("article",{class:"device-work"},
        h("a",{class:"device-open",href:"#/offline/"+row.id},
          h("small",{},row.pinned?"已固定":covered.has(row.id)?"离线合集":"最近阅读"," · ",row.version_id?"日中对照":"日文原文"),
          h("strong",{},row.title),h("small",{},row.creator_name," · ",readingProgress(row),pending?" · 进度待同步":"")),
        h("div",{class:"actions"},
          button(label,()=>perform(async()=>{await books.pin(row.id,!row.pinned);await load();}),"secondary"),
          button("移除",()=>remove(row),"quiet-button",{disabled:transfers.status?.active})));
    }));
    if (shown.length>visible) results.append(button("显示更多作品",()=>{visible+=40;draw();}));
    if (!shown.length) results.append(packs.length || rows.length ?
      feedback(available.length?"没有符合条件的本机作品。":"此合集暂时没有已下载的作品。") :
      empty("还没有离线作品","联网时打开一篇作品，看到「可离线阅读」后即可断网阅读。",
        linkButton("前往作品库","#/library")));
  }
  search.addEventListener("input",()=>{visible=40;draw();});
  const clear=button("清空本机副本",()=>perform(async()=>{
    if (!confirm("清空本机所有合集、作品和待同步进度？云端作品不受影响。")) return;
    await books.clear(false);
    queue.clear();
    transfers.dismiss();
    device.selected="";
    await load();
  }),"quiet-button",{hidden:true});
  root.replaceChildren(title);
  if (fallback || context.disconnected) root.append(h("div",{class:"device-controls"},
    "网络暂不可用，正在使用本机书架。",button("重新连接",()=>location.reload())));
  if (navigator.standalone || window.matchMedia?.("(display-mode: standalone)").matches) {
    root.append(feedback("主屏幕应用有独立的离线书架。浏览器里保存的作品需要在这里重新下载一次。"));
  }
  root.append(transferStatus(context,true),choices,search,h("div",{class:"device-controls"},count,clear),results,sync);
  queue.onSync(draw,context.signal);
  let last=-1;
  transfers.subscribe(state=>{
    if (!state) return;
    if (!state.active || state.done===0 || state.done-last>=5) {
      last=state.done;
      perform(load);
    }
  },context.signal);
  await load();
  device.shell.then(ready=>{sync.textContent=ready ?
    "仅在当前浏览器和登录会话中可用。自动读音保留已加载的页面，浏览器可能在空间不足时回收缓存。" :
    "页面资源尚未保存，断网时可能不能重新打开，请联网刷新。";});
}
