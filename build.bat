@echo off
rem EasyDownloadManager 一键打包脚本
cd /d "%~dp0"

rem 1. 构建前端（Web UI）
cd edm\ui
call npm.cmd ci
if errorlevel 1 (
  echo 前端依赖安装失败
  exit /b 1
)
call npm.cmd run build
if errorlevel 1 (
  echo 前端构建失败
  exit /b 1
)
cd ..\..

rem 2. 打包 EXE
python -m PyInstaller --noconfirm --clean EasyDownloadManager.spec
if errorlevel 1 (
  echo 打包失败，请检查上方日志
  exit /b 1
)
echo.
echo 打包完成：dist\EasyDownloadManager.exe
