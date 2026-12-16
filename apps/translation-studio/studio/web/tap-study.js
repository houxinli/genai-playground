import {masteredForms,normalizeForm} from "./discovery.js";
import {saveLanguage,pointSpan} from "./language-marks.js";
import {h,button} from "./ui.js";
import {autoCollect} from "./wordbook.js";
import {points,isBasic} from "./reading-focus.js";
import {examLink,listen} from "./study.js";
import {renderJapanese,validSpans} from "./reader-aids.js";

const japanese=/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}々ー]/u;
const kana=/^[ぁ-ゖーゝゞ]+$/u;
const keyFor=token=>JSON.stringify([token.lemma,token.reading]);
const segmenter=typeof Intl.Segmenter==="function" ? new Intl.Segmenter("ja",{granularity:"word"}) : null;

// Python offsets count code points. Grammar matches and the DOM use UTF-16.
export function wordRuns(source,words,base=0) {
  if (!Array.isArray(words) || !words.length) return null;
  const chars=Array.from(source),runs=[];
  let cursor=0,at=0;
  for (const word of words) {
    if (!Number.isInteger(word?.start) || word.start-base<cursor || !word.text || !word.lemma) return null;
    const end=word.start-base+Array.from(word.text).length;
    if (chars.slice(word.start-base,end).join("")!==word.text) return null;
    const gap=chars.slice(cursor,word.start-base).join("");
    if (gap) runs.push({text:gap});
    at+=gap.length;
    runs.push({token:word,text:word.text,at});
    at+=word.text.length;
    cursor=end;
  }
  if (cursor<chars.length) runs.push({text:chars.slice(cursor).join("")});
  return runs;
}

function provisional(source,spans) {
  const pieces=validSpans(spans,source) ? spans :
    segmenter ? Array.from(segmenter.segment(source),v=>({text:v.segment})) : Array.from(source,text=>({text}));
  let start=0;
  return pieces.map(({text,reading})=>{
    const at=start;
    start+=text.length;
    return japanese.test(text) ? {at,text,token:{text,lemma:text,spoken:reading,unresolved:true}} : {text};
  });
}

export function shouldRead(token,mode,seen,mastered) {
  if (mode==="off") return false;
  if (mode==="all") return true;
  if (mastered?.has(keyFor(token)))return false;
  if (seen.has(keyFor(token))) return true;
  if (token.pos==="作品用语" || token.pos==="四字熟语") return true;
  if (isBasic(token)) return false;
  return Boolean(token.exam || token.uncommon || /[\p{Script=Han}々]/u.test(token.text||token.lemma||""));
}

export function renderWords(node,source,row,mode,seen,mastered=new Set(),piece={cp:0,at:0}) {
  const runs=wordRuns(source,row?.words,piece.cp) || provisional(source,row?.spans);
  let ruby=false,first=true;
  const nodes=runs.map(run=>{
    const {text,token,at}=run;
    if (!token) return text;
    const item=h("span",{class:"tap-word","data-at":at+piece.at,role:"button",tabindex:first?"0":"-1"});
    first=false;
    if(piece.note && !piece.auto && token.start < piece.note.start+Array.from(piece.note.term).length &&
      token.start+Array.from(text).length>piece.note.start)item.classList.add("guided-expression");
    item.tapToken=token;
    const pronunciation=token.spoken || (token.lemma===text?token.reading:"");
    const show=shouldRead(token,mode,seen,mastered) && /[\p{Script=Han}々]/u.test(text) && kana.test(pronunciation||"");
    ruby ||= show;
    if (show) renderJapanese(item,text,[{text,reading:pronunciation}],true);
    else item.textContent=text;
    return item;
  });
  node.replaceChildren(...nodes);
  node.classList.toggle("has-readings",ruby);
}

export function pointAt(source,at,token) {
  return points(source,"bridge",{start:at,end:at+token.text.length})[0];
}

