<#
.SYNOPSIS
    Self-contained Campus Nexus local demo bootstrap & launcher (PostgreSQL-only, localhost:8000).

.DESCRIPTION
    Designed for fresh GitHub clones:
      1. Bootstraps Python virtualenv (venv/) and installs requirements.txt.
      2. Creates .env from .env.example with a fresh DJANGO_SECRET_KEY (preserving any existing .env).
      3. Verifies PostgreSQL availability (starts local Windows service or offers winget install if missing).
      4. Provisions PostgreSQL role & databases (campus_nexus + campus_guest_demo).
      5. Runs Django migrations (default + guest_demo), collects static assets, and seeds varied demo data.
      6. Launches a standalone Daphne ASGI server on http://127.0.0.1:8000 (localhost only, zero cloudflared).
#>

param(
    [int]$Port = 0,
    [switch]$ResetDemoData,
    [switch]$SkipInstall,
    [switch]$NoLaunch,
    [switch]$NoOpen
)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ScriptDir

function Write-Step([string]$Tag, [string]$Message, [string]$Color = "Cyan") {
    Write-Host "[$Tag] " -ForegroundColor $Color -NoNewline
    Write-Host $Message
}

function New-TempPyFile([string]$Code) {
    $path = [System.IO.Path]::ChangeExtension([System.IO.Path]::GetTempFileName(), ".py")
    [System.IO.File]::WriteAllText($path, $Code, (New-Object System.Text.UTF8Encoding $false))
    return $path
}

function Find-SystemPython {
    $candidates = @("py", "python3", "python")
    foreach ($cmd in $candidates) {
        $resolved = Get-Command $cmd -ErrorAction SilentlyContinue
        if (-not $resolved) { continue }
        try {
            if ($cmd -eq "py") {
                $ver = & $resolved.Source -3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
                if ($LASTEXITCODE -eq 0 -and $ver) {
                    return @{ Exe = $resolved.Source; PrefixArgs = @("-3"); Version = $ver.Trim() }
                }
            } else {
                $ver = & $resolved.Source -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
                if ($LASTEXITCODE -eq 0 -and $ver) {
                    return @{ Exe = $resolved.Source; PrefixArgs = @(); Version = $ver.Trim() }
                }
            }
        } catch { }
    }
    return $null
}

function Test-TcpSocket([string]$HostName, [int]$PortNum, [int]$TimeoutMs = 1200) {
    $client = $null
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $iar = $client.BeginConnect($HostName, $PortNum, $null, $null)
        if ($iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)) {
            $client.EndConnect($iar)
            return $true
        }
        return $false
    } catch {
        return $false
    } finally {
        if ($client) { $client.Dispose() }
    }
}

function Import-DotEnvFile([string]$EnvPath) {
    if (-not (Test-Path $EnvPath)) { return }
    foreach ($rawLine in (Get-Content -Path $EnvPath -Encoding UTF8)) {
        $line = $rawLine.Trim()
        if (-not $line -or $line.StartsWith("#")) { continue }
        $eqIdx = $line.IndexOf("=")
        if ($eqIdx -lt 1) { continue }
        $key = $line.Substring(0, $eqIdx).Trim()
        $val = $line.Substring($eqIdx + 1).Trim()
        if (($val.StartsWith('"') -and $val.EndsWith('"')) -or ($val.StartsWith("'") -and $val.EndsWith("'"))) {
            $val = $val.Substring(1, $val.Length - 2)
        }
        Set-Item -Path "Env:$key" -Value $val
    }
}

