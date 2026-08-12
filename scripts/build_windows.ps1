param(
    [string]$PythonExecutable = ".\.venv\Scripts\python.exe"
)

$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$specPath = Join-Path $projectRoot "packaging\ai_laptop_hunter.spec"
$distribution = Join-Path $projectRoot "dist\AI Laptop Hunter"
$artifacts = Join-Path $projectRoot "artifacts"
$archive = Join-Path $artifacts "ai-laptop-hunter-windows-x64.zip"
$hashFile = "$archive.sha256"

Push-Location $projectRoot
try {
    & $PythonExecutable -m PyInstaller --noconfirm --clean $specPath
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

    & $PythonExecutable scripts\check_distribution.py $distribution
    if ($LASTEXITCODE -ne 0) { throw "Windows distribution validation failed" }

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
    Pop-Location
}
