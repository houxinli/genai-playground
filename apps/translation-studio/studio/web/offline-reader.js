import {readTime} from "./device-books.js";
import {readerWindow} from "./reader-state.js";
import {transient} from "./offline-progress.js";
import {button,h} from "./ui.js";
export {transient};

export const matches = (doc,initial) => doc?.id === initial.id && doc.revision_id === initial.revision_id &&
  doc.version_id === initial.version_id && doc.segment_count === initial.segment_count;

export function studyCopy({tokens,source,source_url,license_url}) {
  return {source,source_url,license_url,tokens:tokens.map(({text,lemma,reading,meaning,pos,exam,gloss_kind})=>
    ({text,lemma,reading,meaning,pos,exam,gloss_kind}))};
}

export function localPage(book, target) {
  const index = target ?? book.reading?.index ?? 0;
  const {offset,limit} = readerWindow(book.segment_count, Math.floor(index / 60));
  return {...book,offline:true,metadata:{creator_name:book.creator_name},segments_total:book.segment_count,
    segments:book.segments.slice(offset,offset+limit)};
}

export function localSearch(book, query, offset) {
  let total = 0;
  const items = [], key = query.toLowerCase();
  for (const {index,source,text} of book.segments) {
    for (const line of [source,text || ""]) {
      const at = line.toLowerCase().indexOf(key);
      if (at === -1) continue;
      if (total++ >= offset && items.length < 8) {
        items.push({index,excerpt:line.slice(Math.max(0,at-14),at+query.length+28)});
      }
      break;
    }
  }
  return {total,items};
}

export function snapshotURL({id,revision_id,version_id}) {
  const query = new URLSearchParams({revision_id});
  if (version_id) query.set("version_id",version_id);
  return "documents/"+id+"/offline?"+query;
}

export function validateSnapshot(doc,expected) {
  if (!matches(doc,expected) || !Array.isArray(doc.segments) || doc.segments.length !== expected.segment_count ||
      !doc.segments.every((s,i)=>s.index===i && typeof s.source==="string" &&
        (expected.version_id ? typeof s.text==="string" : s.text===null))) {
    throw new Error("文章不完整或已更新，请重新打开。");
  }
}

export async function cacheBook(books,initial,api) {
  const {id,revision_id,version_id,reading,title,segment_count,title_zh} = initial;
  const openedAt=readTime();
  const previous = await books.get(id);
  const intact=!initial.guide || (previous?.guide?.id && previous.guide.id===initial.guide.id &&
    Array.from({length:Math.ceil(segment_count/60)},(_,i)=>i*60).every(offset=>{
      const page=previous.annotations?.[offset];
      return page?.segments?.length===Math.min(60,segment_count-offset) &&
        page.segments.every(s=>Array.isArray(s.spans));
    }));
  if (matches(previous,initial) && intact) {
    await books.touch(id,reading,openedAt);
    return previous;
  }
  const doc = !initial.guide && initial.segments.length === segment_count ? initial :
    await api(snapshotURL(initial),{timeout:45000});
  validateSnapshot(doc,initial);
  const book = {id,revision_id,version_id,title,title_zh,segment_count,reading,
    creator_name:doc.creator_name || initial.metadata?.creator_name || initial.creator_id,
    segments:doc.segments.map(({index,source,text,study})=>study?{index,source,text,study}:{index,source,text})};
  if(doc.guide) {
    book.guide=doc.guide;
    book.annotations=doc.annotations;
  } else if (previous?.revision_id === revision_id) book.annotations = previous.annotations;
  await books.put(book,null,null,openedAt);
  return book;
}

function controls(context,initial,ready) {
  const {books,shell} = context.device;
  const status = h("small",{role:"status"},"正在保存全文…");
  const home = () => initial.offline ? null : h("a",{href:"#/library"},"作品库");
  const row = h("div",{class:"device-controls"},status);
  if (!initial.offline) row.prepend(home());
  async function draw() {
    const saved = (await books.list()).find(item=>item.id === initial.id);
    if (!saved || !context.active()) return;
    const toggle = button(saved.pinned?"取消固定":"固定到本机",()=>context.perform(async()=>{
      await books.pin(initial.id,!saved.pinned);
      await draw();
    }),"quiet-button");
    row.replaceChildren(status,toggle);
    if (!initial.offline) row.prepend(home());
    status.textContent = initial.offline ? "正在阅读本机副本" : "全文已保存";
    if (saved.pinned) status.textContent += " · 已固定";
    if (initial.offline) row.append(button("打开在线版",()=>{
      if (location.hash === "#/read/"+initial.id || context.disconnected) {
        history.replaceState(null,"","#/read/"+initial.id);
        location.reload();
      } else context.navigate("read/"+initial.id);
    },"quiet-button"));
    const installed = await shell;
    if (!installed) status.textContent += " · 页面未缓存，请联网刷新";
    else if (!initial.offline) status.textContent = saved.pinned ? "可离线阅读 · 已固定" : "可离线阅读";
  }
  ready.then(draw).catch(error=>{
    status.textContent = error.status === 413 ? "文章过大，无法离线保存" : "未能保存全文，请联网重试";
    row.append(button("重试",context.refresh,"quiet-button"));
  });
  return row;
}

