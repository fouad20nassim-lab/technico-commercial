@echo off
title Electron Medical Algerie - Recuperation Admin Principal
color 0C

echo ========================================================================
echo    ELECTRON MEDICAL ALGERIE -- RECUPERATION D'ACCES ADMINISTRATEUR
echo ========================================================================
echo.

cd /d "%~dp0"

set "PY_CMD="
if exist "C:\Program Files\dotnet\packs\Microsoft.NET.Runtime.Emscripten.3.1.56.Python.win-x64\10.0.9\tools\python.exe" (
    set "PY_CMD=C:\Program Files\dotnet\packs\Microsoft.NET.Runtime.Emscripten.3.1.56.Python.win-x64\10.0.9\tools\python.exe"
    goto RUN
)
python --version >nul 2>&1 && set "PY_CMD=python" && goto RUN
py --version >nul 2>&1 && set "PY_CMD=py" && goto RUN

:RUN
if not defined PY_CMD (
    echo [ERREUR] Moteur Python introuvable.
    pause
    exit /b
)

"%PY_CMD%" RECUPERER_ACCES_ADMIN.py
echo.
pause

