# 号屿 AccountIsland 1.3.0

[English](README.en.md) · [更新记录](CHANGELOG.md) · [下载发行版](https://github.com/s7182625zzz-boop/CodeNest/releases/tag/AccountIsland-v1.3.0) · [隐私说明](PRIVACY.md) · [安全使用](SECURITY.md) · [第三方资源](THIRD_PARTY.md)

查一个手机号绑过哪些应用，区分同一平台的多个账号，记下下一次会员到期日。

**账号信息完全保存在本机。** 号屿只记录你自己填写或导入的内容，不会自动读取第三方账号，也不会把账号上传到服务器。备份、迁移和分享文件都由你发起。号屿没有密码字段，请勿把密码、验证码或恢复密钥写进备注。

## 选择设备

| 设备与说明 | 下载 | 数据保存在 |
| --- | --- | --- |
| [iPhone](iPhone/README.md) | [首次安装 ZIP](https://github.com/s7182625zzz-boop/CodeNest/raw/refs/heads/main/AccountIsland/iPhone/Bindly.zip) · [已有版本更新 HYU](https://github.com/s7182625zzz-boop/CodeNest/raw/refs/heads/main/AccountIsland/iPhone/Haoyu-iPhone.hyu) | 主屏幕网页 App 的本地存储，明文 |
| [安卓](Android/README.md) | [下载 APK](https://github.com/s7182625zzz-boop/CodeNest/raw/refs/heads/main/AccountIsland/Android/Haoyu.apk) | 应用私有空间，本机加密 |
| [Windows](Windows/README.md) | [下载便携版 ZIP](https://github.com/s7182625zzz-boop/CodeNest/raw/refs/heads/main/AccountIsland/Windows/Bindly-Python-Windows.zip) | 当前 Windows 用户目录，本机加密 |
| [网页版](Web/README.md) | [保存单文件 HTML](Web/index.html) | 当前浏览器的本地存储，明文 |

部分文件沿用旧名 `Bindly`。安装前可用 [SHA-256 校验值](SHA256SUMS.txt) 核对下载内容。各设备独立保存，升级、卸载或清理浏览器数据前请先备份。

[原生 iOS 工程预览](src/ios/README.md) 供开发测试，需自行编译签名。日常使用请选表格里的 iPhone 主屏幕版。

## 记下第一个账号

1. 在「我的绑定」添加常用手机号或邮箱，给它取个容易辨认的名称。也可以先跳过。
2. 点「添加账号」，从 147 个预置应用中选择一个或多个。找不到时可自定义应用，网址和头像都可留空。
3. 在「确认关联」选择零个或多个绑定。昵称和账号 ID 填一个即可，备注可留空。需要区分工作号和生活号时，可分别添加并选择分类。
4. 有会员时填写到期日，按需开启「续费提醒」。到期请自行前往官方渠道续费，再更新日期。号屿不会代扣费用。

## 查找与整理

- 点具体的手机号或邮箱查看绑定的账号。在「应用库 → 多账号」对照同一应用的不同账号。
- 点「全部账号」旁的眼睛遮挡 ID。Windows 和安卓通过本机验证后显示 30 秒。iPhone 和网页版会记住显示选择。遮挡只改变屏幕显示，备份仍包含原值。
- 长按账号上下拖动可调整顺序。点「⋯」可收藏、编辑或多选。删除后可立即撤销，或在 30 天内到「设置 → 最近删除」恢复。

<p>
  <img src="docs/id-hidden.png" alt="遮挡账号 ID" width="31%">
  <img src="docs/accounts.png" alt="对照同一应用的账号" width="31%">
  <img src="docs/calendar.png" alt="查看会员到期日" width="31%">
</p>

## 更换手机号或邮箱

在「绑定关系与换号」中打开旧号码，查看与它关联的应用。每到一家平台完成换绑，就标记「已换绑」并在号屿内更新对应账号的绑定。注销和无需更换的账号也可以单独标记。号屿只跟踪进度，实际操作请在各平台完成。

<img src="docs/changeover.png" alt="按绑定查看换号进度" width="32%">

以上截图使用虚构示例数据。在设置里可调整列表密度、开启隐私遮挡，或查看「数据安全」中的备份提醒和可选操作记录。

## 备份和换机

**四个平台之间**建议用加密迁移。原设备进入「设置 → 换机迁移 → 从这台设备导出」，按提示保存 `.haoyu` 文件，记下四组共 16 位迁移码。迁移码关闭后无法找回，请与文件分开保管。把文件传到新设备，选择「从另一台设备导入」，输入迁移码，核对预览并勾选需要更新的记录，再确认合并。原设备的数据会保留。

只需要新账号时选「只补充」。双方都有修改时用「智能合并」，对照冲突后可选择保留两份。需要完全按原设备恢复时，先单独备份目标设备，再确认替换。可按需同步绑定名称、图片、分类图标和顺序。导入后请核对账号数量与绑定，如果发现误操作，立即到「设置 → 数据安全」恢复。恢复点只保留最近一次导入前的内容，退出或重开会失效。

**兼容旧版本**可在「设置 → 数据管理」导出和导入 JSON。JSON 含完整账号、绑定、备注和图片，**未经加密**。只保存在自己的安全位置，不要提交到仓库。先在目标设备备份，再按预览合并。「完整替换」会移除目标设备独有的记录和最近删除的内容。最近删除不参与导出或迁移，需要的账号请先恢复。

## 源码与许可

[源码和构建说明](src/README.md) · [返回 CodeNest](../README.md)

号屿的原创代码及文档采用 [PolyForm Noncommercial 1.0.0](LICENSE) 非商业许可证。许可范围限本目录中的原创内容。第三方运行库、图标及商标的权利归各自权利人所有。应用图标来源见 [应用清单](src/tools/apps.json)，界面图标许可见 [Lucide 许可](src/tools/package/LICENSE)。Windows 包内附相关运行库的许可和声明。
