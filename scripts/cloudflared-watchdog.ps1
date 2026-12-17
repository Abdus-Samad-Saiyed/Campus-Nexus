<#
.SYNOPSIS
    Cloudflared Tunnel Watchdog for Campus Nexus.
    Monitors Cloudflare Tunnel connections and automatically recovers the Windows service
    when all active connections are severed by campus network firewalls.

.DESCRIPTION
    Periodically checks the local Cloudflared Prometheus metrics endpoint (127.0.0.1:20241)
    and verifies active HA tunnel connections (cloudflared_tunnel_ha_connections).
    If all connections drop for 3 consecutive checks (45 seconds), or if the service stops,
    the script automatically restarts the Windows service with a cooldown window to prevent
    flapping.

.PARAMETER CheckIntervalSeconds
    Frequency of health checks in seconds. Default is 15.

.PARAMETER FailureThreshold
    Number of consecutive zero-connection checks required to trigger service recovery. Default is 3.

.PARAMETER RestartCooldownSeconds
    Minimum wait time in seconds between recovery restarts to prevent loops. Default is 120.

.PARAMETER InstallTask
    Installs this watchdog as a Windows Scheduled Task running at system startup as SYSTEM.
    This is the recommended setup as it runs 24/7 without needing an open terminal window or admin login.

.PARAMETER UninstallTask
    Removes the Windows Scheduled Task.

.PARAMETER GrantPermissions
    One-time configuration: Grants standard non-administrator users permission to start and stop
    the Cloudflared service via Windows Service Control Manager ACLs.

.PARAMETER ConfigurePower
    One-time configuration (Admin): Tunes the active Windows power plan for 24/7 tunnel operation
    on Modern Standby (S0ix) systems (keeps standby network connectivity enabled, disables
    unattended re-sleep timeouts, enables wake timers, and disables AC sleep/display sleep).
    Automatically applied by -InstallTask.

.PARAMETER KeepAwakeOnBattery
    Optional modifier for -InstallTask or -ConfigurePower: Also disables display-off and sleep
    timeouts on battery (DC) power so the host does not enter Modern Standby during power cuts.
    Note: Keeps the screen awake on battery unless the lid is closed or screen is turned off manually.

.PARAMETER Status
    Performs an immediate single health check and prints status without entering the monitoring loop.

.PARAMETER Once
    Runs a single check cycle and exits.
#>

[CmdletBinding()]
param(
    [int]$CheckIntervalSeconds = 15,
    [int]$FailureThreshold = 3,
    [int]$RestartCooldownSeconds = 120,
    [int]$MetricsTimeoutSeconds = 5,
    [switch]$InstallTask,
    [switch]$UninstallTask,
    [switch]$GrantPermissions,
    [switch]$ConfigurePower,
    [Alias("KeepAwake")]
    [switch]$KeepAwakeOnBattery,
    [switch]$Status,
    [switch]$Once
)

# ============================================================
# CONFIGURATION
# ============================================================
$ServiceName = "Cloudflared"
$MetricsUrl = "http://127.0.0.1:20241/metrics"
$TaskName = "CloudflaredWatchdog"

$LogDirectory = "C:\ProgramData\cloudflared"
$LogFile = Join-Path $LogDirectory "watchdog.log"
$MaxLogSizeBytes = 5MB
$MutexName = "Global\CampusNexus_CloudflaredWatchdog"

# Ensure Log Directory Exists
if (!(Test-Path $LogDirectory)) {
    try {
        New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null
    }
    catch {
        # Fall back to AppData if ProgramData is restricted
        $LogDirectory = Join-Path $env:LOCALAPPDATA "cloudflared"
        if (!(Test-Path $LogDirectory)) {
            New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null
        }
        $LogFile = Join-Path $LogDirectory "watchdog.log"
    }
}

