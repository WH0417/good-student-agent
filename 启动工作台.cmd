@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
set "entry=%~dp0scripts\open_workbench.py"
if not exist "%entry%" set "entry=%~dp0skills\good-student\scripts\open_workbench.py"
set "exe=%~dp0.runtime\Scripts\python.exe"
if exist "%exe%" goto run
set "exe=%~dp0.good-student-runtime\Scripts\python.exe"
if exist "%exe%" goto run
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 goto pylauncher
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 goto missing
set "exe=python"
:run
"%exe%" -X utf8 -B "%entry%" "%~1"
goto finished
:pylauncher
py -3 -X utf8 -B "%entry%" "%~1"
:finished
if not errorlevel 1 exit /b 0
pause
exit /b 1
:missing
echo 请先安装 Python 3.10 或更高版本，然后重新双击启动工作台。
pause
exit /b 1
