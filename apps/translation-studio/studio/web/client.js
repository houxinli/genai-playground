import { errorMessage, MAX_UPLOAD_BYTES } from "./state.js";
import { hostedToken } from "./integration.js";

export class APIError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

export function makeClient({ token, signal, onUnauthorized, authMode = "token" } = {}) {
  return async function api(path, options = {}) {
    // 在发送和记录 URL 之前取出私密搜索文字。
    if (/^(shelf|study)\?/.test(path) && !options.method) {
      const [endpoint, raw] = path.split("?");
      const query = new URLSearchParams(raw);
      const search = query.get("search");
      if (search) {
        query.delete("search");
        options = {...options, method:"POST", body:{search}};
        path = endpoint + (query.size ? "?" + query : "");
      }
    }
    const credential = authMode === "paperbridge" ? hostedToken() : token;
    const headers = credential ? { Authorization: "Bearer " + credential } : {};
    const request = { method: options.method ?? "GET", headers, credentials: "same-origin",
      ...(options.keepalive ? {keepalive: true} : {signal:signal || options.signal}) };
    if (options.body !== undefined) {
      headers["Content-Type"] = "application/json";
      request.body = JSON.stringify(options.body);
      if (new Blob([request.body]).size > MAX_UPLOAD_BYTES) {
        throw new APIError("上传内容超过 20 MiB。", 413);
      }
    }
    let response;
    let timeout;
    if (options.timeout) {
      const controller = new AbortController();
      const stop = () => controller.abort();
      const parent = request.signal;
      if (parent?.aborted) stop();
      parent?.addEventListener("abort", stop, {once:true});
      request.signal = controller.signal;
      const timer = setTimeout(stop, options.timeout);
      timeout = () => {
        clearTimeout(timer);
        parent?.removeEventListener("abort", stop);
      };
    }
    try {
      response = await fetch("./api/v1/" + path, request);
      if (!response.ok) {
        if ([401,403].includes(response.status) && !signal?.aborted) onUnauthorized?.(response.status);
        const data = await response.json().catch(() => null);
        throw new APIError(errorMessage(data, response.status), response.status);
      }
      const result=await (options.binary ? response.blob() : response.json());
      if (path==="config" && authMode==="paperbridge" && !credential) {
        options.onDeviceScope?.(response.headers?.get("X-Studio-Offline-Scope"));
      }
      return result;
    } catch (error) {
      if (error instanceof APIError || (error.name === "AbortError" && (!timeout || signal?.aborted && !options.keepalive))) throw error;
      throw new APIError(errorMessage(), 0);
    } finally {
      timeout?.();
    }
  };
}

export async function allPages(api, path) {
  const limit = 200;
  const items = [];
  const separator = path.includes("?") ? "&" : "?";
  while (true) {
    const page = await api(path + separator + "offset=" + items.length + "&limit=" + limit);
    items.push(...page.items);
    if (items.length >= page.total || page.items.length === 0) return items;
  }
}

export async function readTextFile(file, { forUpload = true } = {}) {
  if (!file) throw new Error("请选择文件。");
  if (forUpload && file.size > MAX_UPLOAD_BYTES) throw new Error("文件超过 20 MiB。");
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
  } catch {
    throw new Error("文件需要使用 UTF-8 编码。");
  }
}

export function parseJSON(text) {
  try {
    return JSON.parse(text);
  } catch {
    throw new Error("无法读取 JSON，请检查文件格式。");
  }
}

export function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

export function saveJSON(value, filename) {
  saveBlob(new Blob([JSON.stringify(value, null, 2)], { type: "application/json" }), filename);
}
