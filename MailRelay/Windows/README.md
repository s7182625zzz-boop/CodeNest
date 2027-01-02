# 多邮箱转发助手 Windows v1.0

第五次构建的变更见[发布说明](../发布说明.md)。已安装版沿用原配置。便携包自带 Python 3.13.14，完整解压后双击「启动可视化软件.vbs」。

Android 和 iOS 独立版的安装与配置见[手机版说明](../手机版说明.md)。

基于 **纯 Python 3 标准库（零第三方依赖、零外部 CDN）** 构建的 Windows 桌面端多邮箱实时中继与多通道分发软件。

---

## 文档导航

| 文档 | 适用对象与内容 |
| :--- | :--- |
| **[软件说明文档 (软件说明文档.md)](软件说明文档.md)** | **一站式完整说明书**：软件简介、功能全景、系统架构图、目录说明、快速上手、授权码与安全备份、排错与手机短信联动 |
| **[使用与运维手册 (docs/USER_GUIDE.md)](docs/USER_GUIDE.md)** | 日常配置、8 种发送通道、三级分流与正则/沙盒用法、DPAPI 加密与跨机备份、故障排查 |
| **[系统架构与工程设计 (docs/ARCHITECTURE.md)](docs/ARCHITECTURE.md)** | 模块分层图、IMAP IDLE / 异步投递时序图、投递状态机、SQLite WAL Schema、安全防御矩阵、Win32 生命周期与测试体系 |
| **[本地 HTTP & SSE API 参考 (docs/API_REFERENCE.md)](docs/API_REFERENCE.md)** | 会话令牌与 CSRF 鉴权规范、全部 30+ 端点请求/响应说明、SSE 事件流协议 |

---

## 目录结构

```text
.\
├── app_gui.py               # 桌面服务宿主（127.0.0.1 HTTP/SSE、CSRF/CSP 防护、原生 Win32 托盘与电源唤醒）
├── mail_forwarder.py        # CLI 入口与向后兼容门面（--check / --test-latest / --auth-outlook / 守护模式）
├── core/                    # 模块化领域引擎（纯标准库）
│   ├── crypto.py            # Windows DPAPI 静态加密、凭据脱敏与高熵会话令牌
│   ├── net.py               # HTTP CONNECT / SOCKS5h 代理、TCP KeepAlive、Retry-After 感知
│   ├── mime_parser.py       # RFC 2047/2231 解码、HTML 隐形预读剥离、高精度 OTP 提取、智能标签
│   ├── imap_client.py       # RFC 3501 Modified UTF-7 中文文件夹、O(1) 基线、大邮件轻量拉取、RFC 2177 IDLE
│   ├── channels.py          # 8 通道分发、令牌桶限速、通道级熔断器、自定义消息模板
│   ├── rules.py             # 子串/通配符/正则过滤、免打扰、三级内容路由与规则沙盒模拟
│   ├── storage.py           # SQLite WAL 持久化、历史检索、每通道投递回执账本与死信自动重试队列
│   ├── metrics.py           # 延迟百分位 (p50/p95)、24h 吞吐趋势与一键全链路健康体检
│   └── engine.py            # 差异化热重载（零断线）监控协调器 + 异步持久化投递工作器
├── ui/                      # Apple HIG & Liquid Glass 桌面界面（严格 CSP，零内联脚本/样式）
│   ├── index.html
│   ├── styles/              # tokens.css（Light/Dark/高对比度语义令牌）, app.css
│   └── js/                  # api.js, components.js, renderers.js, app.js
├── docs/                    # 完整工程架构、API 与使用运维文档
└── tests/
    └── test_suite.py        # 全栈自动化测试与 WCAG 2.1 AA 对比度数学验算套件
```

## 常用命令

- **启动可视化桌面软件**：双击 `启动可视化软件.vbs`（关闭窗口自动驻留右下角托盘）。
- **运行完整自动化测试与 WCAG 对比度验算**：
  ```powershell
  python.exe -m unittest discover -s .\tests -p "test_*.py" -v
  ```
- **命令行连通性自检**：双击 `测试配置.bat` 或运行 `python.exe .\mail_forwarder.py --check`。
