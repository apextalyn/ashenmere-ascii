@echo off
setlocal
cd /d "%~dp0"
set "APP_NAME=Ashenmere ASCII"
call "%~dp0tools\prepare-runtime.bat" build tools\requirements-build.txt
if errorlevel 1 goto fail
"%ASHEN_PYTHON%" -m tools.run_capped --gib 4 --seconds 240 -- -m PyInstaller --noconfirm --clean --windowed ^
    --exclude-module pip --exclude-module setuptools --exclude-module tkinter --exclude-module ashenmere_ascii.studio ^
    --additional-hooks-dir "%ASHEN_ROOT%\tools\pyinstaller-hooks" ^
    --add-data "%ASHEN_ROOT%\src\ashenmere_ascii\qml:ashenmere_ascii\qml" ^
    --add-data "%ASHEN_ROOT%\src\ashenmere_ascii\assets:ashenmere_ascii\assets" ^
    --add-data "%ASHEN_ROOT%\docs\third-party\qt:ashenmere_ascii\assets" ^
    --icon "%ASHEN_ROOT%\src\ashenmere_ascii\assets\ashenmere.ico" ^
    --onedir --name "%APP_NAME%" --paths src --distpath dist\local --workpath .runtime\pyinstaller\work --specpath .runtime\pyinstaller src\ashenmere_ascii\__main__.py
if errorlevel 1 goto fail
echo Local build: dist\local\%APP_NAME%\%APP_NAME%.exe
echo Keep the executable and its _internal folder together.
if /i not "%~1"=="--no-pause" pause
exit /b 0

:fail
echo Build failed. See the error above.
if /i not "%~1"=="--no-pause" pause
exit /b 1
