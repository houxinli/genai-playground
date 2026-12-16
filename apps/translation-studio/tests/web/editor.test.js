import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { setImmediate } from "node:timers/promises";
import { test } from "node:test";
import { showReader } from "../../studio/web/reader.js";
import { showDocument, showLibrary } from "../../studio/web/library.js";
import { showDashboard, showGlossary, showJobs, showImports, showSettings } from "../../studio/web/operations.js";
import { Drafts } from "../../studio/web/state.js";

class Element extends EventTarget {
  constructor(tag) {
    super();
    this.tag = tag;
    if (tag === "input" || tag === "textarea") this.value = "";
    this.children = [];
    this.attributes = {};
    this.classList = { add() {}, toggle() {} };
    this.style = { setProperty() {} };
  }

  setAttribute(key, value) {
    this.attributes[key] = String(value);
    if (key === "readonly") this.readOnly = true;
    if (key === "hidden") this.hidden = true;
  }

  removeAttribute(key) { delete this.attributes[key]; }

  append(...children) {
    this.children.push(...children);
    for (const child of children) {
      if (child instanceof Element) child.parent = this;
    }
  }

  replaceChildren(...children) {
    this.children = [];
    this.append(...children);
  }

  get textContent() {
    return this.children.map((child) => child instanceof Element ? child.textContent : String(child)).join("");
  }

  set textContent(value) {
    this.replaceChildren(value);
  }

  querySelector(selector) {
    if (selector.startsWith("[data-index=")) {
      return this.find((element) => selector === '[data-index="' + element.attributes["data-index"] + '"]');
    }
    return this.find((element) => element.tag === selector);
  }

  find(predicate) {
    for (const child of this.children) {
      if (!(child instanceof Element)) continue;
      const match = predicate(child) ? child : child.find(predicate);
      if (match) return match;
    }
  }

  focus() {}
  remove() {
    if (this.parent) this.parent.children = this.parent.children.filter((child) => child !== this);
  }

  showModal() { this.open = true; }

  close() {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  }

  click() {
    this.dispatchEvent(new Event("click"));
  }
}

function locateButton(root, label) {
  return root.find((element) => element.tag === "button" && element.textContent === label);
}

function type(element, value) {
  element.value = value;
  element.dispatchEvent(new Event("input"));
}

function editorLocked(element) {
  for (let cursor = element; cursor; cursor = cursor.parent) {
    if (cursor.disabled) return true;
  }
  return false;
}

function setup(t, api) {
  const document = { createElement: (tag) => new Element(tag), body: new Element("body") };
  t.mock.method(URL, "createObjectURL", (blob) => {
    downloads.push(blob);
    return "blob:fixture";
  });
  const restoreTimeout = globalThis.setTimeout;
  const restoreDocument = globalThis.document;
  globalThis.setTimeout = (...args) => restoreTimeout(...args).unref();
  globalThis.document = document;
  t.after(() => {
    globalThis.document = restoreDocument;
    globalThis.setTimeout = restoreTimeout;
  });
  const downloads = [];
  const context = {
    root: new Element("main"), api, config: {}, active: () => true,
    drafts: new Drafts(), persistDrafts() {}, notify() {}, perform: (operation) => operation(),
  };
  return { context, downloads };
}

const workId = "a".repeat(64);
const revision1 = "b".repeat(64);
const revision2 = "c".repeat(64);
const version1 = "d".repeat(64);
const version2 = "e".repeat(64);

function work(revision = revision1, version = version1) {
  const segments = [0, 1].map((index) => ({
    id: revision + index, index, source: "日文原文。", text: "原来的译文。", flags: [],
  }));
  return {
    id: workId, revision_id: revision, latest_revision_id: revision, provider: "local", creator_id: "test",
    title: "合成作品", version_id: version, current_version_id: version, segments, versions: [],
    segment_count: segments.length, segments_total: segments.length,
  };
}

test("result template after reopening a changed work uses the previously exported bundle file", async (t) => {
  let current = work();
  let bundleGets = 0;
  const { context, downloads } = setup(t, async (path) => {
    if (!path.endsWith("/bundle")) return current;
    bundleGets += 1;
    return {
      schema_version: 1, bundle_id: current.revision_id === revision1 ? "1".repeat(64) : "2".repeat(64),
      document_id: workId, revision_id: current.revision_id, base_version_id: current.current_version_id,
      segments: current.segments.map(({ id, index, source }) => ({ id, index, source })), glossary: [],
    };
  });

  await showDocument(context, workId);
  locateButton(context.root, "导出任务包").click();
  await setImmediate();
  const original = JSON.parse(await downloads[0].text());

  current = work(revision2, version2);
  context.root = new Element("main");
  await showDocument(context, workId);
  const file = context.root.find((element) => element.tag === "input" &&
    element.attributes.name === "original_bundle");
  file.files = [new File([downloads[0]], "bundle-original.json")];
  locateButton(context.root, "下载结果模板").parent.parent.dispatchEvent(new Event("submit"));
  await setImmediate();
  const template = JSON.parse(await downloads[1].text());
  assert.equal(template.bundle_id, original.bundle_id);
  assert.equal(template.revision_id, revision1);
  assert.equal(template.base_version_id, version1);
  assert.deepEqual(template.translations, ["", ""]);
  assert.equal(bundleGets, 1);
});