function Ensure-VenvAndDeps([string]$RootDir, [switch]$SkipPip) {
    $venvPython = Join-Path $RootDir "venv\Scripts\python.exe"
    if (-not (Test-Path $venvPython)) {
        Write-Step "VENV" "Creating Python virtual environment at venv/..." "Yellow"
        $sysPy = Find-SystemPython
        if (-not $sysPy) {
            throw "Python 3.12+ was not found on PATH. Install Python from https://www.python.org/downloads/ and re-run .\demo.ps1."
        }
        Write-Step "PYTHON" "Using $($sysPy.Exe) (Python $($sysPy.Version))" "DarkGray"
        & $sysPy.Exe @($sysPy.PrefixArgs + @("-m", "venv", "venv"))
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPython)) {
            throw "Failed to create virtual environment at venv/."
        }
        $SkipPip = $false
    } else {
        Write-Step "VENV" "Found existing virtual environment ($venvPython)." "Green"
    }

    if (-not $SkipPip) {
        $needsInstall = $true
        $prevEap = $ErrorActionPreference
        try {
            $ErrorActionPreference = "Continue"
            & $venvPython -c "import django, daphne, psycopg, environ, PIL, webauthn" 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) { $needsInstall = $false }
        } catch { } finally {
            $ErrorActionPreference = $prevEap
        }

        if ($needsInstall -or -not (Test-Path (Join-Path $RootDir "venv\.demo_deps_installed"))) {
            $reqPath = Join-Path $RootDir "requirements.txt"
            $reqCount = @(Get-Content -Path $reqPath -Encoding UTF8 | Where-Object { $_.Trim() -and -not $_.Trim().StartsWith("#") }).Count
            Write-Step "PIP" "Upgrading pip inside venv..." "Yellow"
            & $venvPython -u -m pip install --upgrade pip --progress-bar on
            Write-Step "PIP" "Installing $reqCount packages (+ dependencies) from requirements.txt (live progress below)..." "Yellow"
            & $venvPython -u -m pip install --progress-bar on -r $reqPath
            if ($LASTEXITCODE -ne 0) {
                throw "pip install -r requirements.txt failed."
            }
            "ok" | Set-Content -Path (Join-Path $RootDir "venv\.demo_deps_installed") -Encoding ASCII
            Write-Step "PIP" "All Python dependencies installed cleanly." "Green"
        } else {
            Write-Step "PIP" "Required Python packages already installed." "Green"
        }
    }
}

function Ensure-EnvFile([string]$RootDir, [string]$VenvPython, [int]$TargetPort) {
    $envPath = Join-Path $RootDir ".env"
    $examplePath = Join-Path $RootDir ".env.example"
    if (-not (Test-Path $envPath)) {
        if (-not (Test-Path $examplePath)) {
            throw ".env.example is missing; cannot initialize .env."
        }
        Write-Step "ENV" "Creating .env from .env.example..." "Yellow"
        $content = Get-Content -Path $examplePath -Raw -Encoding UTF8
        $secretKey = (& $VenvPython -c "import secrets; print(secrets.token_urlsafe(48))").Trim()
        if ($secretKey) {
            $content = $content -replace "DJANGO_SECRET_KEY=.*", "DJANGO_SECRET_KEY=$secretKey"
        }
        if ($TargetPort -ne 8000) {
            $content = $content -replace "WEBAUTHN_ALLOWED_ORIGINS=.*", "WEBAUTHN_ALLOWED_ORIGINS=http://localhost:$TargetPort,http://127.0.0.1:$TargetPort"
        }
        [System.IO.File]::WriteAllText($envPath, $content, (New-Object System.Text.UTF8Encoding $false))
        Write-Step "ENV" "Generated .env with localhost PostgreSQL settings and fresh DJANGO_SECRET_KEY." "Green"
    } else {
        Write-Step "ENV" "Using existing .env configuration." "Green"
    }
    Import-DotEnvFile $envPath
    $env:DJANGO_SETTINGS_MODULE = "campus.settings.dev"
    $env:DJANGO_DEBUG = "True"
}

