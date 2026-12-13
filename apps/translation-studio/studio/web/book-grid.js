import {button,h} from "./ui.js";
import {formatDate,readingProgress} from "./state.js";
import {lastRead} from "./device-books.js";
import {coverArt} from "./book-art.js";

const normalize=text=>text.normalize("NFKC").toLocaleLowerCase().trim();
const names=new Intl.Collator("ja",{numeric:true,sensitivity:"base"});

export function shelfRows(rows, {search="",filter="",order="recent"}={}, pending=()=>null) {
  const tokens=normalize(search).split(/\s+/);
  const matches=[];
  for (const row of rows) {
    const draft=pending(row.id);
    const waiting=Boolean(draft && draft.revision_id===row.revision_id && draft.expected_seq>=(row.reading?.seq||0));
    const reading=waiting ? {...row.reading,...draft} : row.reading;
    const date=waiting && Number.isFinite(draft.readAt) ? draft.readAt : lastRead(row);
    const state=reading?.finished?"finished":reading?.index!=null || date?"reading":"unread";
    if (filter==="pinned" ? !row.pinned : filter && state!==filter) continue;
    const text=normalize([row.title,row.title_zh,row.creator_name].join(" "));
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

export function bookTile(row,actions) {
  const art=coverArt(row.id);
  const letters=Array.from(row.title.trim());
  const caption=letters.length>23 ? letters.slice(0,22).join("")+"…" : row.title;
  const title=row.title_zh || row.title;
  const author=row.creator_name || "佚名";
  const progress=readingProgress(row);
  const percent=row.reading?.finished ? 100 : Math.min(99,Math.floor(
    100*((row.reading?.index||0)+(row.reading?.fraction||0))/Math.max(1,row.segment_count)));
  const last=row.date ? " · 上次阅读 "+formatDate(row.date) : "";
  const mode=row.version_id?"对照":"日文";
  const readLabel=row.state==="finished"?"已读完":row.state==="unread"?"未读":percent+"%";
  const cover=h("div",{class:"book-cover"+(art.dark?" book-night":""),"aria-hidden":"true"},
    h("img",{src:art.src,alt:"",loading:"lazy",width:210,height:310,decoding:"async"}),
    h("span",{class:"cover-name"+(letters.length>14?" cover-long":""),lang:"ja"},caption),
    h("span",{class:"cover-author"},author),
    row.pinned && h("span",{class:"book-ribbon"}));
  const link=h("a",{class:"book-link",href:"#/offline/"+row.id,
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
