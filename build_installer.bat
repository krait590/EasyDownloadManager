@echo off
rem EasyDownloadManager 一键构建安装包（EXE + Setup）
cd /d "%~dp0"

echo [1/2] 构建主程序 EXE...
python -m PyInstaller --noconfirm --clean EasyDownloadManager.spec
if errorlevel 1 (
  echo 主程序构建失败，请检查上方日志
  exit /b 1
)

echo [2/2] 打包一键安装程序...
set ISCC="C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if not exist %ISCC% set ISCC="C:\Program Files\Inno Setup 6\ISCC.exe"
if not exist %ISCC% (
  echo 未找到 Inno Setup 6，请先安装：https://jrsoftware.org/isdl.php
  exit /b 1
)
%ISCC% installer.iss
if errorlevel 1 (
  echo 安装包构建失败，请检查上方日志
  exit /b 1
)
echo.
echo 构建完成：
echo   主程序   dist\EasyDownloadManager.exe
echo   安装包   installer\EasyDownloadManager_Setup_2.0.0.exe
