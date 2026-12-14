import {pixivPanel,syncResult} from "./pixiv.js";
import { allPages, parseJSON, readTextFile, saveBlob, saveJSON } from "./client.js";
import { resumeLink, workBadge, workLink } from "./library.js";
import { macStatus, openTranslation } from "./translation-picker.js";
import { formatBytes, formatDate, jobKinds, providers, statusLabel } from "./state.js";
import { badge, button, empty, feedback, field, h, input, linkButton, loading, pageTitle, pager, panel, select, submit } from "./ui.js";

const shortId = (value) => value?.slice(0, 10) || "—";
const jobLink = (job, label) => h("a", { href: "#/jobs/" + job.id, class: "work-link" }, label);
function jobState(job) {
  if (job.kind==="pixiv_sync" && job.result && (job.result.skipped ||
      job.payload.picks && (!job.result.tsunade || !job.result.tawawa))) return badge("部分完成","stale");
  if (job.kind === "import" && job.result?.error_count > 0) return badge("导入有错误", "stale");
  const label = job.cancel_requested && job.status === "running" ? "取消中" : statusLabel(job.status);
  return badge(label, job.status);
}
const isCodex = (job) => job?.kind === "translate" && job.payload?.executor === "codex";
const waitingForMac = (job) => isCodex(job) && job.status === "queued";
const jobName = (job) => isCodex(job) ? "Codex 翻译" : jobKinds[job.kind] || "任务";

export async function showDashboard(context) {
  const data = await context.api("dashboard");
  if (!context.active()) return;
  const stats = [
    ["作品总数", data.documents, "#/library", "library"],
    ["已翻译作品", data.translated, "#/library", "translated"],
    ["待翻译作品", data.document_states.untranslated || 0, "#/library", "untranslated"],
    ["原文已更新", data.document_states.stale || 0, "#/library", "stale"],
  ];
  const workList = data.recent_documents.length ? h("ul", { class: "summary-list" },
    data.recent_documents.map((work) => h("li", {},
      h("div", {}, workLink(work),
        h("small", { class: "row-meta" }, (providers[work.provider] || work.provider) + " · " + work.creator_id + " · " + work.segment_count + " 段")),
      workBadge(work)))) : empty("还没有作品", "从导入页添加原文，开始翻译和审校。", linkButton("导入作品", "#/imports"));
  const jobs = data.recent_jobs.length ? h("ul", { class: "summary-list" },
    data.recent_jobs.slice(0, 6).map((job) => h("li", {},
      h("div", {}, jobLink(job, jobName(job)), h("small", { class: "row-meta" }, formatDate(job.updated_at))),
      jobState(job)))) : empty("任务队列是空的", "提交翻译、迁移或打包后，可在任务页查看进度。");
  context.root.replaceChildren(
    pageTitle("总览", "查看作品状态、继续审校，或提交新的翻译任务。",
      [linkButton("打开作品库", "#/library"), linkButton("导入作品", "#/imports", "primary")]),
    ...[resumeLink(data.continue_reading)].filter(Boolean),
    h("section", { class: "stats-grid", "aria-label": "作品状态统计" }, stats.map(([label, count, href, tone]) =>
      h("a", { class: "stat-card " + tone, href, onClick: () => {
        context.libraryState.filters = tone === "library" ? {} : { status: tone };
        context.libraryState.offset = 0;
        context.saveShelf?.();
      } }, h("span", { class: "stat-label" }, label), h("strong", {}, String(count)),
      h("span", { class: "stat-arrow", "aria-hidden": "true" }, "↗")))),
    h("div", { class: "dashboard-grid" },
      panel("最近更新", workList, linkButton("全部作品", "#/library", "quiet-button")),
      panel("最近任务", jobs, linkButton("查看队列", "#/jobs", "quiet-button"))));
}

