import test from "node:test";
import assert from "node:assert/strict";
import {provenanceRows} from "../../studio/web/provenance-state.js";
test("unknown models are not inferred from executor names or source dates", () => {
 const rows=Object.fromEntries(provenanceRows({available:true,models:[],executors:["codex"],segments:3,unknown_model_segments:3,ambiguous_segments:2,manual_segments:0,origin:"legacy-current",pipeline_id:"legacy-workspace",pipeline_status:"inferred"}, {created_at:"2026-01-01"}));
 assert.match(rows["明确记录的模型"],/未知/);assert.equal(rows["执行器"],"codex");
 assert.match(rows["状态"],/历史译文/);assert.match(rows["最近运行声明完成时间"],/不使用原作品发布时间/);
});
test("model provenance remains explicit for incomplete historical records", () => {
 assert.match(provenanceRows(null)[0][1],/未知/);
});
