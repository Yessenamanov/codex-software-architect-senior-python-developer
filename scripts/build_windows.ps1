param(
    [string]$PythonExecutable = ".\.venv\Scripts\python.exe",
    [string]$NodeExecutable = "node"
)

$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$specPath = Join-Path $projectRoot "packaging\ai_laptop_hunter.spec"
$distribution = Join-Path $projectRoot "dist\AI Laptop Hunter"
$extensionRoot = Join-Path $projectRoot "extension\chrome"
$extensionDistribution = Join-Path $extensionRoot "dist"
$packagedExtension = Join-Path $distribution "chrome-extension"
$artifacts = Join-Path $projectRoot "artifacts"
$archive = Join-Path $artifacts "ai-laptop-hunter-windows-x64.zip"
$hashFile = "$archive.sha256"
$previousPythonPath = $env:PYTHONPATH
$sourcePath = Join-Path $projectRoot "src"
$env:PYTHONPATH = if ($previousPythonPath) {
    "$sourcePath$([System.IO.Path]::PathSeparator)$previousPythonPath"
} else {
    $sourcePath
}

Push-Location $projectRoot
try {
    & $PythonExecutable scripts\prepare_ocr_models.py
    if ($LASTEXITCODE -ne 0) { throw "OCR model preparation failed" }

    & $NodeExecutable (Join-Path $extensionRoot "scripts\build.mjs")
    if ($LASTEXITCODE -ne 0) { throw "Chrome extension build failed" }

    & $PythonExecutable -m PyInstaller --noconfirm --clean $specPath
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

    if (Test-Path -LiteralPath $packagedExtension) {
        Remove-Item -LiteralPath $packagedExtension -Recurse -Force
    }
    Copy-Item -LiteralPath $extensionDistribution -Destination $packagedExtension -Recurse

    & $PythonExecutable scripts\check_distribution.py $distribution
    if ($LASTEXITCODE -ne 0) { throw "Windows distribution validation failed" }

    & $PythonExecutable scripts\smoke_windows_distribution.py $distribution (Join-Path $projectRoot "build")
    if ($LASTEXITCODE -ne 0) { throw "Packaged application smoke test failed" }

    & $PythonExecutable scripts\smoke_packaged_ocr.py $distribution (Join-Path $projectRoot "build")
    if ($LASTEXITCODE -ne 0) { throw "Packaged OCR smoke test failed" }

    New-Item -ItemType Directory -Path $artifacts -Force | Out-Null
    if (Test-Path -LiteralPath $archive) { Remove-Item -LiteralPath $archive -Force }
    if (Test-Path -LiteralPath $hashFile) { Remove-Item -LiteralPath $hashFile -Force }
    Compress-Archive -LiteralPath $distribution -DestinationPath $archive -CompressionLevel Optimal
    $hash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
    [System.IO.File]::WriteAllText($hashFile, "$hash  $(Split-Path $archive -Leaf)`n")
    Write-Host "Created $archive"
    Write-Host "SHA256 $hash"
}
finally {
    $env:PYTHONPATH = $previousPythonPath
    Pop-Location
}
