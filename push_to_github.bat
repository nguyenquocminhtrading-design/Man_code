@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0"
if errorlevel 1 goto :error

for %%I in (.) do set "repo_name=%%~nxI"
set "repo_url=%repo_name: =-%"

where git >nul 2>&1
if errorlevel 1 (
    if exist "%ProgramFiles%\Git\cmd\git.exe" (
        set "PATH=%ProgramFiles%\Git\cmd;%PATH%"
    ) else (
        for /d %%D in ("%LOCALAPPDATA%\GitHubDesktop\app-*") do (
            if exist "%%D\resources\app\git\cmd\git.exe" set "PATH=%%D\resources\app\git\cmd;%PATH%"
        )
    )
)
if exist "%ProgramFiles%\Git\cmd\git-lfs.exe" set "PATH=%ProgramFiles%\Git\cmd;%PATH%"
where git >nul 2>&1
if errorlevel 1 (
    echo ERROR: Khong tim thay Git. Hay cai Git hoac GitHub Desktop roi thu lai.
    goto :error
)

where git-lfs >nul 2>&1
if errorlevel 1 (
    if exist "%LOCALAPPDATA%\GitHubDesktop" (
        for /d %%D in ("%LOCALAPPDATA%\GitHubDesktop\app-*") do (
            if exist "%%D\resources\app\git\cmd\git-lfs.exe" set "PATH=%%D\resources\app\git\cmd;%PATH%"
            if exist "%%D\resources\app\git\mingw64\bin\git-lfs.exe" set "PATH=%%D\resources\app\git\mingw64\bin;%PATH%"
            if exist "%%D\resources\app\git\ucrt64\bin\git-lfs.exe" set "PATH=%%D\resources\app\git\ucrt64\bin;%PATH%"
            if exist "%%D\resources\app\git\ucrt64\libexec\git-core\git-lfs.exe" set "PATH=%%D\resources\app\git\ucrt64\libexec\git-core;%PATH%"
        )
    )
)
git lfs version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Git LFS chua duoc cai dat. Cai Git LFS roi chay lai file nay.
    goto :error
)

if not exist ".git" (
    git init
    if errorlevel 1 goto :error
)
git lfs install --local --force
if errorlevel 1 goto :error

if not exist ".gitattributes" (
    git lfs track "webapp/release/*.exe"
    if errorlevel 1 goto :error
    git lfs track "webapp/desktop/build/**/*.exe"
    if errorlevel 1 goto :error
    git lfs track "webapp/desktop/build/**/*.pkg"
    if errorlevel 1 goto :error
    git lfs track "webapp/desktop/build/**/libtesseract-5.dll"
    if errorlevel 1 goto :error
)

set /p msg="Nhap noi dung commit (neu bo trong se la 'update'): "
if "%msg%"=="" set "msg=update"

git add -A
if errorlevel 1 goto :error
git diff --cached --quiet
if errorlevel 1 (
    git commit -m "%msg%"
    if errorlevel 1 goto :error
) else (
    echo Khong co thay doi moi de commit.
)

git branch -M main
if errorlevel 1 goto :error

git remote get-url origin >nul 2>&1
if errorlevel 1 (
    set "remote_url="
    set /p remote_url="Chua co remote origin. Nhap URL repo GitHub cua ban (de trong neu bo qua): "
    if "!remote_url!"=="" (
        echo ERROR: Can nhap URL GitHub remote origin de day code.
        goto :error
    )
    git remote add origin "!remote_url!"
    if errorlevel 1 goto :error
)

echo ------ Dang day code len GitHub... ------
git push -u origin main
if errorlevel 1 goto :error

echo ------ XONG! Kiem tra repo GitHub cua ban. ------
pause
exit /b 0

:error
echo ------ XONG THAT BAI. Hay kiem tra loi o tren roi thu lai. ------
pause
exit /b 1
