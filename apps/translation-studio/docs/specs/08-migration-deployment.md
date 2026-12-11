# Spec 08 — 迁移、运行与 paperbridge 部署

## 只读迁移
允许根由 `STUDIO_IMPORT_ROOTS` 配置，UI 请求 root_id+relative_path。目录列表签发的 root_id 绑定配置位置、解析路径、设备和 inode。预检、确认与 worker 执行均核对绑定，执行时使用已核对的目录描述符。配置重排、移除、替换或旧排队任务缺少绑定时，请重新预检后提交。resolve 后必须仍在 root 内，拒绝 symlink 文件/目录和路径穿越；限制文件数量 10000、单文件 20 MiB。新数据根不得与导入根重叠。

`LegacyImporter(library, roots).preview(root_id,relative_path='')->dict`、`run(...,progress=None,cancelled=None)->dict`。报告 `{id?,files,documents,versions,skipped,errors,warnings}`；errors 逐文件说明，不静默跳过。preview 不写库/报告，不读 credential 文件内容。 report.assets 记录已读取文件的根内相对路径与 SHA256。

支持：
1. 源 TXT + YAML frontmatter（使用 SafeLoader，正文非空）。上传和目录导入均在构造元数据前拒绝 YAML 别名，包括合并键引用的别名。引号内的星号按普通文字保留，依据 metadata 中 pixiv novel_id/user_id、fanbox id/creatorId、规范 document_id；无外部身份时 local + 路径稳定 source_id。可导入单文件或目录。
2. 原有 `workspaces/*/store/document-revision/<provider>/<creator>/<source>.jsonl`、`candidate/...`、`document-version/...` 与 `refs/.../*.json`。以 current ref 指定 version 的 revision/selections/candidate 关系重建，不猜最新目录。校验所有引用/段哈希；缺失/冲突报告，禁止部分发布。保留所有可解析历史版本及 legacy ID/provenance；current 指向明确版本。重复 workspace 同 document 同版本去重，不同 current 报冲突。 补齐旧 current 引用后可重放导入。临时选择的旧原文随明确引用修正；如工作台已有独立导入的原文，则保留该原文并按实际 revision 标示译文是否过期。已存在的工作台 current 继续保留。 正文段按旧 ordinal 顺序迁入。旧标题、简介、系列名和标签的译文保存于各版本的 legacy.metadata_translations，并保留旧版本、候选及审计决定的标识。
3. 旧渲染目录和带`.zh`、`.bilingual`、`.study`、`_fixed` 等标记的派生产物作为资产记录。旧 TSV、任务、陪读版本及其独立引用也原样保留，在报告中标记为未自动转换。翻译的当前引用仅来自翻译通道。
4. 读取旧实体库 `entities/<scope>/<key>.jsonl`。只将 approved/locked 的全局及作者条目合并到工作台术语；作者的旧 provider:creator 键隔离到相应来源。保留旧实体标识、别名、读音和禁用译名。候选条目及 provider/series/document 作用域记录于报告。译名和旧来源元数据完全相同的条目重复导入会去重，同一作用域的冲突保留工作台已有规则；报告 glossary 字段记录新增、相同、冲突及跳过的数量。

导入按篇事务边界；中止不回滚已导入篇，再运行幂等。保留源路径相对标识及 SHA256；旧目录绝不删除/重命名/移动；API 不提供清空旧数据按钮。大库先 preview，用户选择范围后 run；自动测试和写入型迁移验证均使用合成样本。可选的真实旧库预检只显示汇总，保持新旧数据目录无写入。

## 运行
新项目 README 包含 Python venv 安装、env.example、服务与 worker 命令、make studio-* 统一入口。生产依赖 FastAPI、uvicorn、httpx、PyYAML 和 APSW，测试使用 pytest；不继承整仓库 Conda/GPU 环境。安装 requirements.txt 时一并安装 APSW wheel，其 SQLite 支持以禁止跟随符号链接的标志打开队列。CLI `serve,worker,demo`，demo 仅写新根并明确 synthetic。

Dockerfile 非 root，compose api+worker 共享 data volume、只读 legacy mount，env 外置；独立健康检查，worker 无对外监听端口。挂载路径/权限说明清楚。提供 paperbridge nginx location 示例（推荐独立子域，或剥离前缀的 /translation/，静态资源及 API 相对 URL）。不修改 paperbridge 源码和线上配置。

## 备份与恢复
停止 worker 或快照卷后备份整个 STUDIO_DATA_DIR，包含 library/glossary/jobs DB/bundles/packages/uploads/imports；恢复到空新目录。library 事实不依赖 jobs DB；队列 DB 丢失不丢译文，但需重新提交任务。旧项目回滚只需停止新应用，旧目录从未改变。

## 完成标准与已知边界
合成样本迁移 hash 不变、跨进程队列可恢复、真实本地浏览器通过、CLI/容器配置有效。没有生产凭据时只完成协议级连接器测试，不能声称真实 Pixiv/Fanbox/模型/Drive 已通过。远程 worker 与 SSO、陪读重生成不属首版；保留这些历史数据。
