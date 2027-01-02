# 号屿 1.4.0 · Windows 便携版

[下载 Windows ZIP](https://github.com/s7182625zzz-boop/CodeNest/raw/refs/heads/main/AccountIsland/Windows/Bindly-Python-Windows.zip) · [核对 SHA-256](../SHA256SUMS.txt)

适用于 Windows 11 x64。程序自带 Python，需要 WebView2 运行时。请提前设置 Windows Hello 或 PIN，供查看、复制和导出时验证。

1. 下载 `Bindly-Python-Windows.zip`，右键选择「全部解压缩」。
2. 打开解压后的 `Bindly` 文件夹，双击 `Bindly.exe`。保留同目录的 `app` 和 `runtime`，可给启动程序创建桌面快捷方式。
3. 录入一个账号并重新打开程序，确认记录保留。需要续费提醒时，在账号上填写到期日并开启提醒，再到「设置 → 托盘提醒」选择提醒时间。

开启托盘提醒后，关闭窗口仍可在托盘运行。右键托盘图标可彻底退出。程序不会随系统自动启动，退出后如需提醒，可以在「数据管理」导出日历提醒并导入自己的日历。

## 升级与换机

记录按当前系统用户加密，保存在 `%LOCALAPPDATA%\Bindly`。升级前先导出备份，从托盘退出旧版，再将新版解压到新文件夹。在原 Windows 用户下启动并核对记录。更换电脑、重装系统或转到安卓时，请用 [加密迁移](../README.md#备份和换机)。

[返回号屿](../README.md)

## 统一账号

在「确认关联 → 账号关系」选择共用一个账号，也可在已有记录的「⋯ → 统一账号」中关联或拆分应用。请在迁移前把两端都更新到 1.4.0 或更高版本。[查看操作说明](../README.md#统一账号)
