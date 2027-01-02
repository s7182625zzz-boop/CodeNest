# 系统架构与工程设计文档（v1.0）

本文档面向开发者与技术评审人员，完整说明 **多邮箱转发助手 v1.0** 的系统架构、协议处理、持久化队列、安全威胁模型、Windows 桌面生命周期及前端设计规范。

---

## 1. 设计目标与工程约束

| 维度 | 设计目标 | 关键约束 |
| :--- | :--- | :--- |
| **零依赖部署** | 纯 Python 3 标准库实现全部网络、IMAP、代理、加密、SQLite、HTTP/SSE 与 Win32 能力 | 不引入任何第三方 pip 包，不引用外部 CDN 资源 |
| **不丢消息** | 邮件采集与通道投递彻底解耦，断网/限速/重启后自动恢复送达 | SQLite WAL 持久化队列 + 指数退避 + 死信一键重推 |
| **低延迟低开销** | 单邮箱长连接复用 + RFC 2177 IMAP IDLE 秒级推送 + O(1) 基线初始化 | 超大邮件（> 2 MB）跳过二进制附件仅拉取头与文本 |
| **纵深安全** | 浏览器与 API 零明文凭据暴露、严格 CSP、免疫 CSRF、支持本机静态加密 | 仅监听 `127.0.0.1` + 256-bit 会话令牌 + Windows DPAPI |
| **热更新零断线** | 切换默认通道、改派单邮箱路由或修改过滤/内容规则实时生效 | 基于连接指纹的差异化热重载，不影响健康长连接 |

---

## 2. 总体分层架构

```mermaid
flowchart TD
    subgraph UI["前端表现层 (ui/ — Apple HIG & Liquid Glass, 严格 CSP)"]
        HTML["index.html (纯语义骨架)"]
        CSS["styles/tokens.css + app.css"]
        JS["js/api.js + components.js + renderers.js + app.js"]
    end

    subgraph HOST["本地桌面宿主层 (app_gui.py)"]
        HTTP["AppHTTPServer (127.0.0.1 · Token/CSRF/CSP/SSE)"]
        TRAY["Win32TrayIcon (托盘 · TaskbarCreated · WM_POWERBROADCAST)"]
        MUTEX["Win32 单实例互斥锁 & 窗口前置复用"]
    end

    subgraph ENGINE["领域与调度层 (core/)"]
        MGR["MonitorManager (差异化热重载 · 协调器)"]
        IMAP["imap_client.py (IDLE · UTF-7 · O(1) 基线 · 大邮件裁剪)"]
        MIME["mime_parser.py (RFC 2047/2231 · HTML 清洗 · OTP · 标签)"]
        RULES["rules.py (正则/通配符过滤 · 免打扰 · 三级内容路由 · 沙盒)"]
        CHAN["channels.py (8 通道 · 令牌桶限速 · 熔断器 · 429 避让)"]
        SEC["crypto.py (Windows DPAPI · UI 脱敏 · 密钥保留)"]
        OBS["metrics.py (p50/p95 延迟 · 全链路体检)"]
    end

    subgraph STORE["持久化层 (core/storage.py)"]
        DB["SQLite WAL (data.db)"]
        CFG["config.json (可选 DPAPI 密文)"]
        TOK["tokens/*.json (OAuth2 DPAPI 密文)"]
    end

    JS -- "HTTP JSON (X-MF-Token) / SSE" --> HTTP
    HTTP --> MGR
    TRAY --> MGR
    MGR --> IMAP
    IMAP --> MIME
    MIME --> RULES
    RULES --> DB
    MGR -- "DeliveryWorker 异步消费" --> DB
    DB --> CHAN
    MGR --> SEC
    SEC --> CFG
    IMAP --> TOK
    MGR --> OBS
```

---

## 3. 核心数据流与时序

### 3.1 新邮件实时采集与异步投递（At-Least-Once）