function jobResult(job,context) {
  if (!job.result) return null;
  const result = job.result;
  if (job.kind==="pixiv_sync") return syncResult(context,job);
  if (job.kind === "translate") {
    return h("div", { class: "stack" },
      h("div", { class: "actions" },
        linkButton("阅读译文", "#/read/" + result.document_id, "primary"),
        linkButton("审校译文", "#/library/" + result.document_id)),
      h("p", { class: "quiet" }, "版本 " + shortId(result.version_id) +
        (isCodex(job) ? " · 使用 Codex 额度" : " · 费用 " + (result.cost ?? "未知"))),
      Object.keys(result.usage || {}).length > 0 &&
        h("dl", { class: "fact-list" }, Object.entries(result.usage).map(([label, value]) =>
          h("div", {}, h("dt", {}, ({ prompt_tokens: "输入 token", completion_tokens: "输出 token",
            total_tokens: "总 token" })[label] || label), h("dd", {}, String(value))))));
  }
  if (job.kind === "package") return h("div", { class: "actions" }, linkButton("查看打包产物", "#/packages"));
  if (job.kind === "import") return h("div", { class: "stack" },
    h("p", {}, "处理 " + result.files + " 个文件 · " + result.documents + " 篇作品 · " + result.versions + " 个版本"),
    result.error_count != null && feedback(result.error_count + " 个错误", result.error_count ? "error" : "info"),
    linkButton("查看迁移报告", "#/imports/" + result.id));
  if (job.kind === "upload") return h("div", { class: "stack" },
    h("p", {}, "上传已完成 · " + result.name), linkButton("查看 Drive 收据", "#/packages"));
  return h("div", { class: "stack" },
    h("p", {}, "已入库 " + result.documents + " 篇 · 跳过 " + result.skipped + " 篇"),
    result.failures?.length ? h("ul", { class: "issue-list" },
      result.failures.map((failure) => h("li", {}, failure.source_id + " · " + failure.reason))) : null);
}

function jobReader(job, compact=false) {
  if (job?.kind!=="translate" || !/^[0-9a-f]{64}$/.test(job.payload?.document_id) || job.document_title===null) return null;
  const label=compact ? "阅读" : "打开作品";
  return linkButton(label,"#/read/"+job.payload.document_id,compact ? "quiet-button job-open" : "secondary",
    {"aria-label":label+" · "+(job.document_title || "原文")});
}

function returnLink(previous,server) {
  const last=previous || server;
  if (!last) return null;
  const index=last.id===server?.id ? server.index : null;
  return h("a",{class:"job-resume",href:(last.offline?"#/offline/":"#/read/")+last.id},
    h("strong",{},"← 继续阅读"),h("span",{},last.title),
    Number.isInteger(index) && h("small",{},"第 "+(index+1)+" 段"));
}