test("glossary save blocks edits and add/remove controls while a PUT is pending", async (t) => {
  const revision = "1".repeat(64);
  const original = { source: "雨", target: "雨水", scope: "global" };
  const pending = Promise.withResolvers();
  const requests = [];
  const { context } = setup(t, async (_path, options) => {
    if (!options) return { items: [original], revision_id: revision };
    requests.push(options.body);
    return pending.promise;
  });
  await showGlossary(context);
  const target = context.root.find((node) => node.tag === "input" && node.value === "雨水");
  type(target, "雨");
  const form = context.root.querySelector("form");
  form.dispatchEvent(new Event("submit"));
  try {
    assert.equal(requests.length, 1);
    assert.equal(editorLocked(target), true, "active inputs must be locked");
    assert.equal(editorLocked(locateButton(context.root, "添加术语")), true, "adding must be locked");
    assert.equal(editorLocked(locateButton(context.root, "移除此术语")), true, "removing must be locked");
    assert.equal(requests[0].expected_revision_id, revision);
  } finally {
    pending.resolve({ items: [requests[0].items[0]], revision_id: "2".repeat(64) });
  }
  await setImmediate();
  const saved = context.root.find((node) => node.tag === "input" && node.value === "雨");
  assert.equal(editorLocked(saved), false);
  assert.equal(editorLocked(locateButton(context.root, "添加术语")), false);
});

test("opening another segment cannot re-enable an editor with a pending PATCH", async (t) => {
  const pending = Promise.withResolvers();
  const requests = [];
  let current = work();
  const { context } = setup(t, async (_path, options) => {
    if (!options) return current;
    requests.push(options.body);
    return pending.promise;
  });
  await showDocument(context, workId);
  const segment = (index) => context.root.querySelector('[data-index="' + index + '"]');
  locateButton(segment(0), "编辑译文").click();
  const first = segment(0).querySelector("textarea");
  type(first, "先提交的译文。");
  segment(0).querySelector("form").dispatchEvent(new Event("submit"));
  try {
    assert.equal(first.readOnly, true);
    locateButton(segment(1), "编辑译文").click();
    type(segment(1).querySelector("textarea"), "第二段草稿。");
    const nextEditor = segment(0).querySelector("textarea");
    assert.equal(nextEditor.readOnly, true, "rendered editor must also remain read-only");
    assert.equal(locateButton(segment(0), "保存译文").disabled, true);
    assert.equal(locateButton(segment(0), "关闭编辑").disabled, true);
    assert.equal(requests.length, 1);
  } finally {
    current = work(revision1, version2);
    current.segments[0].text = requests[0].text;
    pending.resolve({ id: version2 });
  }
  await setImmediate();
  assert.equal(segment(0).querySelector("textarea"), undefined);
  assert.equal(segment(1).querySelector("textarea").textContent, "第二段草稿。");
});

async function submitFile(t, button, file) {
  const form = button.parent.parent;
  form.querySelector("input").files = [file];
  const finished = Promise.withResolvers();
  const removeAttribute = form.removeAttribute.bind(form);
  t.mock.method(form, "removeAttribute", (name) => {
    removeAttribute(name);
    if (name === "aria-busy") finished.resolve();
  });
  form.dispatchEvent(new Event("submit"));
  await finished.promise;
  return form;
}

test("template handler accepts a generated bundle larger than the HTTP upload limit", async (t) => {
  const uploadLimit = 20 * 1024 * 1024;
  const digest = (value) => createHash("sha256").update(JSON.stringify(value)).digest("hex");
  const source = "庭".repeat(80);
  const segments = Array.from({ length: 65_000 }, (_, index) => ({
    id: digest([revision1, index, source]), index, source,
  }));
  const core = {
    base_version_id: version1, document_id: workId, glossary: [],
    revision_id: revision1, schema_version: 1, segments,
  };
  const bundle = { ...core, bundle_id: digest(core) };
  const sourceInput = JSON.stringify({
    provider: "local", creator_id: "test", source_id: "large", title: "合成作品",
    text: Array(segments.length).fill(source).join("\n"),
  });
  assert.ok(Buffer.byteLength(sourceInput) < uploadLimit);
  const { context, downloads } = setup(t, async (path) => path.endsWith("/bundle") ? bundle : work());

  await showDocument(context, workId);
  locateButton(context.root, "导出任务包").click();
  await setImmediate();
  const original = new File([downloads[0]], "bundle-large.json", { type: "application/json" });
  assert.ok(original.size > uploadLimit);
  const form = await submitFile(t, locateButton(context.root, "下载结果模板"), original);

  assert.equal(downloads.length, 2, form.textContent);
  const template = JSON.parse(await downloads[1].text());
  assert.equal(template.bundle_id, bundle.bundle_id);
  assert.equal(template.translations.length, segments.length);
  assert.ok(downloads[1].size < uploadLimit);
});

test("Agent result upload handler rejects files over 20 MiB before attempting the request", async (t) => {
  const payload = JSON.stringify({
    schema_version: 1, bundle_id: "1".repeat(64), document_id: workId,
    revision_id: revision1, base_version_id: version1, producer: "fixture",
    translations: ["x".repeat(20 * 1024 * 1024)],
  });
  let uploads = 0;
  const { context } = setup(t, async (_path, options) => {
    if (options?.method === "POST") uploads += 1;
    return work();
  });
  await showDocument(context, workId);

  const form = await submitFile(t, locateButton(context.root, "导入结果"), new File([payload], "result.json"));
  assert.match(form.textContent, /文件超过 20 MiB/);
  assert.equal(uploads, 0);
});


