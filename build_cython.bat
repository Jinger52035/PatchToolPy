@echo off
setlocal

echo [build_cython] Compiling Cython extensions...
echo   - app.uasset.parser.uasset_parser_cy
echo   - app.uasset.parser.property_parser_cy
echo.

cd /d "%~dp0"

python app\uasset\parser\setup.py build_ext --inplace

if errorlevel 1 (
    echo.
    echo [build_cython] ERROR: compilation failed.
    pause
    exit /b 1
)

echo.
echo [build_cython] Done. Cleaning up build artifacts...
if exist build rd /s /q build
if exist app\uasset\parser\uasset_parser_cy.c del /q app\uasset\parser\uasset_parser_cy.c
if exist app\uasset\parser\property_parser_cy.c del /q app\uasset\parser\property_parser_cy.c

echo [build_cython] OK.
pause
