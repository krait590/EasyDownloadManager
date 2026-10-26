# EDM 媒体嗅探扩展

配合 EasyDownloadManager 的“资源嗅探”功能使用：浏览网页时自动嗅探视频 / 音频 / 图片 /
流媒体（.m3u8、.mpd）资源，一键发送到本机 EDM 下载；`.m3u8` 会自动转封装为 MP4。

## 安装（Chrome / Edge，开发者模式加载）

1. 先启动 EasyDownloadManager，打开左侧导航「🔎 资源嗅探」，确认服务已运行
   （默认监听 `http://127.0.0.1:8765`，仅本机可访问）。
2. 浏览器地址栏打开 `chrome://extensions`（Edge 为 `edge://extensions`）。
3. 打开右上角「开发者模式」。
4. 点击「加载已解压的扩展程序」，选择本 `extension` 目录。
5. 扩展图标出现后，播放/浏览网页中的媒体，点击扩展图标即可看到嗅探结果，
   点「下载」发送到 EDM（EDM 会按文件类型自动选择保存目录，也可选择存入隐私空间）。

## Firefox

Firefox 需在 `about:debugging#/runtime/this-firefox` → 「临时载入附加组件」中选择
`manifest.json`（Firefox 对 MV3 支持有限，推荐使用 Chromium 内核浏览器）。

## 工作原理

- 扩展通过 `webRequest` 监听响应，命中媒体类型时 POST 到
  `http://127.0.0.1:8765/sniff`。
- 也可在弹窗中直接 POST `/download` 触发下载。
- 所有数据仅在本机传递，不上传任何服务器。