function jobEnvironment(t, context) {
  const oldWindow = globalThis.window;
  globalThis.window = { setTimeout: () => 0, clearTimeout() {} };
  t.after(() => { globalThis.window = oldWindow; });
  context.signal = new AbortController().signal;
}

test("queue pagination handlers open older jobs and return to the first page", async (t) => {
  const { context } = setup(t, async (path) => {
    const url = new URL(path, "https://studio.invalid/");
    const older = url.searchParams.get("cursor") === workId;
    return { items: [{ id: older ? version2 : workId, kind: "import", status: "queued" }],
      next_cursor: older ? null : workId };
  });
  jobEnvironment(t, context);
  await showJobs(context);
  const next = locateButton(context.root, "下一页");
  assert.ok(next);
  next.click();
  await setImmediate();
  assert.ok(context.root.find((e) => e.attributes.href === "#/jobs/" + version2));
  locateButton(context.root, "上一页").click();
  await setImmediate();
  assert.ok(context.root.find((e) => e.attributes.href === "#/jobs/" + workId));
});

test("finished partial import links to its own report and displays the error count", async (t) => {
  const id = "d".repeat(32);
  const job = { id: workId, kind: "import", status: "succeeded", result: {
    files: 3, documents: 1, versions: 0, error_count: 2, id } };
  const report = {id, relative_path: "原定文件", files: 3, documents: 1, versions: 0, skipped: 2,
    errors: [{path: "bad.txt", message: "原文为空。"}], warnings: []};
  const { context } = setup(t, async (path) => {
    if (path === "imports/" + id) return report;
    return path === "jobs/" + workId ? job : {items: [], total: 0};
  });
  jobEnvironment(t, context);
  await showJobs(context, workId);
  assert.ok(context.root.find((e) => e.attributes.href === "#/imports/" + id));
  assert.match(context.root.textContent, /2 个错误/);
  await showImports(context, id);
  assert.match(context.root.textContent, /原定文件/);
  assert.match(context.root.textContent, /bad.txt/);
});

test("uploaded TXT preview locks edits while pending and retains parsed identity and metadata on Save", async (t) => {
  const pending = Promise.withResolvers();
  let saved;
  const source = {title: "作品名", provider: "pixiv", creator_id: "10", source_id: "20",
    text: "第一段。", metadata: {tags: ["桜"]}};
  const { context } = setup(t, async (path, options) => {
    if (path === "imports/parse-txt") return pending.promise;
    if (path === "documents") { saved = options.body; return { id: workId }; }
    return { items: [], total: 0 };
  });
  context.navigate = () => {};
  await showImports(context);
  const file = context.root.find((e) => e.attributes.type === "file");
  file.files = [new File(["---\nnovel_id: 20\n---\n第一段。"], "001.txt")];
  file.dispatchEvent(new Event("change"));
  await setImmediate();
  const title = context.root.find((e) => e.attributes.name === "title");
  const save = locateButton(context.root, "保存到作品库");
  assert.ok(editorLocked(title) && editorLocked(save));
  pending.resolve(source);
  await setImmediate();
  assert.equal(title.value, source.title);
  assert.match(context.root.textContent, /桜/);
  title.value = "手改标题";
  let form = save.parent;
  while (form.tag !== "form") form = form.parent;
  form.dispatchEvent(new Event("submit"));
  await setImmediate();
  assert.deepEqual(saved, {...source, title: "手改标题"});
});

test("retrying a failed queue page request advances only one page", async (t) => {
  let fail = true;
  const { context } = setup(t, async (path) => {
    const older = new URL(path, "https://studio.invalid/").searchParams.has("cursor");
    if (older && fail) {
      fail = false;
      throw new Error("稍后重试");
    }
    return {items: [{id: older ? version2 : workId, kind: "import", status: "queued"}],
      next_cursor: older ? null : workId};
  });
  jobEnvironment(t, context);
  await showJobs(context);
  locateButton(context.root, "下一页").click();
  await setImmediate();
  assert.match(context.root.textContent, /稍后重试/);
  locateButton(context.root, "下一页").click();
  await setImmediate();
  assert.match(context.root.textContent, /第 2 页/);
  locateButton(context.root, "上一页").click();
  await setImmediate();
  assert.ok(context.root.find((e) => e.attributes.href === "#/jobs/" + workId));
});

function selectMethod(dialog, value) {
  const radio = dialog.find((control) => control.attributes.type === "radio" && control.value === value);
  assert.ok(radio);
  if (!radio.disabled) {
    radio.checked = true;
    radio.dispatchEvent(new Event("change"));
  }
  return radio;
}

async function openPicker(context, label, root = context.root) {
  locateButton(root, label).click();
  await setImmediate();
  const dialog = context.root.querySelector("dialog");
  assert.ok(dialog?.open);
  return dialog;
}

