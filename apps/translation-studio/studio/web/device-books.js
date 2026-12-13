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

export async function openBooks(mode, credential) {
  if (!mode || typeof credential !== "string" || !credential.trim() ||
      !globalThis.crypto?.subtle || !globalThis.indexedDB || !globalThis.navigator?.locks) {
    throw new Error(unavailable);
  }
  const {scope, key} = await session(mode, credential);
  const opening = indexedDB.open("studio-device-books", 1);
  opening.onupgradeneeded = () => opening.result.createObjectStore("books");
  const db = await request(opening);
  let closed = false, writing;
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
    if (!packet && slot === scope) return [];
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
    return navigator.locks.request("studio-books-" + scope, async () => {
      check();
      const result = await action();
      check();
      return result;
    });
  }

  async function commit(apply) {
    check();
    const tx = writing = db.transaction("books", "readwrite");
    try {
      await new Promise((resolve, reject) => {
        tx.oncomplete = resolve;
        tx.onabort = () => reject(new Error("本机保存失败，请检查可用空间。"));
        try { apply(tx.objectStore("books")); }
        catch (error) { tx.abort(); reject(error); }
      });
    } finally {
      writing = null;
    }
  }

  function update(id, edit) {
    return locked(async () => {
      const rows = await read(scope);
      const previous = rows.find(row => row.id === id);
      const change = await edit(previous, rows);
      if (!change) return;
      const {row, body} = change;
      const next = rows.filter(item => item !== previous);
      if (row) next.unshift({...row, savedAt: Date.now()});
      let recent = 0;
      const retained = next.filter(item => item.pinned || ++recent <= 8);
      const index = await seal(scope, encoder.encode(JSON.stringify(retained)));
      const keep = new Set(retained.map(item => item.slot));
      await commit(store => {
        for (const item of rows) if (!keep.has(item.slot)) store.delete(item.slot);
        if (body) store.put(body, row.slot);
        store.put(index, scope);
      });
    });
  }

  return {
    scope, close,
    list: () => locked(async () => (await read(scope)).map(({slot, ...summary}) => summary)),
    get: id => locked(async () => {
      const row = (await read(scope)).find(item => item.id === id);
      if (!row) return null;
      const doc = await read(row.slot);
      return {...doc, reading: row.reading};
    }),
    async put(doc) {
      const {id, title, segment_count, revision_id, version_id, segments, reading} = doc;
      const title_zh = doc.title_zh || doc.metadata?.title_zh || "";
      const creator_name = doc.creator_name || doc.metadata?.creator_name || doc.creator_id || "";
      if (!objectId.test(id) || !objectId.test(revision_id) || !Array.isArray(segments) ||
          segments.length !== segment_count || (reading && reading.revision_id !== revision_id)) {
        throw new Error("书籍内容不完整，请重新下载。");
      }
      const bytes = encoder.encode(JSON.stringify(doc));
      if (bytes.length > 8 * 1024 * 1024) throw new Error("本机保存的单本书籍不能超过 8 MiB。");
      return update(id, async previous => {
        const slot = scope + "/" + crypto.randomUUID();
        const preserve = previous?.revision_id === revision_id && previous.reading?.seq >= (reading?.seq ?? -1);
        const row = {slot, id, title, title_zh, creator_name, segment_count, revision_id, version_id,
          reading: preserve ? previous.reading : reading, pinned: previous?.pinned ?? false};
        return {row, body: await seal(slot, bytes)};
      });
    },
    annotate: (id, revision, page) => update(id, async row => {
      if (!row || row.revision_id !== revision || page.revision_id !== revision) return;
      const doc = await read(row.slot);
      doc.annotations ??= {};
      doc.annotations[page.offset] = page;
      const bytes = encoder.encode(JSON.stringify(doc));
      if (bytes.length > 8 * 1024 * 1024) return;
      return {row, body: await seal(row.slot, bytes)};
    }),
    pin: (id, pinned) => update(id, (row, rows) => {
      if (!row) throw new Error("这本书尚未保存到本机。");
      if (pinned && !row.pinned && rows.filter(item => item.pinned).length >= 20) {
        throw new Error("本机最多可固定 20 本书。");
      }
      return {row: {...row, pinned: Boolean(pinned)}};
    }),
    touch: (id, reading) => update(id, row => {
      if (!row || reading?.revision_id !== row.revision_id || reading.seq < row.reading?.seq) return;
      return {row: {...row, reading}};
    }),
    remove: id => update(id, row => row && {row: null}),
    clear: () => locked(() => commit(store => store.delete(IDBKeyRange.bound(scope, scope + "\uffff")))),
  };
}
