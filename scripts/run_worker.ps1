<#
.SYNOPSIS
    Runs the NBA Live ingestion worker in a self-healing loop with crash recovery.
    Supports running detached in the background.

.PARAMETER Detached
    Runs the worker loop as a detached background process.

.PARAMETER LogLevel
    Log level to pass to the worker (INFO, DEBUG, WARNING). Defaults to INFO.

.PARAMETER Stop
    Terminates any running detached worker processes.

.PARAMETER Status
    Shows status of running worker processes and recent logs.

.EXAMPLE
    .\scripts\run_worker.ps1
    .\scripts\run_worker.ps1 -Detached
    .\scripts\run_worker.ps1 -Status
    .\scripts\run_worker.ps1 -Stop
#>

param(
    [switch]$Detached,
    [switch]$Stop,
    [switch]$Status,
    [string]$LogLevel = "INFO"
)

$RepoRoot = Split-Path -Parent $PSScriptRoot
$LogsDir = Join-Path $RepoRoot "logs"
if (-not (Test-Path $LogsDir)) {
    New-Item -ItemType Directory -Path $LogsDir | Out-Null
}
$LogFile = Join-Path $LogsDir "worker.log"
$PidFile = Join-Path $LogsDir "worker.pid"

# --- STOP COMMAND ---
if ($Stop) {
    if (Test-Path $PidFile) {
        $SavedPid = Get-Content $PidFile
        $Proc = Get-Process -Id $SavedPid -ErrorAction SilentlyContinue
        if ($Proc) {
            Stop-Process -Id $SavedPid -Force
            Write-Host "Stopped worker process (PID $SavedPid)."
        } else {
            Write-Host "Worker PID $SavedPid was not running."
        }
        Remove-Item $PidFile -ErrorAction SilentlyContinue
    } else {
        Write-Host "No active worker PID file found."
    }
    return
}

# --- STATUS COMMAND ---
if ($Status) {
    if (Test-Path $PidFile) {
        $SavedPid = Get-Content $PidFile
        $Proc = Get-Process -Id $SavedPid -ErrorAction SilentlyContinue
        if ($Proc) {
            Write-Host "Worker is RUNNING (PID $SavedPid)."
        } else {
            Write-Host "Worker PID $SavedPid recorded but process is dead."
        }
    } else {
        Write-Host "No active worker PID recorded."
    }

    if (Test-Path $LogFile) {
        Write-Host "`nRecent log lines (last 10):"
        Get-Content $LogFile -Tail 10
    }
    return
}

# --- DETACHED LAUNCH ---
if ($Detached) {
    Write-Host "Starting NBA Live Worker in background detached mode..."
    $ScriptPath = $MyInvocation.MyCommand.Path
    $Proc = Start-Process -FilePath "powershell.exe" `
        -ArgumentList "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$ScriptPath`"", "-LogLevel", $LogLevel `
        -WindowStyle Hidden `
        -PassThru

    $Proc.Id | Set-Content $PidFile
    Write-Host "Worker detached successfully with PID: $($Proc.Id)"
    Write-Host "Logs are streaming to: $LogFile"
    Write-Host "Check status: .\scripts\run_worker.ps1 -Status"
    Write-Host "Stop worker:  .\scripts\run_worker.ps1 -Stop"
    return
}

# --- WORKER SUPERVISOR LOOP (Runs detached or in foreground) ---
$PID | Set-Content $PidFile
Write-Host "NBA Live Worker Supervisor started (PID $PID)."
Write-Host "Streaming logs to: $LogFile"

$MaxConsecutiveCrashes = 10
$CrashCount = 0

while ($true) {
    $Timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    "[$Timestamp] Starting worker instance..." | Out-File -FilePath $LogFile -Append

    try {
        & python -m nba_live.cli run --log-level $LogLevel *>> $LogFile
        $ExitCode = $LASTEXITCODE
    } catch {
        $ExitCode = 1
        "[$Timestamp] Supervisor encountered exception: $_" | Out-File -FilePath $LogFile -Append
    }

    $Timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"

    # Exit code 0 means intentional stop / keyboard interrupt
    if ($ExitCode -eq 0) {
        "[$Timestamp] Worker exited cleanly (code 0). Stopping supervisor." | Out-File -FilePath $LogFile -Append
        break
    } else {
        $CrashCount++
        "[$Timestamp] Worker crashed with exit code $ExitCode (Crash #$CrashCount). Restarting in 5s..." | Out-File -FilePath $LogFile -Append
        Start-Sleep -Seconds 5

        if ($CrashCount -ge $MaxConsecutiveCrashes) {
            "[$Timestamp] Max consecutive crashes ($MaxConsecutiveCrashes) reached. Supervisor terminating." | Out-File -FilePath $LogFile -Append
            break
        }
    }
}

Remove-Item $PidFile -ErrorAction SilentlyContinue