test("untranslated reader checks current Mac status and never queues until explicit submit", async (t) => {
  const posts = [];
  const pending = Promise.withResolvers();
  const { context } = setup(t, async (path, options) => {
    if (path === "config") return { codex_paired: true, codex_online: false, llm_configured: false };
    if (options) {
      posts.push([path, options]);
      return pending.promise;
    }
    return work(revision1, null);
  });
  jobEnvironment(t, context);
  const storage = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value: { getItem: () => "off" } });
  t.after(() => {
    if (storage) Object.defineProperty(globalThis, "localStorage", storage);
    else delete globalThis.localStorage;
  });
  Object.assign(window, { addEventListener() {}, matchMedia: () => ({ matches: true }) });
  Object.assign(document, { addEventListener() {}, querySelector() {} });
  context.config = { llm_configured: true };
  let route;
  context.navigate = (value) => { route = value; };
  await showReader(context, workId);
  const dialog = await openPicker(context, "翻译这篇");
  assert.equal(selectMethod(dialog, "api").disabled, true);
  assert.match(dialog.textContent, /Mac 离线/);
  assert.match(dialog.textContent, /Codex 额度/);
  assert.ok(dialog.find((e) => e.tag === "button" && e.disabled));
  selectMethod(dialog, "codex");
  assert.equal(posts.length, 0);
  const submit = locateButton(dialog, "提交 Codex 翻译");
  submit.click();
  assert.equal(submit.disabled, true);
  submit.click();
  pending.resolve({ id: version1 });
  await setImmediate();
  assert.deepEqual(posts, [["jobs", { method: "POST", body: { kind: "translate", payload: {
    executor: "codex", document_id: workId, revision_id: revision1, base_version_id: null,
  } } }]]);
  assert.equal(route, "jobs/" + version1);
});

test("review offers manual JSON exchange without sending a translation job", async (t) => {
  const requests = [];
  const { context, downloads } = setup(t, async (path, options) => {
    if (path === "config") return { codex_paired: false, llm_configured: false };
    if (path.endsWith("/bundle")) return { bundle_id: version1 };
    if (options) requests.push(path);
    return work();
  });
  context.navigate = () => {};
  await showDocument(context, workId);
  const dialog = await openPicker(context, "全文翻译");
  assert.equal(selectMethod(dialog, "codex").disabled, true);
  assert.match(dialog.textContent, /未配对/);
  selectMethod(dialog, "agent");
  locateButton(dialog, "导出任务包").click();
  await setImmediate();
  assert.equal(downloads.length, 1);
  await submitFile(t, locateButton(dialog, "导入结果"), new File(["{}"], "result.json"));
  assert.deepEqual(requests, ["documents/" + workId + "/result"]);
});

test("segment retry keeps the selected index and cannot send a full Agent bundle", async (t) => {
  const requests = [];
  const { context } = setup(t, async (path, options) => {
    if (path === "config") return { codex_paired: true, codex_online: true, llm_configured: true, model: "test-model" };
    if (!options) return work();
    requests.push(options.body);
    throw new Error("版本冲突");
  });
  await showDocument(context, workId);
  const segment = context.root.querySelector('[data-index="1"]');
  const dialog = await openPicker(context, "单段重译", segment);
  assert.match(dialog.textContent, /第 2 段/);
  assert.match(dialog.textContent, /test-model/);
  assert.equal(selectMethod(dialog, "agent").disabled, true);
  selectMethod(dialog, "api");
  assert.equal(requests.length, 0);
  locateButton(dialog, "提交 API 翻译").click();
  await setImmediate();
  assert.deepEqual(requests, [{ kind: "translate", payload: {
    executor: "api", document_id: workId, base_version_id: version1, revision_id: revision1, segment_indices: [1],
  } }]);
  assert.match(dialog.textContent, /版本冲突/);
  assert.equal(dialog.open, true);
});

test("batch applies one choice, retaining only rejected works in the selection", async (t) => {
  const works = [work(), { ...work(revision2, null), id: version2 }];
  const requests = [];
  const { context } = setup(t, async (path, options) => {
    if (path === "config") return { codex_paired: true, codex_online: true };
    if (!options) return shelfPage(works);
    requests.push(options.body.payload);
    if (requests.length === 2) throw new Error("版本冲突");
    return { id: workId };
  });
  context.selection = new Map(works.map((doc) => [doc.id, doc]));
  context.libraryState = { filters: {}, offset: 0 };
  await showLibrary(context);
  const dialog = await openPicker(context, "批量翻译");
  assert.match(dialog.textContent, /2 篇/);
  selectMethod(dialog, "codex");
  assert.equal(requests.length, 0);
  locateButton(dialog, "提交 Codex 翻译").click();
  await setImmediate();
  assert.deepEqual(requests, works.map((doc) => ({
    executor: "codex", document_id: doc.id, base_version_id: doc.current_version_id, revision_id: doc.revision_id,
  })));
  assert.deepEqual([...context.selection.keys()], [version2]);
});

function translationJob(t, job, requests, config = { codex_paired: true, codex_online: false }) {
  const { context } = setup(t, async (path, options) => {
    if (options) {
      requests.push([path, options]);
      return { id: version2 };
    }
    if (path === "config") return config;
    if (path.startsWith("documents/")) return work();
    if (path === "jobs/" + job.id) return job;
    if (path.startsWith("jobs?")) return { items: [job] };
    return { items: [], total: 0 };
  });
  jobEnvironment(t, context);
  context.navigate = () => {};
  return context;
}

