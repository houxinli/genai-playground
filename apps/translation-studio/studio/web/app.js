import { makeClient } from "./client.js";
import { showStudy, studyActions } from "./study.js";
import { showReader } from "./reader.js";
import { loadIntegration, loginTarget, hostedSignedOut, clearHostedToken, logoutHosted } from "./integration.js";
import { showDocument, showLibrary } from "./library.js";
import { showDashboard, showGlossary, showImports, showJobs, showPackages, showSettings } from "./operations.js";
import { Drafts } from "./state.js";
import { button, empty, feedback, field, h, icon, input, loading, pageTitle, submit } from "./ui.js";

const TOKEN_KEY = "translation-studio.token";
const DRAFTS_KEY = "translation-studio.drafts";
const store = {
  get(key) {
    try { return sessionStorage.getItem(key); } catch { return null; }
  },
  set(key, value) {
    try { sessionStorage.setItem(key, value); } catch { /* Current-tab state still works. */ }
  },
  clear(key) {
    try { sessionStorage.removeItem(key); } catch { /* There is no stored session. */ }
  },
};

function readDrafts() {
  try {
    return new Drafts(JSON.parse(store.get(DRAFTS_KEY) || "[]"));
  } catch {
    return new Drafts();
  }
}

let authMode = "token";
let token = store.get(TOKEN_KEY) || "";
let drafts = readDrafts();
let config = null;
let viewController;
let flushReader;
let navigationSave;
let viewVersion = 0;
let toast = null;
let toastTimer = null;
let content = null;
let navItems = [];
const selection = new Map();
const jobCursors = [null];
const SHELF_KEY = "translation-studio.shelf";
const libraryState = { filters: {}, offset: 0 };
try {
  const saved = JSON.parse(store.get(SHELF_KEY));
  if (saved?.filters && typeof saved.filters === "object" && Number.isSafeInteger(saved.offset) && saved.offset >= 0) {
    libraryState.filters = saved.filters;
    if (typeof saved.filters.search === "string") libraryState.filters.search = saved.filters.search.slice(0,500);
    libraryState.offset = saved.offset;
  }
} catch { /* 旧偏好损坏时使用第一页。 */ }
if ("scrollRestoration" in history) history.scrollRestoration = "manual";

const sections = [
  ["overview", "总览", "overview", showDashboard],
  ["library", "作品库", "library", showLibrary],
  ["study", "学习本", "study", showStudy],
  ["jobs", "任务", "jobs", showJobs],
  ["glossary", "术语", "glossary", showGlossary],
  ["imports", "导入", "imports", showImports],
  ["packages", "产物", "packages", showPackages],
  ["settings", "设置", "settings", showSettings],
];

function brand() {
  return h("div", { class: "brand" },
    h("span", { class: "brand-mark", "aria-hidden": "true" }, h("span", {}, "訳")),
    h("div", {}, h("strong", {}, "翻译工作台"), h("small", {}, "Translation Studio", authMode === "paperbridge" && h("a", {href:"/novels/",class:"legacy-reading-link"}, " · 旧版修订"))));
}

function logout(message) {
  if (typeof message !== "string") message = "";
  viewController?.abort();
  config = null;
  token = "";
  drafts = new Drafts();
  flushReader = null;
  selection.clear();
  jobCursors.splice(1);
  libraryState.filters = {};
  libraryState.offset = 0;
  window.clearTimeout(toastTimer);
  store.clear(SHELF_KEY);
  store.clear(TOKEN_KEY);
  store.clear(DRAFTS_KEY);
  renderLogin(message);
}

function renderLogin(message = "") {
  if (authMode === "paperbridge") {
    document.title = "登录 · 翻译工作台";
    document.body.replaceChildren(h("main",{class:"login-layout"},h("section",{class:"login-card"},brand(),
      h("h1",{},"Paperbridge 翻译阅读"),
      h("p",{},"使用现有 Paperbridge 账号登录。工作台只对所有者开放。"),
      message && feedback(message,"error"),
      h("a",{class:"button primary",href:message.includes("权限")?"/novels/":loginTarget(location.hash)},"前往 Paperbridge 登录"))));
    return;
  }
  const secret = input({ type: "password", name: "access_token", required: true, autocomplete: "current-password" });
  const form = submit(h("form", { class: "login-form" },
    field("访问密钥", secret)), "进入工作台", async () => {
    const candidate = secret.value.trim();
    const settings = await makeClient({ token: candidate })("config");
    secret.value = "";
    token = candidate;
    config = settings;
    store.set(TOKEN_KEY, token);
    renderShell();
    renderRoute();
  });
  document.title = "登录 · 翻译工作台";
  document.body.replaceChildren(h("main", { class: "login-layout" },
    h("section", { class: "login-card" },
      brand(), h("div", { class: "login-copy" }, h("h1", {}, "进入工作台"),
        h("p", {}, "使用服务端配置的访问密钥登录。")),
      message && feedback(message, "error"), form)));
  secret.focus();
}

function renderShell() {
  const nav = h("nav", { class: "nav-items", "aria-label": "工作台导航" });
  navItems = sections.map(([name, label, glyph]) =>
    h("a", { class: "nav-item", href: "#/" + name, "data-section": name }, icon(glyph), h("span", {}, label)));
  nav.append(...navItems);
  content = h("main", { id: "studio-main", tabindex: "-1", class: "main-content" });
  toast = h("div", { class: "toast-slot", "aria-live": "polite" });
  document.body.replaceChildren(h("div", { class: "app-shell" },
    h("aside", { class: "sidebar" }, brand(), nav,
      h("footer", { class: "sidebar-footer" },
        h("span", { class: "connected" }, h("span", { class: "dot" }), "会话已连接"),
        button("退出", async () => { try { await flushReader?.(); if(authMode==="paperbridge")await logoutHosted();logout(); } catch(error){notify(error.message,"error");} }, "quiet-button"))),
    h("div", { class: "workspace" }, content, toast)));
}

