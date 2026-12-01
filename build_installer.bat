@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File build_release.ps1
if errorlevel 1 exit /b 1
echo.
echo Setup: installer\EasyDownloadManager_Setup_2.4.1.exe
