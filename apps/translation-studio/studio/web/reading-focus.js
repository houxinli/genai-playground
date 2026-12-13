import {wordItem,grammarItem} from "./mastery.js";

// These are teaching priorities, not claims about an official JLPT syllabus.
const bridge = [
  [/わけ(?:では|じゃ)(?:なかった|ありません|ない)/,"わけではない","并非……。先找前面的判断，否定它完全成立。","和「わけがない」不同，后者表示根本不可能。"],
  [/わけ(?:に|にも)はいか(?:ない|なかった|ず)|わけにもいかない/,"わけにはいかない","由于责任或处境，不能那样做。","看前面是否也是否定。ないわけにはいかない 表示不得不做。"],
  [/わけが(?:ない|なかった)/,"わけがない","说话人根据理由断定不可能。","试着找出支持这一断言的前一句。"],
  [/とは限ら(?:ない|なかった|ず)/,"とは限らない","未必如此。前面的判断有例外。","不是完全否定。想想说话人承认了哪种可能。"],
  [/ざるを得(?:ない|なかった|ず)|ざるをえ(?:ない|なかった|ず)/,"ざるを得ない","别无选择，只好……。","接动词ない形去掉ない。する 变成 せざるを得ない。"],
  [/(?:ず|ない)にはいられ(?:ない|なかった)/,"ずにはいられない","实在忍不住要做某事。","多指抑制不住的反应，和迫于外界条件的「ざるを得ない」区分。"],
  [/にもかかわらず|にも関わらず/,"にもかかわらず","尽管前项成立，结果却和预期相反。","先预测正常结果，再看后面实际发生的事。"],
  [/に違い(?:ない|なかった|ありません)/,"に違いない","说话人确信一定如此。","这是推断。注意叙述者是否真的亲眼见过。"],
  [/どころか/,"どころか","何止……，甚至……。也可以引出完全相反的事实。","比较前后两项是程度递进，还是方向相反。"],
  [/ものの(?=[、，]|[^のがをにでと])|とはいえ/,"ものの・とはいえ","虽承认前项，后面仍有保留。","看转折后哪个判断更接近人物真正的态度。"],
  [/かねな(?:い|かった)/,"かねない","有可能导致某种不理想的结果。","「かねる」是难以做到，「かねない」却表示有可能。"],
  [/にほかならない|に他ならない/,"にほかならない","正是……，无非是……。","找出作者想强调的原因或本质。"],
  [/というより(?:も)?/,"というより","与其说是前者，更准确地说是后者。","后半句经常是对人物情绪的重新命名。"],
  [/てたまらな(?:い|かった)|でたまらな(?:い|かった)/,"てたまらない","某种感受强烈到了难以忍受的地步。","先找出感受的主体和前面的形容词。"],
  [/にすぎ(?:ない|なかった)|に過ぎ(?:ない|なかった)/,"にすぎない","只不过是……。说话人在限定程度。","注意人物是否在淡化某件事的重要性。"],
  [/ばかりに/,"ばかりに","偏偏因为……，引出了不如意的结果。","先找后半句的后果，再回看哪件事让人物后悔。"],
];
const review = [
  [/たびに|の度に/,"たびに","每当……就……。","常接动词原形或「名词＋の」。找出反复发生的两件事。"],
  [/ようにな(?:った|る|って|りました|らない)/,"ようになる","逐渐变得能做某事，或出现了新习惯。","区别「ようにする」的主动努力。想想人物之前是什么状态。"],
  [/ことにな(?:った|る|って|りました)/,"ことになる","事情定了下来，或按情况会得出某结果。","「ことにする」更强调自己作决定。"],
  [/ことにし(?:た|ている|ました)/,"ことにする","决定做某事，或给自己定下习惯。","试着找出作决定的人。"],
  [/(?:て|で)しま(?:った|う|って|いました)|ちゃった|じゃった/,"てしまう","动作完成了，有时带有懊悔或出乎意料的语气。","对话里的「ちゃった・じゃった」常是口语缩略。"],
  [/なければ(?:ならない|いけない|ならなかった|なりません)/,"なければならない","必须做某事。","把双重否定还原成肯定，看看谁有义务做什么。"],
  [/なくても(?:いい|よい|大丈夫)/,"なくてもいい","没有做这件事的必要。","和禁止做某事的「てはいけない」区分。"],
  [/はず(?:だった|がない|なのに|だ|です)/,"はず","根据已有信息作出预期。","「はずなのに」常暗示现实和预期不符，「はずがない」则否定可能。"],
  [/おかげで|せいで/,"おかげで・せいで","说明导致结果的原因。","前者多表示受益，后者多带责怪。也要留意反讽。"],
  [/ようとし(?:た|て|なかった|ない)/,"ようとする","接在意志形后时，常表示正要做或试图做某事。","找出动作是否真的完成，注意后面是否发生打断。"],
  [/かもしれ(?:ない|なかった|ません)/,"かもしれない","也许如此，保留其他可能。","和「に違いない」相比，说话人的把握更小。"],
  [/うちに(?=[、，])|ないうちに/,"うちに","趁某个状态还在，或在这段时间里发生变化。","根据后半句判断是主动把握机会，还是不知不觉的变化。"],
  [/ふりをし(?:て|た|ない)|ふりをする/,"ふりをする","装作某种样子。","找出人物表现出来的样子，再推测实际想法。"],
  [/としても/,"としても","可表示即便假设前项成立，结论仍不变。","接名词时也可能表示作为某种身份。先看接续。"],
  [/ところだった|ところでした/,"ところだった","差点发生，或当时正处在某个阶段。","前面有「危うく」时常表示险些发生。"],
];