function Get-PgInstallStatus {
    $services = @(Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue)
    $psqlCmd = Get-Command "psql" -ErrorAction SilentlyContinue
    if ($psqlCmd) {
        $psqlCmd = $psqlCmd.Source
    }
    if (-not $psqlCmd) {
        $searchRoots = @(
            "C:\Program Files\PostgreSQL\*\bin\psql.exe",
            "C:\Program Files (x86)\PostgreSQL\*\bin\psql.exe"
        )
        foreach ($pattern in $searchRoots) {
            $foundBin = Get-ChildItem $pattern -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
            if ($foundBin) {
                $psqlCmd = $foundBin.FullName
                break
            }
        }
    }
    if (-not $psqlCmd) {
        $regPaths = @("HKLM:\SOFTWARE\PostgreSQL\Installations\*", "HKLM:\SOFTWARE\WOW6432Node\PostgreSQL\Installations\*")
        foreach ($rp in $regPaths) {
            Get-ItemProperty -Path $rp -ErrorAction SilentlyContinue | ForEach-Object {
                if ($_.PSObject.Properties["Base Directory"] -and -not $psqlCmd) {
                    $cand = Join-Path $_."Base Directory" "bin\psql.exe"
                    if (Test-Path $cand) { $psqlCmd = $cand }
                }
            }
        }
    }
    return @{ Services = $services; PsqlExe = $psqlCmd }
}

function Invoke-VerifiedPostgresDirectInstaller([string]$VenvPython) {
    $edbUrl = "https://get.enterprisedb.com/postgresql/postgresql-18.7-2-windows-x64.exe"
    $expectedSha = "6931c6d04e57c2440bc551365958db91e79b2b041f4f221adc300a8069bb52d2"
    $installerPath = Join-Path $env:TEMP "postgresql-18.7-2-windows-x64.exe"

    Write-Step "POSTGRES" "Downloading official PostgreSQL 18.7 installer from EnterpriseDB..." "Cyan"
    Write-Host "  Tip: Remember the 'postgres' superuser password you enter in the installer — demo setup will ask for it next." -ForegroundColor Gray

    $dlPy = @'
import hashlib, os, sys, urllib.request

url, dest, expected_sha = sys.argv[1], sys.argv[2], sys.argv[3].lower()

def verify_sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1048576)
            if not b:
                break
            h.update(b)
    return h.hexdigest().lower() == expected_sha

if os.path.isfile(dest) and verify_sha(dest):
    print("Cached installer verified cleanly (SHA-256 OK).")
    sys.exit(0)

part = dest + ".part"
req = urllib.request.Request(url, headers={"User-Agent": "CampusNexus-DemoSetup/1.0"})
with urllib.request.urlopen(req, timeout=60) as resp:
    total = int(resp.headers.get("Content-Length") or 0)
    downloaded = 0
    h = hashlib.sha256()
    with open(part, "wb") as out:
        while True:
            chunk = resp.read(262144)
            if not chunk:
                break
            out.write(chunk)
            h.update(chunk)
            downloaded += len(chunk)
            if total > 0:
                pct = downloaded * 100.0 / total
                mb_done = downloaded / (1024 * 1024)
                mb_tot = total / (1024 * 1024)
                print(f"\r  Downloading PostgreSQL 18.7: {mb_done:.1f} / {mb_tot:.1f} MB ({pct:.1f}%)", end="", flush=True)
    print("")
    digest = h.hexdigest().lower()
    if digest != expected_sha:
        os.remove(part)
        raise RuntimeError(f"SHA-256 mismatch: expected {expected_sha}, got {digest}")
os.replace(part, dest)
print("Installer SHA-256 verification passed.")
'@
    $tmpPy = New-TempPyFile $dlPy
    try {
        & $VenvPython -u $tmpPy $edbUrl $installerPath $expectedSha
    } finally {
        Remove-Item -Path $tmpPy -Force -ErrorAction SilentlyContinue
    }
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $installerPath)) {
        throw "Direct PostgreSQL installer download failed. Install manually from https://www.postgresql.org/download/windows/ and re-run .\demo.ps1."
    }

    Write-Step "POSTGRES" "Launching PostgreSQL 18 installer wizard (approve UAC prompt if asked)..." "Yellow"
    $proc = Start-Process -FilePath $installerPath -Wait -PassThru
    if ($proc.ExitCode -ne 0) {
        throw "PostgreSQL installer exited with code $($proc.ExitCode)."
    }
    Start-Sleep -Seconds 2
}

