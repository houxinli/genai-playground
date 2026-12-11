# Spec 07 — API 与 Web UI

## 产品结构
中文个人工作台，桌面侧栏+窄屏横向导航。页面：总览、作品库、任务、术语、导入、产物、设置。布局以可读性为主：暖白底、深绿重点、状态标签、清晰空态、加载/失败/重试状态，避免工程字段挤入主流程。

作品库：作者/provider/状态筛选和搜索、批量选择、翻译和打包；详情抽屉/独立视图逐段对照、QA、编辑、单段重译、历史/恢复、Agent bundle/result。任务：进度、尝试、日志、取消/重试。导入：选择配置根、路径、预检报告、确认导入（此为产品操作，不是开发授权）；另支持文件上传/粘贴。产物：格式、大小、下载、上传 Drive、收据。设置只显示连接状态与变量名称，无 secret 编辑/回显。

## HTTP 契约
所有业务路由 `/api/v1`，响应 `{items:[]}` 用于列表；错误 `{detail:安全消息}`。分页至少限制返回体；详情段落客户端分页/分窗避免超长 DOM。API spec 由 FastAPI OpenAPI 实际生成。

- GET `/health`（只返回 ok）；GET `/api/v1/config`；GET `/api/v1/dashboard`。
- GET/POST `/api/v1/documents`（POST 是 SourceInput），GET `/documents/{id}`，GET `/documents/{id}/versions/{version}`。
- PATCH `/documents/{id}/segments/{index}` body `{text,expected_version_id}`；POST `/documents/{id}/restore` `{version_id,expected_version_id}`。
- GET `/documents/{id}/bundle`；POST `/documents/{id}/result` 接收 result JSON。导出的 v1 包与结果均含必填的 bundle_id。结果中的作品 ID 必须与路由匹配，服务端按已签发包核验术语及版本上下文。
- GET/PUT `/glossary`。GET 和成功的 PUT 返回 `{items:[...],revision_id}`。PUT 接受 `{items:[...],expected_revision_id}`，持锁核对当前术语版本。版本改变返回 409，编辑器保留输入。
- GET/POST `/jobs`（POST `{kind,payload,idempotency_key?}`），GET `/jobs/{id}`, GET `/jobs/{id}/events`, POST `/jobs/{id}/cancel`, POST `/jobs/{id}/retry`。
- GET `/jobs?limit=100&cursor=…` 返回 `{items,next_cursor}`。每页最多 200 项，首次省略 cursor。任务页以 40 项为一页。
- POST `/imports/parse-txt` 接受 `{filename,text}`，按 TXT 文件头返回 `{provider,creator_id,source_id,title,text,metadata}`。此操作仅预检。普通 TXT 的 source_id 为空，用户可输入 ID 或在保存时生成。UI 读取期间锁定表单。
- GET `/import-roots` 返回 `{items:[{id,label}]}`。可选根使用绑定目录身份的不透明 ID，无法读取的根 ID 为 null。POST `/imports/preview` `{root_id,relative_path}`，POST `/imports` 同 body（返回 import job）；GET `/imports` 历史报告。
- GET `/imports/{report_id}` 提供完整迁移报告，历史列表提供计数和报告 ID。导入任务 result.id 指向对应报告，result.error_count 为逐项错误数。任务成功完成扫描且出现导入错误时，任务页显示错误计数并链接到 `#/imports/{report_id}`。
- GET `/packages`，GET `/packages/{id}/download`，GET `/uploads`。
- GET `/api/v1/config` flags：`llm_configured,drive_configured,pixiv_configured,fanbox_configured,model`，不返回 base URL/password/token/绝对路径。

作品库、迁移记录和产物列表支持 offset 和 limit，并返回 total。作品详情按段落分页，qa_only 筛选有 QA 提示的段落，version_offset 分页读取历史。已授权的 OpenAPI 位于 /api/v1/openapi.json。

## 权限
默认本地绑定 127.0.0.1；所有 `/api/v1` 路由要求 `STUDIO_ACCESS_TOKEN` Bearer（启动时强制配置，不提供默认值）。UI 登录框输入访问密钥，只存 sessionStorage，可退出；静态壳可公开，业务接口和文件下载均鉴权。下载通过 fetch blob+Bearer，不把 token 放 URL。无跨域 CORS 默认开放，无凭据 cookie；trusted hosts 可配置；Cache-Control:no-store 与 noindex。生产必须 TLS，paperbridge 只反代本应用，无自作主张共享会话。

## 验收
TestClient 完整授权/未授权、404/409/422；真实 API＋browser 验证导入→编辑→打包→下载，queue worker 另进程；无密钥回显、XSS 文本按 textContent 渲染、移动端无横溢出、表单 label、键盘可用、polling 不覆盖未保存输入。
