import { provenancePanel } from "./provenance-panel.js";
import { allPages, parseJSON, readTextFile, saveJSON } from "./client.js";
import { documentStatus, documentStates, filterDocuments, formatDate, providers, statusLabel } from "./state.js";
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

function enqueueTranslation(context, document, indices) {
  const payload = {
    document_id: document.id, base_version_id: document.current_version_id, revision_id: document.revision_id,
  };
  if (indices) payload.segment_indices = indices;
  return context.api("jobs", { method: "POST", body: { kind: "translate", payload } });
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

export async function showLibrary(context) {
  const { root, selection, libraryState } = context;
  const works = await allPages(context.api, "documents");
  if (!context.active()) return;

  const available = new Map(works.map((work) => [work.id, work]));
  for (const id of selection.keys()) {
    if (available.has(id)) selection.set(id, available.get(id));
    else selection.delete(id);
  }
  const filters = libraryState.filters;
  const titles = [...new Set(works.map((work) => work.creator_id))].sort((a, b) => a.localeCompare(b));
  const search = input({
    type: "search", value: filters.search || "", placeholder: "搜索标题、作者或作品 ID",
  });
  const names = new Map(works.map(work => [work.creator_id, work.creator_name || work.creator_id]));
  const creator = select([["", "全部作者"], ...titles.map(id => [id, names.get(id) === id ? id : names.get(id) + " · " + id])], filters.creator);
  const provider = select([["", "全部来源"], ...Object.entries(providers)], filters.provider);
  const status = select([["", "全部状态"], ...Object.entries(documentStates)], filters.status);
  const tableRegion = h("div", { class: "work-table-region" });
  const count = h("p", { class: "quiet library-count", "aria-live": "polite" });
  const selectionCount = h("span", { class: "selection-count", "aria-live": "polite" });
  let submittingBatch = false;
  const translate = button("批量翻译", () => context.perform(async () => {
    if (submittingBatch) return;
    submittingBatch = true;
    updateSelection();
    let queued = 0;
    const errors = [];
    try {
      for (const work of [...selection.values()]) {
        try {
          await enqueueTranslation(context, work);
          selection.delete(work.id);
          queued += 1;
        } catch (error) {
          if (!context.active()) return;
          errors.push(error.message);
        }
      }
    } finally {
      submittingBatch = false;
      if (context.active()) draw();
    }
    if (errors.length) {
      context.notify("已加入 " + queued + " 个翻译任务，" + errors.length + " 篇未加入。" + errors[0], "error");
    } else {
      context.notify("已加入 " + queued + " 个翻译任务。");
      context.navigate("jobs");
    }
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
    translate.disabled = submittingBatch || selection.size === 0;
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

  function draw() {
    const matching = filterDocuments(works, filters);
    if (libraryState.offset >= matching.length) libraryState.offset = 0;
    const offset = libraryState.offset;
    const current = matching.slice(offset, offset + LIBRARY_LIMIT);
    count.textContent = matching.length + " 篇作品" + (works.length !== matching.length ? " / 共 " + works.length + " 篇" : "");
    updateSelection();
    if (!current.length) {
      tableRegion.replaceChildren(empty(
        works.length ? "没有符合条件的作品" : "作品库是空的",
        works.length ? "调整搜索词或筛选条件。" : "导入一篇原文，即可开始翻译或审校。",
        works.length ? null : linkButton("导入原文", "#/imports", "primary"),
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
        h("th", { scope: "col", class: "wide-column" }, "更新于"))),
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
          cell(workLink(work), h("a", {href:"#/library/"+work.id,class:"review-link","aria-label":"审校 "+work.title},"审校"), h("small", { class: "row-meta" },
            (work.creator_name || work.creator_id) + " · " + work.segment_count + " 段",
            h("span", { class: "narrow-inline" }, " · " + (providers[work.provider] || work.provider)))),
          h("td", { class: "wide-column" }, providers[work.provider] || work.provider),
          cell(workBadge(work)),
          h("td", { class: "wide-column quiet" }, formatDate(work.updated_at)));
      })));
    updateSelectAll();
    tableRegion.replaceChildren(table, ...[pager(offset, LIBRARY_LIMIT, matching.length, (next) => {
      libraryState.offset = next;
      draw();
      tableRegion.focus();
    })].filter(Boolean));
  }

  for (const [name, element] of Object.entries({ search, creator, provider, status })) {
    element.addEventListener(name === "search" ? "input" : "change", () => {
      filters[name] = element.value;
      libraryState.offset = 0;
      draw();
    });
  }
  tableRegion.tabIndex = -1;
  root.replaceChildren(
    pageTitle("作品库", "检索原文与译文，选择要翻译或打包的作品。", [linkButton("导入作品", "#/imports", "primary")]),
    h("section", { class: "panel library-panel", "aria-label": "作品列表" },
      h("div", { class: "filters" }, field("搜索作品", search), field("作者", creator),
        field("来源", provider), field("状态", status)),
      h("div", { class: "library-toolbar" }, count,
        h("div", { class: "actions" }, selectionCount, clear, translate, pack)),
      tableRegion));
  draw();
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
        canEdit && !draft && button("单段重译", () => context.perform(async () => {
          const job = await enqueueTranslation(context, doc, [segment.index]);
          context.notify(heading + "重译已加入队列。");
          context.navigate("jobs/" + job.id);
        }), "quiet-button", { "aria-label": heading + "单段重译" }))),
    h("div", { class: "segment-comparison" },
      h("div", { class: "compared-text source-text" }, h("h4", {}, "日文原文"),
        h("p", { lang: "ja" }, segment.source)), editor),
    segment.flags.length ? h("ul", { class: "qa-list", "aria-label": heading + "质量提示" },
      segment.flags.map((flag) => h("li", {}, badge(flag.severity === "error" ? "错误" : "QA 提示", "stale"), flag.message))) : null);
}

