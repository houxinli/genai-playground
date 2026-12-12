# Spec 01 — 数据与术语

## 责任与输入输出
`Library(data_dir)` 只管理新根内的规范业务 JSON；不调用网络。输入 `SourceInput`：provider（pixiv/fanbox/local）、creator_id、source_id、title、text、metadata。标准化 CRLF 为 LF，正文按非空行分段，保留原完整 text；source 中正文不含 YAML frontmatter。

输出 document 具有 `id, provider, creator_id, source_id, title, revision_id, current_version_id, segment_count, updated_at`；详情另含 `segments:[{id,index,source,text,flags}], versions`。无译文的 text 为 null，不伪造翻译。段号从 0 开始，段 ID 由 revision_id+index+source 派生。

版本含 `schema_version:1, id, document_id, revision_id, parent_version_id, translations:[str], producer, glossary_snapshot, qa, created_at`。相同文本、同 revision 和来源的重复提交可幂等，不创建无意义历史。当前已发布版本与最新原文 revision 不同必须显示 stale，不能把旧译文按新段号拼接。

## API 级领域接口
- `Library.ingest(source: dict) -> dict`：稳定 identity、保留旧 revision，返回 document 摘要。
- `Library.list_documents() -> list[dict]`；`get_document(document_id, version_id=None) -> dict`。
- `Library.publish(document_id, revision_id, translations, *, expected_version_id, producer, glossary_snapshot=None) -> dict`：严格覆盖检查 + per-document flock + CAS。
- `Library.edit(document_id, index, text, expected_version_id) -> dict`：基于 current 完整复制，仅改指定段，保留当前 producer 来源与 manual 标记。
- 人工修订在子版本中记录 `manual_segment_index`。子版本的 `translated_metadata` 为 null 或 `{version_id,values}`，指向最初提供标题、简介等译文的工作台版本。只从同一原文 revision 的父版本继承，旧候选选择保存在原导入版本。
- `Library.restore(document_id, version_id, expected_version_id) -> dict`：仅同最新 revision 版本允许恢复；旧 revision 返回冲突。
- `Library.get_glossary() -> list[dict]`；`set_glossary(entries, *, expected_revision_id=None) -> list[dict]`：entry `{source,target,scope,creator_id?,provider?,legacy?}`，scope=global/creator。作者条目可指定 provider；同一 scope/provider/creator_id/source 组合必须唯一。
- `Library.resolve_glossary(creator_id, provider=None) -> list[dict]`：匹配 provider 的作者规则优先于不指定 provider 的作者规则，其次为全局规则。省略 provider 时只使用全局及不指定 provider 的作者规则。任务冻结解析后的条目。
- 领域错误 `ValidationError`、`NotFoundError`、`ConflictError` 映射 422/404/409。

## 原子性与恢复
不可变对象先写临时文件、fsync、rename；指针最后更新。只允许完整版本引用。读取者看到旧或新完整对象；中断留下未引用对象不会破坏 current。禁止通过 document_id/version_id 路径穿越。单篇锁保护 ingest/publish/edit/restore；术语覆盖和旧术语合并使用同一写锁。指定术语修订号后，覆盖操作持锁检查当前条目规范 JSON 的 SHA-256，修订不符时拒绝写入。

## 验收
重复导入数量不增；元数据或源文变化生成 revision；新 revision 不显示旧译文配对；CAS 双写只成功一次；人工编辑/恢复留历史；重启读到相同版本；恶意 ID 不越界；术语作者覆盖全局且被任务冻结。