test("a failed legacy API job can switch to Codex without retrying the broken API", async (t) => {
  const payload = {
    document_id: workId, revision_id: revision1, base_version_id: version1, segment_indices: [1], model: "old",
  };
  const job = { id: version1, kind: "translate", status: "failed", payload };
  const requests = [];
  const context = translationJob(t, job, requests);
  await showJobs(context, job.id);
  assert.match(context.root.textContent, /API 翻译/);
  assert.equal(locateButton(context.root, "重试任务"), undefined);
  const dialog = await openPicker(context, "重试或切换方式");
  assert.equal(selectMethod(dialog, "api").disabled, true);
  assert.equal(requests.length, 0);
  selectMethod(dialog, "codex");
  locateButton(dialog, "提交 Codex 翻译").click();
  await setImmediate();
  assert.deepEqual(requests, [["jobs", { method: "POST", body: { kind: "translate", payload: {
    document_id: workId, revision_id: revision1, base_version_id: version1, segment_indices: [1], executor: "codex",
  } } }]]);
});

test("a same-method retry requires a choice and reuses its job", async (t) => {
  const payload = { document_id: workId, revision_id: revision1, base_version_id: version1, executor: "codex" };
  const job = { id: version1, kind: "translate", status: "cancelled", payload };
  const requests = [];
  const context = translationJob(t, job, requests);
  await showJobs(context, job.id);
  const dialog = await openPicker(context, "重试或切换方式");
  selectMethod(dialog, "codex");
  assert.equal(requests.length, 0);
  locateButton(dialog, "重试 Codex 翻译").click();
  await setImmediate();
  assert.deepEqual(requests, [["jobs/" + version1 + "/retry", { method: "POST" }]]);
});

test("queued and completed Codex jobs show the Mac state, cancellation and reader link", async (t) => {
  const job = { id: version1, kind: "translate", status: "queued", payload: { executor: "codex", document_id: workId } };
  const requests = [];
  const context = translationJob(t, job, requests);
  await showJobs(context, job.id);
  assert.match(context.root.textContent, /Codex 翻译/);
  assert.match(context.root.textContent, /Mac 离线/);
  locateButton(context.root, "取消任务").click();
  await setImmediate();
  assert.equal(requests[0][0], "jobs/" + job.id + "/cancel");
  job.status = "succeeded";
  job.result = { document_id: workId, version_id: version2 };
  locateButton(context.root, "刷新").click();
  await setImmediate();
  assert.ok(context.root.find((e) => e.attributes.href === "#/read/" + workId));
  await showSettings(context);
  assert.match(context.root.textContent, /Codex/);
  assert.match(context.root.textContent, /Mac 离线/);
});

test("changing the configured API model starts a fresh job after explicit submission", async (t) => {
  const payload = { document_id: workId, revision_id: revision1, base_version_id: version1, model: "" };
  const requests = [];
  const job = { id: version1, kind: "translate", status: "failed", payload };
  const context = translationJob(t, job, requests, { llm_configured: true, model: "current" });
  await showJobs(context, job.id);
  const dialog = await openPicker(context, "重试或切换方式");
  selectMethod(dialog, "api");
  assert.equal(requests.length, 0);
  locateButton(dialog, "提交 API 翻译").click();
  await setImmediate();
  assert.deepEqual(requests, [["jobs", { method: "POST", body: { kind: "translate", payload: {
    document_id: workId, revision_id: revision1, base_version_id: version1, executor: "api",
  } } }]]);
});

test("switching a stale translation job directs the user to review the changed work", async (t) => {
  const payload = { document_id: workId, revision_id: revision2, base_version_id: version1, segment_indices: [0] };
  const requests = [];
  const job = { id: version1, kind: "translate", status: "failed", payload };
  const context = translationJob(t, job, requests);
  await showJobs(context, job.id);
  const dialog = await openPicker(context, "重试或切换方式");
  assert.match(dialog.textContent, /已更新/);
  assert.ok(dialog.find((e) => e.attributes.href === "#/library/" + workId));
  assert.equal(dialog.querySelector("input"), undefined);
  assert.equal(requests.length, 0);
});

test("paging an old translation cannot authorize replacement of a newer edit", async t => {
  const posts=[];
  const { context }=setup(t,async(path,options)=>{
    if(path==="config")return {codex_paired:true,codex_online:true};
    if(options){posts.push(options.body.payload);throw Error("版本冲突");}
    const second=path.includes("/versions/");
    const value=work();
    value.segments_total=value.segment_count=61;
    if(second){value.current_version_id=version2;value.segments[0].index=59;value.segments[1].index=60;}
    return value;
  });
  jobEnvironment(t,context);
  const storage=Object.getOwnPropertyDescriptor(globalThis,"localStorage");
  Object.defineProperty(globalThis,"localStorage",{configurable:true,value:{getItem:()=>"off"}});
  t.after(()=>{if(storage)Object.defineProperty(globalThis,"localStorage",storage);else delete globalThis.localStorage;});
  Object.assign(window,{addEventListener(){},matchMedia:()=>({matches:false})});
  Object.assign(document,{addEventListener(){},querySelector(){}});
  await showReader(context,workId);
  locateButton(context.root,"下一页").click();
  await setImmediate();
  assert.match(context.root.textContent,/第 2 \/ 2 页/);
  const dialog=await openPicker(context,"重新翻译");
  selectMethod(dialog,"codex");
  locateButton(dialog,"提交 Codex 翻译").click();
  await setImmediate();
  assert.equal(posts[0].base_version_id,version1);
});

