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

echo ------ Trang thai thay doi hien tai ------
git status --short

rem Chi stage cac file da track (khong dung git add -A).
git add -u
if errorlevel 1 goto :error

set "has_untracked="
for /f "delims=" %%F in ('git ls-files --others --exclude-standard') do set "has_untracked=1"
if defined has_untracked (
    echo.
    echo Cac file moi chua track:
    git ls-files --others --exclude-standard
    set /p add_new="Them cac file moi nay vao commit? (Y/N): "
    if /I not "!add_new!"=="Y" goto :after_stage
    for /f "delims=" %%F in ('git ls-files --others --exclude-standard') do (
        git add -- "%%F"
        if errorlevel 1 goto :error
    )
)

:after_stage
git diff --cached --quiet
if errorlevel 1 (
    set /p msg="Nhap noi dung commit (neu bo trong se la 'update'): "
    if "!msg!"=="" set "msg=update"
    git commit -m "!msg!"
    if errorlevel 1 goto :error
) else (
    echo Khong co thay doi moi de commit.
)

for /f "delims=" %%B in ('git branch --show-current') do set "current_branch=%%B"
if "!current_branch!"=="" (
    echo ERROR: Khong xac dinh duoc nhanh hien tai.
    goto :error
)

if /I not "!current_branch!"=="main" (
    echo Dang o nhanh !current_branch! - chuyen sang main va merge fast-forward...
    git checkout main
    if errorlevel 1 goto :error
    git merge --ff-only "!current_branch!"
    if errorlevel 1 (
        echo ERROR: Khong the fast-forward nhanh !current_branch! vao main.
        echo Hay merge/rebase thu cong roi chay lai file nay.
        goto :error
    )
)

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

echo ------ Dang dong bo refs voi GitHub... ------
git fetch origin
if errorlevel 1 goto :error

echo ------ Dang day code len GitHub... ------
git push -u origin main
if errorlevel 1 (
    echo ERROR: Push that bai. Co the remote da co commit moi hoac can dang nhap GitHub.
    echo Hay chay: git pull --rebase origin main  roi chay lai file nay.
    goto :error
)

echo ------ XONG! Kiem tra repo GitHub cua ban. ------
if not defined DOF_PUSH_NO_PAUSE pause
exit /b 0

:error
echo ------ XONG THAT BAI. Hay kiem tra loi o tren roi thu lai. ------
if not defined DOF_PUSH_NO_PAUSE pause
exit /b 1
