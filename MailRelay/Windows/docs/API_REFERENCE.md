# 本地 HTTP & SSE API 接口参考（v1.0）

本地桌面服务仅绑定在 **`127.0.0.1`**（默认端口 `18625`，实际端口记录于 `gui_port.txt`）。

---

## 1. 认证与安全约定

- **会话令牌**：每次启动动态生成 256-bit 高熵令牌，同时写入本机 `gui_token.txt`、注入首页 `<meta name="mf-token">` 并通过 `Set-Cookie: mf_session=<token>; Path=/; HttpOnly; SameSite=Strict` 下发。
- **鉴权要求**：
  - `GET /api/ping`：公开探活，不含任何业务或敏感数据。
  - 其余全部 `GET /api/*`：要求合法本机 `Host`/`Origin`/`Sec-Fetch-Site`，且携带 `X-MF-Token` 请求头或 `mf_session` Cookie；不合法返回 **`403`**。
  - 全部 `POST /api/*`：**必须**显式携带 `X-MF-Token` 请求头（仅带 Cookie 仍返回 **`403`**，彻底防御 CSRF）。
- **统一 JSON 格式**：
  - 成功：`{"ok": true, "message": "...", "data": ...}`
  - 失败：`{"ok": false, "message": "错误说明"}`

---

## 2. 系统状态、实时流与可观测性

| 方法与路径 | 鉴权 | 说明 |
| :--- | :--- | :--- |
| `GET /api/ping` | 无 | 单实例探活，返回 `{"ok": true, "app": "mail_forwarder_gui", "version": "1.0.0"}` |
| `GET /api/state` | Cookie / Header | 获取完整脱敏状态快照（运行状态、邮箱实时延迟、通道健康、24h 趋势、最近 200 条历史；**不含任何明文密码/密钥**） |
| `GET /api/stream` | Cookie / Header | **Server-Sent Events** 实时事件流，推送 `{"v": <int>, "kind": "<kind>"}`，`kind` 取值：`hello` / `mail` / `poll` / `error` / `config` / `delivery` / `event` / `history` / `log` / `state`；每 18 秒心跳 `: keepalive` |
| `GET /api/metrics` | Cookie / Header | 返回 SQLite 统计、投递队列计数、近 7 日通道送达率/耗时、熔断器状态、24 小时逐时吞吐与全局 p50/p95 延迟 |
| `GET /api/diagnostics` | Cookie / Header | 执行 6 项全链路系统健康体检（Python、SQLite WAL、DPAPI、IMAP、投递队列、系统代理） |
| `GET /api/diagnostics/download` | Cookie / Header | 下载不含任何密钥的脱敏诊断报告 JSON |
| `GET /api/system-proxy` | Cookie / Header | 探测当前 Windows 系统代理地址 |

---

## 3. 监控控制

| 方法与路径 | 请求体示例 | 说明 |
| :--- | :--- | :--- |
| `POST /api/monitor/start` | `{}` | 启动全部已启用邮箱的 IMAP 长连接监控 |
| `POST /api/monitor/stop` | `{}` | 停止所有监控 Worker |
| `POST /api/monitor/poll-now` | `{}` 或 `{"index": 5}` | 立即唤醒全部邮箱（或指定索引邮箱）检查新邮件/重试连接 |

---

## 4. 邮箱管理

| 方法与路径 | 请求体示例 | 说明 |
| :--- | :--- | :--- |
| `POST /api/accounts/save` | `{"index": null\|0, "account": {...}}` | 新增或编辑邮箱；编辑时 `password` / `bark_url` 留空自动保留既有密钥；触发差异化热重载 |
| `POST /api/accounts/route` | `{"index": 5, "channel_ids": ["ch_fs"]}` | 快速改派单邮箱发送通道（空数组表示跟随默认出口）；**零断线即时生效** |
| `POST /api/accounts/folders` | `{"index": 5, "account": {...}}` | 实时连接 IMAP 服务器执行 `LIST` 并返回 Modified UTF-7 解码后的文件夹列表 |
| `POST /api/accounts/toggle` | `{"index": 5, "enabled": true}` | 启用或停用指定邮箱（差异化热重载） |
| `POST /api/accounts/delete` | `{"index": 5}` | 删除指定邮箱配置 |
| `POST /api/test/account` | `{"index": 5, "account": {...}}` | 测试 IMAP 登录连通性，返回耗时（ms）、邮件数与 IDLE 支持情况 |
| `POST /api/test/all` | `{}` | 并发批量检测全部已启用邮箱 |
| `POST /api/test/latest` | `{"index": 5}` | O(1) 拉取指定邮箱最新 1 封邮件并立即测试推送（不修改已读状态） |
| `POST /api/outlook/start-auth` | `{"index": 4, "account": {...}}` | 启动微软 OAuth2 Device Code 授权流，返回 `flow_id`、`verification_uri`、`user_code` |
| `GET /api/outlook/auth-status?flow_id=...` | — | 轮询 Outlook OAuth2 设备码授权结果（令牌自动经 DPAPI 加密保存） |

---

## 5. 发送通道管理

