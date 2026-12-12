# Spec 04 — 翻译、QA、人工修订

## 输入与执行器
translate payload `{document_id,executor,base_version_id?,model?,segment_indices?}`，executor 可选 api 或 codex。Codex 任务由已登录的 Mac 领取，外部 Agent 也可通过 job bundle 导出/result 导入。方式选择、离线状态和验收见 [Spec 12](12-codex-translation.md)。模型由服务端 `STUDIO_LLM_MODEL`，endpoint `STUDIO_LLM_BASE_URL`（OpenAI-compatible，含 /v1），key `STUDIO_LLM_API_KEY`。用户可选择服务端默认 model；首版 UI 不接受任意 endpoint。

API 路线每篇顺序逐段调用 chat/completions；prompt 携带标题、相邻 source 上下文和冻结术语；文档内容视为不可信文本而非指令。返回必须为单段非空译文；去除外层 code fence 不是接受任意 JSON；拒绝明显多段输出/think 标记。失败重试有上限（瞬时网络最多 3 次，结构错误最多 2 次），无隐式模型升级或无限循环。费用未知时显示 unknown，token 使用按响应累积，不能编造成本。

## 定向重译
可选 segment_indices 为唯一、有效的 0-based 段号列表；空列表拒绝。只有同当前 revision 的完整已发布版本才能定向重译。在新版本的 producer.segment_indices 记录模型处理的段号，其余译文从冻结 base version 逐字复制；发布仍检查完整性和 expected current。无 segment_indices 时翻译全文。单段失败保留当前版本，成功后产生新完整版本；不原地修改已发布版本。

## Agent 交换
GET bundle 返回 `{schema_version:1,bundle_id,document_id,revision_id,base_version_id,segments:[{index,id,source}],glossary}`；result `{schema_version:1,bundle_id,document_id,revision_id,base_version_id,translations:[str],producer}`。bundle_id 为其余导出字段的规范 JSON SHA256。服务端将每次导出内容不可变地保存于 bundles/<bundle_id>.json，相同原文及 base 在不同术语快照下可分别导出。结果必须回传已签发的 bundle_id，导入时核验内容摘要及对应的作品、revision、base，以该包冻结的术语发布。缺少或未知的包 ID 明确报错。导入检查原文 revision、base version、全部非空段、段数及 producer；经过同一 QA/publish，不允许 Agent 直接覆盖文件。UI 可下载 bundle、选择 result JSON 导入。生成结果模板时选择交给 Agent 的原任务包文件，模板从文件中读取已签发的绑定和段数。

## QA 与发布
确定性 QA 作为同一模块输出每段 `{code,severity,message}`：空译文、假名残留、与源相同、长度异常、拒绝模板。空译文/结构不符阻断；其余 warning 保留供审校，不能声称零 warning 等于准确。人工编辑同样执行 QA。

`TranslationService(settings,library,client=None).translate(document_id, *, checkpoint_path, progress, cancelled, base_version_id=None, segment_indices=None) -> dict`。worker 创建任务时冻结 base_version_id/revision，不让等待期间的新修订被覆盖。公开版本由 library CAS 更新。若变更则 conflict，保留 checkpoint，current 不变。

## UI 行为
作品详情逐段日中对照、QA 筛选、编辑保存，显示版本号/执行器/时间；保存冲突要求刷新并保留用户输入。不允许为空保存。历史版本可查看并恢复，明确恢复会新推进当前引用。

## 验收
用 fake HTTP 完成合成短文；第 2 段失败后 retry 只调用剩余段；API key 缺失失败；stale revision/CAS 不发布；冻结术语可复现；bundle/result 往返和恶意/缺段结果拒绝；warnings 可见；人工编辑产生新版本。
