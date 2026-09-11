param(
    [string]$PythonExecutable = ".\.venv\Scripts\python.exe",
    [string]$InnoCompiler = ""
)

$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$distribution = Join-Path $projectRoot "dist\AI Laptop Hunter"
$installerScript = Join-Path $projectRoot "packaging\ai_laptop_hunter.iss"
$artifacts = Join-Path $projectRoot "artifacts"

if (-not (Test-Path -LiteralPath (Join-Path $distribution "AI Laptop Hunter.exe"))) {
    throw "Build the verified Windows distribution before compiling the installer"
}

if (-not $InnoCompiler) {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 7\ISCC.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
        "C:\Program Files\Inno Setup 7\ISCC.exe",
        "C:\Program Files (x86)\Inno Setup 7\ISCC.exe",
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    )
    $InnoCompiler = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}
if (-not $InnoCompiler -or -not (Test-Path -LiteralPath $InnoCompiler)) {
    throw "Inno Setup compiler ISCC.exe was not found"
}

$previousPythonPath = $env:PYTHONPATH
$env:PYTHONPATH = Join-Path $projectRoot "src"
try {
    $version = & $PythonExecutable -c "from ai_laptop_hunter.__about__ import __version__; print(__version__)"
    if ($LASTEXITCODE -ne 0 -or -not $version) { throw "Cannot resolve application version" }
    $version = $version.Trim()
    New-Item -ItemType Directory -Path $artifacts -Force | Out-Null
    & $InnoCompiler "/DAppVersion=$version" "/DSourceDir=$distribution" "/O$artifacts" $installerScript
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed" }

    $installer = Join-Path $artifacts "ai-laptop-hunter-setup-$version-windows-x64.exe"
    & $PythonExecutable scripts\check_installer.py $installer $version
    if ($LASTEXITCODE -ne 0) { throw "Installer validation failed" }

    # The Codex filesystem sandbox cannot resolve the real LocalAppData shell
    # folder. Compile the same installer contract with a workspace-local
    # default directory solely for lifecycle testing; the release keeps the
    # per-user LocalAppData default above.
    $smokeCompilerOutput = Join-Path $projectRoot "build\installer-smoke-compiler"
    $smokeDefaultDirectory = Join-Path $smokeCompilerOutput "default-install"
    New-Item -ItemType Directory -Path $smokeCompilerOutput -Force | Out-Null
    & $InnoCompiler "/DAppVersion=$version" "/DSourceDir=$distribution" "/DDefaultInstallDir=$smokeDefaultDirectory" "/DSmokeTestMode" "/O$smokeCompilerOutput" $installerScript
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup smoke compilation failed" }
    $smokeInstaller = Join-Path $smokeCompilerOutput "ai-laptop-hunter-setup-$version-windows-x64.exe"
    # Keep the installed test tree below MAX_PATH on GitHub-hosted runners. The
    # checkout path is already long and PaddleX contains deeply nested assets.
    $smokeWorkRoot = Join-Path ([System.IO.Path]::GetTempPath()) "aih-installer-smoke"
    New-Item -ItemType Directory -Path $smokeWorkRoot -Force | Out-Null
    & $PythonExecutable scripts\smoke_windows_installer.py $smokeInstaller $smokeWorkRoot
    if ($LASTEXITCODE -ne 0) { throw "Installer lifecycle smoke test failed" }
    $hash = (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant()
    $hashFile = "$installer.sha256"
    [System.IO.File]::WriteAllText($hashFile, "$hash  $(Split-Path $installer -Leaf)`n")
    Write-Host "Created $installer"
    Write-Host "SHA256 $hash"
}
finally {
    $env:PYTHONPATH = $previousPythonPath
}
