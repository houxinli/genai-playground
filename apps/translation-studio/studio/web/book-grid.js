import {button,h} from "./ui.js";
import {formatDate,readingProgress} from "./state.js";
import {lastRead} from "./device-books.js";
import {coverArt} from "./book-art.js";

const normalize=text=>text.normalize("NFKC").toLocaleLowerCase().trim();
const names=new Intl.Collator("ja",{numeric:true,sensitivity:"base"});

export function wholeBooks(directory,rows,pending=()=>null,offline=false) {
  const local=new Map(rows.map(r=>[r.id,r]));
  const result=[];
  for(const book of directory) {
    let available=0,waiting=false,pinned=false,latest=null,at=0,total=0,done=0;
    for(const chapter of book.chapters){
      const copy=local.get(chapter.id);
      if(copy)available++;
      if(copy?.pinned)pinned=true;
      const same=copy && copy.revision_id===chapter.revision_id;
      const chosen=copy && (offline || (same && copy.reading?.seq>chapter.reading?.seq))?copy:chapter;
      const draft=pending(chapter.id);
      const matching=draft && draft.revision_id===chosen.revision_id;
      const queued=matching && (draft.expected_seq>=(chosen.reading?.seq||0) || draft.readAt>=lastRead(chosen));
      waiting ||= Boolean(matching);
      const reading=queued?draft:chosen.reading;
      const date=queued?draft.readAt:lastRead(chosen);
      if((!offline || copy) && (!latest || date>latest.date)){
        latest={id:chapter.id,date,reading,chapterTitle:chapter.title,chapterNumber:book.chapters.indexOf(chapter)+1};
        at=total+(reading?.finished?chapter.segment_count:((reading?.index||0)+(reading?.fraction||0)));
      }
      if(reading?.finished)done++;
      total+=chapter.segment_count;
    }
    if(!latest)continue;
    const finished=done===book.chapters.length || (latest.id===book.chapters.at(-1).id && latest.reading?.finished);
    const percent=finished?100:Math.min(99,Math.floor(100*at/Math.max(total,1)));
    result.push({...book,available,pinned,waiting,resume:latest.id,percent,
      chapterTitle:latest.chapterTitle,chapterNumber:latest.chapterNumber,chapterIndex:latest.reading?.index,
      segment_count:total,lastReadAt:latest.date,
      reading:{...latest.reading,index:latest.reading?.index==null?null:Math.floor(at),fraction:at%1,finished:Boolean(finished)}});
  }
  return result;
}

export function shelfRows(rows, {search="",filter="",order="recent"}={}, pending=()=>null) {
  const tokens=normalize(search).split(/\s+/);
  const matches=[];
  for (const row of rows) {
    const draft=pending(row.id);
    const waiting=row.waiting || Boolean(draft && draft.revision_id===row.revision_id && draft.expected_seq>=(row.reading?.seq||0));
    const reading=draft && waiting ? {...row.reading,...draft} : row.reading;
    const date=draft && waiting && Number.isFinite(draft.readAt) ? draft.readAt : lastRead(row);
    const state=reading?.finished?"finished":reading?.index!=null || date?"reading":"unread";
    if(filter==="saved" ? !row.available : filter==="pinned" ? !row.pinned : filter && state!==filter) continue;
    const text=normalize([row.title,row.title_zh,row.creator_name,...(row.chapters||[]).map(c=>c.title)].join(" "));
    if (!tokens.every(token=>text.includes(token))) continue;
    matches.push({...row,reading,state,waiting,date});
  }
  if (order==="collection") return matches;
  return matches.sort((a,b)=>{
    if (order!=="title") {
      if (Boolean(a.date)!==Boolean(b.date)) return a.date ? -1 : 1;
      if (a.date!==b.date) return order==="earliest" ? a.date-b.date : b.date-a.date;
      if (a.state==="unread" && b.state!=="unread") return 1;
      if (b.state==="unread" && a.state!=="unread") return -1;
    }
    return names.compare(a.title,b.title) || a.id.localeCompare(b.id);
  });
}