function shelfPage(items, offset = 0, total = items.length, resume = []) {
  return {
    items, offset, limit: 20, total, total_documents: total, continue_reading: resume,
    creators: [{ id: "test", name: "作者甲" }, { id: "22", name: "作者乙" }],
  };
}

test("the shelf requests a single page, restores filters and keeps selections across pages", async (t) => {
  const paths = [];
  const first = Array.from({ length: 20 }, (_, i) => ({
    ...work(), title: "作品" + i, id: i.toString(16).padStart(64, "0"),
  }));
  const { context } = setup(t, async path => {
    paths.push(path);
    assert.ok(path.startsWith("shelf?"));
    const params = new URLSearchParams(path.split("?")[1]);
    assert.equal(params.get("limit"), "20");
    assert.equal(params.get("search"), "雨 & 雪");
    return params.get("offset") === "0" ? shelfPage(first, 0, 21) : shelfPage([work()], 20, 21);
  });
  context.selection = new Map();
  context.libraryState = { filters: { search: "雨 & 雪" }, offset: 0 };
  await showLibrary(context);
  assert.equal(paths.length, 1);
  assert.match(context.root.textContent, /作者乙/);
  function choose(name) {
    const checkbox = context.root.find(e => e.attributes["aria-label"] === "选择 " + name);
    checkbox.checked = true;
    checkbox.dispatchEvent(new Event("change"));
  }
  choose("作品0");
  locateButton(context.root, "下一页").click();
  await setImmediate();
  choose("合成作品");
  await showLibrary(context);
  assert.equal(paths.length, 3);
  assert.equal(context.libraryState.offset, 20);
  assert.deepEqual([...context.selection.keys()], [first[0].id, workId]);
  assert.match(context.root.textContent, /已选择 2 篇/);
  assert.equal(context.root.find(e => e.attributes.type === "search").value, "雨 & 雪");
});

test("shelf ignores late filter responses and updates server favorites", async (t) => {
  const writes = [];
  let finishSlow;
  const { context } = setup(t, async (path, options) => {
    if (options) {
      writes.push([path, options]);
      return { favorite: true };
    }
    const params = new URLSearchParams(path.split("?")[1]);
    if (params.get("reading") === "unread") return new Promise(resolve => { finishSlow = resolve; });
    return shelfPage([{ ...work(), reading: { index: 0, fraction: .5, favorite: !!writes.length } }]);
  });
  context.selection = new Map();
  context.libraryState = { filters: {}, offset: 0 };
  await showLibrary(context);
  const select = context.root.find(e => e.attributes.name === "reading");
  for (const value of ["unread", "reading"]) {
    select.value = value;
    select.dispatchEvent(new Event("change"));
  }
  await setImmediate();
  finishSlow(shelfPage([]));
  await setImmediate();
  assert.match(context.root.textContent, /25%/);
  context.root.find(e => e.attributes["aria-label"] === "收藏 合成作品").click();
  await setImmediate();
  assert.deepEqual(writes, [["documents/" + workId + "/favorite", { method: "PUT", body: { favorite: true } }]]);
  assert.ok(context.root.find(e => e.attributes["aria-label"] === "取消收藏 合成作品"));
});

test("dashboard and shelf resume the last unfinished work even outside the page", async (t) => {
  const resume = [{ ...work(), reading: { index: 1, fraction: 0, updated_at: "2026-12-01T00:00:00Z" } }];
  const { context } = setup(t, async path => path === "dashboard"
    ? { documents: 1, translated: 1, document_states: {}, recent_documents: [], recent_jobs: [], continue_reading: resume }
    : shelfPage([], 0, 0, resume));
  context.selection = new Map();
  context.libraryState = { filters: {}, offset: 0 };
  for (const open of [showDashboard, showLibrary]) {
    await open(context);
    const resumeLink = context.root.find(e => e.attributes.href === "#/read/" + workId);
    assert.match(resumeLink.textContent, /继续阅读/);
    assert.match(resumeLink.textContent, /第 2 段/);
  }
});

test("author and series browsing combine filters, restore page one and allow clearing", async t=>{
  const urls=[];
  const {context}=setup(t,async path=>{
    urls.push(path);
    const group=new URLSearchParams(path.split("?")[1]).get("group");
    if (group) return {groups:[{name:group==="author"?"雨子":"春の空",key:group+"1",count:6,finished:1,translated:4}]};
    return shelfPage([work()],0,42);
  });
  context.selection=new Map();
  context.libraryState={filters:{},offset:20};
  await showLibrary(context);
  for (const [label,name] of [["作者","雨子"],["系列","春の空"]]) {
    locateButton(context.root,label).click();
    await setImmediate();
    context.root.find(el=>el.attributes["aria-label"]===name+" · 6 篇").click();
    await setImmediate();
  }
  assert.equal(context.libraryState.offset,0);
  assert.match(urls.at(-1),/author=author1/);
  assert.match(urls.at(-1),/series=series1/);
  assert.match(urls.at(-1),/sort=series/);
  locateButton(context.root,"清空筛选").click();
  await setImmediate();
  assert.deepEqual(context.libraryState.filters,{});
  const jump=context.root.find(el=>el.attributes["aria-label"]==="跳到指定页");
  jump.value="2";
  jump.dispatchEvent(new Event("change"));
  await setImmediate();
  assert.match(urls.at(-1),/offset=40/);
});

