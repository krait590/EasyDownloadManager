# EasyDownloadManager 浏览器扩展

这是 EasyDownloadManager 2.4 的 Chrome / Edge MV3 浏览器桥接扩展。扩展只负责收集当前标签页的下载上下文、显示媒体候选，并通过 Native Messaging 与主程序通信；真正的接管规则、任务排期、aria2 和媒体解析都在主程序中完成。

## 安装方式

首发版本使用浏览器开发模式加载，不会静默安装扩展：

1. 安装 EasyDownloadManager 2.4 或运行仓库中的 `build_installer.bat` 构建安装包。
2. 打开 `chrome://extensions`（Edge 为 `edge://extensions`），启用“开发者模式”。
3. 选择“加载已解压的扩展程序”，指向 `%APPDATA%\EDM\extension`。源码开发时也可以直接选择本目录。
4. 扩展 ID 固定为 `glkfnenjhhebbojbmlilgdelmmndlohn`。安装器已在当前用户注册 `com.easydownloadmanager.host`，Chrome 和 Edge 都只允许这个固定来源。
5. 点击扩展图标。右上角显示“EDM 已连接”即表示宿主可用；“EDM 离线”时可点击“打开主程序”。

若安装器未注册宿主，请重新安装或运行安装包中的修复步骤。扩展不会授权任意来源，也不会开放本机 HTTP 端口。

## 下载接管

- 已确认小于 1 MiB 的浏览器下载留给浏览器。
- 大小达到阈值或未知时，扩展先询问主程序，再决定是否取消浏览器下载条目。
- 只有主程序已返回“需要确认”或“直接接管”时才取消；主程序未启动、宿主失败、连接断开或用户在确认框拒绝时，会立即重新发起浏览器下载。
- 取消后只清理仍属于未完成状态且文件名以 `.crdownload` 结尾的临时文件，不删除普通文件或已完成文件。
- `blob:`、`data:`、`file:` 地址以及扩展自身发起的下载不会接管。
- 网点/文件类型规则保存在主程序；当前页可一键设为“此页不接管下载”。

## 媒体与隐私

- 扩展按标签页隔离记录网络请求、`video`/`audio`/`source`/`track`、页面链接和 Performance 资源；导航或关闭标签页时清空。
- 普通下载接管会附带目标 URL 的 Cookie、User-Agent、Referer 和可用请求头。Cookie 和请求头由主程序用 Windows DPAPI 保护后落库。
- 媒体 Cookie 只在用户于弹窗中明确点击下载时才读取。字幕默认不下载，可在“字幕与音轨”中启用。
- 隐身窗口中的浏览器下载会标记为隐私任务；主程序使用加密空间流式保存，主 SQLite、统计和日志不会出现该任务。
- EDM 隐身模式不会清除 Chrome / Edge 自身的历史、缓存或 Cookie。

## 权限说明

| 权限 | 用途 |
| --- | --- |
| `webRequest` | 观察当前页网络媒体请求和请求头上下文 |
| `downloads` | 捕获浏览器下载、在失败时回退、严格清理 `.crdownload` |
| `cookies` | 仅在下载动作中读取目标 URL 的登录 Cookie |
| `tabs`、`scripting` | 按标签页扫描页面媒体，导航时隔离旧记录 |
| `storage.session` | 在 Service Worker 生命周期内保存标签页资源与回退状态 |
| `contextMenus` | 提供“下载此链接”“嗅探当前页”“此页不接管下载” |
| `nativeMessaging` | 使用固定宿主 ID 与本地主程序通信 |

## 已知边界

- Chrome 无法在下载字节产生前真正拦截请求，浏览器可能短暂显示下载条目；接管后会取消它。
- 首次发布仅支持 Windows 10/11 x64、Chrome/Edge 和开发模式加载。
- 不绕过 DRM，不支持直播录制、迅雷云盘或长期做种。
- 商店发布、Firefox 和自动安装扩展不在本版本范围。
