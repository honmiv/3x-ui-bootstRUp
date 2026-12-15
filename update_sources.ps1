$ErrorActionPreference = 'Stop'

$ScriptDir = $PSScriptRoot
$Repo = if ($env:REPO) { $env:REPO } else { 'honmiv/3x-ui-bootstRUp' }
$Branch = if ($env:BRANCH) { $env:BRANCH } else { 'master' }

$TargetDir = $env:TARGET_DIR
if (-not $TargetDir) { $TargetDir = $env:INSTALL_DIR }
if (-not $TargetDir) { $TargetDir = $ScriptDir }

$ArchiveUrl = "https://github.com/$Repo/archive/refs/heads/$Branch.zip"
$LogDir = Join-Path $TargetDir "logs"
$LogFile = Join-Path $LogDir "app.log"

function Write-ScriptLog {
    param(
        [string]$Message,
        [string]$Level = 'INFO',
        [string]$Color = ''
    )
    if ($Color) {
        Write-Host $Message -ForegroundColor $Color
    } else {
        Write-Host $Message
    }
    try {
        if (-not (Test-Path -LiteralPath $LogDir)) {
            New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
        }
        $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
        Add-Content -LiteralPath $LogFile -Value "$ts | $Level | script | $Message" -Encoding UTF8
    } catch {}
}

$TmpDir = Join-Path $env:TEMP ("3x-ui-update-" + [System.Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $TmpDir | Out-Null

function Stop-ManagerProcesses {
    $procs = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.CommandLine -and $_.CommandLine -like '*main.py*'
    })
    foreach ($p in $procs) {
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
}

function Invoke-GitLogged {
    param([string[]]$GitArgs)
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = & git @GitArgs 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevPref
    }
    foreach ($item in $output) {
        $text = if ($item -is [System.Management.Automation.ErrorRecord]) {
            $item.ToString()
        } else {
            "$item"
        }
        if ($text) {
            Write-ScriptLog $text
        }
    }
    if ($code -ne 0) {
        throw "git $($GitArgs -join ' ') failed with exit code $code"
    }
}

try {
    if ((Test-Path (Join-Path $TargetDir ".git")) -and (Get-Command git -ErrorAction SilentlyContinue)) {
        Write-ScriptLog "[..] Detected Git repository. Updating via git fetch & reset..."
        Push-Location $TargetDir
        try {
            Invoke-GitLogged @('fetch', 'origin', $Branch)
            Invoke-GitLogged @('reset', '--hard', "origin/$Branch")
            Write-ScriptLog "[OK] Git repository reset to origin/$Branch."
        } finally {
            Pop-Location
        }
    } else {
        Write-ScriptLog "[..] Downloading latest sources from $ArchiveUrl..."
        Invoke-WebRequest -Uri $ArchiveUrl -OutFile (Join-Path $TmpDir "src.zip") -UseBasicParsing

        Expand-Archive -Path (Join-Path $TmpDir "src.zip") -DestinationPath $TmpDir

        $src = Get-ChildItem -LiteralPath $TmpDir -Directory | Where-Object { $_.Name -ne '__MACOSX' } | Select-Object -First 1
        if (-not $src) {
            Write-ScriptLog "[ERROR] Downloaded archive is empty or invalid." 'ERROR' 'Red'
            exit 1
        }

        Stop-ManagerProcesses

        Write-ScriptLog "[..] Cleaning working directory at $TargetDir..."
        Write-ScriptLog "[..] Preserving 'backups_panel'/'backups_sub_server' folders, 'setup_backup.yml' file, 'servers.json', '.python_env', 'logs', and '.git' repository."

        $preserve = @('backups_panel', 'backups_sub_server', 'backup', 'setup_backup.yml', 'setup_backup.yaml', 'servers.json', '.git', '.python_env', 'panel', 'logs')
        Get-ChildItem -LiteralPath $TargetDir -Force | ForEach-Object {
            if ($preserve -contains $_.Name) {
                Write-ScriptLog "[KEEP] $($_.Name)"
            } else {
                Remove-Item -LiteralPath $_.FullName -Recurse -Force
            }
        }

        Write-ScriptLog "[..] Extracting updated files..."
        Get-ChildItem -LiteralPath $src.FullName -Force | ForEach-Object {
            Copy-Item -LiteralPath $_.FullName -Destination $TargetDir -Recurse -Force
        }
    }

    Write-ScriptLog "[OK] Project files updated successfully."

    Stop-ManagerProcesses

    $startScript = Join-Path $TargetDir "start_3x_ui_deployment_manager.ps1"
    if (Test-Path -LiteralPath $startScript) {
        Write-ScriptLog "[..] Starting local Web UI application..."
        & $startScript
    }
}
catch {
    Write-ScriptLog "[ERROR] Update failed: $($_.Exception.Message)" 'ERROR' 'Red'
    throw
}
finally {
    Remove-Item -LiteralPath $TmpDir -Recurse -Force -ErrorAction SilentlyContinue
}
