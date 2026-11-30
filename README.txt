EasyDownloadManager 2.4
=======================

Windows 10/11 x64 的开源下载器：专为 AI Agent 反复下载失败的问题设计，
支持断点续传、失败自动恢复、可信度判定、结构化日志，同时提供桌面 GUI、
Chrome/Edge 浏览器接管插件、隐私空间、aria2/HLS/DASH 与安全更新。

完整项目介绍与快速开始请见 README.md。
详细使用说明请见 使用说明.md。
Agent 技能文档请见 skills/edm-download/SKILL.md。
浏览器扩展说明请见 extension/README.md。
第三方组件来源与许可证请见 THIRD_PARTY_NOTICES.md。

构建:
  npm --prefix edm\ui ci
  npm --prefix edm\ui run build
  python -m PyInstaller --noconfirm --clean EasyDownloadManager.spec
  powershell -NoProfile -ExecutionPolicy Bypass -File build_release.ps1

测试:
  python -m pytest -q
