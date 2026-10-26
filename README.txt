EasyDownloadManager 2.4
=======================

Windows 10/11 x64 的本地下载器，保留 Vue + pywebview 界面，并新增 Chrome / Edge
浏览器接管、aria2 多源下载、HLS / DASH VOD、可选 yt-dlp / FFmpeg 组件和签名更新。

核心安装包
----------
- 应用、aria2 1.37.0 Windows x64 和浏览器扩展一起安装。
- 发布 Gate：核心 Setup 不得超过 50,000,000 字节；超过 48,000,000 字节会报警。
- yt-dlp 与 FFmpeg 是单独按需下载的可选组件，不计入核心安装包。

主要能力
--------
- 普通 HTTP(S)、FTP、BT、磁力：公开任务优先交给 aria2，异常时普通文件回退内置引擎。
- HLS VOD：主清单分辨率选择、AES-128、EXT-X-MAP、EXT-X-BYTERANGE、独立音轨和字幕。
- DASH VOD：SegmentTemplate / SegmentList / BaseURL、音轨与字幕；拒绝 DRM 和直播清单。
- 浏览器扩展：按标签页收集资源，1 MiB 阈值，确认后取消浏览器下载并在失败时回退。
- 资源规则：站点规则优先于文件类型规则；可记忆“总是 EDM / 总是浏览器”。
- 隐私空间：隐私任务只进入加密索引；主 SQLite、统计、日志、快照和公开任务对象均不可见。
- 安全更新：GitHub Releases 的 Ed25519 签名清单、版本防降级、大小与 SHA256 校验。

安装与扩展
----------
1. 运行 EasyDownloadManager_Setup_2.4.0.exe。
2. 在 Chrome 打开 chrome://extensions，或在 Edge 打开 edge://extensions。
3. 启用开发者模式，加载 %APPDATA%\EDM\extension 目录。
4. 扩展 ID 固定为 glkfnenjhhebbojbmlilgdelmmndlohn。
5. 安装器为当前用户注册 Chrome / Edge 的 com.easydownloadmanager.host 宿主。

扩展只通过 Native Messaging 和受 ACL 保护的命名管道通信，不开放固定 HTTP 端口，
也不使用 CORS 通配。详情见“使用说明.md”和 extension/README.md。

构建
----
PowerShell:
  npm --prefix edm\ui ci
  npm --prefix edm\ui run build
  python -m PyInstaller --noconfirm --clean EasyDownloadManager.spec

完整安装包和 Gate:
  powershell -NoProfile -ExecutionPolicy Bypass -File build_release.ps1

冻结产物自检:
  dist\EasyDownloadManager\EasyDownloadManager.exe --selftest

第三方组件
----------
aria2、yt-dlp、FFmpeg 的来源、版本、哈希和许可证见 THIRD_PARTY_NOTICES.md。
aria2 的完整 GPL 与 OpenSSL 许可证随 core 包附带。

首版边界
--------
- 仅 Windows 10/11 x64、Chrome / Edge 开发模式加载。
- 不包含迅雷云盘、离线云下载、私有加速、DRM 破解、播录直播或完成后长期做种。
- 无 Authenticode 证书，首次运行可能出现 SmartScreen 提示；更新清单仍有独立密码学校验。
- 更新公钥必须由发布 CI 注入到 update_public_key；私钥不得进入仓库。