function Install-PostgreSqlGuided([string]$VenvPython) {
    Write-Host ""
    Write-Step "POSTGRES" "PostgreSQL was not detected on this machine." "Yellow"
    $answer = Read-Host "  Download & install PostgreSQL 18 automatically now? [Y/n]"
    if ($answer -match "^[nN]") {
        throw "Aborted. Install PostgreSQL and re-run .\demo.ps1."
    }

    $winget = Get-Command "winget" -ErrorAction SilentlyContinue
    if ($winget) {
        $candidates = @("PostgreSQL.PostgreSQL.18", "PostgreSQL.PostgreSQL.17", "PostgreSQL.PostgreSQL.16")
        $selectedId = $null
        $prevEap = $ErrorActionPreference
        try {
            $ErrorActionPreference = "Continue"
            foreach ($attempt in 1..2) {
                foreach ($pkgId in $candidates) {
                    & $winget.Source show -e --id $pkgId -s winget --accept-source-agreements 2>$null | Out-Null
                    if ($LASTEXITCODE -eq 0) {
                        $selectedId = $pkgId
                        break
                    }
                }
                if ($selectedId -or $attempt -eq 2) { break }
                Write-Step "POSTGRES" "Refreshing winget package index..." "DarkGray"
                & $winget.Source source update --disable-interactivity 2>$null | Out-Host
            }

            if ($selectedId) {
                Write-Step "POSTGRES" "Installing $selectedId via winget (follow any installer prompt)..." "Cyan"
                Write-Host "  Tip: Remember the 'postgres' superuser password you enter in the installer — demo setup will ask for it next." -ForegroundColor Gray
                & $winget.Source install -e --id $selectedId -s winget --accept-source-agreements --accept-package-agreements
                if ($LASTEXITCODE -eq 0) {
                    Start-Sleep -Seconds 2
                    return
                }
                Write-Host "  winget PostgreSQL installation ($selectedId) returned exit code $LASTEXITCODE." -ForegroundColor Yellow
            } else {
                Write-Host "  winget could not locate a PostgreSQL package in its local catalog." -ForegroundColor Yellow
            }
        } catch {
            Write-Host "  winget installation encountered an error: $_" -ForegroundColor Yellow
        } finally {
            $ErrorActionPreference = $prevEap
        }
        Write-Step "POSTGRES" "Falling back to direct verified PostgreSQL 18 installer..." "Cyan"
    } else {
        Write-Step "POSTGRES" "winget not found; using direct verified PostgreSQL 18 installer..." "Cyan"
    }

    Invoke-VerifiedPostgresDirectInstaller -VenvPython $VenvPython
}

