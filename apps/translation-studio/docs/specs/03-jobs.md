# Spec 03 — 持久任务队列

## 任务与状态
kind：`download, translate, package, upload, import`。状态：`queued → running → succeeded|failed|cancelled`；running 收到取消请求设置 cancel_requested，由 worker 在安全边界退出。failed/cancelled 可显式 retry 回 queued，attempt 递增；succeeded 不自动重做。

`JobQueue(data_dir)` 使用 APSW 打开 SQLite WAL 并设置 busy_timeout。打开数据库时指定 SQLITE_OPEN_NOFOLLOW，并校验队列及其辅助文件是普通文件。任务字段 `id,kind,payload,status,progress,completed,total,attempt,created_at,updated_at,error,result,cancel_requested,lease_owner,lease_until`。progress 是 UI 消息，error 只允许安全信息。events 按 seq 增序持久化（时间、级别、消息），不存原文或密钥。任务 payload 禁止客户端传 credentials。

## 接口
- `enqueue(kind,payload,idempotency_key=None)->dict`，同 key 同 payload 返回原任务；同 key 不同 payload 冲突。
- `job_page(limit=100,cursor=None)->{items,next_cursor}` 按创建时间和 ID 倒序读取。游标为上一页最后一条记录的 ID，下一页从其创建时间和 ID 之后继续。空游标表示首页，返回 null 表示结束。另提供 `list_jobs(limit=100)->list[dict]`, `get(job_id)->dict`, `events(job_id)->list[dict]`。
- `claim(worker_id,lease_seconds=60,*,codex=False)->dict|None` 默认只取服务端任务，codex=True 专取 Mac 任务。网页不返回租约字段。 原子领取一个；回收过期 running，最大尝试 3 次，超过后 failed（worker_lost）。
- `heartbeat(job_id,worker_id,lease_seconds=60)` 续租。
- `progress(job_id,worker_id,completed,total,message)`、`finish(job_id,worker_id,result)`、`fail(job_id,worker_id,error)` 必须检查 lease ownership/expiry，过期 worker 不能提交。
- `cancel(job_id)`、`retry(job_id)`、`is_cancelled(job_id,worker_id)->bool`。
- `Worker(settings, library=None, queue=None, client=None).run_once()->bool`；CLI worker 循环运行，独立 heartbeat 线程保证 HTTP 等待不丢租约。

## 语义与恢复
任务 at-least-once；业务写幂等。本地业务提交必须在 ownership fence 内：在 SQLite BEGIN IMMEDIATE 内核对未取消且租约仍归本 worker，再执行短小的 JSON/ref 提交并结束事务；领取者不能在这个窗口接管。仅靠“写入前检查一次”或 advisory lock 不足以阻止暂停后复活的旧 worker。网络等待不持有此事务；Drive 依赖远端幂等键与恢复核验。translate checkpoint 在新根 `runs/<job_id>/checkpoint.json`，绑定 revision、glossary、model、endpoint 和 source hash。每段成功后原子保存；重试不重复收费已完成段。发布前重新检查 lease/cancel/revision/current expected version。
打包与上传用固定任务 ID 输出/收据，崩溃后可重放；Drive 上传须有 appProperties 幂等键和远端查找，不用文件名判断重复。取消不删除已经完成的业务工件。

## 验收
重启保留队列；两个连接只有一个领取；lease 超时恢复、迟到 worker 无权写结果；取消 queued/running；retry 校验；heartbeat；任务失败不改变 current；幂等键冲突；日志无 secret；jobs GET 不暴露路径或 credentials。
