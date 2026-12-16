import {h} from "./ui.js";
import {examURL} from "./reading-focus.js";

// 只记录公开语法选择题的考期与题号，匹配完整选项，不标记为正确答案。
const refs=new Map(Object.entries({
 "としては": ["2026-07",31],
 "からには": ["2026-07",34],
 "に比べて": ["2026-07",35],
 "に伴って": ["2026-07",35],
 "どころか": ["2025-12",34],
 "にあたって": ["2025-07",31],
 "ながらも": ["2025-07",32],
 "に対して": ["2024-12",33],
 "にすぎない": ["2024-07",39],
 "にとって": ["2023-12",31],
 "にしては": ["2023-12",31],
 "とはいえ": ["2023-12",32],
 "としても": ["2023-12",32],
 "に限らず": ["2023-12",32],
 "にかかわらず": ["2023-12",32],
 "そのうち": ["2023-12",33],
 "にほかならない": ["2023-12",38],
 "につれて": ["2023-07",31],
 "ものの": ["2023-07",33],
 "というより": ["2021-12",34],
 "を問わず": ["2021-07",33],
 "にもかかわらず": ["2021-07",33],
 "たびに": ["2020-12",31],
 "うちに": ["2020-12",31],
 "に応じて": ["2019-12",34],
 "ということだ": ["2017-12",38],
 "かのように": ["2017-07",41],
 "はず": ["2015-12",39],
 "それどころか": ["2014-07",36],
 "しかも": ["2012-07",35],
 "わけがない": ["2012-07",37],
 "わけではない": ["2010-12",37],
 "に先立って": ["2010-07",33]
}));
export function grammarLink(term){
  const ref=refs.get(term);
  if(!ref)return null;
  const [paper,num]=ref;
  return {text:"N2 选项 · "+paper+" 第 "+num+" 题",url:"/jlpt/?level=N2&paper="+paper+"&q=grammar-"+num+"#practice"};
}
export const external=(text,url)=>h("a",{class:"exam-link",href:url,target:"_blank",rel:"noopener noreferrer"},text+" ↗");
const subject=[
 [/てもら|ていただ|てくれ|てあげ|てもら/,"授受"],
 [/というより|とはいえ|ものの|しかも|それどころか|にもかかわらず/,"接续词"],
 [/気にな|気を|目を|気が|仕方が|わざわざ/,"固定搭配"],
 [/ように|ために/,"目的/可能形"],
 [/にとって|に対して|に比べて|に限って/,"助词"]
];
export function relatedN3(item,topics=[]){
  const name=item.concept||item.label||item.token?.lemma;
  if(!name)return null;
  const normalized=name.normalize("NFKC");
  const group=subject.find(([pattern])=>pattern.test(name))?.[1] ||
    (item.kind==="usage"?"固定搭配":item.kind==="word"?"汉字读音":null);
  const matches=topics.find(c=>c.name.normalize("NFKC")===normalized) || topics.find(c=>c.name===group);
  if(!matches)return null;
  return {name:matches.name,weak:matches.wrong+matches.unsure>0,url:"/jlpt/?level=N3#drill/concept/"+encodeURIComponent(matches.name)};
}
export function practiceLinks(context,item){
  if(!context.hosted)return null;
  const word=examURL(item.token);
  const ref=grammarLink(item.concept||item.label)||grammarLink(item.match||item.quote);
  const topic=relatedN3(item,context.practice?.topics);
  if(!ref&&!word&&!topic)return null;
  return h("div",{class:"review-refs"},word&&external("N2 词汇原题",word),
    ref&&external(ref.text,ref.url),topic&&external((topic.weak?"N3 薄弱 · ":"N3 相关 · ")+topic.name,topic.url));
}
export async function getTopics(){
  const r=await fetch("/n3-sync/practice/map",{cache:"no-store",credentials:"same-origin",redirect:"error",signal:AbortSignal.timeout(6500)});
  if(!r.ok)throw Error("无法连接自习室");
  const {concepts}=await r.json();
  return concepts.filter(c=>typeof c.name==="string"&&c.name.length<100&&c.short_total>0)
    .map(c=>({name:c.name,wrong:Number(c.wrong)||0,unsure:Number(c.unsure)||0}));
}