```mermaid
sequenceDiagram
    participant Server as 远端 IMAP 服务器
    participant Worker as AccountWorker (IMAP IDLE)
    participant Parser as MIME & Rules Engine
    participant DB as SQLite WAL (data.db)
    participant DWorker as DeliveryWorker
    participant Channel as 通知通道 (Bark/飞书等)
    participant UI as 桌面界面 (SSE)

    Server-->>Worker: "* 42 EXISTS" (IDLE 毫秒级推送)
    Worker->>Server: "DONE" -> UID SEARCH (last_uid+1):*
    Worker->>Server: UID FETCH (RFC822.SIZE)
    alt 邮件 <= 2MB
        Worker->>Server: UID FETCH BODY.PEEK[]
    else 超大邮件 > 2MB
        Worker->>Server: UID FETCH BODY.PEEK[HEADER] + TEXT<0.128KB> + BODYSTRUCTURE
    end
    Worker->>Parser: 解码 / 去隐形预读 / 提取 OTP / 规则匹配
    Worker->>DB: 原子写入 events + enqueue deliveries (pending) + 更新 last_uid
    Worker-->>DWorker: wake_event.set()
    DWorker->>Channel: 令牌桶限速 + 熔断检查 + HTTP POST
    alt 投递成功
        DWorker->>DB: deliveries -> sent (记录 latency_ms, http_status)
        DWorker-->>UI: SSE 推送 kind="mail" + 托盘弹窗/自动复制
    else 投递失败 / HTTP 429
        DWorker->>DB: deliveries -> retrying (指数退避 / Retry-After) 或 dead_letter
        DWorker-->>UI: SSE 推送 kind="delivery"
    end
```

### 3.2 投递任务状态机

```mermaid
stateDiagram-v2
    [*] --> pending: 新邮件入队 / 手动触发重试
    pending --> sent: HTTP 2xx 且业务码校验通过
    pending --> retrying: 网络异常 / 5xx / 429 / 熔断冷却 (attempts < 5)
    retrying --> sent: 退避重试成功
    retrying --> retrying: 失败且 attempts < 5 (5s -> 15s -> 45s -> 120s -> 300s)
    retrying --> dead_letter: 达到最大重试次数 (5次)
    dead_letter --> pending: 用户点击「立即重试」或「重试死信」
    sent --> [*]
```

---

## 4. 关键子系统设计细节

### 4.1 差异化热重载（Diff-Based Hot-Reload）

位于 [engine.py](../core/engine.py) 的 `MonitorManager.reconcile_workers_if_running()` 为每个已启用账号计算连接指纹 `_conn_fingerprint()`：

- **纳入指纹（变更会重启该单个账号连接）**：`enabled`、`email`、`username`、`password`、`provider`、`auth_type`、`oauth2_client_id`、`oauth2_tenant`、`imap_host`、`imap_port`、`use_ssl`、`send_imap_id`、`proxy`、`folders`、`mark_as_read`、`poll_interval`、`use_imap_idle`。
- **不纳入指纹（零断线内存热生效）**：全局默认出口 `default_channel_id`、单邮箱分流 `channel_ids`、智能内容路由规则 `routing_rules`、全局/单邮箱过滤词、免打扰时段、桌面弹窗与自动复制设置、通道配置。

### 4.2 IMAP 协议鲁棒性（[imap_client.py](../core/imap_client.py)）

