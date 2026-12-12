import { provenanceRows } from "./provenance-state.js";
import { button, h } from "./ui.js";
import { saveJSON } from "./client.js";

export function provenancePanel(context, document) {
  if (!document.version_id) return null;
  const version = document.selected_version || document.versions.find(v => v.id === document.version_id);
  const rows = provenanceRows(version?.provenance_summary, version);
  return h("details", {class:"provenance-panel"},
    h("summary", {}, "译文溯源"),
    h("dl", {}, rows.map(([label, value]) => h("div", {}, h("dt", {}, label), h("dd", {}, value)))),
    h("p", {class:"quiet"}, "执行器名称与精确模型分开记录。未知信息不推测，来源声明不等于质量认证。"),
    button("下载完整溯源 JSON", () => context.perform(async () => {
      const data = await context.api("documents/" + document.id + "/versions/" + document.version_id + "/provenance");
      saveJSON(data, "provenance-" + document.id.slice(0,10) + "-" + document.version_id.slice(0,10) + ".json");
    }), "quiet-button"));
}