export async function resumeCopy(device,id,disconnected) {
  const {books,queue} = device;
  if (!disconnected && queue.pending(id)) await queue.drain(id);
  const cached = await books.get(id).catch(()=>null);
  const pending = queue.pending(id);
  if (cached && pending?.revision_id === cached.revision_id && pending.expected_seq >= cached.reading.seq) {
    cached.reading = {...pending,seq:pending.expected_seq};
  }
  return cached;
}

export async function openReader(context,id,query) {
  const {api,device} = context;
  const path = "documents/"+id;
  const first = path+"?"+query+"&limit=62";
  if (!device) {
    if (context.localOnly) throw new Error("当前浏览器无法读取本机副本。");
    return api(first);
  }
  const {books,queue} = device;
  const cached = await resumeCopy(device,id,context.disconnected);
  if (!context.active()) return;
  let local = context.localOnly || Boolean(cached && (navigator.onLine === false || queue.pending(id)));
  let initial;
  if (!local) {
    try { initial = await api(first,{timeout:cached?1800:15000}); }
    catch (error) {
      if (!cached || !transient(error)) throw error;
      local = true;
    }
  }
  if (local) {
    if (!cached) throw new Error("此篇尚未保存到本机，请联网后在作品库打开。");
    initial = localPage(cached,context.targetIndex);
    if(!context.preview)books.touch(id,cached.reading).catch(()=>{});
  }
  if (!context.active()) return initial;
  const ready = local || context.preview ? Promise.resolve(cached) : cacheBook(books,initial,api);
  if(!context.preview)context.deviceControls = controls(context,initial,ready);
  context.pendingProgress = h("small",{class:"quiet",role:"status",hidden:!queue.pending(id)},"进度已记在本机，联网后同步");
  queue.onSync(synced=>{if(synced===id)context.pendingProgress.hidden=true;},context.signal);
  context.api = async (route,options={}) => {
    if (route === path+"/reading") {
      const saved = await queue.save(id,options.body);
      if (context.active()) context.pendingProgress.hidden = !saved.pending;
      return saved;
    }
    if (route.startsWith(path+"/lookup?")) {
      const index=Number(new URLSearchParams(route.split("?")[1]).get("index"));
      try {
        const result=await api(route,{...options,timeout:12000});
        const study=studyCopy(result);
        ready.then(()=>books.annotate(id,initial.revision_id,{revision_id:initial.revision_id,index,study})).catch(()=>{});
        return result;
      } catch (error) {
        if (!transient(error)) throw error;
        const book=await books.get(id);
        if (book?.revision_id!==initial.revision_id) throw error;
        return {...book.explanations?.[index],tokens:book.explanations?.[index]?.tokens || [],offline:true};
      }
    }
    const reading = route.startsWith(path+"/readings?");
    const find = route === path+"/find";
    const paging = route.startsWith(path+"?offset=") || route.startsWith(path+"/versions/"+initial.version_id+"?offset=");
    if (!reading && !paging && !find) return api(route,options);
    const query=new URLSearchParams(route.split("?")[1]);
    const offset=Number(query.get("offset"));
    const limit=Number(query.get("limit"));
    const cachedPage=cached?.revision_id===initial.revision_id && cached.annotations?.[offset];
    if (reading && cachedPage?.word_version===4 && cachedPage.limit===limit && cachedPage.segments.every(s=>s.spans!=null && Array.isArray(s.words))) return cachedPage;
    if (!local || (reading && !context.disconnected && navigator.onLine!==false)) {
      try {
        const result = await api(route,{...options,timeout:reading?10000:2500});
        if (reading && result.revision_id===initial.revision_id && result.offset===offset && result.limit===limit &&
            limit===Math.min(60,initial.segment_count-offset) && offset%60===0 &&
            result.segments.some(segment=>segment.spans || segment.words?.length)) {
          ready.then(()=>books.annotate(id,initial.revision_id,result)).catch(()=>{});
        }
        return result;
      } catch (error) {
        if (!transient(error)) throw error;
      }
    }
    const book = await books.get(id);
    if (!matches(book,initial)) throw new Error("当前版本尚未保存，请联网后重试。");
    if (find) return localSearch(book,options.body.q,options.body.offset);
    if (reading) {
      if (book.annotations?.[offset]?.limit===limit) return book.annotations[offset];
      if (limit===1) {
        const row=book.annotations?.[Math.floor(offset/60)*60]?.segments.find(s=>s.index===offset);
        if (row) return {revision_id:initial.revision_id,offset,limit,segments:[row]};
      }
      throw new Error("本页未缓存读音。");
    }
    if (!local) context.notify("网络不稳定，已切换到本机副本。");
    local = true;
    return {...localPage(book,offset+1),segments:book.segments.slice(offset,offset+limit)};
  };
  return initial;
}
