# Spec 10 — 完整库单版迁移与译文溯源

用户授权：完整导入本地库、无需旧多版本历史，但必须保留翻译来源以比较不同 pipeline/模型；随后补充少量 Pixiv 作者。不修改本地旧数据，不自动批量重译。

## 导入范围与选择
本次只读盘点基线为9位作者572篇原文，554篇有完整current译文，18篇原文。只枚举 pixiv/<数字作者>/*.txt、fanbox/<creator>/*.txt 和 workspaces 中规范 store 分片；排除副本、trial、mini、聚合输出、陪读 refs-annotate、凭据、日志和任务缓存。身份取原文元数据，按 provider/creator/source 去重。
逐篇校验 current 引用、原文hash、所选candidate hash、选中评价及完整段落。旧父版本只记ID，不要求其存在或可用，不导入未选译文。
不同current优先已发布collection_manifest明确引用；否则唯一current；仍不唯一则报告并停止该篇译文选择，保留原文。选择理由和未选current ID留在报告，不声称已发布版质量更好。实际5篇冲突均有合集明确选择。无current不从零散候选拼凑译文。
每篇在新库只建立一个legacy baseline；原文/译文都不做改写。旧文件的所有内容保持不变。原文中有多余副本或格式不完整的条目必须报告，不静默漏掉。

## 溯源
每个不可变译文版本可附 provenance(schema_version=1)，参加内容hash。实际证据保存在同作品下按SHA256寻址的不可变JSON，版本保存hash与摘要；普通阅读不解析证据文件，显式导出时验证hash并展开。来源集合按正文0-based段号对应，metadata来源单独对应。保留所选旧candidate/segment/revision/version/parent ID、selected attestation、task/result digest、knowledge snapshot、选择策略、来源文件相对路径和SHA256。
attestation按ID去重并校验ID与内容/候选绑定；多条来源不能最后写入覆盖。model只取明确记录的model，执行器name单列；未知model/prompt/pipeline版本/run ID为null，不从文件夹名字猜。
日期区分原作品发布时间、版本生成时间、来源声明完成时间和迁移时间。legacy attestation日期和1970占位不标为翻译完成时间。
历史译文状态为“历史译文，未复核”。规则QA不等于人工质量认证。未来新API记录pipeline标识、prompt hash、请求/返回model、现有run ID、完成时间和源/术语绑定；prompt改动拒绝续跑旧checkpoint。人工修改保留派生来源并标明修改段号，局部重译保留未改段来源。

## 界面和导出
作品列表显示作者名及ID；详情可展开译文溯源，显示模型覆盖、未知/多来源、pipeline与日期含义，可下载完整JSON。普通列表/阅读分页只发摘要，不重复传输大段证据。打包manifest带版本ID及溯源hash引用，独立溯源ZIP包含完整记录；普通产物/任务列表不展开证据，使导出文件脱离数据库仍可追查。

## 安装与保留线上修改
先在本地导出经过验证的单版bundle并记录源文件hash，私密传输到VPS。服务器在旁路目录构建合并库，旧服务在此期间继续读取现有库。
已在线手动编辑或新运行产生的current保留。对于首次迁移的paperbridge-snapshot，仅当原文及译文逐段相同才替换为同内容且补全来源的baseline；不同内容作为冲突保留线上当前版本并报告。
维护主机锁覆盖部署和安装的完整停写/恢复过程；先核验导入ID，再停止Studio API/worker，以唯一文件名备份原数据，核对构建时的库指纹；发生并发变化则中止。目录切换有恢复记录，异常恢复旧库。保持jobs/packages/其他数据和主站API/Gateway原样。重跑不重复作品/版本。

## Pixiv补充
完整本地库验收后，选3位不同的新作者，优先日文原创、全龄、篇幅适中；每位先取1–3篇可访问正文。记录作者/作品原始链接及下载时间，不购买、不绕过限制；现有授权可用则复用，无法访问则说明具体限制。新作品标为待翻译，不伪造译文。

## 验收
合成测试覆盖无历史父链但current有效、合集冲突选择、未知模型/多来源/时间语义、凭据排除、人工current保留、断点/目录切换回滚、重放幂等、API摘要与溯源导出、人工和局部翻译来源继承、prompt变更续跑拒绝。实际确认572篇/9作者/554译文或逐项解释差异，旧源hash不变；VPS匿名401/非owner403/owner可读，主API容器不变。新增Pixiv作品以真实下载结果验收。