test("library previews all query results and a direct author download excludes page offsets",async t=>{
  const requested=[];
  const items=Array.from({length:25},(_,i)=>({id:(i+1).toString(16).padStart(64,"0"),
    revision_id:revision1,version_id:null,segment_count:1}));
  const {context}=setup(t,async path=>{
    const p=new URLSearchParams(path.split("?")[1]);
    if (p.get("group")==="author") return {groups:[{name:"甲",key:"id1",count:25,translated:0,finished:0}]};
    if (p.has("manifest")) {
      requested.push(p);
      return {items,active:{author:"甲"}};
    }
    return shelfPage([work()],20,25);
  });
  context.libraryState={filters:{search:"雨"},offset:20};
  context.selection=new Map();
  const calls=[];
  context.device={books:{packs:async()=>[],list:async()=>items.slice(0,5)},shell:Promise.resolve(true),
    transfers:{subscribe(){},run:async(pack,replace)=>calls.push([pack,replace])}};
  await showLibrary(context);
  locateButton(context.root,"离线保存 · 25 篇").click();
  await setImmediate();
  assert.match(context.root.textContent,/本机可复用 5 篇，需下载 20 篇/);
  assert.equal(requested[0].get("search"),"雨");
  assert.equal(requested[0].has("offset"),false);
  assert.equal(calls.length,0);
  locateButton(context.root,"取消").click();
  locateButton(context.root,"作者").click();
  await setImmediate();
  context.root.find(e=>e.attributes["aria-label"]==="离线保存 甲 的 25 篇").click();
  await setImmediate();
  assert.equal(requested[1].get("author"),"id1");
  assert.equal(requested[1].get("search"),"雨");
  locateButton(context.root,"保存到本机").click();
  assert.equal(calls.length,1);
  assert.equal(calls[0][0].items.length,25);
  assert.equal(calls[0][1],true);
});

test("failed translation links to its own work and preserves a different previous reader",async t=>{
  const job={id:version1,kind:"translate",status:"failed",document_title:"雨の街",payload:{executor:"codex",document_id:workId}};
  const context=translationJob(t,job,[]);
  context.lastReader={id:revision1,title:"前の小説"};
  await showJobs(context,job.id);
  assert.match(context.root.textContent,/雨の街/);
  assert.match(context.root.textContent,/前の小説/);
  assert.ok(context.root.find(e=>e.attributes.href==="#/read/"+revision1));
  assert.ok(context.root.find(e=>e.attributes.href==="#/read/"+workId&&e.textContent==="打开作品"));
  assert.ok(context.root.find(e=>e.attributes.href==="#/read/"+workId&&e.textContent==="阅读"));
});

test("offline study prioritizes grammar, works without requests and keeps read-only actions",async t=>{
  const {studyActions,showStudy}=await import("../../studio/web/study.js");
  const saved=globalThis.window;
  globalThis.window={};
  t.after(()=>{globalThis.window=saved;});
  const {context}=setup(t,async()=>{throw Error("offline request");});
  const token={text:"断った",lemma:"断る",reading:"ことわる",pos:"动词",meaning:"拒绝",exam:{paper:"2025-12",number:19}};
  const source="断ったわけではない。";
  const view=studyActions(context,{offline:true,explanations:{0:{tokens:[token]}}},{index:0,source});
  locateButton(view,"精读").click();
  assert.match(view.textContent,/わけではない/);
  assert.match(view.textContent,/N3 → N2/);
  assert.match(view.textContent,/断る/);
  assert.ok(!locateButton(view,"收生词"));
  assert.match(view.find(n=>n.attributes.href?.includes("vocabulary-19")).attributes.href,/level=N2/);
  context.signal=new AbortController().signal;
  context.api=async()=>({items:[{title:"合成",id:workId,source,token,note:"",index:0,document_id:workId}],total:1});
  await showStudy(context);
  locateButton(context.root,"开始自测").click();
  assert.ok(context.root.find(e=>e.tag==="p"&&e.textContent==="〔　　　　〕わけではない。"));
  const answer=context.root.find(e=>e.attributes.class==="study-answer");
  assert.ok("hidden" in answer.attributes);
  locateButton(context.root,"看答案").click();
  assert.equal(answer.hidden,false);
});