export async function showJobs(context, identity) {
  const content = h("div", { class: "jobs-layout" });
  const back = h("div",{class:"job-back"},returnLink(context.lastReader));
  const state = h("div", { class: "inline-status", "aria-live": "polite" });
  let fingerprint = "";
  const cursors = context.jobCursors || [null];
  let eventOffset = 0;
  let timer;
  let busy = false;
  let mutating = false;
  let pendingPage;
  const eventLimit = 40;

  context.root.replaceChildren(
    pageTitle("任务", "查看任务进度、执行记录和结果。", [button("刷新", () => update(true))]),
    back, state, content);
  content.replaceChildren(loading());

  function planNext() {
    window.clearTimeout(timer);
    if (context.active()) timer = window.setTimeout(() => update(), 2_500);
  }

  async function update(force = false, target = cursors) {
    if (!context.active() || busy || mutating) return;
    if (!force && document.hidden) {
      planNext();
      return;
    }
    busy = true;
    window.clearTimeout(timer);
    try {
      const cursor = target.at(-1);
      const jobs = await context.api("jobs?limit=40" + (cursor ? "&cursor=" + encodeURIComponent(cursor) : ""));
      const [job, events] = identity ? await Promise.all([
        context.api("jobs/" + identity),
        context.api("jobs/" + identity + "/events?offset=" + eventOffset + "&limit=" + eventLimit),
      ]) : [null, { items: [], total: 0 }];
      const config = waitingForMac(job) || jobs.items.some(waitingForMac)
        ? await context.api("config").catch(() => null) : null;
      if (!context.active()) return;
      state.replaceChildren();
      if (target !== cursors) cursors.splice(0, cursors.length, ...target);
      const visibleState = JSON.stringify([jobs, job, events, config?.codex_online, config?.codex_paired]);
      if (force || visibleState !== fingerprint) {
        fingerprint = visibleState;
        draw(jobs, job, events, config);
      }
    } catch (error) {
      if (context.active() && error.name !== "AbortError") {
        state.replaceChildren(feedback(error.message, "error"));
        if (!fingerprint) content.replaceChildren(button("重新加载任务", () => update(true)));
      }
    } finally {
      busy = false;
      if (pendingPage) {
        const next = pendingPage;
        pendingPage = null;
        update(true, next);
      } else {
        planNext();
      }
    }
  }

  function change(action, event) {
    const control = event.currentTarget;
    return context.perform(async () => {
      mutating = true;
      control.disabled = true;
      try {
        await context.api("jobs/" + identity + "/" + action, { method: "POST" });
        context.notify(action === "cancel" ? "已提交取消请求。" : "任务已重新排队。");
      } finally {
        control.disabled = false;
        mutating = false;
      }
      await update(true);
    });
  }

  function turnPage(next) {
    if (mutating) return;
    const target = next ? [...cursors, next] : cursors.slice(0, -1);
    if (busy) pendingPage = target;
    else update(true, target);
  }

  function draw(page, job, events, config) {
    const jobs = page.items;
    back.replaceChildren(...[returnLink(context.lastReader,page.last_read)].filter(Boolean));
    const queue = jobs.length ? h("ul", { class: "queue-list" },
      jobs.map((item) => h("li", { class: item.id === identity ? "active" : "" },
        h("a", { href: "#/jobs/" + item.id, "aria-current": item.id === identity ? "true" : null },
          h("div", {}, h("strong", {}, item.document_title || jobName(item)),
            h("small", { class: "row-meta" }, item.document_title && jobName(item)+" · ",
              formatDate(item.created_at), item.total>0 ? " · "+item.completed+"/"+item.total : " · "+shortId(item.id)),
            waitingForMac(item) && config && macStatus(config)),
          jobState(item)),jobReader(item,true)))) : empty("暂无任务", "在作品库选择作品，即可提交翻译或打包。", linkButton("前往作品库", "#/library"));
    const controls = job ? h("div", { class: "actions" },
      (job.status === "queued" || job.status === "running") && !job.cancel_requested &&
        button("取消任务", (event) => change("cancel", event)),
      (job.status === "failed" || job.status === "cancelled") && (job.kind === "translate"
        ? button("重试或切换方式", () => openTranslation(context, { retryJob: job }), "primary")
        : button("重试任务", (event) => change("retry", event), "primary"))) : null;
    const progress = job?.total > 0 && h("div", { class: "job-progress" },
      h("progress", { max: job.total, value: job.completed, "aria-label": "任务进度" }),
      h("span", {}, job.completed + " / " + job.total));
    const details = job && h("div", { class: "stack job-detail" },
      panel(job.document_title || jobName(job), h("div", { class: "stack" },
        job.document_title && h("small",{class:"quiet"},jobName(job)),
        job.status!=="succeeded" && jobReader(job),
        h("div", { class: "actions" }, jobState(job), h("span", { class: "quiet" }, "尝试 " + job.attempt + " 次")),
        waitingForMac(job) && feedback(!config ? "正在排队，暂时无法获取 Mac 状态。"
          : !config.codex_paired ? "Mac 未配对，任务仍在排队。请重新连接 Mac 上的 Codex。"
          : config.codex_online ? "Mac 在线，最多同时翻译两篇不同作品。当前任务正在排队，可以关闭页面。"
            : "Mac 离线，任务将在 Mac 上线后执行。可以关闭页面。"),
        progress,
        !["failed","cancelled"].includes(job.status) && job.progress && h("p", {}, job.progress),
        h("p", { class: "quiet" }, "最后更新 " + formatDate(job.updated_at)),
        job.error && feedback(job.error, "error"),
        job.kind==="pixiv_sync" && job.status==="queued" && (job.progress ? linkButton("本机连接说明","#/imports") : feedback("正在等待 Mac 接单。可关闭网页。")),
        jobResult(job,context)), controls),
      panel("执行日志", events.items.length
        ? h("div", {}, h("ol", { class: "event-list" }, events.items.map((item) =>
          h("li", {}, h("time", { datetime: item.created_at }, formatDate(item.created_at)),
            h("span", { class: item.level === "error" ? "error-text" : "" },
              ({ succeeded: "任务已完成。", cancelled: "任务已取消。" })[item.message] || item.message)))),
          h("div", { class: "actions event-pager" },
            eventOffset > 0 && button("更新日志", () => {
              eventOffset = Math.max(0, eventOffset - eventLimit);
              update(true);
            }, "quiet-button"),
            eventOffset + eventLimit < events.total && button("更早日志", () => {
              eventOffset += eventLimit;
              update(true);
            }, "quiet-button")))
        : h("p", { class: "quiet" }, "任务还没有执行日志。")));
    const pagination = h("nav", { class: "pager", "aria-label": "任务分页" },
      h("span", { class: "quiet" }, "第 " + cursors.length + " 页"),
      h("div", { class: "actions" },
        button("上一页", () => turnPage(null), "quiet-button", { disabled: cursors.length === 1 }),
        button("下一页", () => turnPage(page.next_cursor), "quiet-button", { disabled: !page.next_cursor })));
    content.replaceChildren(panel("任务队列", h("div", {}, queue,
      (cursors.length > 1 || page.next_cursor) && pagination), identity ? linkButton("返回队列", "#/jobs", "quiet-button") : null),
      ...[details].filter(Boolean));
  }

  context.signal.addEventListener("abort", () => window.clearTimeout(timer), { once: true });
  await update(true);
}

