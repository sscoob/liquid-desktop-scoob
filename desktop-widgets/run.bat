@echo off
cd /d "%~dp0"
if exist "..\.venv\Scripts\pythonw.exe" (
    start "" "..\.venv\Scripts\pythonw.exe" "main.py" %*
    exit /b
)
py -3.12 -c "import PySide6, psutil, numpy, tzdata, pycaw, winrt.windows.media, winrt.windows.media.control" 2>nul || (py -3.12 -m pip install -r requirements.txt || exit /b 1)
start "" pyw -3.12 main.py %*
