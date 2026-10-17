@echo off
rem EasyDownloadManager 一键打包脚本
cd /d "%~dp0"
python -m PyInstaller --noconfirm --clean EasyDownloadManager.spec
if errorlevel 1 (
  echo 打包失败，请检查上方日志
  exit /b 1
)
echo.
echo 打包完成：dist\EasyDownloadManager.exe
