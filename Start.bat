@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
where py >nul 2>nul
if errorlevel 1 goto use_python
py -3 launcher.py %*
goto done
:use_python
where python >nul 2>nul
if errorlevel 1 goto missing
python launcher.py %*
goto done
:missing
echo Python 3.11 or newer is required. Please install Python and try again.
pause
exit /b 1
:done
if errorlevel 1 pause
endlocal
