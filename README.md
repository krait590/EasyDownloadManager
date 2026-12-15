# EasyDownloadManager

> **专为 AI Agent 反复下载失败而生的开源下载器。** 能续传、会自检、给结论、留日志。
> 同时也是一台完整的 Windows 下载工作站：桌面 GUI、浏览器接管插件、隐私空间、aria2 / HLS / DASH、设备互联与签名更新。

[![CI](https://github.com/krait590/EasyDownloadManager/actions/workflows/ci.yml/badge.svg)](https://github.com/krait590/EasyDownloadManager/actions/workflows/ci.yml)
![Windows](https://img.shields.io/badge/Windows-10%2F11%20x64-0078D6?logo=windows)
![Python](https://img.shields.io/badge/Python-3.13-blue?logo=python)
![Version](https://img.shields.io/badge/version-2.4.6-orange)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)

---

## 为什么做这个

让 agent 自己下载文件，通常会遇到同一串问题：

- `curl` / `requests` / `wget` 各写一套，**断点续传时灵时不灵**；
- 服务器 HEAD 不返回 `Content-Length` 和 `Accept-Ranges`，几 GB 的文件被当成 **0 字节、不可续传**，一断就从重来；
- TLS 重置、CDN 抖动、超时之后，**没人知道进度到哪了、该不该重试、文件能不能信**；
- 失败没有结构化记录，下次还是同样的坑。

EasyDownloadManager 把这些问题一次性解决，并封装成**所有 agent 都能直接调用的 skill**。agent 不再重复造下载轮子，只管消费结果和可信度。

> 真实案例：ModelScope 上的 SenseVoiceSmall `model.pt`（936,291,369 字节）HEAD 不返回长度，agent 反复下载失败。用 EDM 后一次性下完；中途强制中断再 `resume`，从已有分片继续；两次产物与已安装模型的 SHA256 完全一致。

## 核心能力

| 能力 | 说明 |
| --- | --- |
| **Agent 优先下载** | 断点续传、瞬时故障自动恢复、哈希校验、可信度判定、结构化日志、失败分类 |
| **双引擎** | 公开 HTTP/FTP/BT/磁力优先 aria2 多源；异常回退内置引擎并保留已下载分片 |
| **完整任务操作** | 右键菜单支持打开、分享、复制、移动、重命名、属性、重新下载与另存；目标文件被占用时安全换名 |
| **浏览器接管插件** | Chrome / Edge MV3 扩展，按标签页嗅探资源、接管下载、失败自动回退浏览器 |
| **隐私空间** | 隐私任务与元数据加密存储，主库/统计/日志/快照均不可见，未解锁不显示存在性 |
| **页面媒体下载** | 内置 HLS VOD 与 DASH VOD：分辨率选择、AES-128、独立音轨、字幕；可选 yt-dlp / FFmpeg |
| **设备互联** | 与手机端 AdmDownloader 互联，跨设备剪贴板与文件互传 |
| **安全更新** | GitHub Releases + Ed25519 签名清单、版本防降级、大小与 SHA256 校验 |

## 三种用法

### 1. Agent：安装 `edm-download` skill（推荐）

在仓库根目录运行一次同步脚本：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\sync_edm_skill.ps1
```

脚本会把 `skills/edm-download/` 更新到 `~/.agents/skills/edm-download`，同步当前 `CODEX_HOME`，并为 Codex、Claude Code、CodeBuddy、WorkBuddy 部署完整独立副本，避免部分客户端无法遍历目录联接。之后这些 agent 遇到下载、续传、查失败原因等任务会按 skill 描述自动选择统一入口；大于 100 MiB 时直接使用 EDM，小文件失败后自动回退 EDM。

```bash
python "<SKILL_DIR>/scripts/edm_dl.py" doctor
python "<SKILL_DIR>/scripts/edm_dl.py" probe "<URL>"
python "<SKILL_DIR>/scripts/edm_dl.py" download "<URL>" -o <保存目录> --name <文件名> \
  --engine internal --threads 8 --hash sha256:<hex> --wait 3600
python "<SKILL_DIR>/scripts/edm_dl.py" status <任务ID>
python "<SKILL_DIR>/scripts/edm_dl.py" logs --failed --limit 50
python "<SKILL_DIR>/scripts/edm_dl.py" report --days 7 --save
```

stdout 恒为**一行 JSON**，agent 可直接解析 `ok` / `status` / `size` / `downloaded` / `trust` / `error_category`；进度和任务 ID 走 stderr，可用 `status` 在另一个进程里轮询。详见 [`skills/edm-download/SKILL.md`](skills/edm-download/SKILL.md)。

**可信度（trust.verdict）**

| 结论 | 含义 |
| --- | --- |
| `trusted` | 哈希校验通过，或探测四项全过且任务完成 |
| `probable` | 仅字节数与服务器声明一致，未做密码学校验 |
| `pending` | 进行中，不是失败 |
| `untrusted` | 失败、哈希不一致或探测被阻断，不要作为产物交付 |

**失败日志**：`%APPDATA%\EDM\logs\edm-agent.jsonl`（append-only，20 MB 轮转）记录了每次探测、开始、进度、失败与成功，含 `error_category`（`tls_error`、`connection_reset`、`integrity_mismatch`、`timeout` 等）与处理建议。`report --save` 会生成按错误类别/域名汇总的 Markdown 复盘报告。

### 2. 命令行：`edm_cli.py`

不想打开界面时直接下载，结果同样是单行 JSON：

```bash
py -3 edm_cli.py download <URL> -o <保存目录> --name <文件名> --threads 8 \
  --proxy <代理地址> --hash sha256:<hex> --wait 3600
```

支持 `probe` 探测大小和 Range、`list` 列出任务、`resume <ID>` 续传。任务状态保存在 `%APPDATA%\EDM\cli`，`--state-dir` 可为不同 agent/项目隔离任务库。

### 3. 桌面应用

Windows 10/11 x64，Vue + pywebview 界面。运行安装包 `EasyDownloadManager_Setup_2.4.6.exe` 即可，安装不需要管理员权限，升级会保留 `%APPDATA%\EDM` 中的配置、历史、组件和加密空间。

## 特色功能

### 浏览器下载插件

Chrome / Edge MV3 扩展，安装后显示当前标签页的媒体候选，并接管浏览器下载：

- 小于 1 MiB 的下载留给浏览器；达到阈值或大小未知时先由 EDM 确认，再取消浏览器条目；
- 浏览器确认使用独立置顶小窗，可记住“此站点 / 此文件类型 / 所有下载”的选择；关闭小窗会立即交还浏览器下载；
- 主程序未启动、宿主失效、用户拒绝或连接断开时，**立即回退浏览器下载**，只清理未完成的 `.crdownload`；
- 携带目标 URL 的 Cookie / Referer / User-Agent，登录态不丢；规则可记忆“总是 EDM / 总是浏览器”；
- 扩展只通过 Native Messaging 和受 ACL 保护的命名管道通信，**不开放固定 HTTP 端口**。

安装：在 `chrome://extensions`（或 `edge://extensions`）启用开发者模式，加载 `%APPDATA%\EDM\extension`。详见 [`extension/README.md`](extension/README.md)。

### 隐私空间

- 隐身模式或从隐身窗口接管的下载自动标记为隐私任务；
- 任务内容和元数据进入加密空间，索引本身也加密；
- 未解锁时不显示隐私任务的存在性；
- 主 SQLite、统计、错误日志、快照和公开任务对象均不包含隐私任务或 Cookie；
- 旧版明文敏感字段在数据库升级时迁移并以 Windows DPAPI 保护；
- EDM 只清除自身痕迹，不清除浏览器历史、缓存或 Cookie。

### 媒体、BT 与设备互联

- HLS VOD：主清单分辨率选择、AES-128、EXT-X-MAP、BYTERANGE、独立音轨与字幕；
- DASH VOD：SegmentTemplate / SegmentList / BaseURL，音轨与字幕，拒绝 DRM 与直播；
- aria2：随机本地 RPC 端口与口令，仅监听 `127.0.0.1`，`seed-time=0`；
- 设备互联：与手机端 AdmDownloader（0.6.11+）同 Wi-Fi 连接，跨设备剪贴板和文件互传。

详细使用方式见 [`使用说明.md`](使用说明.md)。

## 项目结构

```
edm/                 下载引擎、HTTP/aria2/HLS/DASH、CLI、加密空间、更新校验
  cli.py             Agent/脚本用的无界面入口
  httpclient.py      HTTP 探测与连接（含 Range 补探）
  downloader.py      分片下载、续传与重试
  engine.py          任务调度、进度持久化
skills/edm-download/  给所有 agent 用的下载 skill（统一脚本 + 日志 + 失败分类）
extension/            Chrome / Edge MV3 浏览器扩展
tests/                回归测试（含大文件探测、续传、进度回调）
```

## 开发与验证

```bash
pip install -r requirements.txt pytest
python -m pytest -q
```

CI 在 Windows 上运行后端测试、在 Ubuntu 上构建前端，见 `.github/workflows/ci.yml`。冻结产物自检：`EasyDownloadManager.exe --selftest`。完整安装包构建见 `build_release.ps1`。

## 边界

- 仅 Windows 10/11 x64；扩展首发为 Chrome / Edge 开发模式加载；
- 不包含迅雷云盘、离线云下载、DRM 破解、直播录制或完成后长期做种；
- 无 Authenticode 证书，首次运行可能出现 SmartScreen 提示；更新清单有独立密码学校验；
- 发布用 Ed25519 私钥不得进入仓库，默认空公钥会拒绝在线更新。

## 许可证

主程序采用 **Apache License 2.0**（[LICENSE](LICENSE)）：宽松、可商用、带明确专利授权。选择理由与第三方组件的兼容边界见 [`LICENSE-NOTICE.md`](LICENSE-NOTICE.md)。

第三方组件（aria2、yt-dlp、FFmpeg）的来源、版本、哈希与许可证见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。其中 aria2 为 GPL-2.0-or-later，但作为**独立进程**通过 localhost JSON-RPC 调用，不链接进主程序，因此不传染主程序许可证；分发时请随包保留其 GPL 文本与源码获取途径。
