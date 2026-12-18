@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"
if errorlevel 1 goto error
if not exist ".venv\Scripts\python.exe" goto missing
if not exist ".venv\travelmind.ready" goto missing
echo 这一步会调用高德地图查询杭州西湖，短时限流或超时时最多重试一次。
".venv\Scripts\python.exe" check_amap.py
if errorlevel 1 goto error
pause

exit /b 0
:missing
echo 请先双击 1_setup.bat 安装依赖。
pause
exit /b 1
:error
echo 操作未完成。请查看上方提示或 README.md。
pause
exit /b 1
