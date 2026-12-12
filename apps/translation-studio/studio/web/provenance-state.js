export function provenanceRows(summary, version = {}) {
  if (!summary?.available) return [["来源记录", "旧记录未附完整溯源；具体模型未知"]];
  return [
    ["状态", summary.origin === "legacy-current" ? "历史译文，未复核" : "未复核"],
    ["明确记录的模型", summary.models.length ? summary.models.join("、") : "未知（未记录具体模型）"],
    ["请求模型", summary.requested_models?.length ? summary.requested_models.join("、") : "未记录"],
    ["返回模型标识", summary.response_models?.length ? summary.response_models.join("、") : "未返回或旧记录缺失"],
    ["执行器", summary.executors.length ? summary.executors.join("、") : "未知"],
    ["流水线", (summary.pipeline_id || "未知") + " / " + (summary.pipeline_version || "版本未知") + (summary.pipeline_status === "inferred" ? "（由结构推断）" : "")],
    ["模型未知", (summary.unknown_model_segments || 0) + " 段"],
    ["多来源声明", (summary.ambiguous_segments || 0) + " 段；不代表已确认由多个模型共同生成"],
    ["人工修改", (summary.manual_segments || 0) + " 段"],
    ["本次版本创建", version.created_at || "未知"],
    ["旧版本记录时间", summary.legacy_version_created_at || "未知"],
    ["最近运行声明完成时间", summary.translation_completed_at || "未知；不使用原作品发布时间代替"],
    ["Prompt 指纹", summary.prompt_sha256 || "未知"],
  ];
}