function reportView(report) {
  const facts = [
    ["扫描文件", report.files], ["作品", report.documents], ["版本", report.versions], ["跳过", report.skipped],
  ];
  const issues = (label, values) => values.length ? h("details", { class: "report-issues", open: label === "错误" },
    h("summary", {}, label + "（" + values.length + "）"),
    h("ul", { class: "issue-list" }, values.slice(0, 100).map((item) =>
      h("li", {}, h("strong", {}, item.path), h("span", {}, item.message)))),
    values.length > 100 && h("p", { class: "quiet" }, "另有 " + (values.length - 100) + " 条。下载完整报告查看。")) : null;
  const glossary = report.glossary || {};
  return h("div", { class: "report-view stack" },
    h("dl", { class: "fact-list report-counts" }, facts.map(([label, value]) =>
      h("div", {}, h("dt", {}, label), h("dd", {}, String(value))))),
    h("p", { class: "quiet" }, "术语 · 新增 " + (glossary.added || 0) + "，已存在 " + (glossary.unchanged || 0) +
      "，冲突 " + (glossary.conflicts || 0) + "，跳过 " + (glossary.skipped || 0)),
    issues("错误", report.errors), issues("提示", report.warnings),
    h("div", { class: "actions" }, button("下载完整报告", () =>
      saveJSON(report, (report.id ? "import-" + shortId(report.id) : "import-preview") + ".json"), "quiet-button")));
}

