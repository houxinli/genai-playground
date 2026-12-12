import assert from "node:assert/strict";
import { test } from "node:test";
import {
  Drafts, documentStatus, readingProgress, formatBytes, formatDate, statusLabel, errorMessage,
} from "../../studio/web/state.js";

const works = [
  { title: " 雨の庭 ", source_id: "300", creator_id: "Hana", provider: "pixiv", current_version_id: "v" },
  { title: "山の庭", source_id: "314", creator_id: "Hana", provider: "fanbox", stale: true, current_version_id: "v" },
  { title: "雪の日", source_id: "800", creator_id: "Umi", provider: "local", current_version_id: null },
];

test("document and reading status distinguish changed sources and explicit completion", () => {
  assert.equal(documentStatus(works[0]), "translated");
  assert.equal(documentStatus(works[1]), "stale");
  assert.equal(documentStatus(works[2]), "untranslated");
  assert.equal(readingProgress({ reading: { index: null } }), "未读");
  assert.equal(readingProgress({ reading: { index: 0, fraction: 1 }, segment_count: 1 }), "第 1 段 · 99%");
  assert.equal(readingProgress({ reading: { index: 0, finished: true } }), "已读完");
});

test("formats status, local date and file size with fallbacks", () => {
  assert.equal(statusLabel("running"), "执行中");
  assert.equal(statusLabel("unknown-new-state"), "状态未知");
  assert.equal(formatBytes(1536), "1.5 KiB");
  assert.equal(formatBytes(0), "0 B");
  assert.equal(formatDate("invalid"), "—");
  assert.match(formatDate("2026-07-10T23:13:00Z"), /2026/);
});

test("only treats a safe server detail string as user-facing feedback", () => {
  assert.equal(errorMessage({ detail: "版本已变更。" }, 409), "版本已变更。");
  assert.equal(errorMessage({ detail: [{ input: "private" }] }, 422), "请求失败（422）。");
  assert.equal(errorMessage(null), "无法连接工作台。");
});

test("refresh preserves the draft and prevents saving over a newer current version until explicit rebase", () => {
  const drafts = new Drafts();
  const scope = { documentId: "doc", revisionId: "r1", segmentId: "s3", index: 3 };
  drafts.begin(scope, "原译。", "v1");
  drafts.update(scope, "正在编辑。");
  assert.equal(drafts.read(scope, "v2").text, "正在编辑。");
  assert.equal(drafts.read(scope, "v2").conflict, true);
  drafts.rebase(scope, "v2");
  assert.deepEqual(drafts.savePayload(scope), { text: "正在编辑。", expected_version_id: "v2" });
  drafts.clear(scope);
  assert.equal(drafts.read(scope, "v3"), undefined);
});

test("serialized dirty drafts are restored and never attach themselves to a different source revision", () => {
  const drafts = new Drafts();
  const scope = { documentId: "doc", revisionId: "r1", segmentId: "s3", index: 3 };
  drafts.begin(scope, "原译。", "v1");
  drafts.update(scope, "保存在旧原文上的草稿。");
  const restored = new Drafts(JSON.parse(JSON.stringify(drafts.entries())));
  assert.equal(restored.read({ ...scope, revisionId: "r2" }, "v2"), undefined);
  assert.equal(restored.fromOlderRevision("doc", "r2")[0].text, "保存在旧原文上的草稿。");
  assert.equal(restored.fromOlderRevision("other-doc", "r2").length, 0);
});
