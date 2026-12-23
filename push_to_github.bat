@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if errorlevel 1 goto :error

for %%I in (.) do set "repo_name=%%~nxI"
set "repo_url=%repo_name: =-%"

where git >nul 2>&1
if errorlevel 1 goto :error
git lfs version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Git LFS chua duoc cai dat. Cai Git LFS roi chay lai file nay.
    goto :error
)

git init
if errorlevel 1 goto :error
git lfs install
if errorlevel 1 goto :error

git lfs track "webapp/release/*.exe"
if errorlevel 1 goto :error
git lfs track "webapp/desktop/build/**/*.exe"
if errorlevel 1 goto :error
git lfs track "webapp/desktop/build/**/*.pkg"
if errorlevel 1 goto :error
git lfs track "webapp/desktop/build/**/libtesseract-5.dll"
if errorlevel 1 goto :error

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

echo ------ Kiem tra repo GitHub [%repo_url%]... ------
gh repo view "nguyenquocminhtrading-design/%repo_url%" >nul 2>&1
if errorlevel 1 (
    gh repo create "nguyenquocminhtrading-design/%repo_url%" --private
    if errorlevel 1 goto :error
)

git remote get-url origin >nul 2>&1
if errorlevel 1 (
    git remote add origin "https://github.com/nguyenquocminhtrading-design/%repo_url%.git"
    if errorlevel 1 goto :error
) else (
    git remote set-url origin "https://github.com/nguyenquocminhtrading-design/%repo_url%.git"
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
