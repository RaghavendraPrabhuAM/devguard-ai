# Starts DevGuard AI on Windows. Run it by double-clicking START-DEVGUARD.bat.
# The first run on a new PC also installs everything, so it takes several minutes.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$python = Join-Path $backend '.venv\Scripts\python.exe'

# Throwaway login for this PC only. The database listens on 127.0.0.1, never the internet.
$demoEmail = 'demo@example.com'
$demoPassword = 'demo-password-123'

function Write-Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }

function Test-Docker {
    cmd /c 'docker info >nul 2>nul'
    return $LASTEXITCODE -eq 0
}

function Test-Url($url) {
    try { return (Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200 }
    catch { return $false }
}

function Wait-Url($url, $name, $seconds) {
    $end = (Get-Date).AddSeconds($seconds)
    while (-not (Test-Url $url)) {
        if ((Get-Date) -gt $end) { throw "$name did not start. Look for the error in its window." }
        Start-Sleep -Seconds 2
    }
}

function Invoke-Checked($what, [scriptblock]$command) {
    # Native tools print progress on stderr; only their exit code says whether they failed.
    $ErrorActionPreference = 'Continue'
    & $command
    if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)." }
}

function Start-Window($title, $folder, $command) {
    $p = Start-Process cmd.exe -WorkingDirectory $folder -WindowStyle Minimized -PassThru `
        -ArgumentList "/k title $title && $command"
    # stop-local.ps1 closes exactly these windows (id + start time, because ids get reused).
    Add-Content (Join-Path $backend '.venv\devguard-windows.txt') "$($p.Id),$($p.StartTime.Ticks)"
}

try {
    Write-Step 'Checking the programs DevGuard needs'
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw 'Docker Desktop is not installed: https://www.docker.com/products/docker-desktop/'
    }
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        throw 'Node.js is not installed: https://nodejs.org/'
    }

    if (-not (Test-Docker)) {
        Write-Step 'Starting Docker Desktop (can take 2 minutes)'
        Start-Process (Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe')
        $end = (Get-Date).AddMinutes(5)
        while (-not (Test-Docker)) {
            if ((Get-Date) -gt $end) { throw 'Docker Desktop did not start. Open it, then try again.' }
            Start-Sleep -Seconds 3
        }
    }

    $envFile = Join-Path $root '.env'
    if (-not (Test-Path $envFile)) {
        Write-Step 'Creating the .env settings file'
        $bytes = New-Object byte[] 48
        [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        $secret = [Convert]::ToBase64String($bytes) -replace '[+/=]', 'x'
        $text = [IO.File]::ReadAllText((Join-Path $root '.env.example'))
        $text = $text -replace '(?m)^SECRET_KEY=.*$', "SECRET_KEY=$secret"
        $text = $text -replace '(?m)^GEMINI_MODEL=.*$', 'GEMINI_MODEL=gemini-3.5-flash-lite'
        [IO.File]::WriteAllText($envFile, $text)
    }
    # The default model allows only about 20 free requests a day, so use the lighter one
    # unless .env names a model.
    if (-not (Select-String -Path $envFile -Pattern '^GEMINI_MODEL=.+' -Quiet)) {
        $env:GEMINI_MODEL = 'gemini-3.5-flash-lite'
    }
    $hasKey = $env:GEMINI_API_KEY -or (Select-String -Path $envFile -Pattern '^GEMINI_API_KEY=.+' -Quiet)
    if (-not $hasKey) {
        Write-Host 'No Gemini key found: the AI agents will run in simulated mode.' -ForegroundColor Yellow
        Write-Host 'For real AI reviews, put your key after GEMINI_API_KEY= in the .env file.' -ForegroundColor Yellow
    }

    Write-Step 'Starting the database (PostgreSQL) and queue (Redis)'
    Invoke-Checked 'docker compose' {
        docker compose --project-directory $root -f (Join-Path $root 'docker-compose.yml') up -d --wait
    }

    cmd /c 'docker image inspect devguard-scanner:1 >nul 2>nul'
    if ($LASTEXITCODE -ne 0) {
        Write-Step 'Building the code scanner (first run only)'
        Invoke-Checked 'Scanner build' { docker build -t devguard-scanner:1 (Join-Path $root 'infrastructure\scanner') }
    }

    if (-not (Test-Path (Join-Path $backend '.venv\devguard-installed'))) {
        if (-not (Test-Path $python)) {
            Write-Step 'Installing the backend (first run only, a few minutes)'
            $version = $null
            foreach ($v in '3.12', '3.13') {
                cmd /c "py -$v --version >nul 2>nul"
                if ($LASTEXITCODE -eq 0) { $version = $v; break }
            }
            if (-not $version) {
                throw 'Python 3.12 is not installed: https://www.python.org/downloads/ (3.14 does not work)'
            }
            Invoke-Checked 'Python environment' { & py "-$version" -m venv (Join-Path $backend '.venv') }
        }
        Push-Location $backend
        try { Invoke-Checked 'pip install' { & $python -m pip install --disable-pip-version-check -q -e '.[dev]' } }
        finally { Pop-Location }
        Set-Content (Join-Path $backend '.venv\devguard-installed') 'ok'
    }
    if (-not (Test-Path (Join-Path $frontend 'node_modules\next\dist\server\require-hook.js'))) {
        Write-Step 'Installing the dashboard (first run only)'
        Push-Location $frontend
        try { Invoke-Checked 'npm ci' { npm.cmd ci --no-fund --loglevel=error } }
        finally { Pop-Location }
    }

    Write-Step 'Preparing the database tables and security guidelines'
    Push-Location $backend
    try {
        Invoke-Checked 'Database migration' { & $python -m alembic upgrade head }
        Invoke-Checked 'Guideline import' { & $python -m app.rag.ingest }
    } finally { Pop-Location }

    Write-Step 'Starting the API, the worker and the dashboard (three minimized windows)'
    if (-not (Test-Url 'http://127.0.0.1:8000/health/live')) {
        Start-Window 'DevGuard API' $backend '.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000'
        Start-Window 'DevGuard Worker' $backend '.venv\Scripts\python.exe -m celery -A app.workers.celery_app worker -l info --pool=solo'
    }
    if (-not (Test-Url 'http://localhost:3000/login')) {
        Start-Window 'DevGuard Dashboard' $frontend 'npm run dev'
    }
    Wait-Url 'http://127.0.0.1:8000/health/ready' 'The API' 90
    Wait-Url 'http://localhost:3000/login' 'The dashboard' 180

    $body = @{ email = $demoEmail; password = $demoPassword; name = 'Demo User' } | ConvertTo-Json
    $auth = 'http://127.0.0.1:8000/api/v1/auth'
    $isNew = $false
    try {
        Invoke-RestMethod "$auth/login" -Method Post -ContentType 'application/json' -Body $body | Out-Null
    } catch {
        if (-not $_.Exception.Response -or [int]$_.Exception.Response.StatusCode -ne 401) { throw }
        Invoke-RestMethod "$auth/register" -Method Post -ContentType 'application/json' -Body $body | Out-Null
        $isNew = $true
    }
    if ($isNew) {
        Write-Step 'Running the first demo review (about a minute)'
        Push-Location $backend
        try { Invoke-Checked 'Demo review' { & $python -m app.demo --email $demoEmail } }
        finally { Pop-Location }
    }

    Start-Process 'http://localhost:3000/reviews'
    Write-Host "`nDevGuard AI is running: http://localhost:3000" -ForegroundColor Green
    Write-Host "Sign in with  $demoEmail  /  $demoPassword"
    Write-Host 'New demo review: double-click RUN-DEMO-REVIEW.bat'
    Write-Host 'When you finish: double-click STOP-DEVGUARD.bat'
} catch {
    Write-Host "`nDevGuard did not start: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
