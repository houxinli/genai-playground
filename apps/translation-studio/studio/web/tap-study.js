import {h,button} from "./ui.js";
import {wordItem,grammarItem} from "./mastery.js";
import {points,isBasic} from "./reading-focus.js";
import {examLink,listen} from "./study.js";
import {feedbackControls} from "./mastery-ui.js";
import {renderJapanese,validSpans} from "./reader-aids.js";

const japanese=/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}々ー]/u;
const kana=/^[ぁ-ゖーゝゞ]+$/u;
const keyFor=token=>JSON.stringify([token.lemma,token.reading]);
const segmenter=typeof Intl.Segmenter==="function" ? new Intl.Segmenter("ja",{granularity:"word"}) : null;

// Python offsets count code points. Grammar matches and the DOM use UTF-16.
export function wordRuns(source,words) {
  if (!Array.isArray(words) || !words.length) return null;
  const chars=Array.from(source),runs=[];
  let cursor=0,at=0;
  for (const word of words) {
    if (!Number.isInteger(word?.start) || word.start<cursor || !word.text || !word.lemma) return null;
    const end=word.start+Array.from(word.text).length;
    if (chars.slice(word.start,end).join("")!==word.text) return null;
    const gap=chars.slice(cursor,word.start).join("");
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

export function shouldRead(token,mode,mastery,seen) {
  if (mode==="off") return false;
  if (mode==="all") return true;
  const state=mastery?.get(wordItem(token));
  if (state==="known") return false;
  return state==="focus" || seen.has(keyFor(token)) ||
    (!isBasic(token) && Boolean((token.exam || token.uncommon) && token.meaning));
}

export function renderWords(node,source,row,mode,mastery,seen,suggested=new Set()) {
  const runs=wordRuns(source,row?.words) || provisional(source,row?.spans);
  let ruby=false,first=true;
  let budget=Math.min(2,Math.ceil(source.length/55));
  const nodes=runs.map(run=>{
    const {text,token,at}=run;
    if (!token) return text;
    const item=h("span",{class:"tap-word","data-at":at,role:"button",tabindex:first?"0":"-1"});
    first=false;
    item.tapToken=token;
    let show=shouldRead(token,mode,mastery,seen) && /[\p{Script=Han}々]/u.test(text) && kana.test(token.spoken||"");
    if (show && mode==="smart" && mastery?.get(wordItem(token))!=="focus" && !seen.has(keyFor(token))) {
      const key=keyFor(token);
      if (!budget || suggested.has(key)) show=false;
      else {budget--;suggested.add(key);}
    }
    ruby ||= show;
    if (show) renderJapanese(item,text,[{text,reading:token.spoken}],true);
    else item.textContent=text;
    return item;
  });
  node.replaceChildren(...nodes);
  node.classList.toggle("has-readings",ruby);
}

export function pointAt(source,at,token) {
  return points(source,"bridge",null,{start:at,end:at+token.text.length})[0];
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
    const grammar=pointAt(segment.source,at,token);
    const reading=token.spoken || token.reading;
    const label=token.lemma!==token.text ? "原形 "+token.lemma+(token.reading?"（"+token.reading+"）":"") : "";
    const done=button("继续阅读",()=>close(),"primary");
    const controls=h("span",{class:"tap-actions"},done);
    const canSave=!context.disconnected && globalThis.navigator?.onLine!==false && !token.unresolved && token.text.length<=512;
    if (context.mastery && !token.unresolved && context.mastery.get(wordItem(token))!=="focus") {
      const focus=button("重点词",()=>{
        const item=wordItem(token),previous=context.mastery.get(item)||"normal";
        close();
        context.perform(async()=>{
          const saved=await context.mastery.mark(item,"focus");
          if (!context.active()) return;
          context.undo?.("「"+item.name+"」已设为重点"+(saved===false?" · 待同步":""),()=>context.mastery.mark(item,previous));
        });
      },"secondary");
      controls.append(focus);
    }
    if (canSave) {
      const save=button("收生词",()=>context.perform(async()=>{
        if (save.disabled) return;
        save.disabled=true;
        try {
          save.textContent="保存中…";
          await context.api("documents/"+doc.id+"/study",{method:"POST",body:{
            revision_id:doc.revision_id,version_id:doc.version_id,index:segment.index,word:token.text}});
          if (active===current) close();
          if(context.active()) context.notify("已收进学习本 · "+token.lemma);
        } finally {save.disabled=false;save.textContent="收生词";}
      }),"secondary");
      controls.append(save);
    }
    const grammarLine=grammar && h("span",{class:"tap-grammar"},
      h("strong",{lang:"ja"},grammar.identity),"　",grammar.meaning,
      h("small",{},grammar.contrast),feedbackControls(context,grammarItem(grammar),()=>close()));
    const wordLine=grammar && ["助词","助动词"].includes(token.pos) ? null : token.meaning ? h("span",{class:"tap-meaning"},token.meaning) :
      !grammar && h("small",{},token.unresolved?"本页词条尚未载入，联网后可再点一次。":"没有可靠的中文义，可展开本段译文或查看精读。");
    const more=h("details",{class:"tap-more"},h("summary",{},"更多学习操作"),
      !token.unresolved && feedbackControls(context,wordItem(token),()=>close()),
      examLink(token),
      segment.text&&h("span",{lang:"zh-Hans"},segment.text),
      h("small",{},"常见义供参考 · ",h("a",{href:"https://github.com/greyindex/jitendex-yomitan-zh/blob/v2026.08.11-zh.4/NOTICE.md",
        target:"_blank",rel:"noreferrer noopener"},"Jitendex 中文版 / JMdict · CC BY-SA 4.0")));
    panel.replaceChildren(...[
      h("span",{class:"tap-head"},h("strong",{lang:"ja"},token.text),
        reading&&h("span",{lang:"ja"},reading),token.pos&&h("small",{},token.pos),
        listen(token.text,"听读 "+token.text)),
      label&&h("small",{lang:"ja"},label),grammarLine,wordLine,controls,more,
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

  function click(event,segment,doubleEnabled=true) {
    if (event.target.closest?.(".tap-panel")) return true;
    const word=event.target.closest?.(".tap-word");
    if (!word) {close();return false;}
    cancel();
    if (Date.now()<suppressUntil || event.detail>1 || window.getSelection?.()?.isCollapsed===false) return true;
    if (event.detail===0 || !doubleEnabled) open(word,segment,event.detail===0);
    else {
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
    const word=event.target.closest?.(".tap-word");
    if (!word) return;
    if (event.key==="Enter" || event.key===" ") {
      event.preventDefault();open(word,segment,true);
    } else if (event.key==="ArrowRight" || event.key==="ArrowLeft") {
      event.preventDefault();
      const words=Array.from(word.parentElement.querySelectorAll(".tap-word"));
      words[words.indexOf(word)+(event.key==="ArrowRight"?1:-1)]?.focus();
    }
  }
  function double() {suppressUntil=Date.now()+430;close();}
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
  return {click,keydown,double,close,cancel,scrolling,seen,get anchor(){return active?.anchor;}};
}