function notify(text, type = "success") {
  window.clearTimeout(toastTimer);
  toast.replaceChildren(feedback(text, type));
  toastTimer = window.setTimeout(() => toast?.replaceChildren(), 9_000);
}

function parseRoute() {
  return location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
}

function navigate(route) {
  const hash = "#/" + route;
  if (location.hash === hash) renderRoute();
  else location.hash = hash;
}

function syncRouteView() {
  if (!config) return;
  content.focus({ preventScroll: true });
  window.scrollTo(0, 0);
  renderRoute();
}

async function renderRoute() {
  if (!config) return;
  if (flushReader) {
    navigationSave = flushReader();
    flushReader = null;
  }
  viewController?.abort();
  const controller = new AbortController();
  viewController = controller;
  const version = ++viewVersion;
  const [page = "overview", identity, subview, versionId, ...extra] = parseRoute();
  const section = sections.find(([key]) => key === (page === "read" ? "library" : page));
  const isReader = page === "read" && /^[0-9a-f]{64}$/.test(identity ?? "") && !extra.length &&
    (!subview || /^\d{1,8}$/.test(subview)) && (!versionId || /^[0-9a-f]{64}$/.test(versionId));
  const isDetail = page === "library" && /^[0-9a-f]{64}$/.test(identity ?? "") && !extra.length &&
    (!subview || (subview === "versions" && /^[0-9a-f]{64}$/.test(versionId ?? "")));
  const isReport = page === "imports" && /^[0-9a-f]{32}$/.test(identity ?? "") && !subview;
  const isJob = page === "jobs" && /^[0-9a-f]{64}$/.test(identity ?? "") && !subview;
  document.title = (section?.[1] || "页面未找到") + " · 翻译工作台";
  for (const item of navItems) {
    if (item.dataset.section === (isReader ? "library" : page)) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
  const context = {
    api: makeClient({
      token, authMode, signal: controller.signal,
      onUnauthorized: () => { if(authMode==="paperbridge")clearHostedToken();logout("会话已失效，请重新登录。"); },
    }),
    root: content,
    config,
    drafts,
    selection,
    libraryState,
    saveShelf: () => store.set(SHELF_KEY, JSON.stringify({filters: libraryState.filters, offset: libraryState.offset})),
    targetRevision: isReader ? versionId : null,
    targetIndex: isReader && subview ? Number(subview) : null,
    registerReader: flush => { if (!controller.signal.aborted) flushReader = flush; },
    studyActions: (doc, segment) => studyActions(context, doc, segment),
    jobCursors,
    active: () => !controller.signal.aborted && viewVersion === version,
    signal: controller.signal,
    navigate,
    notify,
    refresh: renderRoute,
    persistDrafts: () => store.set(DRAFTS_KEY, JSON.stringify(drafts.entries())),
    async perform(operation) {
      try {
        await operation();
      } catch (error) {
        if (context.active() && error.name !== "AbortError") notify(error.message, "error");
      }
    },
  };
  content.replaceChildren(pageTitle(section?.[1] || "页面未找到"), loading());
  try {
    if (navigationSave) {
      const previous = navigationSave;
      const saved = await previous;
      if (saved?.error && context.active()) notify(saved.error,"error");
      if (previous === navigationSave) navigationSave = null;
      if (!context.active()) return;
    }
    if (isReader) await showReader(context, identity);
    else if(page==="study"&&/^[0-9a-f]{64}$/.test(identity||"")&&!subview)await showStudy(context,identity);
    else if (isDetail) await showDocument(context, identity, versionId);
    else if (isJob) await showJobs(context, identity);
    else if (isReport) await showImports(context, identity);
    else if (section && !identity) await section[3](context);
    else content.replaceChildren(pageTitle("页面未找到"),
      empty("找不到此页面", "请通过工作台导航继续。", button("返回总览", () => navigate("overview"))));
  } catch (error) {
    if (context.active() && error.name !== "AbortError") {
      content.replaceChildren(pageTitle(section?.[1] || "工作台"), feedback(error.message, "error"),
        button("重新加载", renderRoute));
    }
  }
}

window.addEventListener("hashchange", syncRouteView);
async function initialize() {
try { authMode = await loadIntegration(); } catch(error) {
  document.body.replaceChildren(h("main",{class:"login-layout"},h("section",{class:"login-card"},
    brand(),feedback(error.message,"error"),button("重新连接",()=>location.reload()))));
  return;
}
if (authMode === "paperbridge" && hostedSignedOut()) renderLogin();
else if (!token && authMode !== "paperbridge") renderLogin();
else {
  document.body.replaceChildren(h("main", { class: "login-layout" }, loading()));
  try {
    config = await makeClient({ token, authMode })("config");
    renderShell();
    renderRoute();
  } catch (error) {
    if (error.status === 401) { if(authMode==="paperbridge")clearHostedToken();logout(error.message); }
    else renderLogin(error.status===403 ? "当前账号没有工作台权限，请切换为所有者账号。" : error.message);
  }
}

}
await initialize();
