const encoder = new TextEncoder();
const decoder = new TextDecoder();
const objectId = /^[0-9a-f]{64}$/;
const unavailable = "当前浏览器无法使用加密的本机书架。";

function request(req) {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(new Error(unavailable));
  });
}

async function session(mode, credential) {
  const base = new URL(".", location.href).href;
  const input = JSON.stringify(["studio-books-v1", base, mode, credential]);
  // The opaque session secret has high entropy. Keep the public namespace separate from the key.
  const digest = await crypto.subtle.digest("SHA-512", encoder.encode(input));
  const scope = Array.from(new Uint8Array(digest, 0, 32), x => x.toString(16).padStart(2, "0")).join("");
  const key = await crypto.subtle.importKey("raw", digest.slice(32), "AES-GCM", false, ["encrypt", "decrypt"]);
  return {scope, key};
}

// Coarse device clocks can return the same millisecond for consecutive reading actions.
let tick=0;
export function readTime() {
  const now=Date.now();
  tick=Math.floor(tick)===now ? tick+1/1024 : now;
  return tick;
}

export function lastRead(row) {
  if (!row) return 0;
  if (Number.isFinite(row.lastReadAt)) return row.lastReadAt;
  if (row.reading?.index==null && !row.reading?.finished) return 0;
  return Date.parse(row.reading?.updated_at) || row.savedAt || 0;
}

