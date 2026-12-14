import {matches, snapshotURL, validateSnapshot} from "./offline-reader.js";
import {providers,documentStates,pixivFilters} from "./state.js";

const allowed = ["search","author","creator","series","tag","provider","status","reading","favorite","sort","pixiv"];

export function setFilters(source) {
  const result = {};
  for (const key of allowed) {
    const value = typeof source[key] === "string" ? source[key].trim() : source[key];
    if (value && !(key==="sort" && value==="updated")) result[key]=value;
  }
  return result;
}

export function setName(filters,active={}) {
  const parts = [];
  if (filters.search) parts.push("搜索「"+filters.search+"」");
  if (filters.author || filters.creator) parts.push("作者 · "+(active.author || filters.creator || "未知"));
  if (filters.series) parts.push("系列 · "+(active.series || "未知"));
  if (filters.tag) parts.push("#"+(active.tag || "未知"));
  if (filters.provider) parts.push(providers[filters.provider] || filters.provider);
  if (filters.status) parts.push(documentStates[filters.status] || filters.status);
  if (filters.reading) parts.push(({reading:"阅读中",unread:"未读",finished:"已读完"})[filters.reading]);
  if (filters.pixiv) parts.push(pixivFilters[filters.pixiv]);
  if (filters.favorite) parts.push("我的收藏");
  return parts.join(" / ") || "全部作品";
}

export function remaining(pack,rows) {
  const stored = new Map(rows.map(row=>[row.id,row]));
  return pack.items.filter(item=>!matches(stored.get(item.id),item));
}

export async function planSet(api,books,source,prior=null) {
  const filters=setFilters(source);
  const params=new URLSearchParams({...filters,manifest:"true"});
  const {items,active}=await api("shelf?"+params,{timeout:18000});
  if (!Array.isArray(items) || !items.length) throw new Error("目前没有匹配的作品，已有本机副本保持不变。");
  const ids=new Set(items.map(row=>row.id));
  const valid=id=>typeof id==="string" && /^[a-f0-9]{64}$/.test(id);
  if (ids.size!==items.length || !items.every(row=>valid(row.id) && valid(row.revision_id) &&
    (row.version_id===null || valid(row.version_id)) && Number.isSafeInteger(row.segment_count) && row.segment_count>0)) {
    throw new Error("离线清单不完整，请刷新后重试。");
  }
  const existing=prior || (await books.packs()).find(p=>JSON.stringify(p.filters)===JSON.stringify(filters));
  const pack={id:existing?.id || crypto.randomUUID(),filters,items,name:setName(filters,active),
    updated:Date.now(),generation:crypto.randomUUID()};
  return {pack,missing:remaining(pack,await books.list()).length,
    removed:existing?.items.filter(item=>!ids.has(item.id)).length || 0};
}

export function createTransfers(books,api) {
  let current=null, controller=null, closed=false;
  const listeners=new Set();
  function broadcast() {
    for (const fn of listeners) fn(current);
  }
  function subscribe(fn,signal) {
    listeners.add(fn);
    signal?.addEventListener("abort",()=>listeners.delete(fn),{once:true});
    fn(current);
  }
  function pause() {
    controller?.abort();
  }
  function close() {
    closed=true;
    listeners.clear();
    pause();
  }

  async function run(pack,replace=false) {
    if (closed || controller) throw new Error("已有下载任务，请先暂停。");
    controller=new AbortController();
    const {signal}=controller;
    current={id:pack.id,name:pack.name,total:pack.items.length,done:0,failed:0,active:true,message:"正在核对本机副本…"};
    broadcast();
    try {
      if (replace) await books.setPack(pack);
      const pending=remaining(pack,await books.list());
      current.done=current.total-pending.length;
      current.message="";
      broadcast();
      let cursor=0, stopped=false;
      async function next() {
        while (!signal.aborted && !stopped && cursor<pending.length) {
          const item=pending[cursor++];
          try {
            const doc=await api(snapshotURL(item)+"&with_reading=true",{timeout:45000,signal});
            if (signal.aborted) return;
            validateSnapshot(doc,item);
            if (doc.reading?.revision_id!==item.revision_id || !Number.isSafeInteger(doc.reading.seq)) {
              throw new Error("进度校验失败，请更新合集。");
            }
            await books.put(doc,pack.id,pack.generation);
            current.done++;
          } catch (error) {
            if (signal.aborted) return;
            current.failed++;
            if ([409,404].includes(error.status)) current.message="部分作品已变化，请更新合集。";
            else if (error.status===413) current.message="有作品超过 8 MiB，未保存该篇。";
            else {
              stopped=true;
              current.message=error.status===0 ? "网络不可用，联网后可继续。" : error.message;
            }
          }
          broadcast();
        }
      }
      await Promise.all([next(),next()]);
      if (signal.aborted) current.message="已暂停，已保存的作品可直接阅读。";
    } catch (error) {
      current.message=error.message;
      current.failed++;
    } finally {
      current.active=false;
      controller=null;
      broadcast();
    }
  }
  return {run,pause,subscribe,close,get status(){return current;},
    dismiss(){if(!controller){current=null;broadcast();}}};
}