function Ensure-PostgreSqlOnline([string]$VenvPython, [string]$PgHost, [int]$PgPort) {
    Write-Step "POSTGRES" "Checking PostgreSQL on $($PgHost):$($PgPort)..." "Cyan"
    if (Test-TcpSocket $PgHost $PgPort) {
        Write-Step "POSTGRES" "PostgreSQL socket is ONLINE." "Green"
        return
    }

    if ($PgHost -notin @("127.0.0.1", "localhost")) {
        throw "Remote PostgreSQL at $($PgHost):$($PgPort) is unreachable. Update DATABASE_URL in .env and try again."
    }

    $pgDataDev = Join-Path $ScriptDir "pgdata_dev"
    if ($PgPort -ne 5432 -and (Test-Path (Join-Path $pgDataDev "PG_VERSION"))) {
        $pgCtl = (Get-ChildItem "C:\Program Files\PostgreSQL\*\bin\pg_ctl.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1).FullName
        if ($pgCtl) {
            Write-Step "POSTGRES" "Starting isolated dev cluster (pgdata_dev) on port $PgPort..." "Yellow"
            $pgLog = Join-Path $ScriptDir "pg_dev.log"
            & $pgCtl -D $pgDataDev -l $pgLog -o "-p $PgPort" start | Out-Null
            Start-Sleep -Seconds 2
            if (Test-TcpSocket $PgHost $PgPort) {
                Write-Step "POSTGRES" "Isolated dev cluster responding on port $PgPort." "Green"
                return
            }
        }
    }

    $pgInfo = Get-PgInstallStatus
    if ($pgInfo.Services.Count -eq 0 -and -not $pgInfo.PsqlExe) {
        Install-PostgreSqlGuided -VenvPython $VenvPython
        if (Test-TcpSocket $PgHost $PgPort) {
            Write-Step "POSTGRES" "PostgreSQL socket is now ONLINE on $($PgHost):$($PgPort)." "Green"
            return
        }
        $pgInfo = Get-PgInstallStatus
    }

    foreach ($svc in $pgInfo.Services) {
        if ($svc.Status -ne "Running") {
            Write-Step "POSTGRES" "Starting Windows service '$($svc.Name)'..." "Yellow"
            try {
                Start-Service -Name $svc.Name -ErrorAction Stop
            } catch {
                & net start $svc.Name 2>$null | Out-Null
            }
            Start-Sleep -Seconds 2
            if (Test-TcpSocket $PgHost $PgPort) {
                Write-Step "POSTGRES" "Service '$($svc.Name)' started and listening on port $PgPort." "Green"
                return
            }
        }
    }

    if (-not (Test-TcpSocket $PgHost $PgPort)) {
        throw "PostgreSQL is installed but not listening on $($PgHost):$($PgPort). Start the PostgreSQL service (or run as Administrator) and re-run .\demo.ps1."
    }
}

function Ensure-PostgresDatabases([string]$VenvPython, [string]$PgHost, [int]$PgPort, [string]$PgUser, [string]$PgPass, [string]$MainDb, [string]$GuestDb) {
    $probePy = @'
import os, sys, psycopg
host, port, user, password, dbs = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5:]
for db in dbs:
    with psycopg.connect(host=host, port=port, user=user, password=password, dbname=db, connect_timeout=3) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
print("OK")
'@
    $tmpProbe = New-TempPyFile $probePy
    $probeOk = $false
    $prevEap = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        & $VenvPython $tmpProbe $PgHost $PgPort $PgUser $PgPass $MainDb $GuestDb 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { $probeOk = $true }
    } finally {
        $ErrorActionPreference = $prevEap
        Remove-Item -Path $tmpProbe -Force -ErrorAction SilentlyContinue
    }
    if ($probeOk) {
        Write-Step "DB" "Verified PostgreSQL role '$PgUser' and databases '$MainDb', '$GuestDb'." "Green"
        return
    }

    Write-Step "DB" "Databases or role '$PgUser' not yet provisioned on $($PgHost):$($PgPort)." "Yellow"
    $superUser = if ($env:PGUSER) { $env:PGUSER } else { "postgres" }

    $provisionPy = @'
import os, sys, psycopg
from psycopg import sql

host, port, su_user, app_user, main_db, guest_db = sys.argv[1:7]
port = int(port)
su_pass = os.environ.get("CN_PG_SUPASS", "")
app_pass = os.environ.get("CN_PG_APPPASS", "")

