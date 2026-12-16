import {practiceStore} from "./drills.js";
import {showLearning} from "./learning.js";
import {showPatterns} from "./patterns.js";
import {readingHub} from "./reading-hub.js";
import {createWordbook} from "./wordbook.js";
import {createNavigation} from "./navigation.js";
import { startDevice, showOffline } from "./offline.js";
import { transient } from "./offline-progress.js";
import { hostedToken, deviceCredential, bindDevice, forgetDevice, DEVICE_SCOPE_KEY,
  PAPERBRIDGE_TOKEN_KEY, PAPERBRIDGE_SIGNED_OUT_KEY } from "./integration.js";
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
let device = null;
let disconnected = false;
let session = 0;
let credential;
let storageIssue = "";
let practice, hub, wordbook, navigation, backButton;
const currentCredential = () => authMode === "paperbridge" ? deviceCredential() : token;

async function releaseCookieShelf() {
  const previous=currentCredential();
  if (!previous?.startsWith("cookie:")) return;
  forgetDevice();
  const old=await startDevice(authMode,previous,null,notify);
  await old?.signOut().catch(()=>{});
}

function denied(status) {
  if (status === 401 && authMode === "paperbridge") clearHostedToken();
  logout(status === 403 ? "当前账号没有工作台权限，请切换为所有者账号。" : "会话已失效，请重新登录。");
}

async function connect(settings) {
  const ticket = ++session;
  credential = currentCredential();
  const api = makeClient({token,authMode,onUnauthorized:status=>{if(ticket===session)denied(status);}});
  const opened = storageIssue ? null : await startDevice(authMode,credential,api,notify,message=>{storageIssue=message;});
  if (ticket !== session || credential !== currentCredential()) {
    opened?.books.close();
    return;
  }
  device = opened;
  hub=readingHub(api,device,notify);
  practice=practiceStore(api,device?.books,hub,authMode==="paperbridge",notify);
  if(settings)practice.sync();
  disconnected = !settings;
  config = settings || {};
  navigation=createNavigation(history,location,()=>window.scrollY);
  renderShell();
  wordbook=createWordbook(api,device?.books,notify);
  if(settings) wordbook.sync();
  const [page,identity] = parseRoute();
  if (settings && device) {
    const reader = ["read","offline"].includes(page) && identity;
    device.queue.drain(null,reader || null);
  }
  renderRoute();
}

function checkSession() {
  if (authMode === "paperbridge" && config && (hostedSignedOut() || currentCredential() !== credential)) {
    logout("登录会话已变化，请重新登录。");
  }
}
window.addEventListener("storage",event=>{
  if (!event.key || [PAPERBRIDGE_TOKEN_KEY,PAPERBRIDGE_SIGNED_OUT_KEY,DEVICE_SCOPE_KEY].includes(event.key)) checkSession();
});
window.addEventListener("pageshow",checkSession);
window.addEventListener("focus",()=>{
  checkSession();
  if (config && navigator.onLine) {hub?.sync();wordbook?.sync();practice?.sync(true);}
});
window.addEventListener("online",async()=>{
  if (!config) return;
  await Promise.all([hub?.sync(),wordbook?.sync()]);
  await practice?.sync(true);
  if(disconnected && navigator.onLine && hub && !hub.offline) {
    if(/^(read|offline|review)\//.test(parseRoute().join("/"))) {
      disconnected=false;
      const label=document.querySelector(".connected");
      if(label)label.textContent="会话已连接";
    } else location.reload();
  }
});
document.addEventListener("visibilitychange",()=>{
  if(!document.hidden && config && navigator.onLine){hub?.sync();practice?.sync();}
});
window.setInterval(()=>{
  if(config && !document.hidden && navigator.onLine && practice?.waiting)practice.sync();
  if(config && !document.hidden && navigator.onLine && (hub?.waiting || ["read","offline","review","books","study"].includes(parseRoute()[0]||"books")))hub?.sync(true);
},20000);
let viewController;
let flushReader;
let lastReader = null;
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
  ["books", "书架", "offline", showOffline],
  ["library", "作品库", "library", showLibrary],
  ["study", "学习", "study", showLearning],
  ["overview", "总览", "overview", showDashboard],
  ["jobs", "任务", "jobs", showJobs],
  ["glossary", "术语", "glossary", showGlossary],
  ["imports", "导入", "imports", showImports],
  ["packages", "产物", "packages", showPackages],
  ["settings", "设置", "settings", showSettings],
];

function brand() {
  return h("div", { class: "brand" },
    h("span", { class: "brand-mark", "aria-hidden": "true" }, h("span", {}, "訳")),
    h("div", {}, h("strong", {}, "日语阅读"), h("small", {}, "Paperbridge", authMode === "paperbridge" && h("a", {href:"/novels/",class:"legacy-reading-link"}, " · 旧版修订"))));
}