test("offline book grid defaults to all local volumes, hides destructive actions and keeps collection order available",async t=>{
  const before=globalThis.window;
  globalThis.window=new EventTarget();
  t.after(()=>{globalThis.window=before;});
  const {context}=setup(t,async()=>({items:[]}));
  const {showOffline}=await import("../../studio/web/offline.js");
  const make=(title,id,date,index)=>({title,id:id.repeat(64),revision_id:revision1,version_id:null,segment_count:10,
    creator_name:"はる",lastReadAt:date,reading:{index,seq:1}});
  const works=[make("雨の庭","a",100,2),make("未読の本","b",0,null),make("月の海","c",500,6)];
  const pack={name:"庭と海",id:"one",items:[works[0],works[2]]};
  context.device={selected:"one",books:{list:async()=>works,packs:async()=>[pack]},
    queue:{pending:()=>null,onSync(){}},transfers:{subscribe(){}},shell:Promise.resolve(true)};
  context.signal=new AbortController().signal;
  context.view={};
  context.disconnected=true;
  const {readingHub}=await import("../../studio/web/reading-hub.js");
  context.device.queue.drain=async()=>{};
  context.device.books.privateData=async()=>[];
  context.hub=readingHub(context.api,context.device,context.notify);
  await showOffline(context);
  const field=name=>context.root.find(el=>el.attributes["aria-label"]===name);
  const first=()=>context.root.find(el=>el.attributes.class==="book-link");
  assert.equal(first().attributes.href,"#/read/"+works[2].id);
  assert.match(first().textContent,/60%/);
  const resume=context.root.find(el=>el.attributes.class==="recent-book");
  assert.equal(resume.attributes.href,"#/read/"+works[2].id);
  assert.match(resume.textContent,/第 7 段/);
  assert.ok(locateButton(context.root,"同步"));
  assert.ok(!locateButton(context.root,"移除"));
  assert.equal(field("切换离线合集").value,"");
  locateButton(context.root,"未读").click();
  assert.equal(first().attributes.href,"#/read/"+works[1].id);
  locateButton(context.root,"全部").click();
  const picker=field("切换离线合集");
  picker.value="one";picker.dispatchEvent(new Event("change"));
  assert.deepEqual(context.device.sequence,[works[0].id,works[2].id]);
  const sort=field("书架排序");
  sort.value="collection";sort.dispatchEvent(new Event("change"));
  assert.equal(first().attributes.href,"#/offline/"+works[0].id);
  type(field("搜索书架"),"海");
  assert.equal(first().attributes.href,"#/offline/"+works[2].id);
  locateButton(context.root,"管理").click();
  assert.ok(locateButton(context.root,"移除"));
  assert.ok(locateButton(context.root,"固定"));
});

test("tap a non-recommended word, read and save, then continue at the same line",async t=>{
  const {quickStudy,renderWords}=await import("../../studio/web/tap-study.js");
  const previous=globalThis.window;
  let y=0;
  globalThis.window={innerHeight:640,scrollBy:(x,n)=>{y+=n;}};
  t.after(()=>{globalThis.window=previous;});
  const writes=[];
  const {context}=setup(t,async(path,opts)=>{writes.push([path,opts.body]);return {};});
  context.signal=new AbortController().signal;
  const segment={index:32,source:"彼は断った。",text:"他拒绝了。"};
  const doc={id:workId,revision_id:revision1,version_id:version1};
  const token={start:2,text:"断った",lemma:"断る",reading:"ことわる",spoken:"ことわった",meaning:"拒绝",pos:"动词"};
  const line=new Element("p");
  const quick=quickStudy(context,doc,()=>90,()=>{});
  const {createWordbook}=await import("../../studio/web/wordbook.js");
  context.wordbook=createWordbook(async(path,opts)=>{
    writes.push([path,opts.body]);return {id:opts.body.capture_id,seq:1};
  },null,()=>{});
  renderWords(line,segment.source,{words:[token]},"smart",quick.seen);
  const word=line.find(x=>x.attributes["data-at"]==="2");
  assert.equal(line.textContent,segment.source);
  word.dataset={at:"2"};
  word.parentElement=line;
  word.isConnected=true;
  word.classList.remove=()=>{};
  word.getBoundingClientRect=()=>({top:490-y});
  word.after=node=>{
    node.isConnected=true;node.getBoundingClientRect=()=>({bottom:720-y});
    line.append(node);
  };
  line.querySelector=()=>word;
  word.closest=selector=>selector===".tap-word"?word:null;
  t.mock.timers.enable({apis:["setTimeout"]});
  quick.click({target:word,detail:1},segment);
  assert.equal(writes.length,0);
  t.mock.timers.tick(406);
  assert.match(line.textContent,/ことわった/);
  assert.match(line.textContent,/原形 断る/);
  assert.match(line.textContent,/拒绝/);
  assert.ok(y>0);
  await setImmediate();
  assert.match(line.textContent,/已加入单词本/);
  assert.equal(writes.length,1);
  locateButton(line,"继续阅读").click();
  await setImmediate();
  assert.equal(y,0);
  assert.equal(line.textContent,segment.source);
  assert.equal(writes[0][0],"documents/"+workId+"/study");
  const {capture_id,...payload}=writes[0][1];
  assert.match(capture_id,/^[0-9a-f]{64}$/);
  assert.deepEqual(payload,{revision_id:revision1,version_id:version1,index:32,word:"断った",word_offset:2});
  assert.equal(quick.anchor,undefined);
});

test("Pixiv account import separates private-library scope and opted-in adult picks",async t=>{
  const requests=[];
  const {context}=setup(t,async(path,opts)=>{
    if(path==="pixiv/status")return {online:true,authors:[{name:"作者",id:"8"}]};
    if(path==="jobs"){requests.push(opts.body);return {id:version1};}
    return {items:[],total:0};
  });
  context.libraryState={filters:{},offset:20};
  let destination;
  context.navigate=route=>{destination=route;};
  await showImports(context);
  const scope=context.root.find(node=>node.tag==="label" && node.textContent.includes("另选日文"));
  assert.ok(!scope.querySelector("input").checked);
  scope.querySelector("input").checked=true;
  locateButton(context.root,"同步到作品库").click();
  await setImmediate();
  assert.deepEqual(requests,[{kind:"pixiv_sync",payload:{library:true,picks:true}}]);
  assert.equal(destination,"jobs/"+version1);
  context.root.find(node=>node.tag==="a"&&node.textContent==="Pixiv 收藏").click();
  assert.deepEqual(context.libraryState.filters,{pixiv:"bookmarks"});
  assert.equal(context.libraryState.offset,0);
});
