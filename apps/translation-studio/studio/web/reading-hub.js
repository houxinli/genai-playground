// 整书目录和标注与正文共用本机的加密会话。同步时先提交待发标注，再拉取云端状态。
export function readingHub(api,device,notify) {
  const storage=device?.books;
  let books=[],marks=[],history=[],legacy=[],local=[],pending=[],offline=true;
  let refresh,closed=false;
  const listeners=new Set();
  const emit=()=>{if(!closed)for(const fn of listeners)fn();};
  const read=async name=>storage?.privateData(name).catch(()=>[]) || [];
  async function write(name,data) {
    if(!closed && storage)await storage.privateData(name,()=>data);
  }
  function index() {
    const seen=new Set(books.flatMap(b=>b.chapters.map(c=>c.id)));
    return books.concat(local.filter(c=>!seen.has(c.id)).map(c=>({...c,chapters:[c]})));
  }
  function allMarks() {
    const current=new Map(marks.map(m=>[m.id,m]));
    for(const m of pending) {
      if(m.deleted)current.delete(m.id);
      else current.set(m.id,m);
    }
    return [...current.values(),...legacy.map(m=>({...m,kind:"bookmark",legacy:true})),
      ...history.map(m=>({...m,kind:"position"}))];
  }
  async function localRefresh(){
    local=await storage?.list().catch(()=>[]) || [];
    emit();
  }
  const ready=(async()=>{
    if(storage) {
      const [shelf,state,waiting]=await Promise.all([read("directory"),read("marks"),read("outbox")]);
      books=shelf;
      if(state.items)({items:marks,history=[],legacy=[]}=state);
      pending=waiting;
    }
    await localRefresh();
  })();
  function observe(fn,signal) {
    listeners.add(fn);
    signal?.addEventListener("abort",()=>listeners.delete(fn),{once:true});
  }
  async function syncMarks(){
    if(closed || navigator.onLine===false)return;
    for(const mark of [...pending]){
      if(closed)return;
      const {quote,updated_at,...body}=mark;
      const response=await api("reading-marks",{method:"POST",body,timeout:9000});
      marks=marks.filter(m=>m.id!==mark.id);
      if(!response.deleted)marks.push(response.item);
      const keep=list=>list.filter(m=>m.id!==mark.id || m.deleted!==mark.deleted);
      pending=storage?await storage.privateData("outbox",keep):keep(pending);
    }
    const data=await api("reading-marks",{timeout:9000});
    ({items:marks,history=[],legacy=[]}=data);
    await write("marks",data);
    emit();
  }
  let delivery;
  function deliver(){
    if(!delivery)delivery=syncMarks().finally(()=>{delivery=null;});
    return delivery;
  }
  async function edit(mark) {
    await ready;
    const append=list=>[...list.filter(m=>m.id!==mark.id),mark];
    pending=storage?await storage.privateData("outbox",append):append(pending);
    emit();
    if(navigator.onLine!==false) {
      try {
        await deliver();
        if(pending.some(m=>m.id===mark.id))await deliver();
      } catch {notify("标注待同步，请联网后再试。","error");}
    }
  }
  async function update(){
    await ready;
    if(closed)return;
    if(navigator.onLine===false){offline=true;await localRefresh();return;}
    await device?.queue.drain();
    if(storage)pending=await read("outbox");
    deliver().catch(()=>{});
    try {
      const result=await api("books",{timeout:18000});
      if(closed)return;
      books=result.items;
      offline=false;
      emit();
      const positions=books.flatMap(b=>b.chapters.filter(c=>c.reading.updated_at)
        .map(c=>({...c.reading,document_id:c.id})));
      if(storage){
        await storage.mergeReadings(positions,device.queue.pending);
        await write("directory",books);
      }
    } catch(error){
      if(!error.status || error.status>=500)offline=true;
      else if(!closed)notify(error.message,"error");
    }
    await localRefresh();
  }
  function sync(){
    if(!refresh)refresh=update().catch(()=>{}).finally(()=>{refresh=null;});
    return refresh;
  }
  const hub={ready,sync,observe,edit,allMarks,index,localRefresh,
    get offline(){return offline || navigator.onLine===false;},
    get saved(){return local;},
    get waiting(){return pending.length;},
    book:id=>index().find(b=>b.chapters.some(c=>c.id===id)),
    close(){closed=true;listeners.clear();},
    async explain(doc,span) {
      const id=JSON.stringify([doc.id,doc.revision_id,span.index,span.start,span.end]);
      const cached=(await read("lessons")).find(row=>row.id===id);
      if(cached && (cached.value.model==="gpt-6.1-terra" || navigator.onLine===false))return {...cached.value,cached:true};
      if(navigator.onLine===false)throw Error("首次精读需要联网，可先划线，回来后从标注继续。");
      const value=await api("documents/"+doc.id+"/explain",{method:"POST",timeout:85000,
        body:{revision_id:doc.revision_id,index:span.index,start:span.start,end:span.end}});
      if(storage&&!closed)await storage.privateData("lessons",list=>[{id,value},...list.filter(row=>row.id!==id)].slice(0,160)).catch(()=>{});
      return value;
    },
  };
  return hub;
}
