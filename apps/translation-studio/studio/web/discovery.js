import {points} from "./reading-focus.js";
import {pointSpan,languageMark} from "./language-marks.js";

const phrases=[
  [/気にな(?:る|って|った|らない|り始め)/,"気になる","一直惦记、在意，或不由得好奇。","「が気になる」表示某事牵动注意。「を気にする」更强调主动在意。"],
  [/気をつけ(?:る|て|た|ない)|気を付け(?:る|て|た|ない)/,"気をつける","留意、小心。","要留意的对象常由「に」引出。"],
  [/気がつ(?:く|いた|いて)|気が付(?:く|いた|いて)/,"気がつく","察觉到，也可能表示恢复意识。","找「に」前的内容，判断察觉到了什么。"],
  [/気がし(?:た|て|ない)|気がする/,"気がする","说话人主观上有这样的感觉。","前面的整句是感觉的内容，确定性较低。"],
  [/目を(?:そら|逸ら)(?:す|した|して|さない)/,"目をそらす","移开视线，语境中也可能指回避问题。","视线避开的对象往往用「から」表示。"],
  [/思わず/,"思わず","不由自主地，动作先于意识。","留意随后发生的动作。"],
  [/いつの間にか|いつのまにか/,"いつの間にか","在没注意到的时候，变化已经发生。","叙述者常在事后才发现。"],
  [/せっかく[^。！？!?]{1,42}?(?:のに|からには)/,"せっかく～のに・からには","前项包含难得的机会或特意付出的努力。","「のに」带遗憾，「からには」强调既然如此就要利用机会。"],
  [/たまらず/,"たまらず","忍不住，因某种感受而立即行动。","后面接无法抑制的动作。"],
  [/なんとなく|何となく/,"なんとなく","说不清理由，隐约觉得。","修饰后面的感觉或动作。"],
  [/いわゆる/,"いわゆる","所谓的，引出大家惯用的说法。","后面接的是名称或类别。"],
  [/しかも/,"しかも","而且，在前项基础上再补充信息。","后项常进一步强化前面的判断。"],
  [/それどころか/,"それどころか","何止如此，也可完全推翻前面的预想。","比较前后两句的方向和程度。"],
  [/仕方がな(?:い|く|かった)|しょうがな(?:い|く|かった)/,"仕方がない","没有办法，或某种感受强烈得难以控制。","接「て」时要留意前面是否在说感觉。"],
  [/わざわざ/,"わざわざ","特意花工夫去做某事。","结合语气判断是感谢还是觉得多此一举。"],
  [/そのうち/,"そのうち","过一阵子、迟早，或在那些当中。","后接时间变化还是数量说明，会改变意思。"]
];

const structures=[
  [/[」』”](?:と|って)(?=[、，]?[^。！？!?]{0,15}(?:言|いった|呟|つぶや|尋ね|答え|返し|呼|叫|思|考え|聞|囁|笑|話))/,"引用の「と・って」","引号中的话是被引用的内容。「と／って」把它接到后面的言语或心理动词。","先看引号后的主语和谓语，再判断是谁说或想到这句话。"],
  [/(?:すると|くと|ぐと|ると|すと|むと|ぬと|うと|つと|ったら|したら)[、，](?=[^。！？!?、，]{3})/,"動作＋と／たら、結果","前半句交代动作或条件，后半句给出随之发生或发现的事。","先找逗号后真正发生的事。叙述过去的一次经历时，常可译为「一……就发现……」。"],
  [/(?:けれども|けれど|けど|のだが|のですが|だったが|たが)[、，](?=[^。！？!?、，]{3})/,"前提と逆接","前半句交代背景或预期，句子的重心在后半。","试着将前项换成「虽然……」，看后项是否转折。若语义顺承，也可能只是铺垫。"],
  [/(?:のに|にもかかわらず)[、，](?=[^。！？!?、，]{3})/,"のに、予想外の結果","前半是已经成立的事实，后半说的是与预期相反的结果。","找出说话人本来以为会发生的事，留意意外或不满的语气。"],
  [/(?:ので|のだから|ために|ため)[、，](?=[^。！？!?、，]{3})/,"理由・目的と主節","前项补充缘由或目的，后面的动作或结论构成主句。","「ので」接理由。「ため」前的动作若是想要实现的目标，多表示目的。"],
  [/(?:ながら|つつ)[、，](?=[^。！？!?、，]{3})/,"ながら・つつの主節","先找后面的主要动作，再看前面的动作是否与它同时进行。","若两件事无法同时成立，还要考虑「明明……却……」的让步读法。"],
  [/(?:前に|まえに|た後で|たあとで|たとき|た時|るとき|る時|た瞬間)[、，](?=[^。！？!?、，]{3})/,"時間を示す修飾節","前面的动作修饰时间词，由这一整块交代主句发生的时间。","先找主句的动词，再按「前」「後」「時」排出两个动作的先后。"],
  [/(?:た|だ|る|い|ない)ことを(?=知|聞|伝|思い出|覚|忘|認|後悔|確かめ|理解|願)/,"節を名詞にする「ことを」","「こと」把前面的完整事件变成名词性成分，再用「を」作后面动词的宾语。","把「こと」以前的内容替换为「这件事」，就容易找到主句。"],
  [/(?:という|といった)(?=言葉|話|意味|名前|事実|気持ち|考え|質問|理由|表現)/,"引用節＋という＋名詞","前面整句用来说明后面这个名词的内容。","先看中心名词，再往回找说明它的那句话。"],
  [/(?:た|だ|る|い)のを(?=見|聞|待|感|確かめ|知|忘|止)/,"節を受ける「のを」","「の」让前面的动作或状态整体充当宾语。","后面的感知、等待等动词才是主句的谓语。留意两边的动作主体可能不同。"],
  [/(?:という|っていう)の[はが](?=[^。！？!?]{3,})/,"引用内容の話題化","「の」把前面的说法包成一个整体，再用「は／が」接到后面的说明。","可试着把前项替换成「这种说法」。"],
  [/(?:なくては|なければ|なくても|ていても|としても|にしても|ならば)[、，](?=[^。！？!?、，]{3})/,"条件節と主節","先把条件单独圈出来，再读后面能否成立的判断。","「も」常让步，「ば」常设条件。先看前项有没有否定。"],
  [/(?:たまま|だまま|ないまま)[、，]?(?=[^。！？!?,、，]{3})/,"まま＋主動作","前项的状态保持不变，后面是实际发生的动作。","将前项译作「保持着……」或「还没有……就……」，再读主句。"],

  [/のは[、，]?[^。！？!?]{2,64}?から(?:だ|です|だった|でした)/,"のは～からだ","前半句提出需要说明的事，后半句给出原因。","把「のは」前的动作和「から」前的理由分开读。"],
  [/ばかりでなく[^。！？!?]{1,44}?も/,"ばかりでなく～も","前项之外，后项也成立。","找出被「も」追加的人或事。"],
  [/いくら[^。！？!?]{1,50}?(?:ても|でも)/,"いくら～ても","即使前项的程度再高，结果仍然不变。","看后半句中的否定或限制。"],
  [/一方(?:で|、)[^。！？!?]{2,42}?は/,"一方で～は","切换到另一面或另一个主体。","比较两侧的主语，辨认对照关系。"],
  [/(?:と|って)思(?:った|っていた)ら/,"と思ったら","前面是当时的判断，后面往往出现意外变化。","确定引语的范围，寻找后面实际发生的事。"],
  [/という(?:のは|ことは)[^。！？!?]{1,50}?(?:ことだ|ことです|意味だ)/,"というのは～ということだ","前半提出话题，后半换一种方式加以解释。","将主语和定义各自还原成短句。"],
  [/どんなに[^。！？!?]{1,44}?(?:ても|でも)/,"どんなに～ても","承认程度再高，后面的结论依旧成立。","重点落在「ても」后的判断。"]
];

