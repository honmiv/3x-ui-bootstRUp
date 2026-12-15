$ErrorActionPreference = 'Stop'

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$EnvDir = Join-Path $ScriptDir ".python_env"
$PythonUrl = "https://github.com/indygreg/python-build-standalone/releases/download/20240224/cpython-3.12.2+20240224-x86_64-pc-windows-msvc-shared-install_only.tar.gz"
$AppLogDir = Join-Path $ScriptDir "logs"
$AppLogFile = Join-Path $AppLogDir "app.log"

function Write-LauncherLog {
    param([string]$Message, [string]$Level = 'INFO')
    try {
        if (-not (Test-Path -LiteralPath $AppLogDir)) {
            New-Item -ItemType Directory -Path $AppLogDir -Force | Out-Null
        }
        $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
        Add-Content -LiteralPath $AppLogFile -Value "$ts | $Level | script | $Message" -Encoding UTF8
    } catch {}
}

Write-Host "=========================================" -ForegroundColor Cyan
Write-Host "  3X UI Deployment Manager Web UI Launcher  " -ForegroundColor Cyan
Write-Host "=========================================" -ForegroundColor Cyan

$PythonBin = ""

if (Test-Path (Join-Path $EnvDir "python.exe")) {
    $PythonBin = Join-Path $EnvDir "python.exe"
} else {
    $hasSysPython = $false
    try {
        $res = & python -c "import sys; sys.exit(0)" 2>$null
        if ($LASTEXITCODE -eq 0) {
            $PythonBin = "python"
            $hasSysPython = $true
        }
    } catch {}

    if (-not $hasSysPython) {
        try {
            $res = & python3 -c "import sys; sys.exit(0)" 2>$null
            if ($LASTEXITCODE -eq 0) {
                $PythonBin = "python3"
                $hasSysPython = $true
            }
        } catch {}
    }

    if (-not $hasSysPython) {
        Write-Host "[..] Portable Python not found. Downloading isolated runtime..." -ForegroundColor Yellow
        Write-LauncherLog "Portable Python not found. Downloading isolated runtime..."
        $TarGz = Join-Path $ScriptDir "python.tar.gz"
        Invoke-WebRequest -Uri $PythonUrl -OutFile $TarGz
        tar -xzf $TarGz -C $ScriptDir
        $ExtractedPython = Join-Path $ScriptDir "python"
        if (Test-Path $ExtractedPython) {
            if (Test-Path $EnvDir) {
                Remove-Item -LiteralPath $EnvDir -Recurse -Force
            }
            Move-Item -Path $ExtractedPython -Destination $EnvDir -Force
        }
        Remove-Item -Path $TarGz -ErrorAction SilentlyContinue
        $PythonBin = Join-Path $EnvDir "python.exe"
        Write-Host "[OK] Portable Python installed into $EnvDir" -ForegroundColor Green
        Write-LauncherLog "Portable Python installed into $EnvDir"
    }
}

Write-Host "[OK] Starting local Web UI application..." -ForegroundColor Green
Write-LauncherLog "Launcher starting main.py with $PythonBin"
$env:XUI_CLI_EXT = ".ps1"
& $PythonBin (Join-Path $ScriptDir "main.py")
