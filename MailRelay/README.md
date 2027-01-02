# 多邮箱转发助手 MailRelay

**1.0 · 构建 5**　[更新记录](发布说明.md) · [下载校验值](SHA256SUMS.txt) · [非商业许可证](LICENSE)

把多个邮箱的新邮件按规则推送到手机或群聊。Windows 适合长期监控和按内容分流。手机应用可直接连接邮箱，电脑关机后也能检查新邮件。三端分别保存设置和收信进度。

## 选择平台

| 设备 | 下载 | 使用方式 |
| --- | --- | --- |
| Windows 10 / 11 x64 | [便携包](Windows/MailRelay-Windows-1.0-x64.zip) | 解压到可写目录，双击「启动桌面版.bat」。已带 Python 运行环境。[桌面说明](Windows/README.md) |
| Android 8 及以上 | [签名 APK](Android/MailRelay-Android-1.0.apk) | 下载后在手机安装。[安装与后台设置](Android/README.md) |
| iPhone · iOS 18 及以上 | [Xcode 工程 ZIP](iOS/MailRelay-iOS-1.0.zip) | 需要 Mac 和 Xcode 编译签名。尚未通过真机验证。[编译说明](iOS/README.md) |

在 GitHub 文件页点击 **Download raw file** 下载，或进入软件所在目录，用 PowerShell 的 `Get-FileHash` 核对下载文件与校验值。

## 首次使用

1. 在邮箱服务商处启用 IMAP。若要求应用专用密码或授权码，先在服务商处生成。
2. 添加邮箱，填写完整邮箱地址、IMAP 服务器和授权信息。手机端使用 TLS 993 端口。
3. 选择通知通道并填写自己的推送地址。先用「测试推送」确认收件人正确，再开启邮件转发。
4. 等待首次连接成功。程序会记住当前位置，历史邮件不会自动补发。
5. 给自己发一封不含敏感信息的新邮件。手机端点「立即检查」，桌面端查看历史记录和通道回执。

## 能力和限制

- **Windows** 支持多邮箱、IMAP IDLE、验证码提取、内容分流、免打扰、失败重试和历史查询。可使用 Bark、飞书、企业微信、钉钉、Telegram、PushPlus、Server 酱或自定义 Webhook。
- **手机端** 每个邮箱选择一个出口，支持 Bark、飞书、企业微信、钉钉和自定义 Webhook。前台每分钟检查，后台由系统调度，无法保证即时送达。详见[手机版说明](手机版说明.md)。
- 同一邮箱在多台设备启用时可能重复通知。通道确认接收后，手机系统仍可能延迟展示通知。

## 数据与隐私

推送地址可以接收邮件内容。只使用可信目标，避免把验证码转发到公共群聊。手机默认不附带正文。Windows 在「设置 → 实时推送与轮询」可为新邮件开启内容加密，已加密字段无法按关键词搜索。原有记录和导出文件不会自动加密。

请将实际使用目录与源码仓库分开。不要提交使用后的配置、数据库、导出文件、日志、令牌或签名材料。提交问题时请遮挡邮箱地址、授权码和推送地址。

## 本地验证

Windows 安装 Python 3.13 后，在本目录运行以下 PowerShell 命令。测试使用临时目录和模拟数据。

```powershell
Set-Location Windows
python -B -X utf8 -m unittest discover -s tests
python -B -X utf8 tests/benchmark.py . 10000 --stress
```

[运维手册](Windows/docs/USER_GUIDE.md) · [系统架构](Windows/docs/ARCHITECTURE.md) · [本地 API](Windows/docs/API_REFERENCE.md) · [性能测试](性能测试-构建4.md)

## 许可证

本目录的原创代码和文档采用 [PolyForm Noncommercial 1.0.0](LICENSE)。仅限许可范围内的非商业使用。第三方组件保留各自的许可，详见[第三方说明](THIRD_PARTY.md)。
