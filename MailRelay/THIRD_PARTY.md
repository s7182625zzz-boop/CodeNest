# 第三方组件

- Windows 便携包内含 Python 3.13.14 x64 嵌入式运行环境，原有许可和组件声明见包内 `MailRelay/runtime/LICENSE.txt`。
- Android 使用 com.sun.mail 的 android-mail 和 android-activation 1.6.7。安装包内保留 `META-INF/LICENSE.md` 和 `META-INF/NOTICE.md`。两项依赖各自的许可与声明见 [third-party](third-party/)。
- iOS 工程通过 Swift Package Manager 引用 SwiftMail，依赖源码和编译缓存未入库。请查阅 Xcode 解析出的依赖包所附许可。
- 浏览器回归测试可选用 Playwright 和 Edge，未随程序分发。

本项目的非商业许可证不改变以上组件的授权条款。