export function points(source,mode="bridge",mastery) {
  const levels=mode==="review"?[review,bridge]:[bridge,review];
  const hits=[];
  for (const group of levels) {
    for (const [pattern,form,meaning,contrast] of group) {
      const found=pattern.exec(source);
      if (!found || hits.some(hit=>hit.start<found.index+found[0].length && found.index<hit.start+hit.match.length)) continue;
      const identity=form.includes("・") ? found[0] : form;
      hits.push({start:found.index,match:found[0],form,identity,meaning,contrast,
        label:group===bridge?"进阶辨析":"基础巩固"});
    }
  }
  const state=hint=>mastery?.get(grammarItem(hint));
  const shown=hits.filter(hint=>state(hint)!=="known")
    .sort((a,b)=>Number(state(b)==="focus")-Number(state(a)==="focus"));
  return mode==="all" ? shown : shown.slice(0,3);
}

const common=new Set("する いる ある なる こと もの の それ これ あれ ここ そこ どこ 私 僕 俺 あなた 彼 彼女 人 自分 一 今 時 日 今日 明日 昨日 家 言う 思う そう 行く 来る 見る 聞く 食べる やる いい 良い 多い 大きい 小さい 何 ない できる くれる もらう しまう です ため よう 本 犬 学校 友達 はい どう もう とても まだ そんな".split(" "));

export function focusWords(tokens,mode="bridge",mastery) {
  const state=t=>mastery?.get(wordItem(t));
  tokens=tokens.filter(t=>(state(t) ?? (t.familiar && (mastery || mode!=="all")?"known":"normal"))!=="known");
  if (mode==="all") return {main:tokens,rest:[]};
  const weight=t=>(state(t)==="focus"?50:0)+(t.saved?12:0)+(t.exam && mode==="bridge"?8:0)+(t.text && t.text!==t.lemma?4:0)+
    (t.pos==="副词" || t.pos==="接续词"?2:0)+(t.meaning?1:0);
  const main=tokens.filter(t=>state(t)==="focus" || t.saved || t.exam || !common.has(t.lemma))
    .sort((a,b)=>weight(b)-weight(a)).slice(0,mode==="review"?6:4);
  return {main,rest:tokens.filter(t=>!main.includes(t))};
}

export function recall(source,token,mode="bridge",mastery) {
  const hint=token?null:points(source,mode,mastery)[0];
  const answer=token?.text || hint?.match;
  if (!answer || !source.includes(answer)) return {question:source,answer:null,hint:null};
  return {question:source.replaceAll(answer,"〔　　　　〕"),answer,hint};
}

export function examURL(token) {
  const ref=token?.exam;
  if (!ref || !/^20\d{2}-(07|12)$/.test(ref.paper) || !Number.isInteger(ref.number) ||
      ref.number<1 || ref.number>=100) return null;
  return "/jlpt/?level=N2&paper="+ref.paper+"&q=vocabulary-"+ref.number+"#practice";
}
