import {openBooks} from "./device-books.js";
import {progressQueue} from "./offline-progress.js";
import {readingProgress} from "./state.js";
import {button,empty,feedback,h,input,linkButton,pageTitle} from "./ui.js";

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

export async function startDevice(mode, credential, api, notify) {
  try {
    const storage = localStorage;
    const books = await openBooks(mode,credential);
    const queue = progressQueue(books,api,notify,storage);
    return {books,queue,shell,async signOut(){
      try { queue.close(); await books.clear(); }
      finally { books.close(); }
    }};
  } catch { return null; }
}

export async function showOffline(context, fallback=false) {
  const {device,root,perform,refresh} = context;
  const title = pageTitle("离线书架","最近阅读自动保留 8 篇，还可固定 20 篇。退出登录会清空本机副本。");
  if (!device) {
    root.replaceChildren(title,feedback("此浏览器或登录方式无法使用本机书架。请允许站点存储，联网后重新登录。"));
    return;
  }
  const {books,queue} = device;
  const rows = await books.list();
  if (!context.active()) return;
  const pinned = rows.filter(row=>row.pinned).length;
  const search = input({type:"search",placeholder:"搜索书名或作者","aria-label":"搜索本机作品"});
  const results = h("div",{class:"device-list"});
  const sync = h("small",{class:"quiet",role:"status"});
  const remove = row => perform(async()=>{
    if (!confirm("移除《"+row.title+"》的本机副本和待同步进度？云端作品不受影响。")) return;
    await books.remove(row.id);
    queue.remove(row.id);
    refresh();
  });
  function draw() {
    const q = search.value.trim().toLowerCase();
    const shown = rows.filter(row=>[row.title,row.title_zh,row.creator_name].join(" ").toLowerCase().includes(q));
    results.replaceChildren(...shown.map(row=>{
      const label = row.pinned?"取消固定":"固定";
      const pending = queue.pending(row.id);
      return h("article",{class:"device-work"},
        h("a",{class:"device-open",href:"#/offline/"+row.id},
          h("small",{},row.pinned?"已固定":"最近阅读"," · ",row.version_id?"日中对照":"日文原文"),
          h("strong",{},row.title),h("small",{},row.creator_name," · ",readingProgress(row),pending?" · 进度待同步":"")),
        h("div",{class:"actions"},
          button(label,()=>perform(async()=>{await books.pin(row.id,!row.pinned);refresh();}),"secondary"),
          button("移除",()=>remove(row),"quiet-button")));
    }));
    if (!shown.length) results.append(rows.length ? feedback("没有符合条件的本机作品。") :
      empty("还没有离线作品","联网时打开一篇作品，看到「可离线阅读」后即可断网阅读。",
        linkButton("前往作品库","#/library")));
  }
  search.addEventListener("input",draw);
  const clear = button("清空本机副本",()=>perform(async()=>{
    if (!confirm("清空本机所有作品和待同步进度？云端作品不受影响。")) return;
    await books.clear();
    queue.clear();
    refresh();
  }),"quiet-button");
  root.replaceChildren(title);
  if (fallback || context.disconnected) root.append(h("div",{class:"device-controls"},
    "网络暂不可用，正在使用本机书架。",button("重新连接",()=>location.reload())));
  root.append(h("div",{class:"device-controls"},h("strong",{},"共 "+rows.length+" 篇 · 已固定 "+pinned+" 篇"),
    rows.length>0 && clear),search,results,sync);
  draw();
  queue.onSync(draw,context.signal);
  sync.textContent = await device.shell ?
    "仅在当前浏览器和登录会话中可用。自动读音保留已加载的页面，浏览器可能在空间不足时回收缓存。" :
    "页面资源尚未保存，断网时可能不能重新打开，请联网刷新。";
}
