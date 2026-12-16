import {createTransfers,remaining} from "./pack-download.js";
import {offerPack,transferStatus} from "./pack-controls.js";
import {openBooks} from "./device-books.js";
import {progressQueue} from "./offline-progress.js";
import {bookTile,shelfRows,wholeBooks,recentBooks,recentHistory} from "./book-grid.js";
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

export async function showOffline(context,fallback=false) {
  const {device,root,perform,hub}=context;
  if (!device) {
    const grid=h("div",{class:"book-grid"});
    root.replaceChildren(pageTitle("书架"),feedback(context.storageIssue || "仅在线阅读，本机存储不可用。"),grid);
    await hub.sync();
    const render=()=>{
      if(!context.active())return;
      const items=wholeBooks(hub.index(),[]);
      const featured=recentBooks(items);
      grid.replaceChildren(...shelfRows(items).map(b=>bookTile(b)));
      root.querySelector(".recent-section")?.remove();
      if(featured)grid.before(featured);
    };
    hub.observe(render,context.signal);
    render();
    return;
  }
  const {books,queue,transfers}=device;
  const view=context.view || {};
  const chunk=36;
  let packs=[],rows=[],generation=0,visible=view.visible || chunk;
  let selected=view.selected || "",filter=view.filter || "",manage=false;
  const search=input({type:"search",value:view.search || "",placeholder:"搜书名或作者","aria-label":"搜索书架"});
  const picker=select([],"",{"aria-label":"切换离线合集"});
  const sort=select([],"",{"aria-label":"书架排序"});
  const results=h("div",{class:"book-grid"});
  const more=button("显示更多作品",()=>{visible+=chunk;draw();},"secondary book-more");
  const sync=h("small",{class:"quiet",role:"status"});
  const featured=h("div",{class:"featured-volume"});
  const history=h("details",{class:"shelf-history"},h("summary",{},"最近阅读"));
  const historyList=h("div",{class:"history-list"});
  history.append(historyList);
  const refresh=button("同步",()=>perform(async()=>{
    if(navigator.onLine===false)return context.notify("等待联网，本机进度已保留。");
    await hub.sync();
    if(!hub.partial && !hub.offline)context.notify("已同步最近阅读、进度和标注。");
    else context.notify("还有内容待同步，联网后会继续重试。");
  }),"quiet-button",{"aria-label":"立即同步阅读进度和标注"});
  const count=h("small",{class:"book-count",role:"status"});
  const packInfo=h("div",{class:"pack-choices",hidden:true});
  const filters=[["","全部"],["reading","在读"],["unread","未读"],["finished","读完"],["saved","已下载"]];
  const tabs=filters.map(([key,label])=>button(label,()=>{
    filter=key;
    visible=chunk;
    draw();
  },"quiet-button"));
  const manageButton=button("管理",()=>{manage=!manage;draw();},"secondary",{"aria-pressed":"false"});
  const title=pageTitle("书架",null,[manageButton,linkButton("句型本","#/study/patterns","secondary")]);
  const emptyState=h("div",{hidden:true});
  const clear=button("清空本机副本",()=>perform(async()=>{
    if (!confirm("清空本机所有合集和作品副本？保留待同步进度与标注。云端作品与学习偏好不受影响。")) return;
    await books.clear(false);
    transfers.dismiss();
    selected=filter=search.value="";
    manage=false;
    await load();
  }),"quiet-button");
  const manageBar=h("div",{class:"pack-bar",hidden:true},
    h("small",{class:"quiet"},"合集单独保留，另可固定 20 章。退出会清空本机副本。"),clear);
  const tools=h("div",{class:"book-tools"},search,sort,picker);
  const tabBar=h("div",{class:"book-tabs"},h("div",{role:"group","aria-label":"筛选书架"},tabs),count);
  const grid=h("section",{class:"bookshelf","aria-label":"书架作品"},tools,tabBar,packInfo,manageBar,results,more,emptyState);

  async function load() {
    const request=++generation;
    const data=await Promise.all([books.list(),books.packs()]);
    if (!context.active() || generation!==request) return;
    [rows,packs]=data;
    if (!packs.some(p=>p.id===selected)) selected="";
    picker.replaceChildren(h("option",{value:""},"全部合集"),
      ...packs.map(pack=>h("option",{value:pack.id},pack.name+" · "+pack.items.length+" 章")));
    picker.hidden=!packs.length;
    picker.value=selected;
    draw();
  }

  function remove(row) {
    return perform(async()=>{
      if (!confirm("移除《"+row.title+"》的本机副本？保留待同步进度。引用它的合集将需要重新下载该篇。云端不受影响。")) return;
      await books.remove(row.id);
        await load();
    });
  }

  function collection() {
    const pack=packs.find(item=>item.id===selected);
    device.sequence=[];
    packInfo.hidden=!pack;
    if (!pack) return rows;
    const byId=new Map(rows.map(row=>[row.id,row]));
    const saved=pack.items.map(item=>byId.get(item.id)).filter(Boolean);
    device.sequence=saved.map(row=>row.id);
    const missing=remaining(pack,rows).length;
    const busy=transfers.status?.active;
    packInfo.replaceChildren(h("strong",{class:"pack-name"},pack.name),
      h("small",{},saved.length+" / "+pack.items.length+" 章可读"+(missing?" · "+missing+" 章缺失或版本不同":"")),
      h("div",{class:"actions"},
        missing>0 && button("继续下载",()=>perform(()=>transfers.run(pack)),"primary",{disabled:busy}),
        button("更新合集",()=>offerPack(context,pack.filters,pack),"secondary",{disabled:busy}),
        manage && button("移除合集",()=>perform(async()=>{
          if (!confirm("移除「"+pack.name+"」？仅该合集使用的本机副本会被删除，其他合集、固定、最近阅读和云端数据不受影响。")) return;
          await books.dropPack(pack.id);
          if (transfers.status?.id===pack.id) transfers.dismiss();
          selected="";
          visible=chunk;
          await load();
        }),"quiet-button",{disabled:busy})));
    return saved;
  }

  function draw() {
    if (!context.active()) return;
    const available=collection();
    const order=view.order==="collection"&&!selected?"recent":view.order || "recent";
    if (sort.value!==order || Boolean(selected)!==Boolean(sort.hasCollection)) {
      const options=[["recent","最近阅读"],["earliest","最早阅读"],["title","按书名"]];
      if (selected) options.push(["collection","合集顺序"]);
      sort.replaceChildren(...options.map(([value,label])=>h("option",{value},label)));
      sort.value=order;
      sort.hasCollection=Boolean(selected);
    }
    Object.assign(view,{search:search.value,selected,filter,order,visible});
    const grouped=!manage&&!selected;
    const items=grouped?wholeBooks(hub.index(),rows,queue.pending,hub.offline):available.map(row=>({...row,available:1}));
    const shown=shelfRows(items,view,grouped?undefined:queue.pending);
    const clock=hub.lastSync?new Date(hub.lastSync).toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit"}):"";
    sync.textContent=manage?"按章节管理本机副本":hub.syncing?"正在同步…":hub.offline?
      "离线 · 联网自动同步":hub.partial?"部分内容待同步":"已同步 · "+clock;
    if(hub.unsent)sync.textContent+=" · "+hub.unsent+" 条待同步";
    refresh.disabled=hub.syncing;
    const home=grouped && !filter && !search.value && order==="recent";
    const recent=home&&recentBooks(items);
    featured.hidden=!recent;
    featured.replaceChildren(...(recent?[recent]:[]));
    const timeline=recentHistory(grouped?items:wholeBooks(hub.index(),rows,queue.pending,hub.offline));
    history.hidden=!timeline.length || manage;
    historyList.replaceChildren(...timeline);
    tabs.forEach((tab,i)=>tab.setAttribute("aria-pressed",String(filters[i][0]===filter)));
    count.textContent=shown.length+(grouped?" 本":" 章");
    manageButton.textContent=manage?"完成":"管理";
    manageButton.hidden=!rows.length&&!packs.length;
    manageButton.setAttribute("aria-pressed",String(manage));
    manageBar.hidden=!manage;
    clear.disabled=Boolean(transfers.status?.active);
    const actions=manage?{remove,busy:transfers.status?.active,pin:row=>perform(async()=>{
      await books.pin(row.id,!row.pinned);
      await load();
    })}:null;
    results.replaceChildren(...shown.slice(0,visible).map(row=>bookTile(row,actions)));
    more.hidden=shown.length<=visible;
    emptyState.hidden=Boolean(shown.length);
    results.hidden=!shown.length;
    if (!shown.length) {
      emptyState.replaceChildren(!items.length ?
        empty(selected?"这个合集还没有下载完成":"暂无可读的书",
          selected?"联网后可以继续下载。":"联网打开文章会自动保存全文，也可以按作者、系列或标签批量保存。",
          linkButton("去作品库添加","#/library","primary")) :
        empty("没有匹配的作品","试试其他书名、作者或阅读状态。",
          button("清除筛选",()=>{search.value=filter="";draw();})));
    }
  }
  search.addEventListener("input",()=>{visible=chunk;draw();});
  sort.addEventListener("change",()=>{view.order=sort.value;visible=chunk;draw();});
  picker.addEventListener("change",()=>{
    context.checkpoint?.();
    selected=picker.value;
    filter=search.value="";
    visible=chunk;
    draw();
  });
  root.replaceChildren(title);
  if (fallback || context.disconnected) root.append(h("div",{class:"book-network"},
    "离线阅读",button("重新连接",()=>location.reload(),"quiet-button")));
  root.append(h("div",{class:"shelf-status"},sync,refresh,history),featured,transferStatus(context,true),grid,
    h("details",{class:"book-help"},h("summary",{},"离线保存说明"),
      h("p",{},"自动保留最近阅读的 8 章，还可单独固定 20 章。合集单独保留。退出登录会清空本机副本。"),
      h("p",{},"主屏幕应用与浏览器分别保存作品。请在当前设备和应用中下载。")));
  queue.onSync(()=>perform(load),context.signal);
  let last=-1;
  transfers.subscribe(state=>{
    if (state && (!state.active || state.done===0 || state.done-last>=5)) {
      last=state.done;
      perform(load);
    }
  },context.signal);
  hub.observe(()=>perform(load),context.signal);
  await hub.ready;
  await load();
  hub.sync();
  window.addEventListener("offline",draw,{signal:context.signal});
  device.shell.then(ready=>{
    if(!ready && context.active())context.notify("页面尚未缓存，请联网刷新以便离线重开。");
  });
}