function localMatches(text,bank,kind){
  const out=[];
  for(const [regex,form,meaning,contrast] of bank){
    const m=regex.exec(text);
    if(!m)continue;
    const span=pointSpan(text,{start:m.index,match:m[0]});
    out.push({...span,match:m[0],label:form,meaning,contrast,kind,tier:kind==="syntax"?"主干与修饰":"语境辨析"});
  }
  return out;
}

export const normalizeForm=text=>(text||"").normalize("NFKC").replace(/[\\s〜～~・…]/gu,"").toLowerCase();
export function concept(mark){
  if(!languageMark(mark))return "";
  const key=mark.concept||mark.label;
  if(!key || key==="句子结构")return "exact:"+mark.quote;
  return normalizeForm(key);
}
export const masteredForms=marks=>new Set(marks.filter(m=>m.mastered && languageMark(m)).map(concept));

export function discover(segment,marks,mode="bridge",weak=()=>false){
  if(mode==="off")return [];
  const text=segment.source, known=marks instanceof Set?marks:masteredForms(marks);
  const rules=points(text,"all").map(p=>({...pointSpan(text,p),match:p.match,label:p.identity,
    meaning:p.meaning,contrast:p.contrast,kind:p.form.includes("～")?"syntax":"grammar",tier:p.label}));
  const candidates=[...rules.filter(p=>p.kind==="syntax"),...localMatches(text,structures,"syntax"),
     ...localMatches(text,phrases,"usage"),...rules.filter(p=>p.kind!=="syntax")];
  const guide=segment.study;
  if(guide && text.startsWith(guide.term,Array.from(text).slice(0,guide.start).join("").length)){
    const exact=candidates.find(p=>p.start===guide.start && p.match===guide.term);
    if(exact)Object.assign(exact,{meaning:guide.meaning,contrast:guide.analysis,reading:guide.reading});
    else candidates.push({start:guide.start,end:guide.start+Array.from(guide.term).length,kind:"usage",match:guide.term,
      label:guide.term,meaning:guide.meaning,contrast:guide.analysis,reading:guide.reading,tier:"随文精读"});
  }
  const kept=[],seen=new Set(),reserved=[];
  for(const cue of candidates){
    const key=normalizeForm(cue.label);
    if(seen.has(key)||reserved.some(q=>q.start<cue.end&&q.end>cue.start))continue;
    reserved.push(cue);seen.add(key);
    if(known.has(key)||known.has(normalizeForm(cue.match))||known.has("exact:"+cue.match))continue;
    const priority=weak(cue.label)?6:cue.tier==="随文精读"?5:
      (mode==="review"?cue.tier==="基础巩固":cue.tier==="进阶辨析")?4:cue.kind==="syntax"?3:2;
    kept.push({...cue,priority});
  }
  return kept.sort((a,b)=>b.priority-a.priority||a.start-b.start).slice(0,mode==="all"?Infinity:3).sort((a,b)=>a.start-b.start);
}
