# Spec 06 — Google Drive 上传

## 责任与配置
真实 Drive API 上传与本机同步文件夹复制分开。首版实现 Drive v3 API。环境配置 `STUDIO_DRIVE_FOLDER_ID` 和 OAuth `STUDIO_GOOGLE_CLIENT_ID, STUDIO_GOOGLE_CLIENT_SECRET, STUDIO_GOOGLE_REFRESH_TOKEN`；可用短期 `STUDIO_GOOGLE_ACCESS_TOKEN` 供本地验证。仅服务端读取，不上传或持久化 credential 到业务 JSON。

输入 upload payload `{package_id}`；目标目录固定由配置决定，不提供公开分享功能，不创建公开权限。先校验 package 本地 SHA256，再上传。

## 协议
`DriveClient(settings,client=None).upload(package_path, manifest, *, receipt_path)->dict`。receipt `{folder_id,package_id,file_id,name,web_view_link,md5_checksum,size,uploaded_at,sha256}`。仅收到远端 ID 且 size/md5Checksum 与本地一致时成功。不存在 checksum 时再 GET 元数据核验，未能确认不能标 succeeded。

幂等键为 package_id+sha256，写到 Drive appProperties。重试先在固定 folder 查该键；一致远端文件复用；不存在时用 resumable session POST+PUT。会话 Location 仅接受 HTTPS googleapis.com host，不能把 Authorization 发到任意重定向地址。access token 过期可 refresh 一次；401/403 明确失败；429/5xx 有限重试。单次上传超时后重试通过 appProperties 发现已成功文件，避免重复。

收据只有非敏感元数据。全程不把复制成功/请求发出当上传完成。未配置时 UI 显示“未连接”，按钮说明需要配置。

参考：[Drive uploads](https://developers.google.com/workspace/drive/api/guides/manage-uploads)、[files.list](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/list)。

首次创建前通过 files.generateIds 获取文件 ID。以固定目录 ID、package_id 及 SHA256 为键，将预留 ID 写入 uploads/.intents 下的本地 JSON。短事务再次检查任务归属后落盘，再将该 ID 传入创建请求。并发分配只采用第一个已落盘的 ID。重试先查询 appProperties，当列表尚未显示已完成的文件时仍使用同一个预留 ID。创建返回 409 时按该 ID 获取并核对父目录、appProperties、大小与 MD5。上传结果不明确时先查询，必要时探测原续传会话的已收字节位置。收据按目标目录核验。

## 验收
mock transport 验证 refresh、正确父目录、session、checksum、恢复查找、失败无收据、恶意 Location 拒绝；真实云端验证需要用户自行配置凭据，交付报告明确它未被虚构为已测。

预分配与冲突恢复遵循 [Drive 创建文件指南](https://developers.google.com/workspace/drive/api/guides/create-file) 和 [files.generateIds](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/generateIds)。