try:
    with psycopg.connect(host=host, port=port, user=su_user, password=su_pass, dbname="postgres", autocommit=True, connect_timeout=4) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (app_user,))
            if cur.fetchone():
                cur.execute(sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {} SUPERUSER CREATEDB").format(sql.Identifier(app_user), sql.Literal(app_pass)))
            else:
                cur.execute(sql.SQL("CREATE ROLE {} WITH LOGIN PASSWORD {} SUPERUSER CREATEDB").format(sql.Identifier(app_user), sql.Literal(app_pass)))

            for db in (main_db, guest_db):
                cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db,))
                if not cur.fetchone():
                    cur.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(db), sql.Identifier(app_user)))

    for db in (main_db, guest_db):
        with psycopg.connect(host=host, port=port, user=su_user, password=su_pass, dbname=db, autocommit=True, connect_timeout=4) as db_conn:
            with db_conn.cursor() as cur:
                cur.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
                cur.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
except psycopg.OperationalError as exc:
    msg = str(exc).lower()
    if "password authentication failed" in msg or "authentication failed" in msg or "no password supplied" in msg:
        sys.exit(2)
    raise
print("PROVISIONED")
'@
    $tmpProvision = New-TempPyFile $provisionPy
    $provisioned = $false
    $prevEap = $ErrorActionPreference
    $prevSuPass = $env:CN_PG_SUPASS
    $prevAppPass = $env:CN_PG_APPPASS
    try {
        $ErrorActionPreference = "Continue"
        $env:CN_PG_APPPASS = $PgPass

        $autoCandidates = @()
        if ($env:PGPASSWORD) {
            $autoCandidates += $env:PGPASSWORD
        } else {
            $autoCandidates += @("postgres", "", $PgPass)
        }

        $nonAuthFailure = $false
        foreach ($candPass in $autoCandidates) {
            $env:CN_PG_SUPASS = $candPass
            $out = & $VenvPython $tmpProvision $PgHost $PgPort $superUser $PgUser $MainDb $GuestDb 2>&1
            if ($LASTEXITCODE -eq 0) {
                $provisioned = $true
                break
            }
            if ($LASTEXITCODE -ne 2) {
                $nonAuthFailure = $true
                $out | ForEach-Object { Write-Host "  $_" -ForegroundColor Red }
                break
            }
        }

        if (-not $provisioned -and -not $nonAuthFailure) {
            Write-Host "  Note: Fresh winget PostgreSQL installs default the '$superUser' password to 'postgres'." -ForegroundColor Gray
            Write-Host "  If your existing PostgreSQL uses a custom password, enter it below (press Ctrl+C to abort)." -ForegroundColor Gray
            for ($attempt = 1; $attempt -le 3; $attempt++) {
                $sec = Read-Host "  Enter PostgreSQL superuser ('$superUser') password [$attempt/3]" -AsSecureString
                $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
                try {
                    $enteredPass = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
                } finally {
                    [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
                }
                $env:CN_PG_SUPASS = $enteredPass
                $out = & $VenvPython $tmpProvision $PgHost $PgPort $superUser $PgUser $MainDb $GuestDb 2>&1
                if ($LASTEXITCODE -eq 0) {
                    $provisioned = $true
                    break
                }
                if ($LASTEXITCODE -eq 2) {
                    Write-Host "  Authentication failed for user '$superUser'. Please check the password and try again." -ForegroundColor Yellow
                } else {
                    $out | ForEach-Object { Write-Host "  $_" -ForegroundColor Red }
                    break
                }
            }
        }
    } finally {
        $env:CN_PG_SUPASS = $prevSuPass
        $env:CN_PG_APPPASS = $prevAppPass
        $ErrorActionPreference = $prevEap
        Remove-Item -Path $tmpProvision -Force -ErrorAction SilentlyContinue
    }

    if (-not $provisioned) {
        throw "Could not provision PostgreSQL role '$PgUser' and databases '$MainDb' / '$GuestDb'."
    }
    Write-Step "DB" "Provisioned '$PgUser', '$MainDb', and '$GuestDb' cleanly." "Green"
}

