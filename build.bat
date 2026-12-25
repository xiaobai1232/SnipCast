@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" set "PATH=%CD%\.venv\Scripts;%PATH%"
python -m pip install -r requirements.txt "pyinstaller>=6,<7" || exit /b 1
python -m PyInstaller --noconfirm --onefile --windowed --name SnipCast --icon assets/SnipCast.ico --collect-all imageio_ffmpeg --hidden-import pystray._win32 recorder.py
exit /b %errorlevel%
