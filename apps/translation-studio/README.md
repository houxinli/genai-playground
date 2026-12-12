# Translation Studio 翻译工作台

个人日中翻译工作台。可以从 Pixiv/Fanbox 拉取已授权作品，导入旧工作区或粘贴原文，逐段审校并保留译文历史，使用模型或外部 Agent 翻译，并打包为中文或日中对照 TXT / EPUB。Google Drive 上传成功后，工作台保留可核验的收据。

## 从手机使用 Codex 翻译

在 Mac 上使用已登录 ChatGPT 的 Codex CLI。安装命令见 [执行方式和接单器](docs/specs/12-codex-translation.md)。从阅读页选择“翻译这篇”或“重新翻译”，也可在审校和批量操作中选择。关闭网页不取消任务。

## 本地启动

需要 Python 3.11 或更新版本。开发测试另需 Node.js 22 或更新版本。工作台使用独立 venv，由 pip 安装 FastAPI、Uvicorn、HTTPX、PyYAML 和支持 SQLite 无符号链接打开方式的 APSW。仓库根目录执行：

```bash
make studio-install
cp apps/translation-studio/.env.example apps/translation-studio/.env
chmod 600 apps/translation-studio/.env
```

如需明确指定 Python 版本，可用 `make studio-install STUDIO_BOOTSTRAP_PY=python3.12`。

将随机生成的访问密钥填入 .env 中的 STUDIO_ACCESS_TOKEN。密钥仅使用可打印 ASCII 字符，且不含空白。API 和 worker 使用同一数据目录和配置。默认目录从应用目录解析，生产建议填写独立的绝对路径。

