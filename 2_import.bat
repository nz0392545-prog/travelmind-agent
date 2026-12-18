@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"
if errorlevel 1 goto error
if not exist ".venv\Scripts\python.exe" goto missing
if not exist ".venv\travelmind.ready" goto missing
if "%~1"=="" goto original
".venv\Scripts\python.exe" import_config.py "%~1"
goto complete
:original
".venv\Scripts\python.exe" import_config.py
:complete
if errorlevel 1 goto error
echo 配置导入完成。请运行 3_start.bat。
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