export function recentBooks(items){
  const recent=shelfRows(items).filter(book=>book.date>0 && book.chapterIndex!=null);
  const active=recent.find(book=>!book.reading.finished)||recent[0];
  if(!active)return null;
  function location(book) {
    return [book.chapters.length>1?"第 "+book.chapterNumber+" 章":null,
      "第 "+(book.chapterIndex+1)+" 段",book.percent+"%"].filter(Boolean).join(" · ");
  }
  const cover=h("img",{src:coverArt(active.id).src,alt:"",width:54,height:77});
  const featured=h("a",{class:"recent-book",href:"#/read/"+active.resume},
    cover,h("div",{class:"recent-caption"},
      h("small",{},active.reading.finished?"最近读完":"继续阅读"," · ",formatDate(active.date)),
      h("strong",{},active.title),
      active.chapters.length>1&&h("span",{},active.chapterTitle),
      h("small",{},location(active),active.waiting?" · 待同步":"")),
    h("span",{class:"recent-arrow","aria-hidden":"true"},"→"));
  return h("section",{class:"recent-section","aria-label":"最近阅读"},featured);
}

export function recentHistory(items){
  return shelfRows(items).filter(book=>book.date>0 && book.chapterIndex!=null).map(book=>
    h("a",{class:"history-row",href:"#/read/"+book.resume},
      h("span",{},h("strong",{},book.title),h("small",{},(book.chapters.length>1?"第 "+book.chapterNumber+" 章 · ":"")+
        "第 "+(book.chapterIndex+1)+" 段 · "+book.percent+"%")),
      h("time",{datetime:new Date(book.date).toISOString()},formatDate(book.date))));
}

export function bookTile(row,actions) {
  const art=coverArt(row.id);
  const letters=Array.from(row.title.trim());
  const caption=letters.length>23 ? letters.slice(0,22).join("")+"…" : row.title;
  const title=row.title_zh || row.title;
  const author=row.creator_name || "佚名";
  const progress=readingProgress(row);
  const percent=row.percent!=null ? row.percent : row.reading?.finished ? 100 : Math.min(99,Math.floor(
    100*((row.reading?.index||0)+(row.reading?.fraction||0))/Math.max(1,row.segment_count)));
  const last=row.date ? " · 上次阅读 "+formatDate(row.date) : "";
  const mode=row.chapters?(row.available===row.chapters.length?"已下载":row.available?row.available+"/"+row.chapters.length+" 章":row.chapters.length+" 章"):row.version_id?"对照":"日文";
  const readLabel=row.state==="finished"?"已读完":row.state==="unread"?"未读":percent+"%";
  const cover=h("div",{class:"book-cover"+(art.dark?" book-night":""),"aria-hidden":"true"},
    h("img",{src:art.src,alt:"",loading:"lazy",width:210,height:310,decoding:"async"}),
    h("span",{class:"cover-name"+(letters.length>14?" cover-long":""),lang:"ja"},caption),
    h("span",{class:"cover-author"},author),
    row.pinned && h("span",{class:"book-ribbon"}));
  const link=h("a",{class:"book-link",href:row.resume?"#/read/"+row.resume:"#/offline/"+row.id,
    title:row.title+" · "+author+" · "+progress+last,
    "aria-label":[title,author,progress,mode,row.pinned?"已固定":"",row.waiting?"进度待同步":""].filter(Boolean).join(" · ")},
    cover,h("strong",{class:"book-name",lang:row.title_zh?"zh-Hans":"ja"},title),
    h("span",{class:"book-state"},h("span",{},readLabel),h("span",{},mode),
      row.waiting && h("span",{title:"进度待同步","aria-label":"进度待同步"},"↻")),
    h("progress",{value:percent,max:100,"aria-hidden":"true"}));
  return h("article",{class:"book-tile book-"+row.state},link,
    actions && h("div",{class:"book-actions"},
      button(row.pinned?"取消固定":"固定",()=>actions.pin(row),"quiet-button",{"aria-pressed":String(row.pinned)}),
      button("移除",()=>actions.remove(row),"quiet-button",{disabled:actions.busy,"aria-label":"移除 "+row.title})));
}
