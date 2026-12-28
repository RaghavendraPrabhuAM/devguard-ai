# Stops the windows that start-local.ps1 opened, then the database and queue containers.
# Reviews stay saved: the Docker volumes are not touched.
$root = Split-Path $PSScriptRoot -Parent
$list = Join-Path $root 'backend\.venv\devguard-windows.txt'
if (Test-Path $list) {
    foreach ($line in Get-Content $list) {
        $id, $ticks = $line -split ','
        $p = Get-Process -Id $id -ErrorAction SilentlyContinue
        if ($p -and $p.ProcessName -eq 'cmd' -and $p.StartTime.Ticks -eq [long]$ticks) {
            cmd /c "taskkill /PID $id /T /F >nul 2>nul"
        }
    }
    Remove-Item $list
}
docker compose --project-directory $root -f (Join-Path $root 'docker-compose.yml') stop
Write-Host 'DevGuard is stopped. Your reviews are saved.' -ForegroundColor Green
