# Third-Party Notices

EasyDownloadManager 2.4 bundles or optionally installs the following components. No private signing key is stored in this repository or in the application package.

## aria2 1.37.0 (bundled, Windows x64)

- Project: https://github.com/aria2/aria2
- Release asset: https://github.com/aria2/aria2/releases/download/release-1.37.0/aria2-1.37.0-win-64bit-build1.zip
- Bundled executable: `vendor/aria2/aria2c.exe`
- Executable SHA256: `BE2099C214F63A3CB4954B09A0BECD6E2E34660B886D4C898D260FEBFE9D70C2`
- License: GNU General Public License v2.0 or later (GPL-2.0-or-later)
- License texts shipped next to the executable: `COPYING`, `LICENSE.OpenSSL`, `AUTHORS`

aria2 is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY. The complete corresponding source is available from the upstream release and repository.

## yt-dlp 2026.10.21 (optional component)

- Project: https://github.com/yt-dlp/yt-dlp
- Asset: https://github.com/yt-dlp/yt-dlp/releases/download/2026.10.21/yt-dlp.exe
- Size: 17,880,111 bytes
- SHA256: `33121d192d706e62f684a06f80918e3f3a8ba52ac3a65213b6951c39c7d9f555`
- License: Unlicense

yt-dlp is installed only after an explicit user action and is not included in the core installer.

## FFmpeg 8.1.3-24-g92611900bb (optional component)

- Build project: https://github.com/BtbN/FFmpeg-Builds
- Immutable release: https://github.com/BtbN/FFmpeg-Builds/releases/tag/autobuild-2026-10-25-13-00
- Asset: ffmpeg-n8.1.3-24-g92611900bb-win64-lgpl-8.1.zip
- Size: 170,541,297 bytes
- SHA256: `ed8b8dfe088ff978d657834cf96fe40d7dcbb011b37ff374005b66d5272448c9`
- License: LGPL-2.1-or-later build variant
- Upstream source: https://ffmpeg.org/download.html and the BtbN build repository

FFmpeg is installed only after an explicit user action and is not included in the core installer. The LGPL build does not include GPL-only components.

## Python dependencies

The application uses Python packages including pywebview, pystray, Pillow, cryptography, pyperclip and PyInstaller. Their license metadata is available from their respective project distributions. They are not re-licensed by EasyDownloadManager.

## Browser extension

The EasyDownloadManager extension is part of this repository. It does not bundle third-party JavaScript libraries or remote scripts.
