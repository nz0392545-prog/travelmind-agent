@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"
if errorlevel 1 goto error
if not exist ".venv\Scripts\python.exe" goto missing
if not exist ".venv\travelmind.ready" goto missing
echo 仅在本机运行临时测试，需要 Microsoft Edge。首次会联网安装 Playwright。
".venv\Scripts\python.exe" -c "import playwright.async_api" >nul 2>nul
if not errorlevel 1 goto load
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements-load.txt
if errorlevel 1 goto error
:load
".venv\Scripts\python.exe" load_local.py
if errorlevel 1 goto error
pause

exit /b 0
:missing
echo 请先双击 1_setup.bat 安装依赖。
pause
exit /b 1
:error
echo 操作未完成。请查看上方提示或 PILOT.md。
pause
exit /b 1