| 场景 | 常见缺陷 | v1.0 实现方案 |
| :--- | :--- | :--- |
| **中文文件夹名** | 直接发送 UTF-8 `SELECT "已发送"` 报错 | 完整实现 RFC 3501 **Modified UTF-7** 编解码（`encode_imap_utf7` / `decode_imap_utf7`），并提供在线 `LIST` 目录枚举 |
| **大邮箱首次初始化** | `UID SEARCH ALL` 返回几十万 UID 导致超时/高内存 | **O(1) 基线获取**：优先 `FETCH * (UID)`，次选 `SELECT` 响应的 `UIDNEXT - 1`，最后兜底 `SEARCH ALL` |
| **超大附件邮件** | `BODY.PEEK[]` 下载 25 MB 附件只为取 240 字摘要 | 先查 `RFC822.SIZE`，超过 `2 MB` 自动降级拉取 `HEADER + TEXT<0.131072> + BODYSTRUCTURE` |
| **IDLE 握手竞态** | 服务器在 `+ idling` 前发送 untagged `* OK` 导致误判不支持 IDLE | 循环吸收 untagged `* ` 行直至收到 `+` 续行或 tagged 响应 |
| **休眠唤醒半开连接** | 笔记本休眠恢复后 TCP socket 静默假死 | 开启 `SO_KEEPALIVE` + Windows `SIO_KEEPALIVE_VALS`，同时结合 `WM_POWERBROADCAST` 事件与墙钟/单调钟漂移检测（> 20s）立即重建连接 |
| **网易 163/126 拒登** | 触发 `Unsafe Login` 拒绝 `SELECT INBOX` | 登录后自动发送 RFC 2971 `ID` 身份标识命令 |

### 4.3 SQLite WAL 存储 Schema（[storage.py](../core/storage.py)）

数据库文件：`.\data.db`，启动配置：`PRAGMA journal_mode=WAL; synchronous=NORMAL; foreign_keys=ON; busy_timeout=5000; temp_store=MEMORY;`。

| 表名 | 核心用途 | 关键索引 / 策略 |
| :--- | :--- | :--- |
| `meta` | 记录版本号与一次性旧数据迁移标记 | `migrated_state_json`, `migrated_history_json`（无损读取旧文件，原文件不删除） |
| `folder_state` | 记录每个 `email::folder` 的 `uidvalidity` 与 `last_uid` | 主键 `state_key`，检测 `UIDVALIDITY` 重置自动重建基线 |
| `seen_messages` | 基于 `Message-ID` 的跨轮询防重表 | 索引 `idx_seen_at`，自动滚动保留最近 5,000 条 |
| `events` | 全量邮件归档（主题、发件人、摘要、4000 字正文、验证码、语义标签、路由/过滤原因） | `idx_events_ts`, `idx_events_account`, `idx_events_code`, `idx_events_pushed` |
| `deliveries` | 每通道独立投递队列与回执审计账本（`status`, `attempts`, `next_retry_at`, `latency_ms`, `http_status`, `last_error`） | `idx_deliveries_due(status, next_retry_at)`, `idx_deliveries_event`, `idx_deliveries_channel`，外键级联删除 |

### 4.4 安全模型与防御矩阵（[crypto.py](../core/crypto.py) & [app_gui.py](../app_gui.py)）