在两个终端分别运行 `make studio-serve` 和 `make studio-worker`，打开 [127.0.0.1:8765](http://127.0.0.1:8765/) 并输入密钥。使用 `make studio-worker ARGS=--once` 可处理至多一个任务。也可在环境变量导出后执行 `python -m studio serve --host 127.0.0.1 --port 8765` 或 `python -m studio worker`。pip 安装同时提供 `studio` 命令；CLI 直接调用时读取环境变量，根目录的 Make 命令会为 serve 和 worker 载入应用目录的 .env。

### 合成演示

```bash
STUDIO_DATA_DIR=/absolute/path/to/new-demo make studio-demo
```

命令要求目标目录尚不存在，并写入三篇合成作品、两个译文版本和一条演示术语。将 .env 的 STUDIO_DATA_DIR 指向该目录，再启动 API 和 worker。完整测试用例在临时目录生成各自的合成数据。运行 `make studio-test` 可执行 Python 和 Node.js 测试。

### 健康检查

在已导出访问密钥的终端运行以下命令。健康检查返回 `{"ok":true}`，授权检查只返回连接配置标志与模型名。

```bash
curl --fail --silent http://127.0.0.1:8765/health
curl --fail --silent -H "Authorization: Bearer ${STUDIO_ACCESS_TOKEN}" \
  http://127.0.0.1:8765/api/v1/config
```

授权 OpenAPI 位于 `/api/v1/openapi.json`。业务接口和文件下载均要求 Bearer 密钥。浏览器会话仅在当前标签页使用 sessionStorage。工作台退出时清理会话和本地编辑草稿。

## 连接配置

| 用途 | 环境变量 |
| --- | --- |
| API 访问 | STUDIO_ACCESS_TOKEN、可选的逗号分隔 STUDIO_TRUSTED_HOSTS |
| 数据与只读迁移 | STUDIO_DATA_DIR、JSON 路径数组 STUDIO_IMPORT_ROOTS |
| OpenAI 兼容模型 | STUDIO_LLM_BASE_URL（含 /v1）、STUDIO_LLM_MODEL、STUDIO_LLM_API_KEY |
| Pixiv OAuth | STUDIO_PIXIV_REFRESH_TOKEN |
| Fanbox 网站会话 | STUDIO_FANBOX_SESSION_ID |
| Drive 目标和 OAuth | STUDIO_DRIVE_FOLDER_ID，加 STUDIO_GOOGLE_ACCESS_TOKEN 或 STUDIO_GOOGLE_CLIENT_ID、STUDIO_GOOGLE_CLIENT_SECRET、STUDIO_GOOGLE_REFRESH_TOKEN |

连接器是可选配置。导入、术语、审校、外部 Agent 交换和本地打包可独立运行。设置页的「已配置」表示配置项齐备。实际下载、翻译或上传结果见任务记录及 Drive 收据。开发验证使用合成内容和模拟的远端响应。

在 Agent 交换面板下载任务包后，选择交给 Agent 的同一份任务包 JSON 生成结果模板。填入各段译文并导回作品，模板会保留原任务包的 bundle_id 和版本绑定。人工编辑和发布返回版本冲突时，先核对当前译文，再选择是否以当前版本作为保存基准。旧原文的草稿可复制到新原文流程。术语保存若遇到并发更新，当前编辑会留在页面，可先复制改动，再重新加载并核对最新术语。

上传旧下载器生成的 TXT 后，可先核对解析出的平台、作者、作品 ID、标题、正文和元数据，再保存到作品库。普通 TXT 可填写已有作品 ID，留空会在保存时生成新 ID。

批量翻译后，任务页的「下一页」可继续查找较早的任务。

## 旧库迁移与备份

1. 备份既有数据，预先选定工作台的新数据目录，再将 STUDIO_IMPORT_ROOTS 配置为只读的旧数据目录数组。导入根和工作台目录须分离。
2. 在导入页选择根目录及相对路径，先预检。检查逐文件错误、版本缺失、同一作品多个当前引用的冲突及术语冲突。报告记录可读资产的相对路径和 SHA-256。
3. 确认后排队导入。若目录配置顺序或所选目录发生改变，重新预检后提交。任务详情显示逐项错误数，可打开本次报告。保留旧工作区的可验证发布版本。旧渲染文件、陪读与其他派生资产保留在原目录并写入报告。
4. 备份工作台时先停写，包括 API 与 worker，或对卷做一致快照。保存整个 STUDIO_DATA_DIR，包含 library、glossary.json、runtime.sqlite3、bundles、packages、uploads、imports 和 runs。恢复到空的新目录后检查健康、作品、任务及产物。队列数据库丢失时，规范 JSON 的译文继续可读，丢失的任务需重新提交。
5. 若需暂时停用工作台，停止其 API 和 worker。原有翻译脚本继续使用旧数据目录。

## Docker 与反向代理

在应用目录编辑 .env，写入随机访问密钥。可用 `STUDIO_ENV_FILE` 指定单独的 dotenv 路径。需要导入时，设置宿主机的 `STUDIO_LEGACY_DIR` 为已存在的目录，并在 .env 写入 `STUDIO_IMPORT_ROOTS='["/legacy"]'` 或其中的子目录。两个进程以 UID/GID 10001 写入同一个本地命名卷。若改用宿主机数据目录，需给予 10001 写权限，旧库只需授予相应的目录遍历与文件读取权限。Compose 默认将 API 映射到宿主机环回地址。可用 STUDIO_PORT 修改宿主机端口。

```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps
docker compose logs api worker
```

独立子域可直接反向代理至环回地址的 Studio API。已有域名可在 TLS server 中采用 [paperbridge nginx 示例](deploy/paperbridge.nginx.conf)，将 /translation/ 前缀剥离后转发。静态资源和 API 使用相对 URL。启用 STUDIO_TRUSTED_HOSTS 时，除保留容器健康检查用的 127.0.0.1 外，也要加入对外主机名。API 配置了独立的 HTTP 健康检查，worker 无对外监听端口，Compose 检查进程，任务页显示实际处理结果。Docker 配置已做静态检查，本地环境未验证容器运行。

[模块与迁移规范](docs/specs/00-architecture.md) · [旧脚本运行手册](../../tasks/translation/README.md)

最终测试、浏览器操作、真实旧库只读抽查，以及实现取舍与代价见 [验收记录](docs/verification.md)。

## 多语言阅读与 paperbridge 接入

点击作品标题进入阅读页，可切换日语、中文和对照；日语双击段落显示对应中文的前后文。手机也可点“查看中文”，键盘可通过按钮与 Escape 操作。每页 60 段，阅读时固定译文版本，避免翻页混用不同版本。行为见 [阅读规范](docs/specs/09-reader.md)。

托管模式由 paperbridge 反向代理提供 `integration.json`，复用现有登录；内部 Studio 密钥只在服务端通过 `STUDIO_ACCESS_TOKEN_FILE` 读取。独立运行仍使用原访问密钥模式。Docker 可用构建参数 `STUDIO_UID` 调整数据卷及只读密钥的用户 ID。
