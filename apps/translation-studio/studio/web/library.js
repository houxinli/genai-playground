import { offerPack, transferStatus } from "./pack-controls.js";
import {pixivFilters} from "./state.js";
import { directories, workGroups, jumpPages } from "./collections.js";
import { provenancePanel } from "./provenance-panel.js";
import { exchangePanel } from "./agent-exchange.js";
import { openTranslation } from "./translation-picker.js";
import { documentStatus, documentStates, readingProgress, formatDate, providers, statusLabel } from "./state.js";
import {
  badge, button, cell, empty, feedback, field, h, input, linkButton, loading, pageTitle, pager, panel, select, submit,
} from "./ui.js";

const DETAIL_LIMIT = 30;
const LIBRARY_LIMIT = 20;
const shortId = (id) => id?.slice(0, 10) || "—";
const detailRoute = (id) => "library/" + id;

export function workLink(work) {
  return h("a", { class: "work-link", href: "#/read/" + work.id }, work.title);
}

export function workBadge(work) {
  const status = documentStatus(work);
  return badge(statusLabel(status), status);
}

function packageForm(context, selection, close) {
  const title = input({ name: "title", required: true, maxlength: 200 });
  const variant = select([["zh", "中文"], ["bilingual", "日中对照"]], "zh");
  const format = select([["epub", "EPUB"], ["txt", "TXT"]], "epub");
  const form = h("form", { class: "stack" },
    field("书名", title),
    h("div", { class: "form-grid" }, field("内容", variant), field("格式", format)),
    h("p", { class: "quiet" }, "按选中顺序打包 " + selection.size + " 篇作品。每篇需有当前原文的完整译文。"));
  const dialog = h("dialog", { class: "dialog", "aria-labelledby": "package-title" },
    h("div", { class: "panel-heading" }, h("h2", { id: "package-title" }, "创建打包任务"),
      button("关闭", close, "quiet-button")),
    submit(form, "加入打包队列", async () => {
      const job = await context.api("jobs", { method: "POST", body: {
        kind: "package", payload: {
          title: title.value, variant: variant.value, format: format.value, document_ids: [...selection.keys()],
        },
      } });
      close();
      context.notify("打包任务已加入队列。");
      context.navigate("jobs/" + job.id);
    }));
  return dialog;
}

export function resumeLink(works) {
  const work = works?.[0];
  if (!work) return null;
  return h("a", { class: "shelf-resume", href: "#/read/" + work.id },
    h("span", { class: "resume-label" }, "继续阅读"),
    h("span", { class: "resume-work" }, h("strong", {}, work.title),
      h("small", { class: "row-meta" }, work.creator_name || work.creator_id, " · ", readingProgress(work),
        " · ", formatDate(work.reading.updated_at))),
    h("span", { "aria-hidden": "true" }, "→"));
}

