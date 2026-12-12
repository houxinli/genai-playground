import { parseJSON, readTextFile, saveJSON } from "./client.js";
import { button, field, h, input, panel, submit } from "./ui.js";

const shortId = (id) => id.slice(0, 10);

export function exchangePanel(context, document, refresh) {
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
