# 号屿 1.4.0 · iPhone 主屏幕版

| 当前情况 | 下载哪个文件 | 接下来选什么 |
| --- | --- | --- |
| 第一次安装，或旧版还没有「选择更新文件」 | [Bindly.zip](https://github.com/s7182625zzz-boop/CodeNest/raw/refs/heads/main/AccountIsland/iPhone/Bindly.zip) | 解压后选包含 `index.html` 的**文件夹** |
| 主屏幕版已有「选择更新文件」 | [Haoyu-iPhone.hyu](https://github.com/s7182625zzz-boop/CodeNest/raw/refs/heads/main/AccountIsland/iPhone/Haoyu-iPhone.hyu) | 直接选 **.hyu 文件**，无需解压 |

这是本机网页 App。安装在 iPhone 上完成，无需公开网址。账号明文保存在主屏幕网页 App 的本机存储中，不接入 iOS 钥匙串。清理网站数据或移除图标前，请在原图标内导出备份。

## 已有主屏幕版

1. 从**原图标**打开「设置 → 数据管理」，导出 JSON 到私人目录。不要将备份放在安装文件夹里。
2. 将上表的 `Haoyu-iPhone.hyu` 保存到「文件」。打开「设置 → 更新与备份 → 选择更新文件」，选择刚保存的文件。
3. 验证通过后核对版本，点「更新并重开」，再检查账号、备注与排序。本次构建号为 `546b6b8b7f3b0f1a`。已是同一版本时无需重复安装。

如果只有「离线使用与备份」，按下方步骤 1 至 3 启动新版文件夹的本机服务，再从原图标进入「设置 → 离线使用与备份 → 检查本机更新」。有更新时点「打开已保存的版本」，然后执行步骤 5。先保留原图标和备份。

## 首次安装

1. 安装 [a-Shell mini](https://apps.apple.com/cn/app/a-shell-mini/id1543537943)。下载 `Bindly.zip` 到 iPhone 的「文件」，点一下 ZIP 解压。若 Safari 已自动解压，直接使用解压后的文件夹。
2. 打开 a-Shell mini，输入 `pickFolder`，按一次回车。在弹出的选择器里进入解压后的文件夹，点「打开」。输入 `ls` 检查，应直接看见 `index.html`、`sw.js`、`app.webmanifest` 和三个 PNG 图标。请只选这六个文件所在的专用文件夹。
3. 在新的命令行只粘贴一次以下命令并回车，保持服务运行。

   ```sh
   python3 -m http.server 49371 --bind 127.0.0.1
   ```

4. 立即切到 Safari，打开 `http://127.0.0.1:49371/`。点「共享 → 添加到主屏幕」，如有「作为网页 App 打开」请开启。添加后先切回 a-Shell mini，再点主屏幕上的「号屿」图标。
5. **从主屏幕打开后**，到「设置 → 更新与备份 → 检查离线文件」，等待「已可离线使用」。添加一条测试记录。关闭 a-Shell mini 和号屿，断网后从主屏幕重新打开，确认能看到这条记录，再录入正式账号。

## 遇到问题

- **404 或显示目录列表**　用 Ctrl+C 停止服务。重新执行步骤 2，确认 `ls` 直接列出六个文件。避免选到「下载项」或多一层的外部文件夹。
- **服务器停止响应**　切回 a-Shell mini 确认服务仍在运行。若已经回到命令提示符，核对文件夹后重新执行步骤 3，立即从原图标打开。不要重复粘贴命令或更换端口。
- **Safari 能用，主屏幕打不开**　保持本机服务可用，再执行步骤 5。Safari 与主屏幕版的离线文件和记录可能各自独立。系统清理存储后，可能需要重装离线文件并从备份恢复账号。

<details>
<summary>备用启动方式（仅在短命令无法定位安装文件时使用）</summary>

如果已把 `Bindly.zip` 存入 a-Shell mini 的 Documents，或已选中正确的解压文件夹，下面的命令可以查找安装文件并只临时提供六个程序文件。请先停止其他占用该端口的服务。

```sh
python3 -c "from pathlib import Path as P;import http.server as h,zipfile as z,tempfile,functools,sys;n='index.html sw.js app.webmanifest icon-180.png icon-192.png icon-512.png'.split();d=P.home()/'Documents';r=d if d.is_dir() else P.cwd();ok=lambda p:all((p/x).is_file() for x in n) and b'bindly-local' in (p/'index.html').read_bytes()[:2048];dirs=(i.parent for i in r.rglob('sw.js'));a=(z.Path(i) for i in sorted(r.rglob('Bindly*.zip'),key=lambda i:-i.stat().st_mtime) if z.is_zipfile(i));f=P.cwd() if ok(P.cwd()) else max((p for p in [*a,*dirs] if ok(p)),key=lambda p:b'v=haoyu' in (p/'index.html').read_bytes()[:2048],default=None);f or sys.exit('Bindly missing - pickFolder: select the folder with index.html');t=tempfile.TemporaryDirectory();[(P(t.name)/x).write_bytes((f/x).read_bytes()) for x in n];s=h.ThreadingHTTPServer(('127.0.0.1',49371),functools.partial(h.SimpleHTTPRequestHandler,directory=t.name));print('Bindly OK http://127.0.0.1:49371/',flush=True);s.serve_forever()"
```

</details>

[核对 SHA-256](../SHA256SUMS.txt) · [备份和换机](../README.md#备份和换机) · [返回号屿](../README.md)

## 统一账号

在「确认关联 → 账号关系」选择共用一个账号，也可在已有记录的「⋯ → 统一账号」中关联或拆分应用。请在迁移前把两端都更新到 1.4.0 或更高版本。[查看操作说明](../README.md#统一账号)
