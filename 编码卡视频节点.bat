@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
if exist "release\编码卡视频节点.exe" (
  start "" "release\编码卡视频节点.exe"
  exit /b 0
)
where pythonw >nul 2>&1 && start "" pythonw src\vnode_app.py && exit /b 0
where pyw >nul 2>&1 && start "" pyw -3 src\vnode_app.py && exit /b 0
where python >nul 2>&1 && start "" python src\vnode_app.py && exit /b 0
where py >nul 2>&1 && py -3 "src\winutil\win_msg.py" no-runtime && pause && exit /b 1
echo Python was not found, and the packaged program is missing.
echo Run build_windows.bat, then run this file again.
pause