| 方法与路径 | 请求体示例 | 说明 |
| :--- | :--- | :--- |
| `POST /api/channels/save` | `{"index": null\|0, "channel": {...}}` | 新增或编辑通道（支持 8 种类型与 `message_template`）；编辑留空密钥自动保留旧值；零断线生效 |
| `POST /api/channels/set-default` | `{"channel_id": "ch_bark_default" \| "__ALL__"}` | 切换全局默认单选出口（或全部通道群发）；选中停用通道时自动启用；零断线生效 |
| `POST /api/channels/toggle` | `{"index": 0, "enabled": true}` | 启停通道 |
| `POST /api/channels/delete` | `{"index": 0}` | 删除通道并自动清理关联路由引用 |
| `POST /api/channels/test` | `{"index": 0, "channel": {...}}` | 向指定通道发送模拟测试消息并返回耗时（ms） |
| `POST /api/channels/test-all` | `{}` | 并发批量测试所有已启用通道 |

---

## 6. 智能内容路由规则与沙盒模拟

| 方法与路径 | 请求体示例 | 说明 |
| :--- | :--- | :--- |
| `POST /api/rules/save` | `{"rules": [...]}` | 保存有序内容路由规则列表（`match_type`: `has_code` / `sender` / `subject` / `keyword` / `has_attachment`；`action`: `route` / `drop`）；零断线生效 |
| `POST /api/rules/dry-run` | `{"account_index": 5, "sender": "...", "subject": "...", "body": "...", "attachments": []}` | 沙盒模拟：不发任何网络请求，返回是否推送、命中规则、提取的验证码、语义标签与最终目标通道 |

---

## 7. 转发历史、投递回执与死信队列

| 方法与路径 | 请求体 / 查询参数 | 说明 |
| :--- | :--- | :--- |
| `GET /api/events` | `limit`, `offset`, `keyword`, `account`, `status` (`ALL`/`PUSHED`/`FILTERED`/`QUEUE`/`DEAD`/`FAILED`), `code_only` | 查询全部留存记录，返回 events、total、offset、limit。关键词按字面匹配 |
| `GET /api/events/detail?id=<ev_id>` | — | 获取单条邮件详情（含完整正文与 `deliveries` 每通道投递回执列表） |
| `GET /api/history/export?format=csv\|json` | — | 导出最近 2,000 条转发历史（CSV 带 UTF-8 BOM，Excel 打开无乱码） |
| `POST /api/history/resend` | `{"id": "<ev_id>", "channel_id": "__DEFAULT__" \| "__ALL__" \| "<cid>"}` | 将指定历史邮件按原路由或指定通道重新推送，并写入投递回执 |
| `POST /api/history/clear` | `{}` | 清空本地数据库中的历史与投递记录（不影响原邮箱） |
| `POST /api/deliveries/retry` | `{"delivery_id": 12}` | 将单条失败/死信投递任务立即重新入队 |
| `POST /api/deliveries/retry-all` | `{}` | 重置通道熔断器并唤醒全部失败/死信任务重新投递 |

---

## 8. 全局设置、安全、日志与桌面控制

| 方法与路径 | 请求体示例 | 说明 |
| :--- | :--- | :--- |
| `POST /api/config/global` | `{"poll_interval_seconds": 15, "use_imap_idle": true, "desktop_notify": "code", "auto_copy_code": false, ...}` | 更新全局设置（含代理、免打扰、广告过滤、桌面提醒） |
| `GET /api/config/export?masked=0\|1` | — | 导出配置备份（`masked=0` 解密完整备份用于跨机迁移；`masked=1` 脱敏导出） |
| `POST /api/config/import` | `{"config": {...}}` | 从 JSON 备份恢复配置（覆盖前自动备份 `config.json.bak`） |
| `POST /api/security/dpapi` | `{"enable": true}` | 一键启用或停用 Windows DPAPI 本地凭据静态加密 |
| `GET /api/logs?level=ALL\|INFO\|WARN` | — | 读取内存实时日志缓冲（最多 500 条） |
| `GET /api/logs/export` | — | 下载纯文本运行日志 |
| `POST /api/logs/clear` | `{}` | 清空界面日志视图 |
| `POST /api/desktop-notify/test` | `{}` | 发送测试 Windows 右下角托盘提醒 |
| `POST /api/autostart` | `{"enable": true}` | 开启/取消 Windows 开机静默自启（写入用户 Startup 目录） |
| `POST /api/desktop-shortcut` | `{}` | 在 Windows 桌面创建启动快捷方式 |
| `POST /api/open-dir` | `{"target": "root" \| "logs"}` | 在资源管理器打开程序或日志目录 |
| `POST /api/open-window` | `{}` | 前置已有独立桌面窗口，若未打开则拉起新窗口 |
| `POST /api/quit` | `{}` | 停止监控、关闭 SSE、刷新并关闭 SQLite WAL、移除托盘图标并退出 |

### 1.0 第二次构建的接口变化

常规状态快照只携带 history_accounts 邮箱名称列表，不再附带 recent_events 和邮件内容。历史列表按需请求 /api/events，详情请求 /api/events/detail。清理历史保留仍有未完成投递的记录。CSV 与 JSON 导出上限为 2000 条。
