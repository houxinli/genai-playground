# Spec 05 — 渲染与打包

## 输入输出
package payload `{document_ids:[id],variant,format,title}`；variant=zh/bilingual，format=txt/epub。文档 ID 按用户选择顺序，无重复；所有文档必须有与当前 source 匹配的完整发布版本。陪读版历史资产保留在迁移报告，首版不重新生成注解（独立后续能力）。

`PackageService(library,data_dir).build(document_ids,variant,format,title,*,package_id=None)->dict`，result `{id,title,variant,format,filename,sha256,size,documents:[{id,revision_id,version_id}],created_at}`。package_id 默认为随机 ID，worker 使用 job ID 达成重放；不同参数同 ID 必须拒绝。

## 行为
锁定版本快照；从规范 source/version 渲染，不读取旧 rendered 文件。章节优先采用同一原文 revision 的已译标题。旧版本通过同 revision 父链读取标题。中文 TXT 有标题和章节；双语按 source/translation 对照。EPUB3 包含 mimetype 首位不压缩、container、OPF、nav、spine、逐章 XHTML；所有用户文本 XML escape，不能渲染任意 HTML。书名与文件名带中文/日中对照区分。

构建临时目录→校验 EPUB/摘要→原子提交 manifest 与成品。失败不删除或替换旧包。服务端文件下载只接受 package_id，用 manifest 中校验过的受限文件名；响应为 attachment，content type 正确。发布版本之后变化不会改写旧包，UI 显示包版本清单。

## 验收
空集合、缺译文、stale 源阻断；多篇章节顺序；XML 特殊字符；zip 成员/TOC/spine 完整；hash 可验证；任务重试返回同成品；下载路径不可越界。
