# AccountIsland · 1.3.0

[中文说明](README.md) · [Release notes](CHANGELOG.md) · [Privacy](PRIVACY.md)

AccountIsland helps you remember which apps use a phone number or email address, keep multiple accounts separate and plan membership renewals. You enter your own information. Records stay on your device unless you export or share them. The current interface is in Chinese.

| Platform | Installation | Storage |
| --- | --- | --- |
| [iPhone Home Screen](iPhone/README.md) | Unzip Bindly.zip and serve its folder on the phone for initial setup. For an existing installation, select the signed .hyu update from the original icon. | Local browser storage, unencrypted |
| [Android](Android/README.md) | Install Haoyu.apk on Android 9 or later. | Encrypted app storage |
| [Windows](Windows/README.md) | Extract the whole portable ZIP on Windows 11 x64 and run Bindly.exe. | Encrypted per Windows user |
| [Offline web](Web/README.md) | Download index.html and keep the same browser profile and file location. | Local browser storage, unencrypted |

Use 设置 → 换机迁移 to export an encrypted .haoyu file. Keep its 16-character code separately. On the destination, preview the file and review conflicts before merging. Full replacement removes destination-only data. JSON exports contain readable personal information. Do not enter passwords.

[Checksums](SHA256SUMS.txt) · [Source](src/README.md) · [iOS developer preview](src/ios/README.md) · [PolyForm Noncommercial 1.0.0](LICENSE)
