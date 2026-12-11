export const documentStates = {
  translated: "已翻译",
  untranslated: "待翻译",
  stale: "原文已更新",
};

export const providers = { local: "本地", pixiv: "Pixiv", fanbox: "Fanbox" };
export const jobKinds = {
  translate: "API 翻译",
  download: "拉取作品",
  package: "打包",
  upload: "上传 Drive",
  import: "迁移导入",
};

const jobStates = {
  queued: "排队中",
  running: "执行中",
  succeeded: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

export const MAX_UPLOAD_BYTES = 20 * 1024 * 1024;

export function documentStatus(work) {
  if (work.stale) return "stale";
  return work.current_version_id ? "translated" : "untranslated";
}

export function filterDocuments(works, { search = "", creator = "", provider = "", status = "" } = {}) {
  const tokens = search.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return works.filter((work) => {
    if (creator && creator !== work.creator_id) return false;
    if (provider && provider !== work.provider) return false;
    if (status && status !== documentStatus(work)) return false;
    const haystack = [work.title, work.creator_id, work.source_id, work.provider].join(" ").toLowerCase();
    return tokens.every((token) => haystack.includes(token));
  });
}

export function statusLabel(status) {
  return documentStates[status] || jobStates[status] || "状态未知";
}

const timeFormat = new Intl.DateTimeFormat("zh-CN", {
  year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
  hour12: false,
});

export function formatDate(value) {
  const date = new Date(value ?? "");
  return Number.isNaN(date.getTime()) ? "—" : timeFormat.format(date);
}

export function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes < 0) return "—";
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  const index = bytes < 1024 ? 0 : Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  return `${(bytes / 1024 ** index).toLocaleString("en", { maximumFractionDigits: 1, useGrouping: false })} ${units[index]}`;
}

export function errorMessage(data, status) {
  if (typeof data?.detail === "string" && data.detail.trim()) return data.detail;
  return status ? `请求失败（${status}）。` : "无法连接工作台。";
}

const draftKey = (scope) => [scope.documentId, scope.revisionId, scope.segmentId].join("/");

export class Drafts {
  constructor(entries = []) {
    this.drafts = new Map(entries.map((draft) => [draftKey(draft), draft]));
  }

  begin(scope, text, version) {
    const key = draftKey(scope);
    if (!this.drafts.has(key)) this.drafts.set(key, { ...scope, text, original: text, version });
  }

  update(scope, text) {
    this.drafts.get(draftKey(scope)).text = text;
  }

  read(scope, version) {
    const draft = this.drafts.get(draftKey(scope));
    return draft && { ...draft, conflict: draft.version !== version };
  }

  rebase(scope, version) {
    this.drafts.get(draftKey(scope)).version = version;
  }

  savePayload(scope) {
    const { text, version } = this.drafts.get(draftKey(scope));
    return { text, expected_version_id: version };
  }

  clear(scope) {
    this.drafts.delete(draftKey(scope));
  }

  entries() {
    return [...this.drafts.values()].filter((draft) => draft.text !== draft.original);
  }

  fromOlderRevision(documentId, revisionId) {
    return this.entries().filter((draft) => draft.documentId === documentId && draft.revisionId !== revisionId);
  }
}
