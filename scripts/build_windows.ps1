$ErrorActionPreference = "Stop"

if ($env:OS -ne "Windows_NT") {
    throw "Build the Windows package on Windows; PyInstaller does not cross-compile."
}

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

$python = Join-Path $repoRoot ".venv-win\Scripts\python.exe"
if (-not (Test-Path $python)) {
    if ($env:PYTHON) {
        & $env:PYTHON -m venv .venv-win
    } else {
        & py -3.12 -m venv .venv-win
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Could not create the Python 3.12 build environment."
    }
}

& $python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "Could not update pip." }
& $python -m pip install -e ".[windows-release]"
if ($LASTEXITCODE -ne 0) { throw "Could not install Windows packaging dependencies." }

$distRoot = Join-Path $repoRoot "dist\windows-x64"
$workRoot = Join-Path $repoRoot "build\windows-x64"
$archive = Join-Path $distRoot "FNX-Spine-Forge-windows-x64.zip"
& $python -m PyInstaller --noconfirm --clean `
    --distpath $distRoot `
    --workpath $workRoot `
    fnx_spine_forge_windows.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed to build the Windows app." }

$appDirectory = Join-Path $distRoot "FNX Spine Forge"
$executable = Join-Path $appDirectory "FNX Spine Forge.exe"
if (-not (Test-Path $executable)) {
    throw "The Windows executable was not created at the expected path."
}
Compress-Archive -Path $appDirectory -DestinationPath $archive -Force
Write-Output "Windows x64 package created: $archive"
