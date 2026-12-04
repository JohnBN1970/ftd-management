@echo off
setlocal
cd /d "%~dp0"
py -3.12 -m venv .build || exit /b 1
.build\Scripts\python.exe -m pip install "openpyxl>=3.1,<4" "pyinstaller>=6,<7" || exit /b 1
.build\Scripts\python.exe -m PyInstaller --noconfirm --clean --windowed --onedir --name FTD-Management --paths client client\main.py || exit /b 1
"%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" FTD-Setup.iss || exit /b 1
