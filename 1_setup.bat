@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"
if errorlevel 1 goto error
echo 正在检查 Python 3.12 和本项目的虚拟环境...
if exist ".venv\Scripts\python.exe" goto packages
py -3.12 -m venv .venv
if errorlevel 1 goto error
:packages
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto error
".venv\Scripts\python.exe" -m pip check
if errorlevel 1 goto error
".venv\Scripts\python.exe" -c "import service, streamlit, mcp_client"
if errorlevel 1 goto error
echo ready>".venv\travelmind.ready"
echo 安装完成。请先运行 6_accounts.bat 创建账号，在线使用可运行 2_import.bat 导入旧配置。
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
