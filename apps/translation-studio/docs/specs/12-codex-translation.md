# Spec 12 — 翻译方式和 Mac 上的 Codex

## 入口
未译阅读页直接显示“翻译这篇”。已译作品可在审校、单段重译和批量翻译选择执行方式。明确选中后再提交。提供 Codex、已配置的 API 和手动 Agent 任务包。API 缺模型或密钥时禁用，服务端创建或重试同样拒绝。失败任务可切换方式，完成后直接回文章。保留原有 Agent JSON 导出和结果导入、版本 CAS、撤销与溯源。

## 行为
Codex 使用 Mac 上已登录 ChatGPT 的 Codex CLI，只有用户从工作台明确提交的 Codex 翻译任务才会触发。用量计入该账号。手机不用保持页面打开。Mac 休眠时任务等待，界面以最近的接单心跳标注状态。未配对时说明并提供手工任务包。不可切换到 API 或自动重试用户以前失败的 API 任务。
POST /api/v1/jobs 使用 kind=translate，payload.executor 为 codex 或 api，省略仍为 api。GET /config 增加 codex_paired 和 codex_online。冻结 document_id、revision_id、base_version_id、术语和段落范围，重复提交同一未完成的范围只入队一次。普通 worker 不得领取 Codex 任务。

## 执行与发布
本机通过现有受信 SSH 固定命令从 Studio 领取，浏览器和 VPS 均不接收 Codex 登录凭据。只执行固定翻译脚本，作品及术语均为数据，禁用模型 shell、网络搜索、插件和应用工具。按段分批、包含上下文和名字、按冻结段号与原文摘要核对每段字段，旧断点仍校验源文前缀，见[批次恢复](18-translation-recovery.md)。无结果、空译、错位或冲突不得发布。暂停时保留已完成批次，租约过期、取消、原文或版本已变均阻止旧写者提交。
来源包含执行器、可核实的模型、运行 ID、规则和输入指纹、完成时间、逐段来源。全篇翻译可带中文标题，局部只替换指定段。保留旧版本及人工编辑。历史任务失败记录不删除。未配置外部 API 也可由当前 Codex 会话使用仓库 translate skill 完成译文并通过上述校验发布。

## 本机安装
在 Mac 上确认 codex login status 显示 ChatGPT 登录，使用已有 SSH 部署身份。在上游工作台目录执行
`/usr/bin/python3 deploy/install_codex_worker.py --ssh /本机路径/paperbridge/scripts/vps_ssh.sh`。
它以当前用户安装 `dev.paperbridge.translation-codex`，每个空闲接单器每 60 秒检查一次，最多并行两篇不同作品，休眠恢复后继续。本机撤销使用 `/usr/bin/python3 deploy/install_codex_worker.py --remove`。暂停时的检查点保留在用户独有的 Application Support/PaperbridgeTranslation/checkpoints 目录。重试沿用同一任务的有效批次。被服务端明确拒绝的缓存会失效。

网页 Codex 方式用独立的 codex exec 和结构化输出，按约 1200 字的批次带入必要上下文、匹配术语和本篇首次译名。手动 Agent 入口使用 Studio 任务包。会话里执行原仓库 translate 技能时使用原 TSV 流程，并把结果按同一段序映射到 Studio。不同途径分别记录，不推测 CLI 没有返回的模型型号。

## 验收
以截图作品 pixiv 60073070 / 27386241 的 87 段为交付样例，检查段序、完整性、译名、中文标题、阅读和溯源。验证手机和桌面入口、API 未配置、重复提交、离线等待、取消、断线恢复和源版本冲突。只部署 Studio 和 web，主站 API 保持原实例。