function logout(message) {
  if (typeof message !== "string") message = "";
  viewController?.abort();
  ++session;
  practice?.close();practice=null;
  hub?.close();hub=null;
  wordbook?.close();
  wordbook=null;
  navigation=null;
  if (authMode==="paperbridge" && credential?.startsWith("cookie:") && currentCredential()===credential) forgetDevice();
  storageIssue="";
  device?.signOut().catch(()=>renderLogin("已退出，本机清理未完成，请清除站点数据。"));
  device = null;
  config = null;
  token = "";
  drafts = new Drafts();
  flushReader = null;
  selection.clear();
  jobCursors.splice(1);
  libraryState.filters = {};
  libraryState.offset = 0;
  libraryState.sequence = [];
  window.clearTimeout(toastTimer);
  lastReader = null;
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
    store.set(TOKEN_KEY, token);
    await connect(settings);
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
  backButton=button("← 返回",()=>navigation?.back(),"shell-back",{"aria-label":"返回上一页"});
  content = h("main", { id: "studio-main", tabindex: "-1", class: "main-content" });
  toast = h("div", { class: "toast-slot", "aria-live": "polite" });
  document.body.replaceChildren(h("div", { class: "app-shell" },
    h("aside", { class: "sidebar" }, h("div",{class:"shell-head"},backButton,brand()), nav,
      h("footer", { class: "sidebar-footer" },
        h("span", { class: "connected" }, h("span", { class: "dot" }), disconnected?"离线阅读":"会话已连接"),
        button("退出", async () => {
          await flushReader?.();
          if (authMode === "paperbridge") {
            try { await logoutHosted((url,opts)=>fetch(url,{...opts,signal:AbortSignal.timeout(3500)})); }
            catch {
              clearHostedToken(true);
              logout("已退出本机。未能通知服务器，请联网后确认会话。");
              return;
            }
          }
          logout();
        }, "quiet-button"))),
    h("div", { class: "workspace" }, content, toast)));
}

function notify(text, type = "success") {
  window.clearTimeout(toastTimer);
  toast.replaceChildren(feedback(text, type));
  toastTimer = window.setTimeout(() => toast?.replaceChildren(), 9_000);
}

function undo(text,restore) {
  window.clearTimeout(toastTimer);
  const action=button("撤销",async()=>{
    action.disabled=true;
    try {await restore();notify("已撤销");}
    catch (error) {notify(error.message,"error");}
  },"secondary");
  toast.replaceChildren(h("div",{class:"feedback undo-row",role:"status"},h("span",{},text),action));
  toastTimer=window.setTimeout(()=>toast?.replaceChildren(),7500);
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
  if (!config || !navigation?.arrive()) return;
  toast?.replaceChildren();
  content.focus({ preventScroll: true });
  window.scrollTo(0, 0);
  renderRoute(true);
}