export async function showLibrary(context) {
  const { root, selection, libraryState } = context;
  const { filters } = libraryState;
  let request = 0;
  let timer;
  let page;
  const saveResults = button("离线保存",()=>offerPack(context,{...filters}),"secondary",{disabled:true});

  async function fetchPage(offset) {
    saveResults.disabled = true;
    const id = ++request;
    const params = new URLSearchParams({ offset, limit: LIBRARY_LIMIT });
    for (const [key, value] of Object.entries(filters)) {
      if (value) params.set(key, value);
    }
    const result = await context.api("shelf?" + params);
    if (!context.active() || id !== request) return false;
    if (offset && offset >= result.total) {
      return fetchPage(Math.max(0, Math.ceil(result.total / LIBRARY_LIMIT) - 1) * LIBRARY_LIMIT);
    }
    page = result;
    saveResults.disabled = !page.total;
    saveResults.textContent = "离线保存 · "+page.total+" 篇";
    libraryState.offset = page.offset;
    libraryState.sequence = page.sequence || [];
    context.saveShelf?.();
    for (const work of page.items) {
      if (selection.has(work.id)) selection.set(work.id, work);
    }
    return true;
  }

  if (!await fetchPage(libraryState.offset)) return;
  const resume = h("div");
  const search = input({
    type: "search", maxlength: 500, value: filters.search || "", placeholder: "标题、作者、系列、标签或作品 ID", "aria-label": "搜索作品",
  });
  const creator = select([], filters.creator);
  const pixiv=select([["","全部作品"],...Object.entries(pixivFilters)],filters.pixiv,{name:"pixiv"});
  const provider = select([["", "全部来源"], ...Object.entries(providers)], filters.provider);
  const status = select([["", "全部译文状态"], ...Object.entries(documentStates)], filters.status);
  const reading = select([
    ["", "全部阅读状态"], ["unread", "未读"], ["reading", "阅读中"], ["finished", "已读完"],
  ], filters.reading, { name: "reading" });
  const sort = select([
    ["updated","最近更新"],["updated_asc","最早更新"],
    ["recent","最近阅读"],["recent_asc","最早阅读"],
    ["series","系列正序"],["series_desc","系列倒序"],
  ],filters.sort || "updated",{"aria-label":"作品排序"});
  const favorite = input({ type: "checkbox", checked: filters.favorite });
  const tableRegion = h("div", { class: "work-table-region" });
  const count = h("p", { class: "quiet library-count", "aria-live": "polite" });
  const selectionCount = h("span", { class: "selection-count", "aria-live": "polite" });
  const translate = button("批量翻译", () => openTranslation(context, {
    works: [...selection.values()],
    onBatchComplete(queued) {
      for (const work of queued) selection.delete(work.id);
      draw();
    },
  }));
  const pack = button("创建打包", () => {
    const dialog = packageForm(context, selection, () => dialog.close());
    dialog.addEventListener("close", () => dialog.remove(), { once: true });
    root.append(dialog);
    dialog.showModal();
  }, "primary");
  const clear = button("清除选择", () => {
    selection.clear();
    draw();
  }, "quiet-button");

  function updateSelection() {
    selectionCount.textContent = "已选择 " + selection.size + " 篇";
    translate.disabled = selection.size === 0;
    pack.disabled = selection.size === 0;
    clear.disabled = selection.size === 0;
  }

  function toggle(work, enabled) {
    if (enabled && !selection.has(work.id) && selection.size >= 500) {
      context.notify("最多选择 500 篇作品。", "error");
      return false;
    }
    if (enabled) selection.set(work.id, work);
    else selection.delete(work.id);
    return enabled;
  }

  function refresh(offset, focus = false) {
    clearTimeout(timer);
    tableRegion.setAttribute("aria-busy", "true");
    return context.perform(async () => {
      try {
        if (await fetchPage(offset)) {
          draw();
          if (focus) {
            tableRegion.focus({ preventScroll: true });
            tableRegion.scrollIntoView?.({ block: "start" });
          }
        }
      } finally {
        tableRegion.removeAttribute("aria-busy");
      }
    });
  }

  function favoriteButton(work) {
    const marked = !!work.reading?.favorite;
    const label = (marked ? "取消收藏 " : "收藏 ") + work.title;
    const star = button(marked ? "★" : "☆", () => context.perform(async () => {
      star.disabled = true;
      try {
        await context.api("documents/" + work.id + "/favorite", { method: "PUT", body: { favorite: !marked } });
        if (context.active()) await refresh(libraryState.offset);
      } finally {
        star.disabled = false;
      }
    }), "shelf-star", { "aria-label": label, title: label, "aria-pressed": String(marked) });
    return star;
  }

  function draw() {
    const { items: current, total, total_documents: allCount, offset } = page;
    directory.drawActive(page);
    const byReading=["recent","recent_asc"].includes(filters.sort);
    orderHint.hidden = !byReading && !["series","series_desc"].includes(filters.sort);
    orderHint.textContent = byReading ? "按上次阅读时间排序，未读作品排在最后。" :
      "优先按原作集数，缺少集数时按发表时间"+(filters.sort==="series_desc"?"从晚到早":"从早到晚")+"排列。";
    const timeHeading = byReading ? "上次阅读" : "更新于";
    resume.replaceChildren(...[resumeLink(page.continue_reading)].filter(Boolean));
    resume.hidden = !page.continue_reading.length;
    creator.replaceChildren(h("option", { value: "" }, "全部作者"),
      ...page.creators.map(({ id, name }) => h("option", { value: id }, name === id ? id : name + " · " + id)));
    creator.value = filters.creator || "";
    count.textContent = total + " 篇作品" + (allCount !== total ? " / 共 " + allCount + " 篇" : "");
    updateSelection();
    if (!current.length) {
      tableRegion.replaceChildren(empty(
        allCount ? "没有符合条件的作品" : "作品库是空的",
        allCount ? "调整搜索词或筛选条件。" : "导入一篇原文，即可开始翻译或审校。",
        allCount ? null : linkButton("导入原文", "#/imports", "primary"),
      ));
      return;
    }
    const all = h("input", { type: "checkbox", "aria-label": "选择本页所有作品" });
    const rowInputs = new Map();
    function updateSelectAll() {
      const selected = current.filter((work) => selection.has(work.id)).length;
      all.checked = selected === current.length;
      all.indeterminate = selected > 0 && selected < current.length;
    }
    all.addEventListener("change", () => {
      for (const work of current) rowInputs.get(work.id).checked = toggle(work, all.checked);
      updateSelectAll();
      updateSelection();
    });
    const table = h("table", { class: "work-table" },
      h("thead", {}, h("tr", {},
        h("th", { scope: "col", class: "checkbox-cell" }, all),
        h("th", { scope: "col" }, "作品"),
        h("th", { scope: "col", class: "wide-column" }, "来源"),
        h("th", { scope: "col" }, "状态"),
        h("th", { scope: "col", class: "wide-column" }, timeHeading))),
      h("tbody", {}, current.map((work) => {
        const check = h("input", { type: "checkbox", checked: selection.has(work.id), "aria-label": "选择 " + work.title,
          onChange: () => {
            check.checked = toggle(work, check.checked);
            updateSelectAll();
            updateSelection();
          },
        });
        rowInputs.set(work.id, check);
        return h("tr", {},
          h("td", { class: "checkbox-cell" }, check),
          cell(workLink(work), h("small", { class: "row-meta" },
            work.author ? button(work.author.name,()=>directory.pick("author",work.author.key),"work-author") :
              (work.creator_name || work.creator_id), " · " + work.segment_count + " 段",
            h("span", { class: "narrow-inline" }, " · " + (providers[work.provider] || work.provider))),
            workGroups(work,directory.pick),
            h("small", { class: "shelf-progress" }, readingProgress(work),
              h("span",{class:"narrow-inline"},byReading ? work.reading?.updated_at && " · "+formatDate(work.reading.updated_at) : " · "+formatDate(work.updated_at))),
            h("a", { href: "#/library/" + work.id, class: "review-link", "aria-label": "审校 " + work.title }, "审校")),
          h("td", { class: "wide-column" }, providers[work.provider] || work.provider),
          cell(workBadge(work), favoriteButton(work)),
          h("td", { class: "wide-column quiet" }, byReading ? (work.reading?.updated_at ? formatDate(work.reading.updated_at) : "—") : formatDate(work.updated_at)));
      })));
    updateSelectAll();
    const pages = jumpPages(offset, LIBRARY_LIMIT, total, next => refresh(next, true));
    tableRegion.replaceChildren(table, ...[pages].filter(Boolean));
  }

  const fields = { search, creator, provider, status, reading, favorite, sort, pixiv };
  const change = (key,value) => {
    if (key==="all") {
      for (const field of Object.keys(filters)) delete filters[field];
    } else {
      if (key==="author") delete filters.creator;
      if (value) filters[key]=value;
      else delete filters[key];
      if (key==="series") filters.sort=value && value!=="none" ? "series" : "updated";
    }
    for (const [name,control] of Object.entries(fields)) {
      if (name==="favorite") control.checked=Boolean(filters.favorite);
      else control.value=filters[name] || (name==="sort"?"updated":"");
    }
    libraryState.offset=0;
    context.saveShelf?.();
    refresh(0);
  };
  for (const [name, element] of Object.entries(fields)) {
    element.addEventListener(name === "search" ? "input" : "change", () => {
      if (name==="creator") delete filters.author;
      filters[name] = name === "favorite" ? element.checked : element.value;
      libraryState.offset = 0;
      context.saveShelf?.();
      clearTimeout(timer);
      if (name === "search") {
        saveResults.disabled = true;
        ++request;
        timer = setTimeout(() => refresh(0), 220);
      } else refresh(0);
    });
  }
  context.signal?.addEventListener("abort", () => clearTimeout(timer), { once: true });
  const more = h("details", {class:"shelf-more", open:Boolean(filters.creator||filters.provider||filters.reading||filters.status||filters.pixiv)},
    h("summary", {}, "筛选"), h("div",{class:"shelf-extra"},
      field("阅读", reading), field("翻译", status), field("作者", creator), field("来源", provider),field("Pixiv 联动",pixiv)));
  tableRegion.tabIndex = -1;
  const orderHint = h("small",{class:"quiet",hidden:true});
  const panel = h("section", { class: "panel library-panel", "aria-label": "作品列表" },
      h("div", { class: "shelf-controls" }, search, field("排序", sort),
        h("label", { class: "checkbox-label" }, favorite, "仅收藏"),
        more),
      h("div",{class:"pack-bar"},count,saveResults),
      h("div", { class: "library-toolbar" },
        h("div", { class: "actions" }, selectionCount, clear, translate, pack)),
      orderHint,tableRegion);
  const directory = directories(context,filters,panel,change);
  root.replaceChildren(
    pageTitle("作品库",null,[linkButton("导入作品","#/imports","primary")]),
    resume,transferStatus(context),directory.node,panel);
  draw();
  await directory.restore();
}

