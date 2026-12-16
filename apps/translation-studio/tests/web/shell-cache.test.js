import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {test} from "node:test";
import {runInNewContext} from "node:vm";

const script = readFileSync(new URL("../../studio/web/sw.js", import.meta.url), "utf8");
const hosted = "https://example.test/translation/";
const standalone = "https://example.test/";

function worker(scope, version, storage, mode = "paperbridge") {
  const handlers = {};
  const caches = {
    keys: async () => [...storage.keys()],
    delete: async name => storage.delete(name),
    async open(name) {
      if (!storage.has(name)) storage.set(name, new Map());
      const entries = storage.get(name);
      return {
        async addAll(requests) {
          for (const request of requests) {
            assert.equal(request.credentials, "omit");
            assert.equal(request.redirect, "error");
            assert.equal(request.cache, "no-store");
            const config = request.url === scope + "integration.json";
            if (!config) assert.ok(request.integrity);
            entries.set(request.url, config ? Response.json({auth_mode: mode}) : new Response(version));
          }
        },
        match: async url => entries.get(url)?.clone(),
      };
    },
  };
  let claimed = false,ready=false;
  const self = {skipWaiting:async()=>{ready=true;},clients: {claim() { claimed = true; }}, registration: {scope}, addEventListener: (type, fn) => handlers[type] = fn};
  const SHELL = {version, assets: {"./": "sha256-abc", "assets/app.js": "sha256-def"}};
  runInNewContext(script, {self, caches, SHELL, URL, Request});
  return (event, path = "", options) => {
    let result;
    const respond = promise => {result = promise;};
    handlers[event]({waitUntil: respond, respondWith: respond, request: new Request(new URL(path, scope), options)});
    if (event === "install") return result.then(()=>assert.ok(ready));
    if (event === "activate") return result.then(() => assert.ok(claimed));
    return result;
  };
}

test("offline hash navigation and hosted login mode use only this scope's public files", async () => {
  const storage = new Map();
  const dispatch = worker(hosted, "v1", storage);
  await dispatch("install");
  await dispatch("activate");
  assert.equal([...storage.values()][0].size, 3);
  assert.equal(await (await dispatch("fetch", "#/read/123")).text(), "v1");
  assert.equal(await (await dispatch("fetch", "assets/app.js")).text(), "v1");
  assert.deepEqual(await (await dispatch("fetch", "integration.json")).json(), {auth_mode: "paperbridge"});
  for (const path of ["api/v1/documents", "/api/auth/logout", "../assets/app.js", "assets/private.js",
                      "?token=value", "sw.js", "https://other.test/translation/"]) {
    assert.equal(dispatch("fetch", path), undefined);
  }
  assert.equal(dispatch("fetch", "", {method: "POST"}), undefined);
  assert.equal(dispatch("fetch", "", {headers: {Authorization: "Bearer test"}}), undefined);
});

test("broken installs preserve active pages and activation only removes older versions of the same app", async () => {
  const storage = new Map([["unrelated", new Map()]]);
  const root = worker(standalone, "v1", storage, "token");
  const current = worker(hosted, "v1", storage);
  await root("install");
  await current("install");
  await assert.rejects(worker(hosted, "broken", storage, "invalid")("install"));
  assert.equal(storage.size, 3);
  const next = worker(hosted, "v2", storage);
  await next("install");
  assert.equal(await (await current("fetch")).text(), "v1");
  await next("activate");
  assert.equal(storage.size, 3);
  assert.ok(storage.has("unrelated"));
  assert.equal(await (await next("fetch")).text(), "v2");
  assert.deepEqual(await (await root("fetch", "integration.json")).json(), {auth_mode: "token"});
});