Write-Host ""
Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host "   CAMPUS NEXUS - SELF-CONTAINED LOCALHOST DEMO BOOTSTRAP" -ForegroundColor Yellow
Write-Host "======================================================================" -ForegroundColor Cyan

# 1. Virtualenv & dependencies (not assigned so pip/python stream directly to TTY with live progress & ETA)
Ensure-VenvAndDeps -RootDir $ScriptDir -SkipPip:$SkipInstall
$PythonExe = Join-Path $ScriptDir "venv\Scripts\python.exe"

# 2. .env setup & effective port resolution
Ensure-EnvFile -RootDir $ScriptDir -VenvPython $PythonExe -TargetPort $(if ($Port -gt 0) { $Port } else { 8000 })
if ($Port -le 0) {
    if ($env:CAMPUS_APP_PORT -and [int]$env:CAMPUS_APP_PORT -gt 0) {
        $Port = [int]$env:CAMPUS_APP_PORT
    } else {
        $Port = 8000
    }
}
Write-Step "PORT" "Using localhost port $Port" "Cyan"

# 3. Parse PostgreSQL connection details from .env
$dbParsePy = @'
import os, json, urllib.parse
u1 = urllib.parse.urlparse(os.environ.get('DATABASE_URL', 'postgres://campus_admin:CampusPass123!@127.0.0.1:5432/campus_nexus'))
u2 = urllib.parse.urlparse(os.environ.get('GUEST_DEMO_DATABASE_URL', 'postgres://campus_admin:CampusPass123!@127.0.0.1:5432/campus_guest_demo'))
print(json.dumps({
    'scheme': u1.scheme,
    'host': u1.hostname or '127.0.0.1',
    'port': u1.port or 5432,
    'user': urllib.parse.unquote(u1.username or 'campus_admin'),
    'password': urllib.parse.unquote(u1.password or 'CampusPass123!'),
    'main_db': u1.path.lstrip('/') or 'campus_nexus',
    'guest_db': u2.path.lstrip('/') or 'campus_guest_demo',
}))
'@
$tmpDbParse = New-TempPyFile $dbParsePy
try {
    $dbJson = & $PythonExe $tmpDbParse
} finally {
    Remove-Item -Path $tmpDbParse -Force -ErrorAction SilentlyContinue
}
$dbCfg = $dbJson | ConvertFrom-Json
if ($dbCfg.scheme -notmatch "^postgres") {
    throw "demo.ps1 requires PostgreSQL in DATABASE_URL (found scheme '$($dbCfg.scheme)'). Update .env to use postgres://..."
}

