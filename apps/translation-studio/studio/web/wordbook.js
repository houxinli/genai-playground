import {transient} from "./offline-progress.js";
import {isBasic} from "./reading-focus.js";

export function autoCollect(token) {
  return Boolean(token?.lemma && token.reading && !token.unresolved && !isBasic(token) &&
    token.text.length<=512 && !/^[\d０-９〇一二三四五六七八九十百千万億]+$/u.test(token.text));
}

function captureId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(32)),n=>n.toString(16).padStart(2,"0")).join("");
}

// The encrypted outbox belongs to the session, so turning a page cannot abort a save.
export function createWordbook(api,books,notify) {
  let closed=false;
  const running=new Map();
  const forget=id=>books?.wordQueue(records=>records.filter(entry=>entry.body.capture_id!==id));

  async function deliver(entry) {
    const {body,doc}=entry;
    const id=body.capture_id;
    if (closed) return;
    if (books && globalThis.navigator?.onLine===false) return {pending:true,id};
    try {
      const card=await api("documents/"+doc+"/study",{method:"POST",body,timeout:8000});
      await forget(id);
      return {id,created:card.id===id && card.seq===1,card};
    } catch(error) {
      if (books && transient(error)) return {pending:true,id};
      if ([404,409,422].includes(error.status)) await forget(id);
      throw error;
    }
  }

  function send(entry) {
    const id=entry.body.capture_id;
    if (!running.has(id)) running.set(id,deliver(entry).finally(()=>running.delete(id)));
    return running.get(id);
  }

  async function add(doc,index,token) {
    if (closed) throw Error("已退出登录。");
    const body={revision_id:doc.revision_id,version_id:doc.version_id,index,
      word:token.text,word_offset:token.start,capture_id:captureId()};
    const entry={doc:doc.id,body};
    if (books) await books.wordQueue(records=>[...records,entry]);
    return send(entry);
  }

  async function undo(result) {
    if (closed) return;
    const final=await running.get(result.id) || result;
    if (final.pending) {
      let found=false;
      await books.wordQueue(records=>records.filter(entry=>{
        if (entry.body.capture_id!==result.id) return true;
        found=true;
        return false;
      }));
      if (!found) throw Error("词条已同步，请在学习本核对。");
      return;
    }
    if (final.created) await api("study/"+result.id+"/remove",{method:"POST",body:{expected_seq:1}});
  }

  async function sync() {
    if (!books || closed || globalThis.navigator?.onLine===false) return;
    try {
      for (const entry of await books.wordQueue()) {
        if (closed) return;
        try { if ((await send(entry))?.pending) break; }
        catch(error) {
          if (!closed) notify("有词条未能同步，请重新点查对应原文。","error");
          if (![404,409,422].includes(error.status)) break;
        }
      }
    } catch { if (!closed) notify("请检查本机单词本存储。","error"); }
  }
  return {add,undo,sync,close(){closed=true;}};
}
