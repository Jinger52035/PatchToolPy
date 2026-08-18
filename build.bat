@echo off
setlocal

cd /d "%~dp0"

set "PYTHON="
where python >nul 2>nul
if not errorlevel 1 set "PYTHON=python"

if not defined PYTHON (
    where py >nul 2>nul
    if not errorlevel 1 set "PYTHON=py -3"
)

if not defined PYTHON (
    echo [ERROR] Python 3 was not found.
    echo Install Python 3.10 or later and enable "Add Python to PATH".
    pause
    exit /b 1
)

echo [1/4] Installing dependencies...
%PYTHON% -m pip install -r requirements.txt
if errorlevel 1 goto :failed

%PYTHON% -m pip install PyInstaller
if errorlevel 1 goto :failed

echo [2/4] Trying to compile Cython extensions...
set "CYTHON_OK=0"

%PYTHON% -c "import Cython" >nul 2>nul
if errorlevel 1 (
    echo   [SKIP] Cython not installed. Falling back to pure-Python parser.
    goto :skip_cython
)

%PYTHON% app\uasset\parser\setup.py build_ext --inplace >build_cython_log.txt 2>&1
set "BUILD_EXIT=%ERRORLEVEL%"

if %BUILD_EXIT% neq 0 (
    echo   [SKIP] Cython compilation failed. See build_cython_log.txt for details.
    goto :skip_cython
)

if exist build rd /s /q build
if exist app\uasset\parser\uasset_parser_cy.c del /q app\uasset\parser\uasset_parser_cy.c
if exist app\uasset\parser\property_parser_cy.c del /q app\uasset\parser\property_parser_cy.c
if exist build_cython_log.txt del /q build_cython_log.txt
set "CYTHON_OK=1"
echo   [OK] Cython extensions compiled successfully.

:skip_cython

if "%CYTHON_OK%"=="1" (
    echo [3/4] Building PatchTool.exe  [parser: Cython]...
) else (
    echo [3/4] Building PatchTool.exe  [parser: pure-Python]...
)

%PYTHON% -m PyInstaller --noconfirm --clean build.spec
if errorlevel 1 goto :failed

echo [4/4] Build completed.
echo.
if "%CYTHON_OK%"=="1" (
    echo   Parser backend : Cython  [app\uasset\parser\*.pyd]
) else (
    echo   Parser backend : pure-Python  [app\uasset\uasset_parser.py]
    echo   Tip: pip install cython  then re-run build.bat for better performance.
)
echo   Output : %CD%\dist\PatchTool.exe
echo.
pause
exit /b 0

:failed
echo.
echo [ERROR] Build failed. Review the messages above.
pause
exit /b 1
