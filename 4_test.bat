@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"
if errorlevel 1 goto error
if not exist ".venv\Scripts\python.exe" goto missing
if not exist ".venv\travelmind.ready" goto missing
echo 正在运行本地模拟测试，不使用真实的地图或模型服务。
".venv\Scripts\python.exe" -m unittest discover -v
if errorlevel 1 goto error
".venv\Scripts\python.exe" evaluate.py
if errorlevel 1 goto error
echo 测试完成。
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
