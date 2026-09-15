param(
    [string]$PythonExecutable = ".\.venv\Scripts\python.exe",
    [string]$NodeExecutable = "node"
)

$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$specPath = Join-Path $projectRoot "packaging\ai_laptop_hunter.spec"
$buildRoot = Join-Path $projectRoot "build"
$distributionRoot = Join-Path $projectRoot "dist"
$distribution = Join-Path $distributionRoot "AI Laptop Hunter"
$extensionRoot = Join-Path $projectRoot "extension\chrome"
$extensionDistribution = Join-Path $extensionRoot "dist"
$packagedExtension = Join-Path $distribution "chrome-extension"
$artifacts = Join-Path $projectRoot "artifacts"
$archive = Join-Path $artifacts "ai-laptop-hunter-windows-x64.zip"
$hashFile = "$archive.sha256"
$manifestPath = Join-Path $buildRoot "build_manifest.json"
$identityOutput = Join-Path $buildRoot "packaged-build-info.json"
$previousPythonPath = $env:PYTHONPATH
$sourcePath = Join-Path $projectRoot "src"
$env:PYTHONPATH = if ($previousPythonPath) {
    "$sourcePath$([System.IO.Path]::PathSeparator)$previousPythonPath"
} else {
    $sourcePath
}

Push-Location $projectRoot
try {
    $gitShaOutput = & git -C $projectRoot rev-parse HEAD
    if ($LASTEXITCODE -ne 0 -or -not $gitShaOutput) { throw "Cannot resolve exact Git HEAD" }
    $gitSha = ($gitShaOutput | Select-Object -First 1).Trim().ToLowerInvariant()
    if ($gitSha -notmatch '^[0-9a-f]{40}$') { throw "Git HEAD is not a full SHA: $gitSha" }
    $dirty = @(& git -C $projectRoot status --porcelain --untracked-files=no)
    if ($LASTEXITCODE -ne 0) { throw "Cannot inspect Git working tree" }
    if ($dirty.Count -ne 0) {
        throw "Refusing to package tracked working-tree changes; build must match exact Git HEAD"
    }

    $versionOutput = & $PythonExecutable -c "from ai_laptop_hunter.__about__ import __version__; print(__version__)"
    if ($LASTEXITCODE -ne 0 -or -not $versionOutput) { throw "Cannot resolve application version" }
    $version = ($versionOutput | Select-Object -First 1).Trim()
    if (-not $version) { throw "Application version is empty" }

    foreach ($path in @($buildRoot, $distributionRoot, $extensionDistribution, $artifacts)) {
        if (Test-Path -LiteralPath $path) {
            Remove-Item -LiteralPath $path -Recurse -Force
        }
    }
    New-Item -ItemType Directory -Path $buildRoot -Force | Out-Null
    New-Item -ItemType Directory -Path $artifacts -Force | Out-Null

    $manifest = [ordered]@{
        app_version = $version
        git_sha = $gitSha
        short_git_sha = $gitSha.Substring(0, 12)
    }
    $manifestJson = $manifest | ConvertTo-Json -Compress
    [System.IO.File]::WriteAllText(
        $manifestPath,
        $manifestJson + "`n",
        [System.Text.UTF8Encoding]::new($false)
    )

    & $PythonExecutable scripts\prepare_ocr_models.py
    if ($LASTEXITCODE -ne 0) { throw "OCR model preparation failed" }

    & $NodeExecutable (Join-Path $extensionRoot "scripts\build.mjs")
    if ($LASTEXITCODE -ne 0) { throw "Chrome extension build failed" }

    & $PythonExecutable -m PyInstaller --noconfirm --clean $specPath
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

    $packagedExecutable = Join-Path $distribution "AI Laptop Hunter.exe"
    if (-not (Test-Path -LiteralPath $packagedExecutable)) {
        throw "PyInstaller did not produce the expected executable"
    }
    Copy-Item -LiteralPath $extensionDistribution -Destination $packagedExtension -Recurse

    & $PythonExecutable scripts\check_distribution.py $distribution
    if ($LASTEXITCODE -ne 0) { throw "Windows distribution validation failed" }

    if (Test-Path -LiteralPath $identityOutput) { Remove-Item -LiteralPath $identityOutput -Force }
    # AI Laptop Hunter.exe is a windowed PyInstaller executable. PowerShell's native
    # invocation semantics do not provide a reliable process-completion boundary for GUI
    # executables, so waiting explicitly is part of the build-identity file contract.
    $identityProcess = Start-Process -FilePath $packagedExecutable `
        -ArgumentList @("--build-info", $identityOutput) `
        -WorkingDirectory $projectRoot `
        -Wait `
        -PassThru
    if ($identityProcess.ExitCode -ne 0) {
        throw "Packaged executable build identity command failed with exit code $($identityProcess.ExitCode)"
    }
    if (-not (Test-Path -LiteralPath $identityOutput)) {
        throw "Packaged executable did not write build identity"
    }
    $packagedIdentity = Get-Content -LiteralPath $identityOutput -Raw | ConvertFrom-Json
    if ($packagedIdentity.app_version -ne $version) {
        throw "Packaged executable version mismatch: $($packagedIdentity.app_version) != $version"
    }
    if ($packagedIdentity.git_sha -ne $gitSha) {
        throw "Packaged executable Git SHA mismatch: $($packagedIdentity.git_sha) != $gitSha"
    }
    if ($packagedIdentity.short_git_sha -ne $gitSha.Substring(0, 12)) {
        throw "Packaged executable short Git SHA mismatch"
    }

    & $PythonExecutable scripts\smoke_windows_distribution.py $distribution $buildRoot $gitSha $version
    if ($LASTEXITCODE -ne 0) { throw "Packaged application smoke test failed" }

    & $PythonExecutable scripts\smoke_packaged_ocr.py $distribution $buildRoot
    if ($LASTEXITCODE -ne 0) { throw "Packaged OCR smoke test failed" }

    Copy-Item -LiteralPath $manifestPath -Destination (Join-Path $artifacts "build-manifest.json")
    Compress-Archive -LiteralPath $distribution -DestinationPath $archive -CompressionLevel Optimal
    $hash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
    [System.IO.File]::WriteAllText($hashFile, "$hash  $(Split-Path $archive -Leaf)`n")
    Write-Host "Created $archive"
    Write-Host "SHA256 $hash"
    Write-Host "Build identity $version $gitSha"
}
finally {
    $env:PYTHONPATH = $previousPythonPath
    Pop-Location
}
