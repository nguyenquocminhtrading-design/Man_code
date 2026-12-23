@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0"
if errorlevel 1 (
    echo [ERROR] Khong the chuyen den thu muc du an.
    pause
    exit /b 1
)

echo ==================================================
echo   DOF Export Audit - Thiet lap moi truong tu dong
echo ==================================================
echo.

:: 1. Tim Python 3.10+
set "PY_CMD="
where python >nul 2>&1
if not errorlevel 1 (
    python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if not errorlevel 1 set "PY_CMD=python"
)
if not defined PY_CMD (
    where py >nul 2>&1
    if not errorlevel 1 (
        py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
        if not errorlevel 1 set "PY_CMD=py -3"
    )
)
if not defined PY_CMD (
    echo [ERROR] Can Python 3.10 tro len. Vui long cai Python va thu lai.
    echo         Goi y: winget install --id Python.Python.3.12 --exact
    pause
    exit /b 1
)
for /f "delims=" %%V in ('%PY_CMD% --version 2^>^&1') do echo [OK] %%V

:: 2. Cai dat Python packages
echo.
echo [1/3] Dang cai dat Python dependencies...
%PY_CMD% -m pip install -r "webapp\backend\requirements.txt"
if errorlevel 1 (
    echo [WARN] Thu cai dat voi --user...
    %PY_CMD% -m pip install --user -r "webapp\backend\requirements.txt"
    if errorlevel 1 (
        echo [ERROR] Cai dat webapp\backend\requirements.txt that bai.
        pause
        exit /b 1
    )
)
%PY_CMD% -m pip install -r "webapp\desktop\requirements-build.txt"
if errorlevel 1 (
    %PY_CMD% -m pip install --user -r "webapp\desktop\requirements-build.txt"
    if errorlevel 1 (
        echo [ERROR] Cai dat webapp\desktop\requirements-build.txt that bai.
        pause
        exit /b 1
    )
)

:: 3. Tim Node.js va npm
echo.
echo [2/3] Dang kiem tra Node.js va cai dat frontend packages...
set "NPM_CMD="
where npm.cmd >nul 2>&1
if not errorlevel 1 set "NPM_CMD=npm.cmd"
if not defined NPM_CMD if exist "%LOCALAPPDATA%\Programs\nodejs\npm.cmd" (
    set "PATH=%LOCALAPPDATA%\Programs\nodejs;%PATH%"
    set "NPM_CMD=%LOCALAPPDATA%\Programs\nodejs\npm.cmd"
)
if not defined NPM_CMD if exist "%ProgramFiles%\nodejs\npm.cmd" (
    set "PATH=%ProgramFiles%\nodejs;%PATH%"
    set "NPM_CMD=%ProgramFiles%\nodejs\npm.cmd"
)
if not defined NPM_CMD (
    echo [ERROR] Khong tim thay Node.js / npm. Vui long cai Node.js LTS.
    echo         Goi y: winget install --id OpenJS.NodeJS.LTS --exact
    pause
    exit /b 1
)

pushd "webapp\frontend"
if exist "package-lock.json" (
    call "%NPM_CMD%" ci
    if errorlevel 1 (
        echo [WARN] npm ci that bai, thu npm install...
        call "%NPM_CMD%" install
    )
) else (
    call "%NPM_CMD%" install
)
if errorlevel 1 (
    popd
    echo [ERROR] Cai dat npm packages that bai.
    pause
    exit /b 1
)
popd

:: 4. Kiem tra Tesseract OCR
echo.
echo [3/3] Dang kiem tra Tesseract OCR...
set "TESS_FOUND="
where tesseract >nul 2>&1
if not errorlevel 1 set "TESS_FOUND=1"
if not defined TESS_FOUND if exist "%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe" set "TESS_FOUND=1"
if not defined TESS_FOUND if exist "%ProgramFiles%\Tesseract-OCR\tesseract.exe" set "TESS_FOUND=1"
if not defined TESS_FOUND if exist "%ProgramFiles(x86)%\Tesseract-OCR\tesseract.exe" set "TESS_FOUND=1"

if defined TESS_FOUND (
    echo [OK] Da tim thay Tesseract OCR.
) else (
    echo [WARN] Chua tim thay Tesseract OCR. De build EXE hoac OCR PDF scan, hay cai:
    echo        winget install --id UB-Mannheim.TesseractOCR --exact
)

echo.
echo ==================================================
echo   HOAN TAT! Ban co the:
echo   - Chay dev: powershell -ExecutionPolicy Bypass -File webapp\start_dev.ps1
echo   - Build EXE: cd webapp\frontend ^&^& npm.cmd run desktop:build
echo ==================================================
pause
exit /b 0
