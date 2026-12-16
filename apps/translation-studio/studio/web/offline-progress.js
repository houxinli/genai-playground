import {readTime} from "./device-books.js";

export function transient(error) {
  return error.status === 0 || error.status === 408 || error.status >= 500;
}

// Keep only position fields here. Synchronous writes also survive pagehide on mobile.
export function progressQueue(books, api, notify, storage = localStorage) {
  const prefix = "studio-position:" + books.scope + ":";
  const inFlight = new Map();
  const listeners = new Set();
  let closed = false;
  const ids = () => Array.from({length:storage.length}, (_,i)=>storage.key(i))
    .filter(key=>key?.startsWith(prefix)).map(key=>key.slice(prefix.length));
  function remove(id) {
    storage.removeItem(prefix + id);
    for (const callback of listeners) callback(id);
  }
  function onSync(callback,signal) {
    listeners.add(callback);
    signal.addEventListener("abort",()=>listeners.delete(callback),{once:true});
  }
  function pending(id) {
    try { return JSON.parse(storage.getItem(prefix + id) || "null"); }
    catch { return null; }
  }

  async function deliver(id, record, serialized) {
    const {readAt,...body}=record;
    if(Number.isFinite(readAt))body.read_at=Math.floor(readAt);
    const current = () => storage.getItem(prefix + id) === serialized;
    const endpoint = "documents/" + id;
    const local = {...body,seq:body.expected_seq,pending:true};
    try {
      if (globalThis.navigator?.onLine === false) throw {status:0};
      const saved = await api(endpoint + "/reading", {method:"PUT",body,keepalive:true,timeout:2200});
      if (current()) {
        if(saved.conflict)notify("另一个设备的进度较新，原位置已保留在目录的标注中。");
        await books.touch(id,saved,Date.parse(saved.updated_at) || readAt || 0).catch(()=>{});
        if (current()) remove(id);
      }
      return saved;
    } catch (error) {
      if (transient(error)) {
        if (current()) await books.touch(id,local,readAt || 0).catch(()=>{});
        return local;
      }
      if (error.status === 409 && current()) {
        const {reading} = await api(endpoint + "?resume=true&limit=1",{timeout:2500});
        if (current()) {
          await books.touch(id,reading,Date.parse(reading.updated_at) || 0).catch(()=>{});
          if (current()) remove(id);
          if (["index","fraction","finished","revision_id"].every(k=>reading[k]===body[k])) return reading;
          notify("其他设备已更新进度或原文，保留了云端记录。请重新打开作品。","error");
        }
      }
      throw error;
    }
  }

  function send(id, body) {
    const serialized = JSON.stringify(body);
    const previous = inFlight.get(id);
    if (previous?.serialized === serialized) return previous.promise;
    const promise = deliver(id,body,serialized).finally(()=>{
      if (inFlight.get(id)?.promise === promise) inFlight.delete(id);
    });
    inFlight.set(id,{serialized,promise});
    return promise;
  }

  async function save(id, body) {
    if (closed) throw new Error("已退出登录。");
    const record={...body,readAt:readTime()};
    try { storage.setItem(prefix + id,JSON.stringify(record)); }
    catch { return api("documents/" + id + "/reading",{method:"PUT",body,keepalive:true}); }
    return send(id,record);
  }

  async function drain(only,skip) {
    for (const id of only ? [only] : ids()) {
      if (closed) break;
      if (id === skip) continue;
      const body = pending(id);
      if (!body) continue;
      try {
        const result = await send(id,body);
        if (result.pending) break;
      } catch (error) {
        if (error.status !== 409) break;
      }
    }
  }
  const clear = () => ids().forEach(remove);
  return {save,drain,pending,count:()=>ids().length,remove,clear,onSync,close(){closed=true;listeners.clear();clear();}};
}
