import {exercise,languageMark,labels} from "./language-marks.js";
import {concept,masteredForms} from "./discovery.js";
import {relatedN3} from "./jlpt-links.js";

const day=86400000;
export function applyGrade(last={},event) {
  if(last.event===event.event || last.at>event.at)return last;
  const streak=event.rating==="good"?(last.streak||0)+1:0;
  const delay=event.rating==="again"?600000:event.rating==="unsure"?14400000:
    streak?[1,3,7,14,30][Math.min(4,streak-1)]*day:0;
  return {...event,due:event.at+delay,streak,mistakes:(last.mistakes||0)+Number(event.rating==="again")};
}

const isWrong=state=>state?.rating==="again"||state?.rating==="unsure";
export function planRound(items,states,scope,now=Date.now(),topics=[]) {
  const known=masteredForms(items);
  const live=items.filter(m=>!m.mastered && (!languageMark(m)||!known.has(concept(m))));
  const seen=new Set();
  const score=m=>{
    const stat=states[m.id];
    return (isWrong(stat)?10:0)+(stat&&stat.due<=now?5:0)+(relatedN3(m,topics)?.weak?2:0);
  };
  return live.filter(m=>scope==="wrong"?isWrong(states[m.id]):scope==="due"?
      (!states[m.id]||states[m.id].due<=now):true)
    .sort((a,b)=>score(b)-score(a)||((b.changed_ms||Date.parse(b.updated_at)||0)-(a.changed_ms||Date.parse(a.updated_at)||0)))
    .filter(m=>{
      const key=m.kind==="word"?"word:"+m.token.lemma+"/"+m.token.reading:"pattern:"+concept(m);
      if(seen.has(key))return false;
      seen.add(key);return true;
    });
}

export function makeQuestion(item,items,random=Math.random){
  let answer,prompt,options,title;
  if(item.kind==="word"){
    answer=item.token.reading;
    if(!answer||answer===item.token.lemma)return null;
    prompt=item.token.lemma;
    title="选出词典形的读音";
    options=items.filter(m=>m.kind==="word"&&m.token.lemma!==prompt).map(m=>m.token.reading);
  }else{
    if(item.kind==="syntax" && !item.label.includes("～"))return null;
    if(!item.quote||item.quote.length>45)return null;
    title="按读过的原句补全表达";
    answer=item.quote;
    prompt=exercise(item);
    const pair=item.label.split("～");
    if(pair.length===2 && answer.startsWith(pair[0]) && answer.endsWith(pair[1])){
      answer=item.label;
      options=items.map(m=>m.label).filter(t=>t?.includes("～")).concat(["いくら～ても","からといって～わけではない","ば～ほど","のは～からだ","たとえ～ても"]);
    }else{
      options=items.filter(m=>m.kind===item.kind && m.label!==item.label).map(m=>m.quote)
        .concat(["わけではない","わけがない","とは限らない","に違いない","ことにした","ものの","どころか"]);
    }
  }
  const unique=Array.from(new Set(options.filter(t=>t && t!==answer && t.length<46)));
  if(unique.length<3)return null;
  const mix=a=>{
    for(let i=a.length-1;i>0;i--){
      const j=Math.floor(random()*(i+1));[a[i],a[j]]=[a[j],a[i]];
    }
    return a;
  };
  return {answer,prompt,title,options:mix([...mix(unique).slice(0,3),answer])};
}

export function practiceStore(api,books,hub,hosted,notify){
  let snapshot={words:[],reviews:{}},pending=[],topics=[],syncing,closed=false,warmed=false;
  const get=name=>books?books.privateData(name):Promise.resolve([]);
  const listeners=new Set();
  function emit(){if(!closed)for(const fn of listeners)fn();}
  function subscribe(fn,signal){listeners.add(fn);signal.addEventListener("abort",()=>listeners.delete(fn),{once:true});}
  const ready=(async()=>{
    if(!books)return;
    const [data,grades,concepts]=await Promise.all([get("practice"),get("ratings"),get("n3-topics")]);
    if(data.words)snapshot=data;
    pending=grades;topics=concepts;
    emit();
  })().catch(()=>{});
  const reviews=()=>{
    const next={...snapshot.reviews};
    for(const e of pending)next[e.target]=applyGrade(next[e.target],e);
    return next;
  };
  function words(){
    return snapshot.words.map(word=>{
      const action=pending.filter(e=>e.target===word.id && ["master","restore"].includes(e.rating)).at(-1);
      return action?{...word,mastered:action.rating==="master"}:word;
    });
  }
  async function map(){
    if(!hosted || closed || navigator.onLine===false)return;
    const {getTopics}=await import("./jlpt-links.js");
    const data=await getTopics();
    if(!closed){
      topics=data;
      await books?.privateData("n3-topics",()=>data);
      emit();
    }
  }
  async function update(force){
    await ready;
    if(closed||navigator.onLine===false)return;
    if(!warmed || force)map().catch(()=>{});
    if(books)pending=await get("ratings");
    if(warmed&&!pending.length&&!force)return;
    if(pending.length)await hub.sync(true);
    for(const event of [...pending]){
      if(closed)return;
      try{
        const row=await api("learning/review",{method:"POST",body:event,timeout:9000});
        snapshot.reviews[event.target]=row;
        if(["master","restore"].includes(row.rating)){
          const word=snapshot.words.find(w=>w.id===event.target);
          if(word)word.mastered=row.rating==="master";
        }
        await books?.privateData("practice",()=>snapshot);
      }catch(error){
        if(error.status!==404)throw error;
        if(hub.waiting)continue;
      }
      const drop=list=>list.filter(e=>e.event!==event.event);
      pending=books?await books.privateData("ratings",drop):drop(pending);
    }
    const results=await api("learning",{timeout:22000});
    if(closed)return;
    snapshot=results;warmed=true;
    await books?.privateData("practice",()=>snapshot);
    emit();
  }
  function sync(force=false){
    if(!syncing)syncing=update(force).catch(()=>{if(!closed)warmed=false;}).finally(()=>{syncing=null;});
    return syncing;
  }
  async function rate(item,rating,mode){
    await ready;
    if(closed)return;
    const event={target:item.id,event:crypto.randomUUID().replaceAll("-",""),at:Date.now(),rating,mode};
    if(!books){
      const row=await api("learning/review",{method:"POST",body:event});
      snapshot.reviews[item.id]=row;
      if(["master","restore"].includes(rating))item.mastered=rating==="master";
      emit();
      return;
    }
    pending=await books.privateData("ratings",list=>[...list,event]);
    emit();
    if(navigator.onLine!==false)sync().then(()=>{if(pending.some(m=>m.event===event.event))sync();});
  }
  return {ready,sync,rate,subscribe,words,reviews,get topics(){return topics;},get waiting(){return pending.length;},
    items(){return [...hub.allMarks().filter(languageMark),...words()];},
    close(){closed=true;listeners.clear();}};
}