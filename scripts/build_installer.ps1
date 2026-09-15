param(
    [string]$PythonExecutable = ".\.venv\Scripts\python.exe",
    [string]$NodeExecutable = "node",
    [string]$InnoCompiler = ""
)

$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$distribution = Join-Path $projectRoot "dist\AI Laptop Hunter"
$installerScript = Join-Path $projectRoot "packaging\ai_laptop_hunter.iss"
$artifacts = Join-Path $projectRoot "artifacts"
$manifestPath = Join-Path $projectRoot "build\build_manifest.json"

# Never trust an existing dist. The installer owns a clean source->dist build so a
# stale executable cannot be packaged accidentally.
& (Join-Path $projectRoot "scripts\build_windows.ps1") `
    -PythonExecutable $PythonExecutable `
    -NodeExecutable $NodeExecutable
if ($LASTEXITCODE -ne 0) { throw "Fresh Windows application build failed" }

if (-not (Test-Path -LiteralPath $manifestPath)) {
    throw "Fresh build did not produce build_manifest.json"
}
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
$version = [string]$manifest.app_version
$gitSha = ([string]$manifest.git_sha).ToLowerInvariant()
$shortGitSha = [string]$manifest.short_git_sha
if (-not $version) { throw "Build manifest has no application version" }
if ($gitSha -notmatch '^[0-9a-f]{40}$') { throw "Build manifest has an invalid Git SHA" }
if ($shortGitSha -ne $gitSha.Substring(0, 12)) { throw "Build manifest short Git SHA mismatch" }

$currentHeadOutput = & git -C $projectRoot rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or -not $currentHeadOutput) { throw "Cannot re-check Git HEAD" }
$currentHead = ($currentHeadOutput | Select-Object -First 1).Trim().ToLowerInvariant()
if ($currentHead -ne $gitSha) {
    throw "Source HEAD changed after fresh distribution build: $currentHead != $gitSha"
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
    New-Item -ItemType Directory -Path $artifacts -Force | Out-Null
    & $InnoCompiler `
        "/DAppVersion=$version" `
        "/DSourceDir=$distribution" `
        "/O$artifacts" `
        $installerScript
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed" }

    $installer = Join-Path $artifacts "ai-laptop-hunter-setup-$version-windows-x64.exe"
    & $PythonExecutable scripts\check_installer.py $installer $version
    if ($LASTEXITCODE -ne 0) { throw "Installer validation failed" }

    $smokeCompilerOutput = Join-Path $projectRoot "build\installer-smoke-compiler"
    $smokeDefaultDirectory = Join-Path $smokeCompilerOutput "default-install"
    if (Test-Path -LiteralPath $smokeCompilerOutput) {
        Remove-Item -LiteralPath $smokeCompilerOutput -Recurse -Force
    }
    New-Item -ItemType Directory -Path $smokeCompilerOutput -Force | Out-Null
    & $InnoCompiler `
        "/DAppVersion=$version" `
        "/DSourceDir=$distribution" `
        "/DDefaultInstallDir=$smokeDefaultDirectory" `
        "/DSmokeTestMode" `
        "/O$smokeCompilerOutput" `
        $installerScript
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup smoke compilation failed" }
    $smokeInstaller = Join-Path $smokeCompilerOutput "ai-laptop-hunter-setup-$version-windows-x64.exe"
    $smokeWorkRoot = Join-Path ([System.IO.Path]::GetTempPath()) "aih-installer-smoke"
    New-Item -ItemType Directory -Path $smokeWorkRoot -Force | Out-Null
    & $PythonExecutable scripts\smoke_windows_installer.py `
        $smokeInstaller `
        $smokeWorkRoot `
        $gitSha `
        $version
    if ($LASTEXITCODE -ne 0) { throw "Installer lifecycle smoke test failed" }

    $currentHeadOutput = & git -C $projectRoot rev-parse HEAD
    if ($LASTEXITCODE -ne 0 -or -not $currentHeadOutput) { throw "Cannot verify final Git HEAD" }
    $currentHead = ($currentHeadOutput | Select-Object -First 1).Trim().ToLowerInvariant()
    if ($currentHead -ne $gitSha) {
        throw "Source HEAD changed during installer build: $currentHead != $gitSha"
    }

    $hash = (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant()
    $hashFile = "$installer.sha256"
    [System.IO.File]::WriteAllText($hashFile, "$hash  $(Split-Path $installer -Leaf)`n")
    $installerInfo = Get-Item -LiteralPath $installer
    $metadata = [ordered]@{
        installer_filename = $installerInfo.Name
        installer_size = $installerInfo.Length
        sha256 = $hash
        app_version = $version
        git_sha = $gitSha
        short_git_sha = $shortGitSha
    }
    [System.IO.File]::WriteAllText(
        (Join-Path $artifacts "release-metadata.json"),
        ($metadata | ConvertTo-Json -Compress) + "`n",
        [System.Text.UTF8Encoding]::new($false)
    )
    Write-Host "Created $installer"
    Write-Host "SHA256 $hash"
    Write-Host "Source Git SHA $gitSha"
}
finally {
    $env:PYTHONPATH = $previousPythonPath
}
