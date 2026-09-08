param(
    [switch]$WithPackaging
)

$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"

function Invoke-SystemPython {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments)

    if (Get-Command python -ErrorAction SilentlyContinue) {
        & python @Arguments
    }
    elseif (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3.12 @Arguments
    }
    else {
        throw "Python 3.12 is not available. Install Python.Python.3.12 with winget, then reopen PowerShell."
    }
    if ($LASTEXITCODE -ne 0) { throw "Python command failed" }
}

Push-Location $projectRoot
try {
    if (-not (Test-Path -LiteralPath $venvPython)) {
        Invoke-SystemPython -Arguments @("-m", "venv", ".venv")
    }

    & $venvPython -m pip install --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed" }

    $extra = if ($WithPackaging) {
        ".[notifications,ocr,dev,package]"
    } else {
        ".[notifications,dev]"
    }
    & $venvPython -m pip install -e $extra
    if ($LASTEXITCODE -ne 0) { throw "Project dependency installation failed" }

    & $venvPython -m pytest
    if ($LASTEXITCODE -ne 0) { throw "Test suite failed" }

    & $venvPython scripts\check_utf8.py
    if ($LASTEXITCODE -ne 0) { throw "UTF-8 validation failed" }

    Write-Host "Development environment is ready: $venvPython"
}
finally {
    Pop-Location
}