function localSourceForm(context) {
  const title = input({ name: "title", required: true, maxlength: 500 });
  const creator = input({ name: "creator_id", required: true, value: "local", maxlength: 256 });
  const identity = input({ name: "source_id", maxlength: 256 });
  const provider = select(Object.entries(providers), "local", { name: "provider" });
  const text = h("textarea", { name: "text", rows: 8, required: true, placeholder: "在此粘贴原文，每个非空行作为一段。" });
  const file = input({ type: "file", accept: ".txt,.json,text/plain,application/json" });
  const fileStatus = h("div", { "aria-live": "polite" });
  let metadata = {};
  const metadataView = h("div");
  let parsing = false;
  file.addEventListener("change", async () => {
    const entry = file.files[0];
    if (!entry || parsing) return;
    parsing = true;
    const controls = [file, title, creator, identity, provider, text, form.querySelector("button")];
    for (const control of controls) control.disabled = true;
    fileStatus.replaceChildren(loading());
    try {
      const content = await readTextFile(entry);
      const data = entry.name.toLowerCase().endsWith(".json") ? parseJSON(content)
        : await context.api("imports/parse-txt", { method: "POST", body: { filename: entry.name, text: content } });
      if (!context.active()) return;
      if (!data || typeof data.text !== "string") throw new Error("文件需要包含作品原文 text 字段。");
      title.value = typeof data.title === "string" ? data.title : "";
      creator.value = typeof data.creator_id === "string" ? data.creator_id : "local";
      identity.value = typeof data.source_id === "string" ? data.source_id : "";
      provider.value = Object.hasOwn(providers, data.provider) ? data.provider : "local";
      text.value = data.text;
      metadata = data.metadata ?? {};
      metadataView.replaceChildren(...(Object.keys(metadata).length ? [
        h("details", {}, h("summary", {}, "原文元数据"), h("pre", { class: "source-metadata" }, JSON.stringify(metadata, null, 2))),
      ] : []));
      fileStatus.replaceChildren(feedback("已载入文件，可先检查表单，再写入作品库。", "success"));
    } catch (error) {
      if (context.active()) fileStatus.replaceChildren(feedback(error.message, "error"));
    } finally {
      parsing = false;
      for (const control of controls) control.disabled = false;
    }
  });
  const form = h("form", { class: "stack" },
    field("选择 TXT / JSON 文件", file, "UTF-8，最多 20 MiB。也可直接粘贴。"), fileStatus,
    field("作品标题", title),
    h("div", { class: "form-grid" }, field("来源", provider), field("作者 ID", creator)),
    field("作品 ID", identity, "留空则生成新作品 ID。更新已有作品时，使用相同来源、作者和作品 ID。"),
    field("原文", text), metadataView);
  return submit(form, "保存到作品库", async () => {
    if (parsing) throw new Error("正在读取文件，请稍候。");
    identity.value ||= crypto.randomUUID();
    const work = await context.api("documents", { method: "POST", body: {
      provider: provider.value, creator_id: creator.value, source_id: identity.value,
      title: title.value, text: text.value, metadata,
    } });
    context.notify("原文已保存到作品库。");
    context.navigate("library/" + work.id);
  });
}

function downloadForm(context) {
  const provider = select([["pixiv", "Pixiv"], ["fanbox", "Fanbox"]], "pixiv", { name: "provider" });
  const author = input({ name: "creator_id", required: true, maxlength: 128, pattern: "[a-zA-Z0-9_\\-]{1,128}" });
  const count = input({ name: "limit", type: "number", min: 1, max: 500, value: "20", required: true });
  const configured = h("span", { "aria-live": "polite" });
  const update = () => {
    const ready = context.config[provider.value + "_configured"];
    configured.replaceChildren(badge(ready ? "已配置" : "未配置", ready ? "translated" : "stale"));
  };
  provider.addEventListener("change", update);
  update();
  return submit(h("form", { class: "stack" },
    h("div", { class: "form-grid" }, field("平台", provider), field("作品数量上限", count)),
    field("平台作者 ID", author), configured), "提交拉取任务", async () => {
    const job = await context.api("jobs", { method: "POST", body: {
      kind: "download", payload: { provider: provider.value, creator_id: author.value, limit: Number(count.value) },
    } });
    context.notify("拉取任务已加入队列。");
    context.navigate("jobs/" + job.id);
  });
}

