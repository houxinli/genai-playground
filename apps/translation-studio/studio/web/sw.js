const scope = self.registration.scope;
const prefix = "translation-studio:shell:" + scope + ":";
const cacheName = prefix + SHELL.version;
const integration = new URL("integration.json", scope).href;
const files = new Map(Object.entries(SHELL.assets).map(([path, hash]) => [new URL(path, scope).href, hash]));
files.set(integration, "");

async function install() {
  const cache = await caches.open(cacheName);
  try {
    // Integrity rejects a mixed release if the server changes during installation.
    await cache.addAll(Array.from(files, ([url, integrity]) => new Request(url, {
      cache: "no-store", credentials: "omit", redirect: "error", mode: "same-origin", integrity,
    })));
    const config = await (await cache.match(integration)).json();
    if (Object.keys(config).length !== 1 || !["paperbridge", "token"].includes(config.auth_mode)) {
      throw new Error("Invalid Studio login configuration");
    }
    await self.skipWaiting();
  } catch (error) {
    await caches.delete(cacheName);
    throw error;
  }
}

async function activate() {
  const stale = (await caches.keys()).filter(key => key.startsWith(prefix) && key !== cacheName);
  await Promise.all(stale.map(key => caches.delete(key)));
  await self.clients.claim();
}

self.addEventListener("install", event => event.waitUntil(install()));
self.addEventListener("activate", event => event.waitUntil(activate()));
self.addEventListener("fetch", event => {
  const request = event.request;
  if (request.method !== "GET" || request.headers.has("Authorization")) return;
  const url = request.url.split("#", 1)[0];
  if (!files.has(url)) return;
  event.respondWith(caches.open(cacheName).then(cache => cache.match(url)).then(hit => hit || fetch(request)));
});