function producerLabel(version) {
  const producer = version?.producer;
  if (typeof producer === "string") return producer;
  if (!producer) return "来源未知";
  return producer.model || producer.name || producer.executor || producer.type || "已记录执行来源";
}

function oldDrafts(context, doc, render, pendingSegments) {
  const conflicts = context.drafts.fromOlderRevision(doc.id, doc.latest_revision_id);
  if (!conflicts.length) return null;
  return h("section", { class: "draft-notice panel" },
    h("h2", {}, "旧原文上的未保存草稿"),
    h("p", {}, "原文已更新。可复制草稿并按新原文重新编辑。"),
    conflicts.map((draft) =>
      h("div", { class: "stack" },
        field("旧原文第 " + (draft.index + 1) + " 段草稿",
          h("textarea", { readonly: true, rows: 2 }, draft.text)),
        h("div", { class: "actions" }, button("清除这份草稿", () => {
          context.drafts.clear(draft);
          context.persistDrafts();
          render();
        }, "quiet-button", { disabled: pendingSegments.has(draft.segmentId) })))));
}

function segmentCard(context, doc, segment, historical, refresh, rerender, pendingSegments) {
  const heading = "第 " + (segment.index + 1) + " 段";
  const scope = { documentId: doc.id, revisionId: doc.revision_id, segmentId: segment.id, index: segment.index };
  const draft = !historical && context.drafts.read(scope, doc.current_version_id);
  const canEdit = !historical && doc.version_id && !doc.stale;
  const translation = segment.text === null ? "待翻译" : segment.text;
  const editor = h("div", { class: "compared-text target-text" },
    h("h4", {}, "中文"), h("p", { class: segment.text === null ? "quiet" : "" }, translation));
  if (canEdit && draft) {
    const pending = () => pendingSegments.has(segment.id);
    const area = h("textarea", { rows: 3, required: true, name: "text", readonly: pending() }, draft.text);
    const versionNote = draft.conflict ? feedback(
      "当前版本已更新。核对上方译文后，可用最新版本作为保存基准，草稿会保留。", "warning",
    ) : null;
    const message = h("div", { "aria-live": "polite" }, pending() && loading());
    const save = h("button", { type: "submit", class: "button primary", disabled: draft.conflict || pending() }, "保存译文");
    const rebase = draft.conflict && button("用最新版本作为保存基准", () => {
      if (pending()) return;
      context.drafts.rebase(scope, doc.current_version_id);
      context.persistDrafts();
      rerender(segment.index);
    }, "secondary", { disabled: pending() });
    const close = button("关闭编辑", () => {
      if (pending()) return;
      if (area.value !== draft.original && !window.confirm("是否放弃这段未保存的草稿？")) return;
      context.drafts.clear(scope);
      context.persistDrafts();
      rerender(segment.index);
    }, "quiet-button", { disabled: pending() });
    const form = h("form", { class: "stack segment-form", onSubmit: async (event) => {
      event.preventDefault();
      if (draft.conflict || pending()) return;
      const payload = context.drafts.savePayload(scope);
      if (!payload.text.trim()) {
        message.replaceChildren(feedback("译文不能为空。", "error"));
        return;
      }
      pendingSegments.add(segment.id);
      save.disabled = true;
      area.readOnly = true;
      close.disabled = true;
      message.replaceChildren(loading());
      let failure;
      try {
        await context.api("documents/" + doc.id + "/segments/" + segment.index, { method: "PATCH", body: payload });
      } catch (error) {
        failure = error;
      } finally {
        pendingSegments.delete(segment.id);
      }
      if (!context.active()) return;
      if (!failure) {
        context.drafts.clear(scope);
        context.persistDrafts();
        context.notify("译文已保存。");
      } else if (failure.status === 409) {
        context.notify("保存出现版本冲突，已保留你的草稿。", "warning");
      } else {
        rerender(segment.index);
        context.notify(failure.message, "error");
        return;
      }
      try {
        await refresh(segment.index);
      } catch (error) {
        if (context.active()) {
          rerender(segment.index);
          context.notify(error.message, "error");
        }
      }
    } }, field(heading + "译文", area), versionNote, h("div", { class: "actions" }, save, rebase, close), message);
    area.addEventListener("input", () => {
      if (pending()) return;
      context.drafts.update(scope, area.value);
      context.persistDrafts();
    });
    editor.append(form);
  }
  return h("article", { class: "segment", "data-index": segment.index, tabindex: "-1" },
    h("header", { class: "segment-heading" }, h("h3", {}, heading),
      h("div", { class: "actions" },
        canEdit && !draft && button("编辑译文", () => {
          context.drafts.begin(scope, segment.text, doc.current_version_id);
          rerender(segment.index, true);
        }, "quiet-button", { "aria-label": heading + "编辑译文" }),
        canEdit && !draft && button("单段重译", () =>
          openTranslation(context, { works: [doc], indices: [segment.index] }),
          "quiet-button", { "aria-label": heading + "单段重译" }))),
    h("div", { class: "segment-comparison" },
      h("div", { class: "compared-text source-text" }, h("h4", {}, "日文原文"),
        h("p", { lang: "ja" }, segment.source)), editor),
    segment.flags.length ? h("ul", { class: "qa-list", "aria-label": heading + "质量提示" },
      segment.flags.map((flag) => h("li", {}, badge(flag.severity === "error" ? "错误" : "QA 提示", "stale"), flag.message))) : null);
}

