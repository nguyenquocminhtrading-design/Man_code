$ErrorActionPreference = "Stop"

$DesktopDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$AppRoot = Split-Path -Parent $DesktopDir
$BackendDir = Join-Path $AppRoot "backend"
$FrontendDir = Join-Path $AppRoot "frontend"
$BuildDir = Join-Path $DesktopDir "build\standalone"
$TesseractOutput = Join-Path $BuildDir "tesseract"
$NodeDir = Join-Path $env:LOCALAPPDATA "Programs\nodejs"

$NodeExe = (Get-Command node.exe -ErrorAction SilentlyContinue).Source
$NpmCommand = (Get-Command npm.cmd -ErrorAction SilentlyContinue).Source
if (-not $NodeExe -and (Test-Path (Join-Path $NodeDir "node.exe"))) {
    $NodeExe = Join-Path $NodeDir "node.exe"
}
if (-not $NpmCommand -and (Test-Path (Join-Path $NodeDir "npm.cmd"))) {
    $NpmCommand = Join-Path $NodeDir "npm.cmd"
}
if (-not $NodeExe -or -not $NpmCommand) {
    throw "Node.js and npm are required. Install Node.js LTS and retry."
}
$env:PATH = "$(Split-Path -Parent $NodeExe);$env:PATH"

$TesseractCandidates = @(
    $env:DOF_TESSERACT_CMD,
    (Join-Path $env:LOCALAPPDATA "Programs\Tesseract-OCR\tesseract.exe"),
    "C:\Program Files\Tesseract-OCR\tesseract.exe",
    "C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"
)
$TesseractExe = $TesseractCandidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $TesseractExe) {
    throw "Tesseract OCR was not found. Set DOF_TESSERACT_CMD to its local executable."
}
$TesseractSource = Split-Path -Parent $TesseractExe
$TessdataSource = Join-Path $TesseractSource "tessdata"
if (-not (Test-Path (Join-Path $TessdataSource "eng.traineddata"))) {
    throw "Tesseract English data is missing from $TessdataSource."
}

$Python = (Get-Command python.exe -ErrorAction SilentlyContinue).Source
if (-not $Python) {
    throw "Python 3.10+ is required to build the standalone EXE."
}
& $Python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
if ($LASTEXITCODE -ne 0) {
    throw "Python 3.10 or newer is required to build the standalone EXE."
}
& $Python -c "import PyInstaller, fastapi, uvicorn, webview"
if ($LASTEXITCODE -ne 0) {
    throw "Python build dependencies are missing. Install backend\requirements.txt and desktop\requirements-build.txt first."
}

Write-Host "Building the production frontend..." -ForegroundColor Cyan
Push-Location $FrontendDir
try {
    & $NpmCommand run build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed with exit code $LASTEXITCODE." }
}
finally {
    Pop-Location
}

if (-not (Test-Path (Join-Path $FrontendDir "dist\index.html"))) {
    throw "Frontend build output is missing."
}

New-Item -ItemType Directory -Force -Path $BuildDir, $TesseractOutput | Out-Null
Get-ChildItem -LiteralPath $TesseractOutput -Force | Remove-Item -Recurse -Force
Copy-Item -LiteralPath $TesseractExe -Destination (Join-Path $TesseractOutput "tesseract.exe")
Get-ChildItem -LiteralPath $TesseractSource -Filter "*.dll" -File | Copy-Item -Destination $TesseractOutput
New-Item -ItemType Directory -Force -Path (Join-Path $TesseractOutput "tessdata") | Out-Null
Copy-Item -LiteralPath (Join-Path $TessdataSource "eng.traineddata") -Destination (Join-Path $TesseractOutput "tessdata")

$OutputDir = Join-Path $AppRoot "release"
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
$ExcludedModules = @(
    "pandas", "torch", "torchvision", "torchaudio", "tensorflow", "keras", "scipy", "sklearn", "skimage",
    "matplotlib", "cv2", "gradio", "transformers", "datasets", "spacy", "thinc", "numba", "llvmlite",
    "pyarrow", "h5py", "soundfile", "librosa", "pydub", "moviepy", "imageio", "imageio_ffmpeg",
    "plotly", "kaleido", "statsmodels", "sympy", "xarray", "rdflib", "altair", "narwhals", "timm",
    "onnxruntime", "jax", "google", "grpc", "httplib2", "pygame", "OpenGL", "IPython", "jupyter",
    "pytest", "jedi", "parso", "sphinx", "docutils", "babel", "lightning", "hydra", "tensorboard",
    "nbformat", "numexpr", "bottleneck", "sqlalchemy", "pymysql", "polars", "dask", "tables", "pywt",
    "networkx", "huggingface_hub", "tokenizers", "sentencepiece", "tiktoken", "accelerate",
    "diffusers", "xgboost", "lightgbm", "catboost"
)
$PyInstallerArgs = @(
    "-m", "PyInstaller",
    "--noconfirm",
    "--clean",
    "--onefile",
    "--windowed",
    "--name", "DOF-Export-Audit",
    "--distpath", $OutputDir,
    "--workpath", (Join-Path $BuildDir "pyinstaller-work"),
    "--specpath", $BuildDir,
    "--paths", $BackendDir,
    "--add-data", "$(Join-Path $FrontendDir 'dist');frontend_dist",
    "--add-data", "$TesseractOutput;tesseract",
    "--collect-all", "pymupdf",
    "--collect-all", "webview",
    "--collect-all", "pythonnet",
    "--hidden-import", "webview.platforms.edgechromium",
    "--hidden-import", "clr"
)
foreach ($module in $ExcludedModules) {
    $PyInstallerArgs += @("--exclude-module", $module)
}
$PyInstallerArgs += @((Join-Path $BackendDir "standalone_launcher.py"))

Write-Host "Packaging the standalone PyWebView executable..." -ForegroundColor Cyan
Push-Location $BackendDir
try {
    & $Python @PyInstallerArgs
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE." }
}
finally {
    Pop-Location
}

$Executable = Join-Path $OutputDir "DOF-Export-Audit.exe"
if (-not (Test-Path $Executable)) {
    throw "Standalone executable was not created: $Executable"
}
Write-Host "Standalone executable created: $Executable" -ForegroundColor Green
