import {button,h,input,linkButton,feedback} from "./ui.js";
import {formatDate,pixivFilters} from "./state.js";

function browse(context,pixiv,name,creator) {
  return h("a",{class:"button secondary",href:"#/library",onClick:()=>{
    context.libraryState.filters={pixiv,...(creator?{creator}:{})};
    context.libraryState.offset=0;
    context.saveShelf?.();
  }},name);
}

export function syncResult(context,job) {
  const result=job.result;
  const partial=result.skipped || (job.payload.picks && (!result.tsunade || !result.tawawa));
  return h("div",{class:"stack"},
    h("p",{},"新增 "+result.documents+" 篇 · 已在库 "+result.existing+" 篇 · 未读入 "+result.skipped+" 篇"),
    job.payload.library && h("p",{},"关注作者 "+result.authors+" 位，收藏小说 "+result.bookmarks+" 篇。"),
    job.payload.picks && h("p",{},"本次专题匹配 · 纲手 "+result.tsunade+" 篇 · 星期一的丰满 "+result.tawawa+" 篇"),
    partial && feedback("有作品未能读取或专题没有匹配。请核对账号可见范围，成功导入的原文已保留。","warning"),
    result.failures?.length>0 && h("details",{},h("summary",{},"未读入的作品 ID（最多 100 个）"),h("p",{},result.failures.join("、"))),
    h("div",{class:"actions"},browse(context,"following","关注作者作品"),
      browse(context,"bookmarks","收藏小说"),browse(context,"picks","R-18 专题"),linkButton("同步设置","#/imports")));
}

export function pixivPanel(context,data) {
  const library=input({type:"checkbox",checked:true});
  const picks=input({type:"checkbox"});
  const start=button("同步到作品库",()=>context.perform(async()=>{
    if(!library.checked && !picks.checked) throw Error("请选择至少一项同步内容。");
    start.disabled=true;
    try {
      const job=await context.api("jobs",{method:"POST",body:{kind:"pixiv_sync",payload:{
        library:library.checked,picks:picks.checked,
      }}});
      if(context.active())context.navigate("jobs/"+job.id);
    } finally {start.disabled=false;}
  }),"primary");
  const authors=data?.authors || [];
  const authorList=h("details",{},h("summary",{},"关注作者 · "+authors.length+" 位"),
    h("div",{class:"actions pixiv-authors"},authors.map(a=>browse(context,"following",a.name,a.id))));
  return h("section",{class:"panel stack pixiv-link"},
    h("div",{class:"panel-heading"},h("h2",{},"我的 Pixiv"),
      h("small",{class:"quiet"},data?.waiting?"等待本机登录配置":data?.online?"Mac 已连接，执行时校验账号":"等待 Mac 接单")),
    h("p",{class:"quiet"},data?.last_sync?"上次同步 "+formatDate(data.last_sync)+" · "+data.bookmarks+" 篇小说收藏":
      "首次同步会读取公开和私密关注、小说收藏。只添加能读取的小说，不改变 Pixiv 上的任何内容。"),
    h("label",{class:"checkbox-label"},library,"关注作者的全部小说和我的小说收藏"),
    h("label",{class:"checkbox-label"},picks,"另选日文 R-18 成人角色同人 · 纲手 / 星期一的丰满（各最多 3 篇）"),
    h("p",{class:"quiet"},"已在库的正文、译文和学习记录保持不变。可以关闭网页，Mac 需要保持联网。"),
    h("div",{class:"actions"},start,...Object.entries(pixivFilters).filter(([k])=>k!=="r18")
      .map(([key,label])=>browse(context,key,label))),
    authors.length>0 && authorList,
    h("details",{open:Boolean(data?.waiting)},h("summary",{},"Mac 连接说明"),
      h("p",{},"由本机 Pixiv 接单器读取原翻译项目的登录配置。登录信息只在 Mac 上使用，不要粘贴到网页或聊天中。"),
      h("p",{},"如果系统不允许读取文稿，可在 Mac 的 Finder 中把原有 tasks/translation/data/config.json 复制到以下位置并改名，配置就绪后，正在等待的任务会继续。"),
      h("code",{},"~/Library/Application Support/PaperbridgeTranslation/Pixiv/pixiv-config.json"),
      h("p",{},"请仅在已满足 Pixiv 年龄要求、账号允许查看的情况下使用成人专题。未登录、权限不足和限流时不会绕过限制。")));
}