export async function showImports(context, reportId) {
  if (reportId) {
    const report = await context.api("imports/" + reportId);
    if (context.active()) context.root.replaceChildren(
      pageTitle("迁移报告", report.relative_path || "整个导入目录", [], ["返回导入", "#/imports"]), reportView(report));
    return;
  }
  const [roots, history, pixiv] = await Promise.all([context.api("import-roots"), allPages(context.api, "imports"),
    context.api("pixiv/status").catch(()=>null)]);
  if (!context.active()) return;
  const previewRegion = h("div", { class: "stack preview-region", "aria-live": "polite" });
  let previewSequence = 0;
  const available = roots.items.filter((entry) => entry.id);
  const root = select(available.map((entry) => [entry.id, entry.label]), available[0]?.id, { name: "root_id" });
  const path = input({ name: "relative_path", placeholder: "留空则选择整个导入目录", maxlength: 4096 });
  for (const control of [root, path]) control.addEventListener("input", () => {
    previewSequence += 1;
    previewRegion.replaceChildren();
  });
  const migration = available.length ? h("div", { class: "stack" },
    submit(h("form", { class: "stack" },
      field("导入目录", root), field("根目录内的相对路径", path)), "预检导入", async () => {
      const request = ++previewSequence;
      const selection = { root_id: root.value, relative_path: path.value.trim() };
      previewRegion.replaceChildren();
      const result = await context.api("imports/preview", { method: "POST", body: selection });
      if (request !== previewSequence || !context.active()) return;
      previewRegion.replaceChildren(h("h3", {}, "预检报告"), reportView(result),
        button("确认导入", (event) => context.perform(async () => {
          const control = event.currentTarget;
          control.disabled = true;
          try {
            const job = await context.api("imports", { method: "POST", body: selection });
            context.notify("导入任务已加入队列。");
            context.navigate("jobs/" + job.id);
          } finally {
            control.disabled = false;
          }
        }), "primary"));
    }), previewRegion) : empty("没有可读取的导入目录", "请检查服务端 STUDIO_IMPORT_ROOTS。也可直接上传文件或粘贴原文。");

  const historyRegion = h("div");
  function drawHistory(offset) {
    const page = history.slice(offset, offset + 15);
    historyRegion.replaceChildren(h("ul", { class: "reports" }, page.map((item) => {
      const reportRegion = h("div", { class: "report-region" });
      const disclosure = h("details", { class: "report-disclosure", onToggle: () => {
        if (!disclosure.open || reportRegion.dataset.loaded) return;
        reportRegion.replaceChildren(loading());
        context.api("imports/" + item.id).then((report) => {
          if (!context.active()) return;
          reportRegion.dataset.loaded = "true";
          reportRegion.replaceChildren(reportView(report));
        }).catch((error) => {
          if (context.active()) reportRegion.replaceChildren(feedback(error.message, "error"),
            h("p", { class: "quiet" }, "可关闭报告后重新打开。"));
        });
      } }, h("summary", {},
        h("span", {}, h("strong", {}, item.relative_path || "整个导入目录"),
          h("small", { class: "row-meta" }, formatDate(item.created_at))),
        badge(item.documents + " 篇 · " + item.error_count + " 个错误", item.error_count ? "stale" : "neutral")),
      reportRegion);
      return h("li", {}, disclosure);
    })), ...[pager(offset, 15, history.length, drawHistory)].filter(Boolean));
  }
  if (history.length) drawHistory(0);
  context.root.replaceChildren(
    pageTitle("导入", "添加原文，或从配置好的旧工作区迁移原文和可验证版本。"),
    pixivPanel(context,pixiv),
    h("div", { class: "form-columns" },
      h("div", { class: "stack" },
        panel("从旧目录迁移", migration, null, "先预检读取范围，再确认加入导入队列。"),
        panel("从平台拉取", downloadForm(context), null, "使用服务端配置的账号凭据。")),
      panel("上传或粘贴原文", localSourceForm(context))),
    panel("迁移记录", history.length ? historyRegion :
      empty("没有迁移记录", "完成一次旧目录导入后，可以在这里查看报告。")));
}