export async function openBooks(mode, credential) {
  if (!mode || typeof credential !== "string" || !credential.trim()) throw new Error("本机离线会话缺失，请联网后重试。");
  if (!globalThis.crypto?.subtle) throw new Error("无法启用加密，请使用 HTTPS 打开工作台。");
  if (!globalThis.indexedDB) throw new Error("无法使用本机数据库，请允许站点存储。");
  const {scope, key} = await session(mode, credential);
  const packKey = scope + "/sets";
  const captureKey = "wordbook/" + scope;
  const opening = indexedDB.open("studio-device-books", 1);
  opening.onupgradeneeded = () => opening.result.createObjectStore("books");
  const db = await request(opening);
  let closed = false, writing, observed;
  let tail=Promise.resolve();
  const locks=globalThis.navigator?.locks;
  function close() {
    closed = true;
    try { writing?.abort(); } catch { /* The transaction already committed. */ }
    db.close();
  }
  db.onversionchange = close;
  db.onclose = () => { closed = true; };

  function check() {
    if (closed) throw new Error("本机书架已关闭。");
  }

  async function seal(slot, bytes) {
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const params = {name: "AES-GCM", iv, additionalData: encoder.encode(slot)};
    return {iv, data: await crypto.subtle.encrypt(params, key, bytes)};
  }

  async function read(slot) {
    const packet = await request(db.transaction("books").objectStore("books").get(slot));
    if (slot===scope || slot===captureKey || slot.startsWith(scope+"/private/")) observed=packet?.iv.join(",");
    if (!packet && (slot === scope || slot === packKey || slot === captureKey || slot.startsWith(scope+"/private/"))) return [];
    try {
      const params = {name: "AES-GCM", iv: packet.iv, additionalData: encoder.encode(slot)};
      const bytes = await crypto.subtle.decrypt(params, key, packet.data);
      return JSON.parse(decoder.decode(bytes));
    } catch {
      throw new Error("本机书籍数据已损坏，请清除后重新保存。");
    }
  }

  // Crypto awaits would auto-commit an IndexedDB transaction. Lock the whole read/modify/write across tabs.
  async function locked(action) {
    check();
    const run=async()=>{
      check();
      const result = await action();
      check();
      return result;
    };
    if (locks?.request) return locks.request("studio-books-" + scope,run);
    const task=tail.then(run);
    tail=task.catch(()=>{});
    return task;
  }

  async function commit(apply, verify=false, keyToCheck=scope) {
    check();
    const tx = writing = db.transaction("books", "readwrite");
    try {
      await new Promise((resolve, reject) => {
        tx.oncomplete = resolve;
        tx.onabort = () => reject(new Error("本机保存失败，请检查可用空间。"));
        const store=tx.objectStore("books");
        function write() {
          try { apply(store); }
          catch (error) { tx.abort(); reject(error); }
        }
        if (!verify || locks?.request) return write();
        // Without Web Locks, compare the encrypted index nonce inside this write transaction.
        const latest=store.get(keyToCheck);
        latest.onsuccess=()=>{
          if (latest.result?.iv.join(",")!==observed) {
            tx.abort();
            reject(new Error("另一页已更新书架，请重试。"));
          } else write();
        };
      });
    } finally {
      writing = null;
    }
  }

  async function persist(rows, next, packs, savePacks, body, slot) {
    const covered = new Set(packs.flatMap(pack=>pack.items.map(item=>item.id)));
    let recent = 0;
    const retained = next.filter(item=>item.pinned || covered.has(item.id) ||
      (item.recent !== false && ++recent <= 8));
    const index = await seal(scope, encoder.encode(JSON.stringify(retained)));
    const sets = savePacks && await seal(packKey, encoder.encode(JSON.stringify(packs)));
    const keep = new Set(retained.map(item=>item.slot));
    await commit(store=>{
      for (const item of rows) if (!keep.has(item.slot)) store.delete(item.slot);
      if (body && keep.has(slot)) store.put(body,slot);
      store.put(index,scope);
      if (sets) store.put(sets,packKey);
    },true);
  }

  function editPacks(id, replacement) {
    return locked(async()=>{
      const rows = await read(scope);
      const packs = (await read(packKey)).filter(pack=>pack.id!==id);
      if (replacement) packs.unshift(replacement);
      await persist(rows,rows,packs,true);
    });
  }

  function update(id, edit) {
    return locked(async () => {
      const rows = await read(scope);
      const previous = rows.find(row => row.id === id);
      const packs = await read(packKey);
      if (previous) previous.lastReadAt=lastRead(previous);
      const change = await edit(previous, rows, packs);
      if (!change) return;
      const {row, body} = change;
      const next = rows.filter(item => item !== previous);
      if (row) {
        if (change.background) {
          if (previous) next.splice(rows.indexOf(previous),0,row);
          else next.push(row);
        } else next.unshift({...row, savedAt: Date.now()});
      }
      await persist(rows,next,packs,false,body,row?.slot);
    });
  }

  return {
    scope, close,
    packs: () => locked(()=>read(packKey)),
    setPack: pack => editPacks(pack.id,pack),
    dropPack: id => editPacks(id,null),
    list: () => locked(async () => (await read(scope)).map(({slot, ...summary}) => summary)),
    get: id => locked(async () => {
      const row = (await read(scope)).find(item => item.id === id);
      if (!row) return null;
      const doc = await read(row.slot);
      return {...doc, reading: row.reading};
    }),
    async put(doc, packId=null, generation=null, openedAt=packId ? 0 : readTime()) {
      const {id, title, segment_count, revision_id, version_id, segments, reading} = doc;
      const title_zh = doc.title_zh || doc.metadata?.title_zh || "";
      const creator_name = doc.creator_name || doc.metadata?.creator_name || doc.creator_id || "";
      if (!objectId.test(id) || !objectId.test(revision_id) || !Array.isArray(segments) ||
          segments.length !== segment_count || (reading && reading.revision_id !== revision_id)) {
        throw new Error("书籍内容不完整，请重新下载。");
      }
      return update(id, async (previous,rows,packs) => {
        if (packId) {
          const target = packs.find(p=>p.id===packId && (!generation || p.generation===generation))?.items.find(item=>item.id===id);
          if (!target || target.revision_id!==revision_id || target.version_id!==version_id) {
            throw new Error("离线合集已移除或更新。");
          }
        }
        if (previous?.revision_id===revision_id) {
          const old=await read(previous.slot);
          if (old.annotations && !doc.annotations) doc={...doc,annotations:old.annotations};
          if (old.explanations) doc={...doc,explanations:old.explanations};
        }
        const bytes = encoder.encode(JSON.stringify(doc));
        if (bytes.length > 8 * 1024 * 1024) throw new Error("本机保存的单本书籍不能超过 8 MiB。");
        const slot = scope + "/" + crypto.randomUUID();
        const preserve = previous?.revision_id === revision_id && previous.reading?.seq >= (reading?.seq ?? -1);
        const row = {slot, id, title, title_zh, creator_name, segment_count, revision_id, version_id,
          reading: preserve ? previous.reading : reading, pinned: previous?.pinned ?? false};
        row.lastReadAt = packId ? (preserve ? lastRead(previous) : lastRead(row)) : openedAt;
        if (packId) {
          row.recent = previous ? previous.recent !== false : false;
          row.savedAt = previous?.savedAt || Date.now();
        }
        return {row, body: await seal(slot, bytes), background:Boolean(packId)};
      });
    },
    annotate: (id, revision, page) => update(id, async row => {
      if (!row || row.revision_id !== revision || page.revision_id !== revision) return;
      const doc = await read(row.slot);
      if (page.study) {
        if (!Number.isInteger(page.index) || !doc.segments[page.index]) return;
        doc.explanations ??= {};
        doc.explanations[page.index] = page.study;
      } else {
        doc.annotations ??= {};
        doc.annotations[page.offset] = page;
      }
      const bytes = encoder.encode(JSON.stringify(doc));
      if (bytes.length > 8 * 1024 * 1024) return;
      return {row, body: await seal(row.slot, bytes)};
    }),
    pin: (id, pinned) => update(id, (row, rows) => {
      if (!row) throw new Error("这本书尚未保存到本机。");
      if (pinned && !row.pinned && rows.filter(item => item.pinned).length >= 20) {
        throw new Error("本机最多可固定 20 本书。");
      }
      return {row: {...row, pinned: Boolean(pinned), recent:true}};
    }),
    touch: (id, reading, readAt=readTime()) => update(id, row => {
      if (!row || reading?.revision_id !== row.revision_id || reading.seq < row.reading?.seq) return;
      return {row: {...row, reading, lastReadAt:readAt || lastRead(row), recent:true}};
    }),
    mergeReadings: (items,pending) => locked(async()=>{
      const updates=new Map(items.map(({document_id,...reading})=>[document_id,reading]));
      const rows=await read(scope);
      const next=rows.map(row=>{
        const reading=updates.get(row.id);
        if (!reading || reading.revision_id!==row.revision_id || pending(row.id) ||
            !Number.isSafeInteger(reading.seq) || reading.seq<=(row.reading?.seq ?? 0) ||
            !Number.isSafeInteger(reading.index) || reading.index<0 || reading.index>=row.segment_count ||
            !Date.parse(reading.updated_at)) return row;
        return {...row,reading:{...row.reading,...reading,pending:false},lastReadAt:Date.parse(reading.updated_at)};
      });
      if (!next.some((row,i)=>row!==rows[i])) return false;
      await persist(rows,next,await read(packKey),false);
      return true;
    }),
    remove: id => update(id, row => row && {row: null}),
    privateData: (name,edit) => locked(async()=>{
      const slot=scope+"/private/"+name;
      const records=await read(slot);
      if(!edit)return records;
      const updated=edit(records);
      const packet=await seal(slot,encoder.encode(JSON.stringify(updated)));
      await commit(store=>store.put(packet,slot),true,slot);
      return updated;
    }),
    wordQueue: edit => locked(async()=>{
      const records = await read(captureKey);
      if (!edit) return records;
      const updated=edit(records);
      const packet=await seal(captureKey,encoder.encode(JSON.stringify(updated)));
      await commit(store=>store.put(packet,captureKey),true,captureKey);
      return updated;
    }),
    clear: (forgetWords=true) => locked(() => commit(store => {
      if(forgetWords)store.delete(IDBKeyRange.bound(scope,scope+"\uffff"));
      else {
        store.delete(scope);
        store.delete(packKey);
        store.delete(IDBKeyRange.bound(scope+"/0",scope+"/g"));
        store.delete(scope+"/private/lessons");
      }
      store.delete("mastery/"+scope);
      if (forgetWords) store.delete(captureKey);
    })),
  };
}