function exchangePanel(context, document, refresh) {
  const route = "documents/" + document.id;
  const download = () => context.perform(async () => {
    const bundle = await context.api(route + "/bundle");
    saveJSON(bundle, "bundle-" + shortId(bundle.bundle_id) + ".json");
  });
  const original = input({ type: "file", name: "original_bundle", accept: ".json,application/json", required: true });
  const templateForm = submit(h("form", { class: "stack" },
    field("已导出的任务包 JSON", original, "选择交给 Agent 的同一份任务包。")), "下载结果模板", async () => {
    const bundle = parseJSON(await readTextFile(original.files[0], { forUpload: false }));
    const isId = (value) => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
    if (bundle?.schema_version !== 1 || bundle.document_id !== document.id || !isId(bundle.bundle_id) ||
      !isId(bundle.revision_id) || (bundle.base_version_id !== null && !isId(bundle.base_version_id)) ||
      !Array.isArray(bundle.segments) || !bundle.segments.length) {
      throw new Error("请选择为本作品导出的任务包 JSON。");
    }
    const { schema_version, bundle_id, document_id, revision_id, base_version_id } = bundle;
    saveJSON({ schema_version, bundle_id, document_id, revision_id, base_version_id,
      translations: bundle.segments.map(() => ""), producer: "external-agent" }, "result-" + shortId(bundle_id) + ".json");
  });
  const file = input({ type: "file", accept: ".json,application/json", required: true });
  const form = submit(h("form", { class: "stack" }, field("Agent 结果 JSON", file)), "导入结果", async () => {
    const result = parseJSON(await readTextFile(file.files[0]));
    await context.api(route + "/result", { method: "POST", body: result });
    context.notify("Agent 结果已发布。");
    await refresh();
  });
  return panel("Agent 交换", h("div", { class: "stack" },
    h("p", { class: "quiet" }, "将任务包交给外部 Agent，完成后导入同一 bundle_id 的完整译文。"),
    h("div", { class: "actions" }, button("导出任务包", download)),
    templateForm, form));
}

export async function showDocument(context, documentId, versionId) {
  const { root } = context;
  let offset = 0;
  let versionOffset = 0;
  let qaOnly = false;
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
      : [button("全文翻译", () => context.perform(async () => {
        const job = await enqueueTranslation(context, doc);
        context.notify("全文翻译已加入队列。");
        context.navigate("jobs/" + job.id);
      }), "primary")];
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
        !historical && !context.config.llm_configured && feedback("API 模型未配置。可使用 Agent 任务包完成翻译。"),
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
