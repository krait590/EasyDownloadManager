# 开源许可证说明

EasyDownloadManager 主程序采用 **Apache License 2.0**（见 [LICENSE](LICENSE)）。

## 为什么选 Apache-2.0

- **宽松、可商用**：允许修改、闭源衍生、商业分发，只需保留版权与许可证声明。对希望把下载能力集成到自己工具链里的 agent / 开发者最友好。
- **明确的专利授权**：Apache-2.0 第 3 条提供明示的专利许可与专利报复条款。下载器涉及 TLS、HLS/DASH、媒体封装等技术，明确的专利边界对企业采用尤其重要。
- **与捆绑组件的兼容边界清晰**：见下节。
- **与既有 NOTICE 机制契合**：仓库已有 `THIRD_PARTY_NOTICES.md` 逐项声明第三方组件来源、版本、哈希与许可证，Apache-2.0 的 NOTICE 要求正好由它承载。

## 与 GPL / LGPL 组件的边界

本项目**捆绑或可选安装**以下第三方组件，它们的许可证独立存在，不因打包分发而改变主程序的许可证：

| 组件 | 分发方式 | 许可证 | 与主程序的关系 |
| --- | --- | --- | --- |
| aria2 1.37.0 | 随核心安装包捆绑 | GPL-2.0-or-later | **独立进程**，通过 localhost JSON-RPC 调用，不链接、不链接进主程序二进制（mere aggregation） |
| yt-dlp | 用户主动安装的可选组件 | Unlicense | 独立进程调用 |
| FFmpeg (LGPL build) | 用户主动安装的可选组件 | LGPL-2.1-or-later | 独立进程调用，使用 LGPL 构建变体，不含 GPL-only 组件 |

关键点：

- aria2 是**独立可执行文件**，`subprocess.Popen` 启动，主程序只通过本地 JSON-RPC 通信。它没有被静态或动态链接进 EasyDownloadManager，因此 GPL 的 copyleft 不传染到主程序代码。
- 完整上游源码与许可证文本随 aria2 一并提供，`THIRD_PARTY_NOTICES.md` 给出了下载地址与 SHA256。
- 若你重新分发本软件，仍需遵守各第三方组件自身的许可证义务（尤其是随包保留 aria2 的 GPL 文本与源码获取途径）。

## 你可以做什么

在 Apache-2.0 下，你可以：

- 自由使用、复制、修改、合并、发布、分发本软件；
- 用于商业目的、闭源衍生产品；
- 需要保留：版权声明、许可证文本、本 `LICENSE-NOTICE.md` 与 `THIRD_PARTY_NOTICES.md`；
- 修改过的文件需显著标注变更（Apache-2.0 第 4 条）。

商标、浏览器扩展 ID 与更新签名密钥不包含在许可证授权中；更新公钥由发布 CI 注入，私钥不进仓库。