export async function showDocument(context, documentId, versionId) {
  const { root } = context;
  const view=context.view || {};
  let offset = view.offset || 0;
  let versionOffset = view.versionOffset || 0;
  let qaOnly = view.qaOnly || false;
  let doc;
  let requestNumber = 0;
  const pendingSegments = new Set();
  const apiRoute = "documents/" + documentId + (versionId ? "/versions/" + versionId : "");

  async function refresh(focusIndex, focusPanel) {
    const request = ++requestNumber;
    const query = new URLSearchParams({ offset, limit: DETAIL_LIMIT, qa_only: qaOnly, version_offset: versionOffset });
    const latest = await context.api(apiRoute + "?" + query);
    if (!context.active() || request !== requestNumber) return;
    doc = latest;
    if (offset > 0 && offset >= doc.segments_total) {
      offset = Math.max(0, Math.floor((doc.segments_total - 1) / DETAIL_LIMIT) * DETAIL_LIMIT);
      return refresh(focusIndex, focusPanel);
    }
    Object.assign(view,{offset,versionOffset,qaOnly});
    render(focusIndex);
    if (focusPanel) root.querySelector(focusPanel)?.focus();
  }

  function render(focusIndex, edit = false) {
    const historical = Boolean(versionId);
    const activeVersion = doc.selected_version ?? doc.versions.find((version) => version.id === doc.version_id);
    const choices = doc.versions.map((version) => h("li", { class: "version-row" },
      h("div", {},
        h("a", { href: "#/" + detailRoute(doc.id) + "/versions/" + version.id },
          version.manual ? "人工修订" : producerLabel(version)),
        h("small", { class: "row-meta" }, formatDate(version.created_at) + " · " + shortId(version.id))),
      version.id === doc.current_version_id && badge("当前", "translated"),
      version.revision_id !== doc.latest_revision_id && badge("旧原文", "stale")));
    const history = panel("版本历史", choices.length
      ? h("div", {}, h("ul", { class: "versions" }, choices),
        pager(versionOffset, 25, doc.versions_total, (next) => {
          versionOffset = next;
          context.perform(() => refresh(undefined, ".version-panel"));
        }))
      : h("p", { class: "quiet" }, "发布译文后将在这里保留版本。"));
    history.classList.add("version-panel");
    history.tabIndex = -1;
    const actions = historical
      ? [linkButton("返回当前版本", "#/" + detailRoute(doc.id))]
      : [button("全文翻译", () => openTranslation(context, { works: [doc] }), "primary")];
    if (historical && doc.version_id !== doc.current_version_id && doc.revision_id === doc.latest_revision_id) {
      actions.push(button("恢复为当前版本", () => context.perform(async () => {
        if (!window.confirm("将此译文版本设为当前版本？")) return;
        await context.api("documents/" + doc.id + "/restore", { method: "POST", body: {
          version_id: doc.version_id, expected_version_id: doc.current_version_id,
        } });
        context.notify("已恢复选中的译文版本。");
        context.navigate(detailRoute(doc.id));
      }), "primary"));
    }
    const qa = h("input", { type: "checkbox", checked: qaOnly, onChange: (event) => {
      qaOnly = event.currentTarget.checked;
      offset = 0;
      context.perform(() => refresh(undefined, ".reading-panel"));
    } });
    const reading = h("section", { class: "panel reading-panel", tabindex: "-1" },
      h("div", { class: "panel-heading reading-heading" },
        h("div", {}, h("h2", {}, "日中对照"),
          h("p", { class: "quiet" }, doc.segment_count + " 段" + (qaOnly ? " · " + doc.segments_total + " 段有 QA 提示" : ""))),
        h("div", { class: "actions" },
          h("label", { class: "checkbox-label" }, qa, "仅显示 QA 提示"),
          button("刷新作品", () => context.perform(() => refresh()), "quiet-button"))),
      !doc.segments.length && empty("没有 QA 提示", "可取消筛选，阅读全部段落。"),
      doc.segments.map((segment) => segmentCard(
        context, doc, segment, historical, (index) => refresh(index), render, pendingSegments,
      )),
      pager(offset, DETAIL_LIMIT, doc.segments_total, (next) => {
        offset = next;
        context.perform(() => refresh(undefined, ".reading-panel"));
      }));
    root.replaceChildren(
      pageTitle(doc.title, (providers[doc.provider] || doc.provider) + " · 作者 " + doc.creator_id,
        actions, ["作品库", "#/library"]),
      h("div", { class: "actions document-meta" }, historical ? badge("历史版本") : workBadge(doc),
        doc.version_id && h("span", { class: "quiet" }, "版本 " + shortId(doc.version_id)),
        activeVersion && h("span", { class: "quiet" }, producerLabel(activeVersion) + " · " + formatDate(activeVersion.created_at))),
      ...[
        !historical && doc.stale && feedback("原文已更新。请在版本历史查看与旧原文配对的译文。", "warning"),
        !historical && oldDrafts(context, doc, render, pendingSegments),
      ].filter(Boolean),
      ...[provenancePanel(context, doc)].filter(Boolean),
      h("div", { class: "detail-grid" }, reading,
        h("aside", { class: "detail-aside" }, history, !historical && exchangePanel(context, doc, refresh))));
    if (Number.isInteger(focusIndex)) {
      const row = root.querySelector('[data-index="' + focusIndex + '"]');
      if (edit) row?.querySelector("textarea")?.focus();
      else row?.focus({ preventScroll: true });
    }
  }

  await refresh();
}