export function quickStudy(context,doc,line,refresh) {
  let active=null, timer, suppressUntil=0;
  const seen=new Set();
  const pending=new Map();
  const cancel=()=>{clearTimeout(timer);timer=null;};
  function close(restore=true) {
    cancel();
    if (!active) return false;
    const {anchor,panel,top,keyboard}=active;
    active=null;
    panel.remove();
    anchor.classList.remove("word-selected");
    anchor.removeAttribute("aria-expanded");
    if (restore && anchor.isConnected) {
      const parent=anchor.parentElement;
      const at=anchor.dataset.at;
      refresh();
      const replacement=parent.querySelector('[data-at="'+at+'"]') || parent;
      const delta=replacement.getBoundingClientRect().top-top;
      if (Math.abs(delta)>1) window.scrollBy(0,delta);
      if (keyboard) replacement.focus({preventScroll:true});
    }
    return true;
  }
  function fit(current) {
    if (active!==current || !current.panel.isConnected) return;
    const space=window.innerHeight-current.panel.getBoundingClientRect().bottom-14;
    const offset=current.anchor.getBoundingClientRect().top-line()-8;
    if (space<0 && offset>0) window.scrollBy(0,Math.min(-space,offset));
  }
  function draw(current,token) {
    if (active!==current) return;
    const {panel,segment,at}=current;
    const hint=pointAt(segment.source,at,token);
    const grammar=hint && !masteredForms(context.hub?.allMarks()||[]).has(normalizeForm(hint.identity))?hint:null;
    const reading=token.spoken || token.reading;
    const label=token.lemma!==token.text ? "原形 "+token.lemma+(token.reading?"（"+token.reading+"）":"") : "";
    const done=button("继续阅读",()=>close(),"primary");
    const controls=h("span",{class:"tap-actions"},done);
    const message=h("span",{class:"capture-status",role:"status"});
    async function collect() {
      message.textContent="正在收录…";
      try {
        const result=await context.wordbook.add(doc,segment.index,token);
        if (!result || active!==current) return;
        if (!result.created && !result.pending) {
          message.textContent="已在单词本";
          return;
        }
        const undo=button("撤销",()=>context.perform(async()=>{
          await context.wordbook.undo(result);
          message.textContent="已撤销";
        }),"quiet-button");
        message.replaceChildren(result.pending?"离线待同步":"已加入单词本",undo);
      } catch {
        if (active===current) message.replaceChildren("未能收录",button("重试",collect,"quiet-button"));
      }
    }
    if (context.wordbook && !token.unresolved && token.text.length<=512 && Number.isInteger(token.start)) {
      controls.append(message);
      if (autoCollect(token)) collect();
      else message.append(button("加入单词本",collect,"quiet-button"));
    }
    const examples=grammar && context.hub?.allMarks().filter(m=>m.kind==="grammar" &&
      m.label===grammar.identity && !m.mastered && (m.document_id!==doc.id||m.index!==segment.index));
    const grammarLine=grammar && h("span",{class:"tap-grammar"},
      examples?.length>0 && h("small",{},"又遇到了 · 学习本中有 "+examples.length+" 个例句"),
      h("strong",{lang:"ja"},grammar.identity),"　",grammar.meaning,
      h("small",{},grammar.contrast),
      context.hub && button("记语法",()=>saveLanguage(context,doc,segment,pointSpan(segment.source,grammar),
        "grammar",{onSaved:()=>close()}),"quiet-button"));
    const wordLine=grammar && ["助词","助动词"].includes(token.pos) ? null : token.meaning ? h("span",{class:"tap-meaning"},token.gloss_kind==="related"?"近词性参考 · ":token.gloss_kind==="usage"?"用法 · ":"",token.meaning) :
      !grammar && h("small",{},token.unresolved?"本页词条尚未载入，联网后可再点一次。":"未找到与这个词形和读音匹配的可靠中文义。可双击查看上下文。");
    const more=h("details",{class:"tap-more"},h("summary",{},segment.text?"译文与词典来源":"词典来源"),
      examLink(token),
      segment.text&&h("span",{lang:"zh-Hans"},segment.text),
      h("small",{},"分词和读音来自 Sudachi，常见义供参考 · ",h("a",{href:"https://github.com/greyindex/jitendex-yomitan-zh/blob/v2026.08.11-zh.4/NOTICE.md",
        target:"_blank",rel:"noreferrer noopener"},"Jitendex 中文版 / JMdict · CC BY-SA 4.0")));
    panel.replaceChildren(...[
      h("span",{class:"tap-head"},h("strong",{lang:"ja"},token.text),
        reading&&h("span",{lang:"ja"},reading),token.pos&&h("small",{},token.pos),
        listen(token.text,"听读 "+token.text)),
      token.text==="瞠目結舌" && h("a",{href:"https://yoji.jitenon.jp/yojig/3464",target:"_blank",rel:"noopener noreferrer"},"核对整词读音 · 四字熟语辞典"),label&&h("small",{lang:"ja"},label),grammarLine,wordLine,controls,more,
    ].filter(Boolean));
    fit(current);
  }

  function open(anchor,segment,keyboard=false) {
    if (!anchor.isConnected || !context.active()) return;
    if (active?.anchor===anchor) {close();return;}
    if (active) {
      const before=anchor.getBoundingClientRect().top;
      close(false);
      window.scrollBy(0,anchor.getBoundingClientRect().top-before);
    }
    const token=anchor.tapToken,at=Number(anchor.dataset.at);
    const panel=h("span",{class:"tap-panel",role:"region","aria-label":"随读查词",lang:"zh-Hans"});
    const current=active={anchor,panel,at,segment,top:anchor.getBoundingClientRect().top,keyboard};
    anchor.after(panel);
    anchor.classList.add("word-selected");
    anchor.setAttribute("aria-expanded","true");
    if (!token.unresolved) {
      seen.add(keyFor(token));
      draw(current,token);
    } else {
      panel.textContent="正在查词…";
      const path="documents/"+doc.id+"/readings?"+new URLSearchParams({
        revision_id:doc.revision_id,offset:segment.index,limit:1,with_words:true});
      if (!pending.has(path)) pending.set(path,context.api(path).finally(()=>pending.delete(path)));
      pending.get(path).then(data=>{
        if (active!==current || data.revision_id!==doc.revision_id) return;
        const row=data.segments?.[0];
        const found=row?.index===segment.index && wordRuns(segment.source,row.words)?.find(r=>r.token && r.at<=at && at<r.at+r.text.length);
        if (found) {
          current.at=found.at;seen.add(keyFor(found.token));
        }
        draw(current,found?.token || token);
      }).catch(()=>draw(current,token));
    }
    if (keyboard) panel.querySelector("button.primary")?.focus({preventScroll:true});
  }

  function click(event,segment) {
    if (event.target.closest?.(".tap-panel")) return true;
    const study=event.target.closest?.(".study-hit");
    const word=event.target.closest?.(".tap-word");
    if(study?.hint && context.openCue) {
      cancel();
      if(Date.now()<suppressUntil || event.detail>1 || window.getSelection?.()?.isCollapsed===false)return true;
      const hint=study.hint;
      timer=setTimeout(()=>{
        if(window.getSelection?.()?.isCollapsed!==false)context.openCue(hint,word);
      },405);
      return true;
    }
    if (!word) {close();return false;}
    cancel();
    if (Date.now()<suppressUntil || event.detail>1 || window.getSelection?.()?.isCollapsed===false) return true;
    {
      const parent=word.parentElement, at=Number(word.dataset.at);
      timer=setTimeout(()=>{
        if (window.getSelection?.()?.isCollapsed===false) return;
        const target=word.isConnected?word:Array.from(parent?.querySelectorAll(".tap-word")||[]).find(node=>{
          const start=Number(node.dataset.at);
          return start<=at && at<start+node.tapToken.text.length;
        });
        if(target)open(target,segment);
      },405);
    }
    return true;
  }
  function keydown(event,segment) {
    const cue=event.target.closest?.(".study-hit") || event.target.querySelector?.(".study-hit");
    if(cue?.hint && context.openCue && (event.key==="Enter"||event.key===" ")){
      event.preventDefault();cancel();context.openCue(cue.hint,cue.closest(".tap-word"));return;
    }
    const word=event.target.closest?.(".tap-word");
    if (!word) return;
    if (event.key==="Enter" || event.key===" ") {
      event.preventDefault();cancel();open(word,segment,true);
    } else if (event.key==="ArrowRight" || event.key==="ArrowLeft") {
      event.preventDefault();
      const words=Array.from(word.parentElement.querySelectorAll(".tap-word"));
      words[words.indexOf(word)+(event.key==="ArrowRight"?1:-1)]?.focus();
    }
  }
  function double() {if (Date.now()<suppressUntil) return false; suppressUntil=Date.now()+425;close();return true;}
  function scrolling() {
    cancel();
    if (!active) return false;
    const box=active.panel.getBoundingClientRect();
    if (box.bottom<line() || box.top>window.innerHeight) {
      const below=box.bottom<line(),height=box.height;
      close(false);
      if (below) window.scrollBy(0,-height);
      return false;
    }
    return true;
  }
  context.signal?.addEventListener("abort",()=>close(false),{once:true});
  return {click,open,keydown,double,close,cancel,scrolling,seen,get anchor(){return active?.anchor;}};
}