# ============================================================
# HELPER: PRIVILEGE & SERVICE PERMISSION VERIFICATION
# ============================================================
function Test-IsAdministrator {
    $Identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $Principal = New-Object Security.Principal.WindowsPrincipal($Identity)
    return $Principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Test-ServiceControlPermission {
    param([string]$Name = $ServiceName)
    if (Test-IsAdministrator) {
        return $true
    }
    try {
        # Check if Interactive Users (IU) or Authenticated Users (AU) have Start/Stop rights in service SDDL
        $sd = sc.exe sdshow $Name 2>$null
        if ($sd -and ($sd -match ';;;IU\).*RP.*WP' -or $sd -match ';;;AU\).*RP.*WP' -or $sd -match ';;;WD\).*RP.*WP')) {
            return $true
        }
        return $false
    }
    catch {
        return $false
    }
}

# ============================================================
# HELPER: WIN32 POWER REQUESTS & POWER POLICY MANAGEMENT
# ============================================================
$script:PowerRequestHandle = [IntPtr]::Zero
$script:WatchdogMutex = $null
$script:MutexOwned = $false

function Initialize-WatchdogPowerNative {
    if ('WatchdogPowerNative' -as [type]) {
        return $true
    }
    try {
        Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;

public static class WatchdogPowerNative {
    public enum POWER_REQUEST_TYPE : int {
        PowerRequestDisplayRequired = 0,
        PowerRequestSystemRequired = 1,
        PowerRequestAwayModeRequired = 2,
        PowerRequestExecutionRequired = 3
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    public struct REASON_CONTEXT {
        public uint Version;
        public uint Flags;
        [MarshalAs(UnmanagedType.LPWStr)]
        public string SimpleReasonString;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct SYSTEM_POWER_STATUS {
        public byte ACLineStatus;
        public byte BatteryFlag;
        public byte BatteryLifePercent;
        public byte SystemStatusFlag;
        public uint BatteryLifeTime;
        public uint BatteryFullLifeTime;
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern IntPtr PowerCreateRequest(ref REASON_CONTEXT Context);

    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool PowerSetRequest(IntPtr PowerRequest, POWER_REQUEST_TYPE RequestType);

    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool PowerClearRequest(IntPtr PowerRequest, POWER_REQUEST_TYPE RequestType);

    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool CloseHandle(IntPtr hObject);

    [DllImport("kernel32.dll")]
    public static extern uint SetThreadExecutionState(uint esFlags);

    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool GetSystemPowerStatus(out SYSTEM_POWER_STATUS lpSystemPowerStatus);
}
"@ -ErrorAction Stop
        return $true
    }
    catch {
        return $false
    }
}

function Get-HostPowerStatus {
    if (-not (Initialize-WatchdogPowerNative)) {
        return $null
    }
    try {
        $status = New-Object WatchdogPowerNative+SYSTEM_POWER_STATUS
        if ([WatchdogPowerNative]::GetSystemPowerStatus([ref]$status)) {
            return [PSCustomObject]@{
                ACLineStatus       = [int]$status.ACLineStatus
                IsAC               = ($status.ACLineStatus -eq 1)
                BatteryLifePercent = [int]$status.BatteryLifePercent
            }
        }
    }
    catch {}
    return $null
}

function Assert-WatchdogPowerRequests {
    if (-not (Initialize-WatchdogPowerNative)) {
        return $false
    }

    $ES_CONTINUOUS = [uint32]2147483648      # 0x80000000
    $ES_SYSTEM_REQUIRED = [uint32]1          # 0x00000001
    $ES_DISPLAY_REQUIRED = [uint32]2         # 0x00000002
    $ES_AWAYMODE_REQUIRED = [uint32]64       # 0x00000040
    $execFlags = $ES_CONTINUOUS -bor $ES_SYSTEM_REQUIRED -bor $ES_AWAYMODE_REQUIRED
    if ($KeepAwakeOnBattery) {
        $execFlags = $execFlags -bor $ES_DISPLAY_REQUIRED
    }
    [void][WatchdogPowerNative]::SetThreadExecutionState($execFlags)

    try {
        if ($script:PowerRequestHandle -eq [IntPtr]::Zero) {
            $ctx = New-Object WatchdogPowerNative+REASON_CONTEXT
            $ctx.Version = 0
            $ctx.Flags = 1 # POWER_REQUEST_CONTEXT_SIMPLE_STRING
            $ctx.SimpleReasonString = "Campus Nexus Cloudflared Watchdog active"
            $handle = [WatchdogPowerNative]::PowerCreateRequest([ref]$ctx)
            if ($handle -ne [IntPtr]::Zero -and $handle -ne [IntPtr]::new(-1)) {
                $script:PowerRequestHandle = $handle
            }
        }

        if ($script:PowerRequestHandle -ne [IntPtr]::Zero) {
            $okSys = [WatchdogPowerNative]::PowerSetRequest($script:PowerRequestHandle, [WatchdogPowerNative+POWER_REQUEST_TYPE]::PowerRequestSystemRequired)
            $okExe = [WatchdogPowerNative]::PowerSetRequest($script:PowerRequestHandle, [WatchdogPowerNative+POWER_REQUEST_TYPE]::PowerRequestExecutionRequired)
            $okDisp = $true
            if ($KeepAwakeOnBattery) {
                $okDisp = [WatchdogPowerNative]::PowerSetRequest($script:PowerRequestHandle, [WatchdogPowerNative+POWER_REQUEST_TYPE]::PowerRequestDisplayRequired)
            }
            return ($okSys -and $okExe -and $okDisp)
        }
    }
    catch {}
    return $false
}

function Clear-WatchdogPowerRequests {
    if (-not ('WatchdogPowerNative' -as [type])) {
        return
    }
    try {
        $ES_CONTINUOUS = [uint32]2147483648
        [void][WatchdogPowerNative]::SetThreadExecutionState($ES_CONTINUOUS)
        if ($script:PowerRequestHandle -ne [IntPtr]::Zero) {
            if ($KeepAwakeOnBattery) {
                [void][WatchdogPowerNative]::PowerClearRequest($script:PowerRequestHandle, [WatchdogPowerNative+POWER_REQUEST_TYPE]::PowerRequestDisplayRequired)
            }
            [void][WatchdogPowerNative]::PowerClearRequest($script:PowerRequestHandle, [WatchdogPowerNative+POWER_REQUEST_TYPE]::PowerRequestExecutionRequired)
            [void][WatchdogPowerNative]::PowerClearRequest($script:PowerRequestHandle, [WatchdogPowerNative+POWER_REQUEST_TYPE]::PowerRequestSystemRequired)
            [void][WatchdogPowerNative]::CloseHandle($script:PowerRequestHandle)
            $script:PowerRequestHandle = [IntPtr]::Zero
        }
    }
    catch {}
}

function Get-PowerSettingIndices {
    param(
        [string]$SubgroupGuid,
        [string]$SettingGuid
    )
    try {
        $out = (& powercfg.exe /qh SCHEME_CURRENT $SubgroupGuid $SettingGuid 2>$null) -join "`n"
        $acMatch = [regex]::Match($out, 'Current AC Power Setting Index:\s*0x([0-9a-fA-F]+)')
        $dcMatch = [regex]::Match($out, 'Current DC Power Setting Index:\s*0x([0-9a-fA-F]+)')
        if ($acMatch.Success -and $dcMatch.Success) {
            return [PSCustomObject]@{
                AC = [Convert]::ToInt64($acMatch.Groups[1].Value, 16)
                DC = [Convert]::ToInt64($dcMatch.Groups[1].Value, 16)
            }
        }
    }
    catch {}
    return $null
}

function Set-WatchdogPowerPolicy {
    param([switch]$KeepAwakeOnBattery)

    $SUB_SLEEP = "238c9fa8-0aad-41ed-83f4-97be242c8f20"
    $STANDBYIDLE = "29f6c1db-86da-48c5-9fdb-f2b67b1f44da"
    $UNATTENDSLEEP = "7bc4a2f9-d8fc-4469-b07b-33eb785aaca0"
    $RTCWAKE = "bd3b718a-0680-4d9d-8ab2-e1d2b4ac806d"

    $SUB_VIDEO = "7516b95f-f776-4464-8c53-06167f40cc99"
    $VIDEOIDLE = "3c0bc021-c8a8-4e07-a973-6b14cbcb2b7e"

    $SUB_NONE = "fea3413e-7e05-4911-9a71-700331f1c294"
    $CONNECTIVITYINSTANDBY = "f15576e8-98b7-4186-b944-eafa664402d9"

    $commands = @(
        @("/setacvalueindex", "SCHEME_CURRENT", $SUB_SLEEP, $STANDBYIDLE, "0"),
        @("/setacvalueindex", "SCHEME_CURRENT", $SUB_VIDEO, $VIDEOIDLE, "0"),
        @("/setacvalueindex", "SCHEME_CURRENT", $SUB_SLEEP, $UNATTENDSLEEP, "0"),
        @("/setdcvalueindex", "SCHEME_CURRENT", $SUB_SLEEP, $UNATTENDSLEEP, "0"),
        @("/setacvalueindex", "SCHEME_CURRENT", $SUB_NONE, $CONNECTIVITYINSTANDBY, "1"),
        @("/setdcvalueindex", "SCHEME_CURRENT", $SUB_NONE, $CONNECTIVITYINSTANDBY, "1"),
        @("/setacvalueindex", "SCHEME_CURRENT", $SUB_SLEEP, $RTCWAKE, "1"),
        @("/setdcvalueindex", "SCHEME_CURRENT", $SUB_SLEEP, $RTCWAKE, "1")
    )

    if ($KeepAwakeOnBattery) {
        $commands += @(
            @("/setdcvalueindex", "SCHEME_CURRENT", $SUB_SLEEP, $STANDBYIDLE, "0"),
            @("/setdcvalueindex", "SCHEME_CURRENT", $SUB_VIDEO, $VIDEOIDLE, "0")
        )
    }

    foreach ($argsList in $commands) {
        & powercfg.exe @argsList 2>$null | Out-Null
    }
    & powercfg.exe /setactive SCHEME_CURRENT 2>$null | Out-Null
}

function Stop-OtherWatchdogInstances {
    try {
        $procs = Get-CimInstance Win32_Process -Filter "Name='powershell.exe' OR Name='pwsh.exe'" -ErrorAction SilentlyContinue
        foreach ($p in $procs) {
            if ($p.ProcessId -eq $PID) { continue }
            if ($p.CommandLine -and $p.CommandLine -match 'cloudflared-watchdog\.ps1' -and $p.CommandLine -notmatch '-(Status|InstallTask|UninstallTask|GrantPermissions|ConfigurePower)') {
                Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
            }
        }
    }
    catch {}
}

function Enter-WatchdogSingleInstance {
    $createdNew = $false
    try {
        $script:WatchdogMutex = New-Object System.Threading.Mutex($false, $MutexName, [ref]$createdNew)
        try {
            $acquired = $script:WatchdogMutex.WaitOne(0, $false)
        }
        catch [System.Threading.AbandonedMutexException] {
            $acquired = $true
        }
        if (-not $acquired) {
            $script:WatchdogMutex.Dispose()
            $script:WatchdogMutex = $null
            return $false
        }
        $script:MutexOwned = $true
        return $true
    }
    catch [System.UnauthorizedAccessException] {
        # Global mutex exists and is owned by another privileged session (e.g. SYSTEM scheduled task)
        return $false
    }
    catch {
        # Non-fatal fallback if mutex creation fails unexpectedly
        return $true
    }
}

function Exit-WatchdogSingleInstance {
    if ($script:WatchdogMutex) {
        try {
            if ($script:MutexOwned) {
                $script:WatchdogMutex.ReleaseMutex()
            }
        }
        catch {}
        try {
            $script:WatchdogMutex.Dispose()
        }
        catch {}
        $script:WatchdogMutex = $null
        $script:MutexOwned = $false
    }
}

function Test-WatchdogRunningInstance {
    try {
        $m = [System.Threading.Mutex]::OpenExisting($MutexName)
        $m.Dispose()
        return "Active"
    }
    catch [System.UnauthorizedAccessException] {
        return "ActiveAsSystem"
    }
    catch {
        return "NotRunning"
    }
}

# ============================================================
# LOGGING FUNCTION (Console + File with size rotation)
# ============================================================
function Write-WatchdogLog {
    param(
        [string]$Message,
        [string]$Level = "INFO"
    )

    $Timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $Entry = "[$Timestamp] [$Level] $Message"

    # Console output with color
    $Color = switch ($Level) {
        "ERROR"   { "Red" }
        "WARNING" { "Yellow" }
        "SUCCESS" { "Green" }
        default   { "Gray" }
    }
    Write-Host $Entry -ForegroundColor $Color

    # File logging with size safety
    try {
        if (Test-Path $LogFile) {
            $fileItem = Get-Item $LogFile -ErrorAction SilentlyContinue
            if ($fileItem -and $fileItem.Length -gt $MaxLogSizeBytes) {
                # Keep last 1,000 lines when log exceeds limit
                $recentLines = Get-Content -Path $LogFile -Tail 1000 -ErrorAction SilentlyContinue
                Set-Content -Path $LogFile -Value $recentLines -ErrorAction SilentlyContinue
                Add-Content -Path $LogFile -Value "[$Timestamp] [INFO] Log rotated (exceeded 5MB limit)." -ErrorAction SilentlyContinue
            }
        }
        Add-Content -Path $LogFile -Value $Entry -ErrorAction SilentlyContinue
    }
    catch {
        # Fall back gracefully if log file is locked
    }
}

# ============================================================
# SERVICE PERMISSION DELEGATION (-GrantPermissions)
# ============================================================
if ($GrantPermissions) {
    if (-not (Test-IsAdministrator)) {
        Write-Host "Requesting Administrator privileges to grant service control permissions..." -ForegroundColor Yellow
        $ScriptPath = if ($MyInvocation.MyCommand.Path) { $MyInvocation.MyCommand.Path } else { Join-Path $PSScriptRoot "cloudflared-watchdog.ps1" }
        Start-Process powershell.exe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$ScriptPath`" -GrantPermissions" -Verb RunAs
        exit 0
    }

    Write-Host "Configuring Windows Service Control ACL for '$ServiceName'..." -ForegroundColor Cyan
    try {
        # Grants Local System (SY), Built-in Administrators (BA), and Interactive Users (IU) start/stop/control access
        $sddl = "D:(A;;CCLCSWRPWPDTLOCRRC;;;SY)(A;;CCDCLCSWRPWPDTLOCRSDRCWDWO;;;BA)(A;;CCLCSWRPWPDTLOCRRC;;;IU)(A;;CCLCSWLOCRRC;;;SU)"
        $res = & sc.exe sdset $ServiceName $sddl
        if ($LASTEXITCODE -eq 0) {
            Write-Host "`nSUCCESS: Non-administrator users can now restart the '$ServiceName' service!" -ForegroundColor Green
            Write-Host "You can now run .\cloudflared-watchdog.ps1 in any standard, non-elevated PowerShell window." -ForegroundColor Green
            exit 0
        }
        else {
            Write-Host "ERROR: sc.exe sdset failed with exit code $LASTEXITCODE : $res" -ForegroundColor Red
            exit 1
        }
    }
    catch {
        Write-Host "ERROR: Failed to update service ACL: $_" -ForegroundColor Red
        exit 1
    }
}

# ============================================================
# POWER POLICY CONFIGURATION (-ConfigurePower)
# ============================================================
if ($ConfigurePower) {
    if (-not (Test-IsAdministrator)) {
        Write-Host "Requesting Administrator privileges to configure host power policy..." -ForegroundColor Yellow
        $ScriptPath = if ($MyInvocation.MyCommand.Path) { $MyInvocation.MyCommand.Path } else { Join-Path $PSScriptRoot "cloudflared-watchdog.ps1" }
        $extraArgs = if ($KeepAwakeOnBattery) { " -KeepAwakeOnBattery" } else { "" }
        Start-Process powershell.exe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$ScriptPath`" -ConfigurePower$extraArgs" -Verb RunAs
        exit 0
    }

    Write-Host "Configuring Windows power policy for 24/7 Cloudflared Watchdog resilience..." -ForegroundColor Cyan
    Set-WatchdogPowerPolicy -KeepAwakeOnBattery:$KeepAwakeOnBattery
    Write-Host "SUCCESS: Power settings updated:" -ForegroundColor Green
    Write-Host "  - AC Sleep / Display idle timeouts  : Disabled (Never)" -ForegroundColor Gray
    Write-Host "  - Unattended sleep timeout (AC/DC)  : Disabled (Prevents immediate re-sleep on AC restore)" -ForegroundColor Gray
    Write-Host "  - Standby network connectivity      : Enabled (AC & Battery; prevents Adaptive Connected Standby drops)" -ForegroundColor Gray
    Write-Host "  - Wake timers (AC & Battery)        : Enabled" -ForegroundColor Gray
    if ($KeepAwakeOnBattery) {
        Write-Host "  - Battery (DC) sleep & display idle : Disabled (Host stays awake during power cuts)" -ForegroundColor Yellow
    }
    else {
        Write-Host "  - Battery (DC) display/sleep idle   : Preserved (Pass -KeepAwakeOnBattery to keep awake on battery)" -ForegroundColor Gray
    }
    exit 0
}

# ============================================================
# SCHEDULED TASK MANAGEMENT (-InstallTask / -UninstallTask)
# ============================================================
if ($InstallTask) {
    if (-not (Test-IsAdministrator)) {
        Write-Host "Requesting Administrator privileges to install scheduled background task..." -ForegroundColor Yellow
        $ScriptPath = if ($MyInvocation.MyCommand.Path) { $MyInvocation.MyCommand.Path } else { Join-Path $PSScriptRoot "cloudflared-watchdog.ps1" }
        $extraArgs = if ($KeepAwakeOnBattery) { " -KeepAwakeOnBattery" } else { "" }
        Start-Process powershell.exe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$ScriptPath`" -InstallTask$extraArgs" -Verb RunAs
        exit 0
    }

    $ScriptPath = $MyInvocation.MyCommand.Path
    if (-not $ScriptPath) {
        $ScriptPath = Join-Path $PSScriptRoot "cloudflared-watchdog.ps1"
    }

    Write-Host "Stopping any existing watchdog instances..." -ForegroundColor Cyan
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Stop-OtherWatchdogInstances

    Write-Host "Configuring Windows power policy for Modern Standby resilience..." -ForegroundColor Cyan
    Set-WatchdogPowerPolicy -KeepAwakeOnBattery:$KeepAwakeOnBattery

    Write-Host "Registering Windows Scheduled Task: $TaskName..." -ForegroundColor Cyan
    $Action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$ScriptPath`""

    $Triggers = New-Object System.Collections.Generic.List[object]
    $Triggers.Add((New-ScheduledTaskTrigger -AtStartup))
    # 5-minute heartbeat safeguard with MultipleInstances=IgnoreNew guarantees recovery if killed without duplicating
    $Triggers.Add((New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)))

    try {
        $cimTriggerClass = Get-CimClass -ClassName MSFT_TaskEventTrigger -Namespace Root/Microsoft/Windows/TaskScheduler -ErrorAction Stop
        $powerTrigger = New-CimInstance -CimClass $cimTriggerClass -ClientOnly
        $powerTrigger.Enabled = $true
        # Trigger immediately on AC/DC power source change (105), Modern Standby exit (507), or Sleep resume (1)
        $powerTrigger.Subscription = '<QueryList><Query Id="0" Path="System"><Select Path="System">*[System[(Provider[@Name="Microsoft-Windows-Kernel-Power"] and (EventID=105 or EventID=507)) or (Provider[@Name="Microsoft-Windows-Power-Troubleshooter"] and EventID=1)]]</Select></Query></QueryList>'
        $Triggers.Add($powerTrigger)
    }
    catch {
        Write-Host "WARNING: Could not attach Kernel-Power event trigger ($_); continuing with startup + 5-min heartbeat triggers." -ForegroundColor Yellow
    }

    $Principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
    $Settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -WakeToRun `
        -StartWhenAvailable `
        -MultipleInstances IgnoreNew `
        -RestartCount 5 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit (New-TimeSpan -Days 0)

    try {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue | Out-Null
        Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Triggers.ToArray() -Principal $Principal -Settings $Settings -Description "Campus Nexus Cloudflared Tunnel Watchdog daemon (Power & Modern Standby resilient)" | Out-Null
        Start-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Write-Host "`nSUCCESS: Scheduled task '$TaskName' registered and started." -ForegroundColor Green
        Write-Host "The watchdog is now actively running in the background as SYSTEM with power-loss recovery triggers." -ForegroundColor Green
        if (-not $KeepAwakeOnBattery) {
            Write-Host "TIP: If you also want the laptop to stay awake indefinitely on battery during outages, re-run with -KeepAwakeOnBattery." -ForegroundColor Cyan
        }
        exit 0
    }
    catch {
        Write-Host "ERROR: Failed to register scheduled task: $_" -ForegroundColor Red
        exit 1
    }
}

if ($UninstallTask) {
    if (-not (Test-IsAdministrator)) {
        Write-Host "Requesting Administrator privileges to remove scheduled task..." -ForegroundColor Yellow
        $ScriptPath = if ($MyInvocation.MyCommand.Path) { $MyInvocation.MyCommand.Path } else { Join-Path $PSScriptRoot "cloudflared-watchdog.ps1" }
        Start-Process powershell.exe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$ScriptPath`" -UninstallTask" -Verb RunAs
        exit 0
    }

    Write-Host "Removing Windows Scheduled Task: $TaskName..." -ForegroundColor Yellow
    try {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Stop-OtherWatchdogInstances
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction Stop
        Write-Host "SUCCESS: Scheduled task '$TaskName' removed." -ForegroundColor Green
        exit 0
    }
    catch {
        Write-Host "ERROR: Failed to remove scheduled task: $_" -ForegroundColor Red
        exit 1
    }
}

# ============================================================
# STATUS CHECK (-Status)
# ============================================================
function Show-StatusSummary {
    Write-Host "`n=== CLOUDFLARED TUNNEL WATCHDOG STATUS ===" -ForegroundColor Cyan
    $svc = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
    if ($svc) {
        $statusColor = if ($svc.Status -eq "Running") { "Green" } else { "Red" }
        Write-Host "Service Name   : $($svc.Name)"
        Write-Host "Service Status : " -NoNewline
        Write-Host "$($svc.Status)" -ForegroundColor $statusColor
    }
    else {
        Write-Host "Service '$ServiceName' : NOT FOUND" -ForegroundColor Red
    }

    # Query metrics
    try {
        $Response = Invoke-WebRequest -Uri $MetricsUrl -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
        $Match = [regex]::Match($Response.Content, '(?m)^cloudflared_tunnel_ha_connections\s+([0-9]+(?:\.[0-9]+)?)\s*$')
        if ($Match.Success) {
            $connCount = [int][double]$Match.Groups[1].Value
            Write-Host "Active HA Conn : " -NoNewline
            $connColor = if ($connCount -gt 0) { "Green" } else { "Red" }
            Write-Host "$connCount (via Metrics endpoint 127.0.0.1:20241)" -ForegroundColor $connColor
        }
    }
    catch {
        Write-Host "Metrics Socket : Unreachable ($MetricsUrl)" -ForegroundColor Yellow
    }

    # Check TCP established connections on port 7844
    if ($svc -and $svc.Status -eq "Running") {
        try {
            $cimSvc = Get-CimInstance Win32_Service -Filter "Name='$ServiceName'" -ErrorAction SilentlyContinue
            if ($cimSvc -and $cimSvc.ProcessId -gt 0) {
                $tcpConns = @(Get-NetTCPConnection -State Established -RemotePort 7844 -OwningProcess $cimSvc.ProcessId -ErrorAction SilentlyContinue)
                Write-Host "Established TCP: $($tcpConns.Count) connections to Cloudflare Edge (:7844)"
            }
        }
        catch {}
    }

    # Check Active Watchdog Instance (via Global Mutex)
    $instanceState = Test-WatchdogRunningInstance
    switch ($instanceState) {
        "Active"         { Write-Host "Watchdog Loop  : Running (Single instance active)" -ForegroundColor Green }
        "ActiveAsSystem" { Write-Host "Watchdog Loop  : Running as SYSTEM" -ForegroundColor Green }
        default          { Write-Host "Watchdog Loop  : Not running" -ForegroundColor Yellow }
    }

    # Check Scheduled Task Status (handles SYSTEM-owned task visibility for non-admins)
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($task) {
        Write-Host "Background Task: Registered [$($task.State)] (Auto-runs on boot & power events as SYSTEM)" -ForegroundColor Green
    }
    else {
        $schOut = (& schtasks.exe /query /tn $TaskName 2>&1) -join " "
        if ($LASTEXITCODE -eq 0) {
            Write-Host "Background Task: Registered (Runs as SYSTEM)" -ForegroundColor Green
        }
        elseif ($schOut -match "Access is denied") {
            Write-Host "Background Task: Registered (Runs as SYSTEM; run elevated to inspect details)" -ForegroundColor Green
        }
        else {
            Write-Host "Background Task: Not registered (Use -InstallTask to run permanently in background)" -ForegroundColor Gray
        }
    }

    # Check non-admin service control permission
    $canRestart = Test-ServiceControlPermission -Name $ServiceName
    if ($canRestart) {
        Write-Host "Service Control: Permission GRANTED for current user (Can restart without admin)" -ForegroundColor Green
    }
    else {
        Write-Host "Service Control: Administrator privilege required to restart (or run -GrantPermissions)" -ForegroundColor Yellow
    }

    # Check Host Power & Modern Standby Configuration
    $pwr = Get-HostPowerStatus
    if ($pwr) {
        $pwrLabel = if ($pwr.IsAC) { "AC Online" } else { "On Battery (DC)" }
        Write-Host "Power Source   : $pwrLabel ($($pwr.BatteryLifePercent)%)"
    }
    $standbyNet = Get-PowerSettingIndices -SubgroupGuid "fea3413e-7e05-4911-9a71-700331f1c294" -SettingGuid "f15576e8-98b7-4186-b944-eafa664402d9"
    $unattend = Get-PowerSettingIndices -SubgroupGuid "238c9fa8-0aad-41ed-83f4-97be242c8f20" -SettingGuid "7bc4a2f9-d8fc-4469-b07b-33eb785aaca0"
    $videoIdle = Get-PowerSettingIndices -SubgroupGuid "7516b95f-f776-4464-8c53-06167f40cc99" -SettingGuid "3c0bc021-c8a8-4e07-a973-6b14cbcb2b7e"
    if ($standbyNet -or $unattend -or $videoIdle) {
        $warnings = New-Object System.Collections.Generic.List[string]
        if ($standbyNet -and ($standbyNet.DC -ne 1 -or $standbyNet.AC -ne 1)) {
            $warnings.Add("Standby network is Managed/Disabled (AC=$($standbyNet.AC), DC=$($standbyNet.DC))")
        }
        if ($unattend -and ($unattend.AC -gt 0 -or $unattend.DC -gt 0)) {
            $warnings.Add("Unattended sleep timeout active (AC=$($unattend.AC)s, DC=$($unattend.DC)s)")
        }
        if ($videoIdle -and $videoIdle.DC -gt 0) {
            $warnings.Add("Battery display-off enters Modern Standby after $($videoIdle.DC)s")
        }
        if ($warnings.Count -eq 0) {
            Write-Host "Power Policy   : Hardened for 24/7 operation" -ForegroundColor Green
        }
        else {
            Write-Host "Power Policy   : $($warnings -join '; ') (Run -InstallTask or -ConfigurePower as Admin)" -ForegroundColor Yellow
        }
    }

    Write-Host "Log File Path  : $LogFile"
    if (Test-Path $LogFile) {
        Write-Host "`n--- Recent Watchdog Log Entries (Last 5) ---" -ForegroundColor DarkGray
        Get-Content $LogFile -Tail 5 -ErrorAction SilentlyContinue | ForEach-Object {
            Write-Host "  $_" -ForegroundColor Gray
        }
    }
    Write-Host "==========================================`n" -ForegroundColor Cyan
}

if ($Status) {
    Show-StatusSummary
    exit 0
}

# ============================================================
# CORE WATCHDOG ROUTINES
# ============================================================

# Obtain active tunnel connection count
function Get-TunnelConnections {
    # Method 1: Local Prometheus metrics endpoint
    try {
        $Response = Invoke-WebRequest `
            -Uri $MetricsUrl `
            -UseBasicParsing `
            -TimeoutSec $MetricsTimeoutSeconds `
            -ErrorAction Stop

        $Match = [regex]::Match(
            $Response.Content,
            '(?m)^cloudflared_tunnel_ha_connections\s+([0-9]+(?:\.[0-9]+)?)\s*$'
        )

        if ($Match.Success) {
            return [PSCustomObject]@{
                Count  = [int][double]$Match.Groups[1].Value
                Source = "Metrics"
            }
        }
    }
    catch {
        # Metrics endpoint unavailable, fall back to TCP connection inspection
    }

    # Method 2: Inspect established TCP sockets to Cloudflare edge (:7844)
    try {
        $Service = Get-CimInstance Win32_Service `
            -Filter "Name='$ServiceName'" `
            -ErrorAction Stop

        if ($Service -and $Service.ProcessId -gt 0) {
            $Connections = @(
                Get-NetTCPConnection `
                    -State Established `
                    -RemotePort 7844 `
                    -OwningProcess $Service.ProcessId `
                    -ErrorAction Stop
            )

            return [PSCustomObject]@{
                Count  = $Connections.Count
                Source = "TCP"
            }
        }
    }
    catch {
        Write-WatchdogLog "Unable to inspect TCP sockets: $_" "WARNING"
    }

    return $null
}

# Repair / restart cloudflared service
function Repair-Tunnel {
    Write-WatchdogLog "Attempting Cloudflared service recovery..." "WARNING"

    try {
        $Service = Get-Service -Name $ServiceName -ErrorAction Stop

        if ($Service.Status -eq "StartPending") {
            Write-WatchdogLog "Cloudflared service is StartPending; waiting for startup..." "INFO"
            $Service.WaitForStatus("Running", [TimeSpan]::FromSeconds(20))
        }
        elseif ($Service.Status -eq "StopPending") {
            Write-WatchdogLog "Cloudflared service is StopPending; waiting for stop before starting..." "INFO"
            $Service.WaitForStatus("Stopped", [TimeSpan]::FromSeconds(20))
            Start-Service -Name $ServiceName -ErrorAction Stop
            $Service = Get-Service -Name $ServiceName -ErrorAction Stop
            $Service.WaitForStatus("Running", [TimeSpan]::FromSeconds(20))
        }
        elseif ($Service.Status -eq "Running") {
            Write-WatchdogLog "Stopping Cloudflared service..." "INFO"
            Stop-Service -Name $ServiceName -Force -ErrorAction Stop
            $Service.WaitForStatus("Stopped", [TimeSpan]::FromSeconds(20))
            Write-WatchdogLog "Starting Cloudflared service..." "INFO"
            Start-Service -Name $ServiceName -ErrorAction Stop
            $Service = Get-Service -Name $ServiceName -ErrorAction Stop
            $Service.WaitForStatus("Running", [TimeSpan]::FromSeconds(20))
        }
        else {
            Write-WatchdogLog "Starting stopped Cloudflared service..." "INFO"
            Start-Service -Name $ServiceName -ErrorAction Stop
            $Service = Get-Service -Name $ServiceName -ErrorAction Stop
            $Service.WaitForStatus("Running", [TimeSpan]::FromSeconds(20))
        }

        # Allow service time to stabilize and re-establish edge connections
        Start-Sleep -Seconds 5

        $Service = Get-Service -Name $ServiceName -ErrorAction Stop
        if ($Service.Status -eq "Running") {
            $Tunnel = Get-TunnelConnections
            if ($null -ne $Tunnel -and $Tunnel.Count -gt 0) {
                Write-WatchdogLog "Cloudflared service restarted with $($Tunnel.Count) active connections." "SUCCESS"
                return $true
            }
            Write-WatchdogLog "Cloudflared is running but tunnel connectivity is unconfirmed." "WARNING"
            return $false
        }
        else {
            Write-WatchdogLog "Service recovery attempted, but service status is: $($Service.Status)" "ERROR"
            return $false
        }
    }
    catch {
        Write-WatchdogLog "Service recovery failed: $_" "ERROR"
        if ($_ -match "Cannot open Cloudflared service" -or $_ -match "Access is denied") {
            Write-WatchdogLog "HINT: Non-admin users cannot restart services by default. Run '.\cloudflared-watchdog.ps1 -GrantPermissions' once as Admin or use -InstallTask." "WARNING"
        }
        return $false
    }
}

# ============================================================
# MAIN MONITORING EXECUTION & PRIVILEGE CHECK
# ============================================================

# Verify service control capabilities
if (-not (Test-ServiceControlPermission -Name $ServiceName)) {
    Write-Host "`n============================================================" -ForegroundColor Yellow
    Write-Host " ELEVATED PRIVILEGES OR SERVICE PERMISSION REQUIRED" -ForegroundColor Yellow
    Write-Host "============================================================" -ForegroundColor Yellow
    Write-Host "Restarting the Windows service '$ServiceName' requires administrator rights"
    Write-Host "because Windows Service Control Manager restricts service restarts by default.`n"
    Write-Host "Choose how to proceed:" -ForegroundColor White
    Write-Host "  [1] Open elevated Administrator monitoring window (UAC prompt)" -ForegroundColor Green
    Write-Host "  [2] Install as background Windows Task (Runs as SYSTEM 24/7, no terminal needed)" -ForegroundColor Cyan
    Write-Host "  [3] Grant non-admin users permission to restart '$ServiceName' permanently" -ForegroundColor Magenta
    Write-Host "  [4] Run in read-only observation mode (Alerts on connection drops, no restart)" -ForegroundColor DarkYellow
    Write-Host "  [5] Exit" -ForegroundColor Gray

    $scriptToRun = if ($MyInvocation.MyCommand.Path) { $MyInvocation.MyCommand.Path } else { Join-Path $PSScriptRoot "cloudflared-watchdog.ps1" }
    $choice = Read-Host "`nEnter selection [1-5]"
    switch ($choice) {
        "1" {
            $elevArgs = "-NoProfile -ExecutionPolicy Bypass -File `"$scriptToRun`" -CheckIntervalSeconds $CheckIntervalSeconds -FailureThreshold $FailureThreshold -RestartCooldownSeconds $RestartCooldownSeconds -MetricsTimeoutSeconds $MetricsTimeoutSeconds"
            if ($KeepAwakeOnBattery) { $elevArgs += " -KeepAwakeOnBattery" }
            if ($Once) { $elevArgs += " -Once" }
            Start-Process powershell.exe -ArgumentList $elevArgs -Verb RunAs
            exit 0
        }
        "2" {
            Start-Process powershell.exe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$scriptToRun`" -InstallTask" -Verb RunAs
            exit 0
        }
        "3" {
            Start-Process powershell.exe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$scriptToRun`" -GrantPermissions" -Verb RunAs
            exit 0
        }
        "4" {
            Write-Host "Starting watchdog in observation mode (monitoring only, will not restart)..." -ForegroundColor Yellow
        }
        default {
            exit 1
        }
    }
}

if (-not $Once) {
    if (-not (Enter-WatchdogSingleInstance)) {
        Write-WatchdogLog "Another Cloudflared Watchdog instance is already running. Exiting duplicate instance (PID $PID)." "WARNING"
        exit 0
    }
}

$hostPowerPolicyApplied = $false
if ($KeepAwakeOnBattery -and -not $Once -and (Test-IsAdministrator)) {
    Set-WatchdogPowerPolicy -KeepAwakeOnBattery
    $hostPowerPolicyApplied = $true
}

$powerReqActive = Assert-WatchdogPowerRequests
$initialPower = Get-HostPowerStatus
$powerDesc = if ($initialPower) {
    if ($initialPower.IsAC) { "AC Online ($($initialPower.BatteryLifePercent)%)" } else { "Battery/DC ($($initialPower.BatteryLifePercent)%)" }
} else { "Unknown" }

$powerReqSummary = if ($powerReqActive) {
    if ($KeepAwakeOnBattery) { "DisplayRequired + SystemRequired + ExecutionRequired active" } else { "SystemRequired + ExecutionRequired active" }
} else {
    if ($KeepAwakeOnBattery) { "SetThreadExecutionState (Display + System) fallback" } else { "SetThreadExecutionState fallback" }
}

Write-WatchdogLog "============================================"
Write-WatchdogLog "Campus Nexus Cloudflared Watchdog started (PID: $PID)."
Write-WatchdogLog "Monitoring service : $ServiceName"
Write-WatchdogLog "Metrics endpoint   : $MetricsUrl"
Write-WatchdogLog "Check interval     : $CheckIntervalSeconds seconds"
Write-WatchdogLog "Failure threshold  : $FailureThreshold consecutive checks (~$($CheckIntervalSeconds * $FailureThreshold)s)"
Write-WatchdogLog "Restart cooldown   : $RestartCooldownSeconds seconds"
Write-WatchdogLog "Power requests     : $powerReqSummary"
if ($KeepAwakeOnBattery) {
    Write-WatchdogLog "KeepAwake mode     : Enabled ($(if ($hostPowerPolicyApplied) { 'Host AC/DC sleep & standby disconnect disabled' } else { 'Session power requests active; run elevated to also update powercfg' }))"
}
Write-WatchdogLog "Host power source  : $powerDesc"
Write-WatchdogLog "Log file           : $LogFile"
Write-WatchdogLog "============================================"

$ConsecutiveFailures = 0
$ConsecutiveStoppedFailures = 0
$LastRestart = [datetime]::MinValue
# Record the polling sleep independently of connection checks and repair work.
function Wait-WatchdogPoll {
    $BeforePoll = Get-Date
    Start-Sleep -Seconds $CheckIntervalSeconds
    $script:PollGapSeconds = ((Get-Date) - $BeforePoll).TotalSeconds
}
$PollGapSeconds = 0
$LastACLine = if ($initialPower) { $initialPower.ACLineStatus } else { -1 }

try {
    while ($true) {
        try {
            $WasSuspended = ($PollGapSeconds -gt [math]::Max($CheckIntervalSeconds * 3, 45))

            $CurrentPower = Get-HostPowerStatus
            $CurrentACLine = if ($CurrentPower) { $CurrentPower.ACLineStatus } else { -1 }
            $ACRestored = ($LastACLine -eq 0 -and $CurrentACLine -eq 1)
            $ACLost = ($LastACLine -eq 1 -and $CurrentACLine -eq 0)

            if ($ACLost) {
                Write-WatchdogLog "Host power switched to battery (DC, $($CurrentPower.BatteryLifePercent)%). Re-asserting power requests." "WARNING"
                [void](Assert-WatchdogPowerRequests)
            }
            elseif ($ACRestored) {
                Write-WatchdogLog "AC power restored ($($CurrentPower.BatteryLifePercent)%). Refreshing power requests and resetting recovery cooldown." "INFO"
                [void](Assert-WatchdogPowerRequests)
                $LastRestart = [datetime]::MinValue
                $ConsecutiveStoppedFailures = 0
                $ConsecutiveFailures = 0
            }
            elseif ($WasSuspended) {
                $RoundedGap = [math]::Round($PollGapSeconds)
                Write-WatchdogLog "Detected sleep/standby suspension gap (${RoundedGap}s). Refreshing power requests and triggering immediate check." "WARNING"
                [void](Assert-WatchdogPowerRequests)
                $LastRestart = [datetime]::MinValue
                $ConsecutiveStoppedFailures = 0
                $ConsecutiveFailures = 0
            }
            else {
                [void](Assert-WatchdogPowerRequests)
            }

            if ($CurrentACLine -ne -1) {
                $LastACLine = $CurrentACLine
            }

            # 1. Verify Windows Service State
            $Service = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue

            if ($null -eq $Service) {
                Write-WatchdogLog "Service '$ServiceName' not found on this system." "ERROR"
                if ($Once) { break }
                Wait-WatchdogPoll
                continue
            }

            if ($Service.Status -ne "Running") {
                $ConsecutiveFailures = 0
                $Elapsed = ((Get-Date) - $LastRestart).TotalSeconds

                if ($Elapsed -lt $RestartCooldownSeconds) {
                    $Remaining = [math]::Ceiling($RestartCooldownSeconds - $Elapsed)
                    Write-WatchdogLog "Cloudflared service is $($Service.Status) ($ConsecutiveStoppedFailures consecutive failures). Cooldown active: ${Remaining}s remaining." "WARNING"
                }
                else {
                    Write-WatchdogLog "Cloudflared service is $($Service.Status). Requesting recovery after cooldown check." "ERROR"
                    $LastRestart = Get-Date
                    $recovered = Repair-Tunnel
                    if ($recovered) {
                        $ConsecutiveStoppedFailures = 0
                    }
                    else {
                        $ConsecutiveStoppedFailures++
                    }
                }

                if ($Once) { break }
                Wait-WatchdogPoll
                continue
            }

            $ConsecutiveStoppedFailures = 0

            # 2. Check Active Tunnel Connections
            $Tunnel = Get-TunnelConnections

            if ($null -eq $Tunnel) {
                Write-WatchdogLog "Unable to determine tunnel connection count. No blind restart triggered." "WARNING"
                $ConsecutiveFailures = 0
                if ($Once) { break }
                Wait-WatchdogPoll
                continue
            }

            $ConnectionCount = $Tunnel.Count

            if ($ConnectionCount -gt 0) {
                Write-WatchdogLog "Tunnel healthy: $ConnectionCount active connections (source: $($Tunnel.Source))." "INFO"
                $ConsecutiveFailures = 0
            }
            else {
                $ConsecutiveFailures++
                Write-WatchdogLog "NO ACTIVE TUNNEL CONNECTIONS. Failure $ConsecutiveFailures/$FailureThreshold." "WARNING"

                if ($ConsecutiveFailures -ge $FailureThreshold) {
                    $Elapsed = ((Get-Date) - $LastRestart).TotalSeconds

                    if ($Elapsed -ge $RestartCooldownSeconds) {
                        Write-WatchdogLog "Connection loss confirmed ($FailureThreshold consecutive failures). Initiating service recovery." "ERROR"
                        $LastRestart = Get-Date
                        [void](Repair-Tunnel)
                    }
                    else {
                        $Remaining = [math]::Ceiling($RestartCooldownSeconds - $Elapsed)
                        Write-WatchdogLog "Restart cooldown active. $Remaining seconds remaining before next restart attempt." "WARNING"
                    }

                    $ConsecutiveFailures = 0
                }
            }
        }
        catch {
            Write-WatchdogLog "Monitoring loop exception: $_" "ERROR"
        }

        if ($Once) {
            break
        }

        Wait-WatchdogPoll
    }
}
finally {
    Clear-WatchdogPowerRequests
    if (-not $Once) {
        Exit-WatchdogSingleInstance
    }
}