async function renderRoute(restore=false) {
  if (!config) return;
  if (flushReader) {
    navigationSave = flushReader();
    flushReader = null;
  }
  viewController?.abort();
  const controller = new AbortController();
  viewController = controller;
  const version = ++viewVersion;
  const route=parseRoute();
  if (route[0]==="mastery") {route[0]="study";navigation.clean("#/study");}
  if(route[0]==="offline" && route.length===1){route[0]="books";navigation.clean("#/books");}
  const [page = "books", identity, subview, versionId, ...extra] = route;
  const view=navigation.view;
  const scroll=navigation.scroll;
  backButton.hidden=!navigation.canBack();
  if (page==="library" && !identity && view.shelf) {
    libraryState.filters={...view.shelf.filters};
    libraryState.offset=view.shelf.offset;
  }
  const navKey=page==="review"?"study":["read","offline"].includes(page)?"books":page;
  const section = sections.find(([key]) => key === navKey);
  const isReader = (page === "read" || page === "offline" || page==="review") && /^[0-9a-f]{64}$/.test(identity ?? "") && !extra.length &&
    (!subview || /^\d{1,8}$/.test(subview)) && (!versionId || /^[0-9a-f]{64}$/.test(versionId));
  const isDetail = page === "library" && /^[0-9a-f]{64}$/.test(identity ?? "") && !extra.length &&
    (!subview || (subview === "versions" && /^[0-9a-f]{64}$/.test(versionId ?? "")));
  const isReport = page === "imports" && /^[0-9a-f]{32}$/.test(identity ?? "") && !subview;
  const isJob = page === "jobs" && /^[0-9a-f]{64}$/.test(identity ?? "") && !subview;
  document.title = (section?.[1] || "页面未找到") + " · 日语阅读";
  for (const item of navItems) {
    if (item.dataset.section === navKey) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
  const api = makeClient({token,authMode,signal:controller.signal,onUnauthorized:denied});
  const context = {
    wordbook,undo,view,hub,practice,preview:page==="review",
    checkpoint:()=>{navigation.checkpoint();backButton.hidden=false;},
    back:()=>navigation.back(),
    cleanRoute:hash=>navigation.clean(hash),
    device,storageIssue,hosted:authMode==="paperbridge",disconnected,localOnly:page==="offline" || disconnected,
    api: (path,opts)=>api(path,device && /^(dashboard$|shelf\?)/.test(path) ? {timeout:3500,...opts} : opts),
    root: content,
    config,
    drafts,
    selection,
    libraryState,
    saveShelf: () => {
      view.shelf={filters:{...libraryState.filters},offset:libraryState.offset};
      store.set(SHELF_KEY,JSON.stringify(view.shelf));
    },
    targetRevision: isReader ? versionId || view.anchor?.revision : null,
    targetIndex: isReader ? (subview ? Number(subview) : view.anchor?.index ?? null) : null,
    lastReader,
    registerReader(flush,work) {
      if (!controller.signal.aborted) {
        flushReader=flush;
        lastReader={id:work.id,title:work.title,offline:work.offline};
      }
    },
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
    if (page==="study" && identity==="patterns" && (!subview || /^[0-9a-f]{64}$/.test(subview)) && !versionId)
      await showPatterns(context,subview);
    else if (page==="study" && !identity)await showLearning(context);
    else if(page==="study" && identity==="words" && !subview)await showStudy(context);
    else if (disconnected && page !== "books" && !isReader) await showOffline(context,true);
    else if (isReader) await showReader(context, identity);
    else if(page==="study"&&/^[0-9a-f]{64}$/.test(identity||"")&&!subview)await showStudy(context,identity);
    else if (isDetail) await showDocument(context, identity, versionId);
    else if (isJob) await showJobs(context, identity);
    else if (isReport) await showImports(context, identity);
    else if (section && !identity) await section[3](context);
    else content.replaceChildren(pageTitle("页面未找到"),
      empty("找不到此页面", "请通过工作台导航继续。", button("返回总览", () => navigate("overview"))));
    if (restore===true && !isReader && scroll && context.active()) window.scrollTo(0,scroll);
  } catch (error) {
    if (context.active() && error.name !== "AbortError") {
      if (device && transient(error) && !identity && ["library","overview"].includes(page)) {
        return showOffline(context,true);
      }
      content.replaceChildren(pageTitle(section?.[1] || "工作台"), feedback(error.message, "error"),
        button("重新加载", renderRoute), h("a",{href:"#/books"}," 返回书架"));
    }
  }
}

if(navigator.serviceWorker?.controller) {
  navigator.serviceWorker.addEventListener("controllerchange",()=>{
    if(!config||!toast)return;
    const update=button("刷新",async()=>{
      await flushReader?.();
      location.reload();
    },"secondary");
    toast.replaceChildren(h("div",{class:"feedback undo-row",role:"status"},"新版已就绪，刷新后使用。",update));
  });
}
window.addEventListener("popstate", syncRouteView);
window.addEventListener("hashchange", syncRouteView);
async function initialize() {
try { authMode = await loadIntegration(); } catch(error) {
  document.body.replaceChildren(h("main",{class:"login-layout"},h("section",{class:"login-card"},
    brand(),feedback(error.message,"error"),button("重新连接",()=>location.reload()))));
  return;
}
if (authMode === "paperbridge" && hostedSignedOut()) {await releaseCookieShelf();renderLogin();}
else if (!token && authMode !== "paperbridge") renderLogin();
else {
  document.body.replaceChildren(h("main", { class: "login-layout" }, loading()));
  try {
    let scope;
    const settings = await makeClient({ token, authMode })("config",{timeout:5000,onDeviceScope:v=>{scope=v;}});
    if (authMode==="paperbridge" && !hostedToken()) {
      if (currentCredential() !== "cookie:"+scope) await releaseCookieShelf();
      try { bindDevice(scope); }
      catch (error) { storageIssue=error.name==="Error" ? error.message : "本机存储无法写入，请检查站点存储权限和可用空间。"; }
    }
    await connect(settings);
  } catch (error) {
    if ([401,403].includes(error.status)) {
      credential=currentCredential();
      device = await startDevice(authMode,credential,null,notify);
      denied(error.status);
    } else if (transient(error) && currentCredential()) await connect(null);
    else renderLogin(error.message);
  }
}

}
await initialize();