export async function showGlossary(context) {
  const snapshot = await context.api("glossary");
  if (!context.active()) return;
  const { items } = snapshot;
  let revisionId = snapshot.revision_id;
  let offset = 0;
  const limit = 12;
  const glossaryRows = h("div", { class: "glossary-rows" });
  const dirty = h("span", { class: "quiet", "aria-live": "polite" });
  let changed = false;
  function markChanged() {
    changed = true;
    dirty.textContent = "有未保存的修改";
  }
  function render() {
    const visible = items.slice(offset, offset + limit);
    glossaryRows.replaceChildren(
      ...visible.map((entry, index) => {
        const linkedInput = (name, attributes = {}) => input({ value: entry[name], ...attributes,
          onInput: (event) => {
            entry[name] = event.currentTarget.value;
            markChanged();
          },
        });
        const provider = select([["", "不限来源"], ...Object.entries(providers)], entry.provider,
          { onChange: (event) => {
            entry.provider = event.currentTarget.value;
            markChanged();
          } });
        const creator = linkedInput("creator_id", { maxlength: 256 });
        const authorFields = h("div", { class: "form-grid" }, field("作者 ID", creator), field("作者来源", provider));
        function updateAuthorFields() {
          const author = entry.scope === "creator";
          authorFields.hidden = !author;
          creator.required = author;
        }
        const scope = select([["global", "全局"], ["creator", "按作者"]], entry.scope, { onChange: (event) => {
          entry.scope = event.currentTarget.value;
          updateAuthorFields();
          markChanged();
        } });
        updateAuthorFields();
        return h("fieldset", { class: "glossary-entry" },
          h("legend", {}, "术语 " + (offset + index + 1)),
          h("div", { class: "form-grid glossary-fields" },
            field("原文术语", linkedInput("source", { required: true })),
            field("中文译名", linkedInput("target", { required: true })),
            field("作用域", scope)),
          authorFields,
          h("div", { class: "actions" }, entry.legacy && badge("来自旧术语库"),
            button("移除此术语", () => {
              items.splice(offset + index, 1);
              if (offset > 0 && offset === items.length) offset -= limit;
              markChanged();
              render();
            }, "quiet-button")));
      }),
      ...[pager(offset, limit, items.length, (next) => {
        offset = next;
        render();
      })].filter(Boolean),
      ...[!items.length && empty("术语库是空的", "添加全局术语，或为某位作者指定译法。")].filter(Boolean));
  }
  const add = button("添加术语", () => {
    items.push({ source: "", target: "", scope: "global" });
    offset = Math.floor((items.length - 1) / limit) * limit;
    markChanged();
    render();
    glossaryRows.querySelector("fieldset:last-of-type input")?.focus();
  });
  const editor = h("fieldset", { class: "glossary-editor", "aria-label": "术语条目" }, glossaryRows);
  const form = submit(h("form", { class: "stack" }, editor), "保存术语", async () => {
    const payload = items.map(({ scope, creator_id, provider, ...entry }) => ({
      ...entry, scope, ...(scope === "creator" ? { creator_id, ...(provider ? { provider } : {}) } : {}),
    }));
    if (!changed) return "当前术语已保存。";
    editor.disabled = true;
    add.disabled = true;
    try {
      const saved = await context.api("glossary", {
        method: "PUT", body: { items: payload, expected_revision_id: revisionId },
      });
      revisionId = saved.revision_id;
      items.splice(0, items.length, ...saved.items);
      changed = false;
      dirty.textContent = "";
      render();
      return "术语已保存。";
    } finally {
      editor.disabled = false;
      add.disabled = false;
    }
  });
  render();
  context.root.replaceChildren(
    pageTitle("术语", "统一人名、地名和固定译法。匹配来源的作者规则优先。"),
    panel("术语表", form, h("div", { class: "actions" }, dirty, add)));
}

function driveLink(address) {
  try {
    const url = new URL(address);
    if (url.protocol === "https:" && ["drive.google.com", "docs.google.com"].includes(url.hostname)) {
      return h("a", { href: url.href, target: "_blank", rel: "noopener noreferrer" }, "在 Drive 中打开");
    }
  } catch { /* Receipts may have no browser link. */ }
  return null;
}