# 4. PostgreSQL service + DB creation
Ensure-PostgreSqlOnline -VenvPython $PythonExe -PgHost $dbCfg.host -PgPort ([int]$dbCfg.port)
Ensure-PostgresDatabases -VenvPython $PythonExe -PgHost $dbCfg.host -PgPort ([int]$dbCfg.port) `
    -PgUser $dbCfg.user -PgPass $dbCfg.password -MainDb $dbCfg.main_db -GuestDb $dbCfg.guest_db

# 5. Migrations (default + guest_demo)
Write-Step "MIGRATE" "Applying PostgreSQL migrations on '$($dbCfg.main_db)' and '$($dbCfg.guest_db)'..." "Cyan"
& $PythonExe manage.py migrate --database=default --no-input
if ($LASTEXITCODE -ne 0) { throw "Migrations failed on default database." }
& $PythonExe manage.py migrate --database=guest_demo --no-input
if ($LASTEXITCODE -ne 0) { throw "Migrations failed on guest_demo database." }

# 6. Collect static files if needed
$logsDir = Join-Path $ScriptDir "logs"
if (-not (Test-Path $logsDir)) { New-Item -ItemType Directory -Path $logsDir -Force | Out-Null }
$staticFilesDir = Join-Path $ScriptDir "staticfiles"
if (-not (Test-Path $staticFilesDir)) {
    Write-Step "STATIC" "Collecting static files for Daphne + WhiteNoise..." "Cyan"
    & $PythonExe manage.py collectstatic --no-input
    if ($LASTEXITCODE -ne 0) { throw "collectstatic failed." }
} else {
    Write-Step "STATIC" "Static bundle present (staticfiles/)." "Green"
}

# 7. Seed extensive demo cohort (240 Bachelors matrix + paired test accounts) & generate demo.md
$demoMdPath = Join-Path $ScriptDir "demo.md"
Write-Step "SEED" "Seeding 240 matrix accounts (2024-2028 x 8 branches x M/F), paired test accounts, rides, stays, notices, and chats..." "Cyan"
$seedArgs = @("manage.py", "seed_demo_data", "--port", "$Port", "--demo-md", $demoMdPath)
if ($ResetDemoData) { $seedArgs += "--reset" }
& $PythonExe @seedArgs
if ($LASTEXITCODE -ne 0) { throw "seed_demo_data failed." }

if (-not $NoOpen -and (Test-Path $demoMdPath)) {
    Write-Step "GUIDE" "Opening $demoMdPath..." "Green"
    try {
        Invoke-Item $demoMdPath -ErrorAction Stop
    } catch {
        try {
            Start-Process "notepad.exe" -ArgumentList "`"$demoMdPath`"" | Out-Null
        } catch {
            Write-Step "GUIDE" "Could not auto-open demo.md graphically; view it at: $demoMdPath" "Yellow"
        }
    }
}

if ($NoLaunch) {
    Write-Host ""
    Write-Step "READY" "Demo setup complete (-NoLaunch set). Start anytime with: .\demo.ps1" "Green"
    exit 0
}

# 8. Check local port availability and start standalone Daphne (NO cloudflared)
if (Test-TcpSocket "127.0.0.1" $Port 600) {
    throw "Port $Port on 127.0.0.1 is already in use. Stop the existing server or run with -Port <other>."
}

$redisParsePy = @'
import os, json, urllib.parse
u = urllib.parse.urlparse(os.environ.get('REDIS_URL', 'redis://127.0.0.1:6379/0'))
print(json.dumps({'host': u.hostname or '127.0.0.1', 'port': u.port or 6379}))
'@
$tmpRedisParse = New-TempPyFile $redisParsePy
try {
    $redisInfo = (& $PythonExe $tmpRedisParse) | ConvertFrom-Json
} finally {
    Remove-Item -Path $tmpRedisParse -Force -ErrorAction SilentlyContinue
}
$redisOnline = Test-TcpSocket $redisInfo.host ([int]$redisInfo.port) 400
$channelNote = if ($redisOnline) { "RedisChannelLayer ($($redisInfo.host):$($redisInfo.port))" } else { "InMemoryChannelLayer (no Redis needed)" }

Write-Host ""
Write-Host "======================================================================" -ForegroundColor Green
Write-Host "  CAMPUS NEXUS LOCAL DEMO RUNNING (NO CLOUDFLARED TUNNEL)" -ForegroundColor Yellow
Write-Host "======================================================================" -ForegroundColor Green
Write-Host "  Local URL  : http://localhost:$Port/  (or http://127.0.0.1:$Port/)" -ForegroundColor White
Write-Host "  Database   : PostgreSQL ($($dbCfg.host):$($dbCfg.port)/$($dbCfg.main_db))" -ForegroundColor Gray
Write-Host "  WebSockets : $channelNote" -ForegroundColor Gray
Write-Host "  Tunnel     : Disabled (Localhost only)" -ForegroundColor DarkGray
Write-Host "  Stop       : Press CTRL+C" -ForegroundColor DarkGray
Write-Host "======================================================================" -ForegroundColor Green
Write-Host ""

& $PythonExe -m daphne -b 127.0.0.1 -p $Port campus.asgi:application
