# 多邮箱转发助手 · iPhone

[下载 Xcode 工程](MailRelay-iOS-1.0.zip) · [返回项目](../README.md)

面向 iOS 18 及以上版本。当前提供源码，尚未在 macOS 编译或用真机验证，ZIP 无法直接安装。

1. 在 Mac 上用 Xcode 打开 `MailRelay.xcodeproj`，等待 SwiftMail 依赖解析完成。
2. 在 Signing & Capabilities 选择自己的开发团队，按需修改 Bundle Identifier，选择设备后运行。
3. 添加 IMAP 邮箱和 HTTPS 推送地址，完成首次同步，再用新邮件测试。
4. 在系统设置中允许后台 App 刷新。iOS 自行决定唤醒时机，重要邮件请主动检查。

[配置、队列与重试说明](../手机版说明.md)