export async function showPackages(context) {
  const [packages, uploads] = await Promise.all([allPages(context.api, "packages"), allPages(context.api, "uploads")]);
  if (!context.active()) return;
  const region = h("div");
  const limit = 15;

  function draw(offset) {
    const current = packages.slice(offset, offset + limit);
    region.replaceChildren(h("ul", { class: "package-list" }, current.map((item) => h("li", {},
      h("div", { class: "package-info" },
        h("h3", {}, item.title), h("p", { class: "quiet" }, item.filename),
        h("p", { class: "quiet" }, formatBytes(item.size) + " · " + formatDate(item.created_at)),
        h("div", { class: "actions" }, badge(item.format.toUpperCase()),
          badge(item.variant === "zh" ? "中文" : "日中对照"), badge(item.documents.length + " 篇作品")),
        h("details", { class: "package-versions" }, h("summary", {}, "作品版本"),
          h("ul", { class: "issue-list" }, item.documents.map((work) => h("li", {},
            h("a", { href: "#/library/" + work.id + "/versions/" + work.version_id },
              "作品 " + shortId(work.id) + " · 版本 " + shortId(work.version_id))))))),
      h("div", { class: "actions package-actions" },
        ... (item.provenance_filename ? [button("下载溯源包", () => context.perform(async () => {
          saveBlob(await context.api("packages/" + item.id + "/provenance", {binary: true}), item.id.slice(0,10) + ".provenance.zip");
        }), "quiet-button")] : []),
        button("下载", (event) => context.perform(async () => {
          const control = event.currentTarget;
          control.disabled = true;
          try {
            const blob = await context.api("packages/" + item.id + "/download", { binary: true });
            saveBlob(blob, item.filename);
            context.notify("下载已开始。");
          } finally {
            control.disabled = false;
          }
        }), "primary", { "aria-label": "下载 " + item.title }),
        button("上传 Drive", () => context.perform(async () => {
          const job = await context.api("jobs", { method: "POST", body: {
            kind: "upload", payload: { package_id: item.id },
          } });
          context.notify("上传任务已加入队列。");
          context.navigate("jobs/" + job.id);
        }), "secondary", { "aria-label": "上传 Drive " + item.title, disabled: !context.config.drive_configured }))))),
      ...[pager(offset, limit, packages.length, draw)].filter(Boolean));
  }
  if (packages.length) draw(0);
  const receiptsRegion = h("div");
  function receipts(offset) {
    const visible = uploads.slice(offset, offset + limit);
    receiptsRegion.replaceChildren(h("ul", { class: "summary-list receipts-list" }, visible.map((receipt) => h("li", {},
      h("div", {}, h("strong", {}, receipt.name),
        h("small", { class: "row-meta" }, formatBytes(receipt.size) + " · " + formatDate(receipt.uploaded_at)),
        h("small", { class: "row-meta" }, "文件 ID " + receipt.file_id)),
      h("div", { class: "actions" }, badge("已上传", "translated"), driveLink(receipt.web_view_link))))),
      ...[pager(offset, limit, uploads.length, receipts)].filter(Boolean));
  }
  if (uploads.length) receipts(0);
  context.root.replaceChildren(
    pageTitle("产物", "下载已打包的文件，查看 Google Drive 上传收据。", [linkButton("去作品库打包", "#/library")]),
    panel("打包文件", packages.length ? region :
      empty("暂无产物", "在作品库选择已翻译作品并创建打包任务。", linkButton("前往作品库", "#/library")),
    badge(context.config.drive_configured ? "Drive 已配置" : "Drive 未配置",
      context.config.drive_configured ? "translated" : "neutral")),
    panel("Drive 上传收据", uploads.length ? receiptsRegion :
      empty("暂无上传收据", "完成一次 Drive 上传后，收据会显示在这里。")));
}

const connections = [
  ["llm_configured", "API 模型", ["STUDIO_LLM_MODEL", "STUDIO_LLM_BASE_URL", "STUDIO_LLM_API_KEY"]],
  ["pixiv_configured", "Pixiv 服务端单作者下载", ["STUDIO_PIXIV_REFRESH_TOKEN"]],
  ["fanbox_configured", "Fanbox", ["STUDIO_FANBOX_SESSION_ID"]],
  ["drive_configured", "Google Drive", ["STUDIO_DRIVE_FOLDER_ID", "STUDIO_GOOGLE_ACCESS_TOKEN", "STUDIO_GOOGLE_CLIENT_ID",
    "STUDIO_GOOGLE_CLIENT_SECRET", "STUDIO_GOOGLE_REFRESH_TOKEN"]],
];

export async function showSettings(context) {
  const config = await context.api("config");
  if (!context.active()) return;
  context.root.replaceChildren(
    pageTitle("设置", "查看服务端连接配置。连接结果以任务记录为准。", [button("刷新状态", context.refresh)]),
    h("div", { class: "settings-grid" },
      panel("Codex", h("div", { class: "stack" },
        h("p", {}, "通过 Mac 上已登录的 ChatGPT 账号翻译。只有主动提交或重试 Codex 任务才会使用该账号的 Codex 额度。"),
        h("p", { class: "quiet" }, config.codex_paired
          ? "在线状态取决于 Mac 最近是否连接工作台。休眠时任务排队等待，手机可以关闭页面。"
          : "配对前，可在翻译方式中选择外部 Agent，手动交换 JSON 任务包。")), macStatus(config)),
      connections.map(([key, label, variables]) =>
        panel(label, h("div", { class: "stack" },
          key === "llm_configured" && h("p", {}, "模型 " + (config.model || "未指定")),
          h("ul", { class: "variable-list" }, variables.map((variable) => h("li", {}, h("code", {}, variable))))),
        badge(config[key] ? "已配置" : "未配置", config[key] ? "translated" : "neutral")))));
}
