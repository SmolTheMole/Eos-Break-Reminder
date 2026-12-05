@echo off
rem Builds dist\Eos\Eos.exe on your own PC. Run from this folder.
py -m pip install -r requirements.txt pyinstaller || goto :fail
py -m PyInstaller --noconfirm --windowed --name Eos --icon eos/assets/eos.ico --collect-all customtkinter --hidden-import pystray._win32 --add-data "eos/assets;eos/assets" run_eos.pyw || goto :fail
echo.
echo Done: dist\Eos\Eos.exe  (keep the whole dist\Eos folder together)
pause
exit /b 0
:fail
echo.
echo Build failed. Scroll up for the error.
pause
exit /b 1
