# Translation Studio — 架构与范围

日期：2026-12-10（America/Los_Angeles）。状态：实现契约。用户已选择独立应用方案 A，并授权无需逐项确认。

## 目标
把下载、翻译、数据、审校、打包、Google Drive 上传变成可管理、可恢复的个人工作台。保留 genai-playground 的已有数据；本地先运行，之后可通过 paperbridge 的反向代理部署。此版本是可运行的完整个人应用，不替换旧脚本或迁移线上实例。

## 方案与取舍
- 采用：独立 `apps/translation-studio/`，Python 3.11+、FastAPI、httpx、SQLite、原生 ES modules/CSS。复用 paperbridge 的 Python 服务技术；静态页面无 Node 构建和框架运行时。选择是实现者判断，用户批准的是独立应用路线。
- 未采用：直接把任务塞入 paperbridge API；会把模型、下载会话和长任务故障耦合到现有网站。
- 未采用：给旧 Make/shell 入口套页面；无法消除目录即状态、多条修复入口及日志解析依赖。
- 新业务代码不 import 旧 translation core。保留格式和经验，通过只读迁移适配器接入；不复制旧大模块。

## 模块
[数据](01-library.md) · [下载](02-downloads.md) · [队列](03-jobs.md) · [翻译与审校](04-translation.md) · [打包](05-packaging.md) · [Drive](06-drive.md) · [API/UI](07-web.md) · [迁移部署](08-migration-deployment.md) · [阅读](09-reader.md) · [溯源](10-corpus-provenance.md) · [行内读音](11-inline-readings.md) · [Codex 翻译](12-codex-translation.md)。

## 运行结构

```mermaid
flowchart LR
    UI[Web 工作台] --> API[FastAPI]
    API -->|创建 / 查询任务| Q[SQLite 任务队列]
    W[独立 worker] -->|领取 / 续租| Q
    W --> C[下载 / 模型 API]
    OLD[旧源文件与工件库] -->|只读导入| W
    W --> STORE[规范 JSON / 版本引用]
    API -->|查询 / 人工修订| STORE
    STORE --> PACK[TXT / EPUB]
    W --> PACK
    PACK --> DRIVE[Google Drive]
```

## 存储与边界
- `STUDIO_DATA_DIR` 为唯一新数据根，默认 `./var/studio`。禁止等于旧数据目录、位于旧目录内，或包含配置的导入根。
- `library/<document_id>/source/<revision_id>.json`：不可变原文版本，含元数据、逐段 source；`versions/<version_id>.json`：不可变完整译文、QA、来源；`current.json`：原子指针；`document.json`：最新原文指针及目录元数据。
- document_id 为 provider/creator/source 外部身份的确定性 SHA256，路径只使用程序生成 ID。revision/version 摘要来自规范 JSON。任何相同 ID 的不同内容写入均拒绝。
- `glossary.json` 保存全局和作者级术语规则，任务冻结其快照。`imports/` 保留迁移报告；`packages/` 保存版本清单和成品；`uploads/` 保存可核验远端收据。
- `runtime.sqlite3`：durable jobs、attempt、lease、progress、events。它是运行状态，不是译文真相；library 可直接从 JSON 枚举，无双写索引要求。
- 单台主机/共享本地卷；API 只提交任务，worker 运行网络/模型/打包。进程锁+SQLite 事务；不声称支持 NFS 或多机共享 SQLite。
- 每篇顺序翻译，篇间可由多个 worker 并行。远程 GPU 通过 OpenAI 兼容 endpoint 接入；跨机器任务分发协议留待实际需要，不能伪装为已支持。

## 不变量
1. 旧源文件、TSV、JSONL、current refs 均不改写、不删除；导入前后 SHA256 必须相同。
2. UI 不执行 shell、不接受任意绝对路径写入；只允许配置的导入根下受限相对路径。
3. 译文覆盖所有非空源段才允许发布；空段、错序、过期 revision 阻断。QA warnings 不等于语义质量证明。
4. 重译、人工改段产新版本；发布使用 expected current version 乐观锁，冲突返回 409，旧版本仍可查看/恢复。
5. 外部调用默认不自动发生。任务必须由用户在 UI/CLI 明确创建；测试使用合成文本和 HTTP fake transport。
6. 网络凭据仅环境变量/挂载 secret 文件；配置 API 只给 configured 状态，不回显凭据；任务日志不含正文、token 或响应 body。
7. 新应用无真实翻译示例默认库；可由显式 demo 命令导入安全合成日文故事及译文，标明“演示”。

## 非目标
不重写音乐、健身、电影；不删旧 translation；不部署线上、不公开语料、不自动消费历史待办。无多用户注册系统，首版是受单一访问密钥保护的个人服务；paperbridge SSO 是后续独立集成。

## 端到端验收
导入/下载 → 作品库 → 翻译任务进度 → 完整新版本 → 逐段审校/编辑 → TXT/EPUB → Drive 上传收据。断网失败可重试，重启任务可恢复，迁移源不变。浏览器验证空态、导入、过滤、编辑冲突、任务状态、打包下载及窄屏。

多语言阅读及托管登录契约见 [Spec 09](09-reader.md)。
