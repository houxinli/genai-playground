import {transient} from "./offline-progress.js";

export const wordItem = token=>({kind:"word",name:token.lemma.trim(),reading:(token.reading||"").trim()});
export const grammarItem = hint=>({kind:"grammar",name:hint.identity || hint.form,reading:""});
const key = item=>JSON.stringify([item.kind,item.name,item.reading]);
const byKey = rows=>new Map(rows.map(row=>[key(row),row]));

export async function createMastery(api,books,notify) {
  let data=new Map(),closed=false,serial=Promise.resolve();
  const subscribers=new Set();
  let cache=books;
  if (cache) {
    try {data=byKey(await cache.mastery());}
    catch {cache=null;notify("无法读取本机学习偏好，本次仅在线保存。","error");}
  }

  function ordered(work) {
    const task=serial.then(()=>closed ? undefined : work());
    serial=task.catch(()=>{});
    return task;
  }
  async function update(edit) {
    if (closed) return;
    const apply=rows=>[...edit(byKey(rows)).values()];
    const rows=cache ? await cache.mastery(apply) : apply([...data.values()]);
    if (closed) return;
    const changed=rows.length!==data.size || rows.some(row=>{
      const old=data.get(key(row));
      return old?.state!==row.state || old.pending!==row.pending || old.seq!==row.seq;
    });
    data=byKey(rows);
    if (changed) for (const listener of subscribers) listener();
  }
  async function send(row) {
    const {kind,name,reading,state,seq}=row;
    const body={kind,name,reading,state,expected_seq:seq};
    let saved;
    try {
      saved=await api("mastery",{method:"PUT",body,timeout:4500});
    } catch(error) {
      if (error.status===409) {
        const remote=await api("mastery",{timeout:4500});
        saved=remote.items.find(item=>key(item)===key(row));
        if (!saved) throw error;
        notify("另一台设备已更改「"+name+"」，已保留云端设置。","error");
      } else if (cache && transient(error)) return false;
      else throw error;
    }
    await update(map=>{
      const current=map.get(key(row));
      if (!current?.pending || current.pending===row.pending) map.set(key(row),saved);
      return map;
    });
    return true;
  }

  function sync() {
    return ordered(async()=>{
      if (globalThis.navigator?.onLine===false) return;
      const remote=await api("mastery",{timeout:4500});
      await update(local=>{
        const merged=byKey(remote.items);
        for (const [id,item] of local) {
          if (item.pending || (merged.get(id)?.seq ?? 0)<item.seq) merged.set(id,item);
        }
        return merged;
      });
      for (const item of data.values()) {
        if (closed || (item.pending && !await send(item))) break;
      }
    }).catch(error=>{
      if (!closed && !transient(error) && error.name!=="AbortError") notify("学习偏好同步失败，请稍后重试。","error");
    });
  }

  function mark(item,state) {
    return ordered(async()=>{
      const id=key(item);
      let row={kind:item.kind,name:item.name,reading:item.reading,state,seq:data.get(id)?.seq || 0};
      if (cache) await update(map=>{
        row={...row,seq:map.get(id)?.seq || 0,pending:crypto.randomUUID()};
        return map.set(id,row);
      });
      if (closed) return;
      if (cache && globalThis.navigator?.onLine===false) return false;
      return send(row);
    });
  }
  return {
    sync,mark, get:item=>data.get(key(item))?.state,
    list:()=>[...data.values()].filter(item=>item.state!=="normal")
      .sort((a,b)=>(b.updated_at||"").localeCompare(a.updated_at||"")),
    pending:()=>[...data.values()].filter(item=>item.pending).length,
    subscribe(listener,signal){
      subscribers.add(listener);
      const stop=()=>subscribers.delete(listener);
      signal?.addEventListener("abort",stop,{once:true});
      return stop;
    },
    close(){ closed=true; subscribers.clear(); data.clear(); },
  };
}
