# 号屿 1.4.0 源码

成品和安装流程请看 [设备选择](../README.md#选择设备)。以下命令从本目录运行。发布包包含可运行的版本，源码目录不附带开发环境、签名私钥或用户数据。

## 构建单文件网页版

使用 Python 3.12 和标准库，应用图标已放在 `assets/`，构建过程无需下载资源。

```powershell
python build.py --web
Get-FileHash .\index.html -Algorithm SHA256
```

用浏览器打开生成的 `index.html`。对原版源码，可将结果与 [发布文件的校验值](../SHA256SUMS.txt) 中的 `Web/index.html` 比较。

## 目录与其他构建目标

- `source/` 存放共享界面、数据模型与迁移逻辑。`source/iphone/` 包含离线缓存、安装引导与更新逻辑。`tools/apps.json` 记录应用与图标来源，`tools/package/` 包含使用的图标及许可。
- `desktop/` 是 Windows Python 桌面端，`android/` 是安卓 Kotlin 容器。`tools/` 包含预览、签名和回归检查脚本。

以下打包脚本使用 Windows 本机工具链。先按对应目标准备依赖。首次签名会在本机生成独立密钥，请单独妥善保管。自建签名包无法覆盖不同签名的安卓安装，也不能作为原 iPhone 安装的签名更新。

| 目标 | 命令 | 依赖和路径 |
| --- | --- | --- |
| iPhone 本机版 | `python build.py --phone-local` | PowerShell 7、`tools/python-build/segno.whl`。输出 `Bindly.zip` 和 `Haoyu-iPhone.hyu` |
| 安卓 | `python build.py --android` | 在 `tools/android-build/` 下按 `android/build_apk.py` 的目录布局准备 `jdk/` 下的 JDK 17、`sdk/` 下的 Android Build Tools、`platform/` 下的 Android 36 与 `kotlin/` 下的 Kotlin 2.1.21 编译器和运行库 |
| Windows | `python build.py` | `tools/python-build/runtime/` 下的 Python 3.12 x64 嵌入版，`tools/python-build/` 下的 pythonnet、clr_loader、cffi、pycparser、distlib 和 segno 的 wheel 文件，`tools/webview2/` 下解包的 WebView2 SDK |

## 验证

运行 `python tools/verify_release.py`，核对五个分发文件、内部文件、文档链接和网页重建结果。该命令会重建当前源码目录中的 `index.html`。

持续集成使用 Chromium 和 WebKit 运行 `tools/integrity-check.cjs`、`tools/care-check.cjs`、`tools/relations-check.cjs` 和 `tools/iphone-update.cjs`，覆盖保存失败、同名账号、加密迁移、导入恢复与离线更新。另在 macOS 构建[原生 iOS 工程预览](ios/README.md)的未签名模拟器版本。

生成网页版后，准备 Node.js、Playwright Core 和 Chrome。可在本目录安装 `playwright-core`，或将 `PW_PATH` 指向本地包目录。非默认安装路径可通过 `CHROME_PATH` 指定浏览器。先创建 `previews/` 目录，再运行 `node tools/check.cjs`。

`node tools/transfer-check.cjs` 使用虚构数据和模拟系统验证，读取安卓打包目录中的 `tools/android-build/output/assets/index.html` 及桌面端的 `Bindly/app/ui.html`。`node tools/iphone-update.cjs` 使用本机回环地址和浏览器测试环境，需要本机版构建产物及 Playwright 浏览器。真实系统权限、设备生物识别、后台提醒和主屏幕冷启动需另行在设备上检查。

[非商业许可证](../LICENSE)

### 账号关系

本版保留旧记录结构，关联时在应用记录上写入 `parentId` 和 `relation`（`shared` 或 `login`）。主账号只由内部标识引用，不依赖昵称和登录 ID。读取备份时检查缺失父项和循环。跨设备合并按主账号优先的顺序重新映射内部标识。共用信息仅在界面派生，提醒只读取独立保存的日期。
