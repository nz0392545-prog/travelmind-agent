@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"
if errorlevel 1 goto error
if not exist ".venv\Scripts\python.exe" goto missing
if not exist ".venv\travelmind.ready" goto missing
".venv\Scripts\python.exe" -c "import accounts,sys;sys.exit(0 if accounts.active_count() else 1)"
if errorlevel 1 goto noaccount
echo 浏览器打开后请保留此窗口。按 Ctrl+C 可停止服务。
".venv\Scripts\python.exe" -m streamlit run app.py --server.address=127.0.0.1 --server.headless=false
if errorlevel 1 goto error

exit /b 0
:noaccount
echo 未找到可用账号。请先双击 6_accounts.bat，输入 1 创建账号。
pause
exit /b 1
:missing
echo 请先双击 1_setup.bat 安装依赖。
pause
exit /b 1
:error
echo 操作未完成。请查看上方提示或 README.md。
pause
exit /b 1
