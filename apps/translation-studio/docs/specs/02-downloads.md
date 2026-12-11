# Spec 02 — 下载与本地导入

## 责任
连接器负责从授权的 Pixiv/Fanbox 读取作者作品并转换 `SourceInput`；worker 负责入库、逐篇进度和错误；UI 不接触会话凭据。

## 输入
任务 kind=`download`，payload `{provider,creator_id,limit}`。provider 只能 pixiv/fanbox；creator_id 限安全标识符；limit 1..500，默认 20。Pixiv 使用 `STUDIO_PIXIV_REFRESH_TOKEN` 服务端换 access token；Fanbox 使用 `STUDIO_FANBOX_SESSION_ID`，固定 Origin/Referer。站点 URL 均为代码固定 host，用户不能传任意 URL。

## 行为
分页枚举、遵守 limit；HTTP 超时；429/5xx 可重试；401/403 为 authentication_required，说明更新登录态，不绕过验证。逐篇抽取正文、标题、作者和远端 ID；Pixiv ruby 转可读文本；Fanbox text/article block 段落与 ruby，unsupported/无访问权限给明确失败/跳过原因。成功篇即时入库，部分失败不丢成功篇；摘要列出计数和失败 ID，不暴露正文。

对于 Fanbox 必须支持本地文件导入作为可靠替代；无法保证远端服务器能通过站点验证，这不是成功状态。没有凭据时任务失败且说明缺失变量，不伪造下载。

Fanbox 的 article 按返回顺序读取 p、text、header、heading、quote 和 codeBlock。代码段保留字面文本。遇到其他块类型或段落文本格式异常时，整篇记入失败明细，继续处理同批其他作品。

## 本地导入
UI 从配置的 `STUDIO_IMPORT_ROOTS`（JSON 路径数组）列出的只读根选择，提交 root_id + relative_path；可通过表单粘贴文本或选择 TXT/JSON 文件（上传大小 20 MiB）。根 ID 不泄漏服务器绝对路径。上传 TXT 与目录迁移共用 YAML 文件头解析器，保留标题、外部作品与作者 ID、元数据。普通 TXT 默认本地来源，保存时生成 ID。详见迁移规范。

## 接口
`DownloadClient(settings, client=None).fetch(provider, creator_id, limit) -> iterable[dict]`；每个 dict 是 `SourceInput`，网络错误为带安全描述的 `ConnectorError`。HTTP client 可注入 MockTransport；禁止测试真实站点。

## 验收
两站分页、limit、鉴权失败、429、正文缺失和幂等重新下载。来源 ID 不是 filename stem 猜测。源更新只增加 revision，不覆盖已存历史。