| 潜在威胁 | 防御措施 |
| :--- | :--- |
| **局域网/公网探测** | HTTP 服务仅绑定 `127.0.0.1`，拒绝非本机 `Host` |
| **浏览器跨站请求伪造 (CSRF) / DNS 重绑定** | 校验 `Host`、`Origin`、`Sec-Fetch-Site`；`GET` 校验 `HttpOnly; SameSite=Strict` Cookie 或 `X-MF-Token`；全部 `POST` 写操作**强制要求显式 `X-MF-Token` 请求头**（常量时间 `hmac.compare_digest` 校验） |
| **XSS 注入与脚本窃密** | 严格 CSP：`default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; object-src 'none'`（零 `unsafe-inline`），全站零内联脚本/样式与事件属性，HTML 渲染全部经 `esc()` 转义 |
| **静态资源路径穿越** | `/styles/*`、`/js/*` 拒绝 `..` 与 `\`，经 `Path.resolve().relative_to(UI_DIR)` 二次校验 |
| **前端内存/DOM 泄露密钥** | `redact_config_for_ui()` 剥离全部明文密码与密钥，仅返回 `has_*` 与 `*_masked`；后端保存时 `merge_preserved_secrets()` 无感保留未改动密钥 |
| **本机配置文件明文窃取** | 支持 Windows **DPAPI**（`crypt32.dll` `CryptProtectData`，附带应用熵值与 `CRYPTPROTECT_UI_FORBIDDEN`）加密 `config.json` 与 `tokens/*.json`，绑定当前 Windows 用户身份 |

### 4.5 通道限速与熔断保护（[channels.py](../core/channels.py)）

- **通道级最小请求间隔**：Bark `0.15s`、飞书 `0.25s`、企微/钉钉 `0.45s`、PushPlus/Server酱 `0.50s`、Telegram `0.60s`、Webhook `0.10s`。
- **熔断器（`ChannelGuardRegistry`）**：单通道连续失败达 `4` 次后打开熔断器 `45s`（或按 HTTP `429 Retry-After` 精确冷却），期间任务自动延后退避而不冲击上游接口；测试与手动重推可通过 `bypass_breaker=True` 主动探测恢复。

### 4.6 Windows 原生桌面生命周期（[app_gui.py](../app_gui.py)）

- **单实例防竞态**：启动时创建命名互斥锁 `Local\MailForwarderDesktopRelayV3Mutex`，并优先通过 `gui_port.txt` + `gui_token.txt` 唤醒已有实例。
- **窗口前置复用**：通过 `EnumWindows` 查找已打开的独立窗口并 `ShowWindow(SW_RESTORE)` + `SetForegroundWindow()`，避免重复打开多个 Edge `--app` 窗口。
- **托盘自愈与电源感知**：隐藏消息窗口同时监听 `RegisterWindowMessageW("TaskbarCreated")`（Explorer 崩溃重启后自动重挂图标）与 `WM_POWERBROADCAST`（休眠唤醒自动触发 `manager.notify_power_resume()`）。
- **64 位安全剪贴板**：所有 `ctypes` Win32 API 均显式声明 `argtypes` / `restype`，避免 64 位指针截断崩溃。

### 4.7 前端视觉与无障碍规范（Apple HIG & Liquid Glass）

- **双层材质纪律**：仅浮动导航功能层（左侧浮动侧边栏、滚动触发顶部工具栏、窄屏底部浮动标签栏）使用 Liquid Glass；所有内容区均使用不透明语义表面（`--bg-cell` / `--bg-inset`）。
- **无障碍底线**：支持 `prefers-color-scheme`、`prefers-contrast: more`、`prefers-reduced-transparency: reduce`、`prefers-reduced-motion: reduce`、弹窗焦点陷阱（Tab Trap）与焦点恢复、全键盘导航。
- **WCAG 2.1 AA 对比度**：自动化测试覆盖 Light / Dark 共 44 组文本与背景配色（含半透明 Alpha 叠加），所有组合均 >= `4.5:1`。

---

## 5. 自动化测试覆盖（[tests/test_suite.py](../tests/test_suite.py)）

运行命令：

```powershell
python.exe -m unittest discover -s .\tests -p "test_*.py" -v
```

测试套件全部在临时隔离目录中运行（绝不修改生产 `config.json` 与 `data.db`），涵盖 16 个核心测试组：
1. Windows DPAPI 往返加密、明文兼容、UI 脱敏与留空密钥保留
2. 延迟百分位 `p50 / p95 / avg` 最近秩精确计算
3. RFC 3501 Modified UTF-7 中文与特殊字符文件夹往返编解码
4. RFC 2177 IMAP IDLE Mock 服务器（前置 untagged 行吸收 + `EXISTS` 实时唤醒 + `DONE` 退出）
5. 13 组复杂 OTP 验证码提取与误报排除、HTML 隐形预读剥离、RFC 2231 附件与智能标签
6. 正则/通配符过滤、跨午夜免打扰、三级内容路由优先级与规则沙盒
7. Mock 通道分发（含飞书/钉钉 HMAC-SHA256 签名校验）、HTTP 429 `Retry-After` 与熔断器
8. SQLite WAL 模式校验、旧版 JSON 无损迁移、失败→退避→死信→一键恢复全生命周期
9. 异步 `DeliveryWorker` 端到端消费与回执写回
10. 本地 HTTP 服务器鉴权、CSRF 拒绝、严格 CSP、路径穿越拦截、零明文响应
11. 全站零内联事件/样式/CDN 检查、DOM ID 完整性检查、主页隐私边界检查与 44 组 WCAG 2.1 AA 对比度验算
