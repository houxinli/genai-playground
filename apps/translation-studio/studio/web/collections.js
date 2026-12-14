import {h,button,feedback,input,loading,select} from "./ui.js";
import {offerPack} from "./pack-controls.js";
import {providers,pixivFilters} from "./state.js";

const labels = {author:"作者",series:"系列",tag:"标签"};
const options = [["","作品"],...Object.entries(labels)];
const normalized = value => value.normalize("NFKC").toLocaleLowerCase().trim();

export function directories(context, filters, panel, change) {
  const tabs = h("div",{class:"directory-tabs",role:"group","aria-label":"浏览作品库"});
  const shelf = h("section",{class:"directory-panel",hidden:true});
  const applied = h("div",{class:"directory-active"});
  let ticket = 0;
  const view=context.view || {};
  const buttons = options.map(([key,label])=>button(label,()=>open(key),"directory-tab"));
  tabs.append(...buttons);
  const node = h("section",{class:"directory"},tabs,applied,shelf);

  function display(key) {
    ++ticket;
    buttons.forEach((item,i)=>item.setAttribute("aria-pressed",String(options[i][0]===key)));
    shelf.hidden = !key;
    panel.hidden = Boolean(key);
    shelf.replaceChildren();
  }

  function pick(key, value) {
    context.checkpoint?.();
    view.directory=null;
    display("");
    change(key,value);
  }

  function drawActive(page) {
    const chips = [];
    for (const [key,label] of Object.entries(labels)) {
      if (!filters[key]) continue;
      const name = page.active?.[key] || label;
      chips.push(button(label+" · "+name+" ×",()=>pick(key,""),"directory-chip",{"aria-label":"移除"+label+"筛选"}));
    }
    if (filters.search) chips.push(button("搜索 · "+filters.search+" ×",()=>pick("search",""),"directory-chip"));
    if (filters.creator) chips.push(button("作者 · "+(page.creators.find(c=>c.id===filters.creator)?.name||filters.creator)+" ×",()=>pick("creator",""),"directory-chip"));
    if (filters.pixiv) chips.push(button(pixivFilters[filters.pixiv]+" ×",()=>pick("pixiv",""),"directory-chip"));
    if (filters.provider) chips.push(button((providers[filters.provider]||filters.provider)+" ×",()=>pick("provider",""),"directory-chip"));
    if (chips.length || filters.favorite || filters.reading || filters.status) {
      chips.push(button("清空筛选",()=>pick("all",""),"quiet-button"));
    }
    applied.replaceChildren(...chips);
  }

  async function open(key,restore=false) {
    if (!restore && key!==(view.directory?.key || "")) context.checkpoint?.();
    if (!restore) view.directory=key?{key}:null;
    display(key);
    if (!key) return;
    const token = ticket;
    shelf.replaceChildren(loading());
    const query = new URLSearchParams({group:key});
    for (const [k,value] of Object.entries(filters)) {
      if (value && k!==key && !(key==="author" && k==="creator")) query.set(k,value);
    }
    try {
      const {groups} = await context.api("shelf?"+query);
      if (token!==ticket || !context.active()) return;
      const search = input({type:"search",value:view.directory?.query || "",placeholder:"查找"+labels[key],"aria-label":"查找"+labels[key]});
      const order = select([["count","作品最多"],["name","按名称"]],view.directory?.order || "count",{"aria-label":"分类排序"});
      const tally = h("small",{class:"quiet",role:"status"});
      const list = h("div",{class:"directory-grid directory-"+key});
      function render() {
        const previous=view.directory;
        const limit=previous?.query===search.value && previous?.order===order.value ? previous.limit||60 : 60;
        view.directory={key,query:search.value||"",order:order.value,limit};
        const needle = normalized(search.value || "");
        const rows = groups.filter(g=>normalized(g.name+" "+(g.creator||"")).includes(needle));
        if (order.value==="name") rows.sort((a,b)=>a.name.localeCompare(b.name,"ja",{numeric:true}));
        tally.textContent = rows.length+" 项 · 点击查看作品";
        list.replaceChildren();
        if (!rows.length) list.append(feedback("没有匹配项，请调整搜索或清空筛选。"));
        let shown = 0;
        function more() {
          const end=shown===0?limit:shown+60;
          for (const row of rows.slice(shown,end)) {
            const detail = row.creator || providers[row.provider] || "";
            const card = button("",()=>pick(key,row.key),"directory-card",{
              "aria-pressed":String(row.key===filters[key]),"aria-label":row.name+" · "+row.count+" 篇",
            });
            card.append(h("strong",{},row.name),h("span",{class:"directory-number"},row.count+" 篇"),
              h("small",{},detail && detail+" · ","已译 "+row.translated+" · 读完 "+row.finished));
            if (context.device?.transfers) {
              const save=button("离线",()=>{
                const scope={...filters,[key]:row.key};
                if (key==="author") delete scope.creator;
                if (key==="series") scope.sort=row.key==="none"?"updated":"series";
                offerPack(context,scope);
              },"quiet-button directory-save",{"aria-label":"离线保存 "+row.name+" 的 "+row.count+" 篇"});
              list.append(h("div",{class:"directory-choice"},card,save));
            } else list.append(card);
          }
          shown=end;
          view.directory.limit=shown;
          if (shown<rows.length) {
            const next = button("再显示 "+Math.min(60,rows.length-shown)+" 项",()=>{next.remove();more();},"secondary");
            list.append(next);
          }
        }
        more();
      }
      search.addEventListener("input",render);
      order.addEventListener("change",render);
      shelf.replaceChildren(h("div",{class:"directory-tools"},search,order),tally,list);
      render();
    } catch (error) {
      if (token===ticket && context.active()) shelf.replaceChildren(feedback(error.message,"error"),button("重试",()=>open(key)));
    }
  }
  display("");
  return {node,drawActive,pick,restore:()=>view.directory?.key && open(view.directory.key,true)};
}

export function workGroups(work,pick) {
  const chips = [];
  if (work.series) {
    const text = work.series.name+(work.series_order!=null?" · 第 "+work.series_order+" 篇":"");
    chips.push(button(text,()=>pick("series",work.series.key),"work-series"));
  }
  const tags = work.tags || [];
  const tagButton = tag => button("#"+tag.name,()=>pick("tag",tag.key),"work-tag");
  chips.push(...tags.slice(0,2).map(tagButton));
  if (tags.length>2) {
    const extra = button("+"+(tags.length-2),()=>{
      extra.parentNode.replaceChildren(...chips.slice(0,-1),...tags.slice(2).map(tagButton));
    },"work-tag",{"aria-label":"展开其余 "+(tags.length-2)+" 个标签"});
    chips.push(extra);
  }
  return chips.length ? h("div",{class:"work-groups"},chips) : null;
}

export function jumpPages(offset,limit,total,go) {
  const count = Math.ceil(total/limit);
  if (count<2) return null;
  const index = Math.floor(offset/limit);
  const pages = select(Array.from({length:count},(_,i)=>[String(i),"第 "+(i+1)+" / "+count+" 页"]),
    String(index),{"aria-label":"跳到指定页"});
  pages.addEventListener("change",()=>go(Number(pages.value)*limit));
  return h("nav",{class:"jump-pages","aria-label":"作品分页"},
    button("上一页",()=>go(offset-limit),"secondary",{disabled:index===0}),
    pages,button("下一页",()=>go(offset+limit),"secondary",{disabled:index+1===count}));
}
