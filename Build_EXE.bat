@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv-build\Scripts\python.exe" (
    py -3.12-64 -m venv .venv-build
    if errorlevel 1 goto failed
)
".venv-build\Scripts\python.exe" -m pip install -r requirements-build.txt
if errorlevel 1 goto failed
".venv-build\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed --name VirtualRTE_Studio --add-data "vrte\Harness.c;vrte" --exclude-module PyQt5 --exclude-module PyQt6 --exclude-module PySide2 run_studio.py
if errorlevel 1 goto failed
echo Built: "%CD%\dist\VirtualRTE_Studio.exe"
if not defined CI pause
exit /b 0
:failed
echo EXE build failed. Check the output above.
if not defined CI pause
exit /b 1

