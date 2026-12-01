param([switch]$Uninstall)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

# TAPING always lives in one fixed folder, C:\taping, and that folder is put on the
# user PATH, so typing `taping` works in every new cmd / PowerShell window.
# Where install.ps1 itself was saved does not matter.
$PreferredDir = 'C:\taping'
# Only used when C:\taping cannot be created (locked-down PCs). Older installers used it too.
$FallbackDir = Join-Path $env:LOCALAPPDATA 'Programs\taping'
$EnvironmentKey = 'Environment'   # HKCU registry key that stores the user PATH
$PackageFiles = @('taping.exe', 'README.md', 'README.txt', 'LICENSE', 'NOTICE')

$ReleaseUrl = 'https://github.com/HilaliAhmer/taping/releases/latest/download/'
$ZipUrl = $ReleaseUrl + 'taping-windows-x64.zip'
$HashUrl = $ReleaseUrl + 'SHA256SUMS'
$TempDir = Join-Path $env:TEMP ('taping-install-' + [guid]::NewGuid().ToString('N'))
$TempZip = Join-Path $TempDir 'taping-windows-x64.zip'
$TempHashes = Join-Path $TempDir 'SHA256SUMS'
$ExtractDir = Join-Path $TempDir 'extract'
$Failure = $null
$Installed = $false

# ---- PATH helpers -----------------------------------------------------------
# The user PATH is edited in the registry directly. [Environment]::SetEnvironmentVariable
# would turn entries such as %USERPROFILE%\bin into fixed text and could break other tools.

function Get-UserPath {
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey($EnvironmentKey)
    if (-not $key) { return '' }
    try {
        return [string]$key.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
    }
    finally { $key.Close() }
}

function ConvertTo-PathKey([string]$Entry) {
    return [Environment]::ExpandEnvironmentVariables($Entry.Trim().Trim('"')).TrimEnd('\').ToLowerInvariant()
}

function Send-EnvironmentChange {
    # Tell Windows the environment changed, so newly opened windows pick up the new PATH.
    try {
        if (-not ('TapingNative.Win32' -as [type])) {
            Add-Type -Namespace TapingNative -Name Win32 -MemberDefinition (
                '[DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Auto)] ' +
                'public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint Msg, UIntPtr wParam, ' +
                'string lParam, uint fuFlags, uint uTimeout, out UIntPtr lpdwResult);')
        }
        $result = [UIntPtr]::Zero
        [void][TapingNative.Win32]::SendMessageTimeout([IntPtr]0xffff, 0x001A, [UIntPtr]::Zero, 'Environment', 2, 5000, [ref]$result)
    }
    catch { }
}

# Puts $Add first on the user PATH (once, whatever its spelling) and drops $Remove entries.
function Update-UserPath([string]$Add, [string[]]$Remove) {
    $raw = Get-UserPath
    $dropKeys = @($Remove | Where-Object { $_ } | ForEach-Object { ConvertTo-PathKey $_ })
    if ($Add) { $dropKeys += ConvertTo-PathKey $Add }
    $kept = @($raw -split ';' | Where-Object { $_.Trim() -and ($dropKeys -notcontains (ConvertTo-PathKey $_)) })
    if ($Add) { $entries = @($Add) + $kept } else { $entries = $kept }
    $new = $entries -join ';'
    if ($new -ne $raw) {
        $key = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey($EnvironmentKey)
        try { $key.SetValue('Path', $new, [Microsoft.Win32.RegistryValueKind]::ExpandString) }
        finally { $key.Close() }
        Send-EnvironmentChange
    }
}

# First taping.exe that a NEW window would run (Windows searches the system PATH first, then the user PATH).
function Find-FirstTaping {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $all = [Environment]::ExpandEnvironmentVariables($machine + ';' + (Get-UserPath))
    foreach ($dir in ($all -split ';')) {
        $dir = $dir.Trim().Trim('"')
        if (-not $dir) { continue }
        try {
            $candidate = Join-Path $dir 'taping.exe'
            if (Test-Path -LiteralPath $candidate) { return $candidate }
        }
        catch { }
    }
    return $null
}

function Remove-PackageFiles([string]$Dir) {
    foreach ($name in $PackageFiles) {
        Remove-Item -LiteralPath (Join-Path $Dir $name) -Force -ErrorAction SilentlyContinue
    }
    if ((Test-Path -LiteralPath $Dir) -and (@(Get-ChildItem -LiteralPath $Dir -Force).Count -eq 0)) {
        Remove-Item -LiteralPath $Dir -Force -ErrorAction SilentlyContinue
    }
}

function Resolve-InstallDir {
    try {
        New-Item -ItemType Directory -Path $PreferredDir -Force | Out-Null
        $probe = Join-Path $PreferredDir '.taping-write-test'
        Set-Content -LiteralPath $probe -Value 'x'
        Remove-Item -LiteralPath $probe -Force
        return $PreferredDir
    }
    catch {
        Write-Host "Could not use $PreferredDir ($($_.Exception.Message))" -ForegroundColor Yellow
        Write-Host "Installing for the current user in $FallbackDir instead." -ForegroundColor Yellow
        New-Item -ItemType Directory -Path $FallbackDir -Force | Out-Null
        return $FallbackDir
    }
}

# ---- Uninstall --------------------------------------------------------------

if ($Uninstall) {
    foreach ($dir in @($PreferredDir, $FallbackDir)) {
        if (-not (Test-Path -LiteralPath $dir)) { continue }
        Remove-PackageFiles $dir
        if (Test-Path -LiteralPath $dir) {
            Write-Host "$dir still contains other files (for example install.ps1). Delete the folder yourself if you no longer need it." -ForegroundColor Yellow
        }
    }
    Update-UserPath -Add $null -Remove @($PreferredDir, $FallbackDir)
    Write-Host 'TAPING was removed and its PATH entry was deleted. Open a new window for the change to apply.' -ForegroundColor Green
    exit 0
}

# ---- Install / update -------------------------------------------------------

Write-Host 'TAPING installer - verifying release files before installation...'

try {
    # Keep other already enabled security protocols; add TLS 1.2.
    [Net.ServicePointManager]::SecurityProtocol = (
        [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    )
    New-Item -ItemType Directory $TempDir -Force | Out-Null
    New-Item -ItemType Directory $ExtractDir -Force | Out-Null

    try {
        Invoke-WebRequest -Uri $ZipUrl -OutFile $TempZip -UseBasicParsing
        Invoke-WebRequest -Uri $HashUrl -OutFile $TempHashes -UseBasicParsing
    }
    catch {
        throw ("Could not download TAPING from GitHub.`n" +
            "Reason: $($_.Exception.Message)`n" +
            "A 'connection closed', 'reset' or 'SSL' error usually means your network or firewall blocks`n" +
            "release-assets.githubusercontent.com. Ask your IT team to allow it (HTTPS, port 443) or try another network.")
    }

    $Expected = $null
    foreach ($line in (Get-Content $TempHashes)) {
        if ($line -match '^([A-Fa-f0-9]{64})\s+\*?taping-windows-x64\.zip\s*$') {
            $Expected = $Matches[1].ToLowerInvariant()
            break
        }
    }
    if (-not $Expected) { throw 'SHA256SUMS is missing the expected ZIP checksum.' }

    $Actual = (Get-FileHash -Path $TempZip -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($Actual -ne $Expected) { throw 'SHA-256 checksum mismatch. Installation cancelled.' }
    Write-Host 'Archive SHA-256 verified.' -ForegroundColor Green

    Expand-Archive -Path $TempZip -DestinationPath $ExtractDir -Force
    $SourceDir = Join-Path $ExtractDir 'taping'
    if (-not (Test-Path $SourceDir)) { throw 'Invalid ZIP: taping folder missing.' }
    if (-not (Test-Path (Join-Path $SourceDir 'taping.exe'))) {
        throw 'Invalid ZIP: taping.exe missing.'
    }

    $InstallDir = Resolve-InstallDir
    try {
        Copy-Item (Join-Path $SourceDir '*') $InstallDir -Recurse -Force
    }
    catch {
        throw ("Could not copy the files into $InstallDir.`n" +
            "If taping is still running (for example 'taping 8.8.8.8 -t'), close it and run the installer again.`n" +
            "Details: $($_.Exception.Message)")
    }
    $AppPath = (Resolve-Path -LiteralPath $InstallDir).Path.TrimEnd('\')

    # The other known TAPING folder is obsolete now: remove its PATH entry and its files.
    $OtherDirs = @($PreferredDir, $FallbackDir) | Where-Object {
        (ConvertTo-PathKey $_) -ne (ConvertTo-PathKey $AppPath)
    }
    Update-UserPath -Add $AppPath -Remove @($OtherDirs)
    foreach ($other in $OtherDirs) {
        # Not Join-Path: it throws when the drive (for example C:) does not exist on this PC.
        if (Test-Path -LiteralPath ([IO.Path]::Combine($other, 'taping.exe'))) {
            Remove-PackageFiles $other
            Write-Host "Removed the old copy in $other" -ForegroundColor Cyan
        }
    }

    $present = @((Get-UserPath) -split ';' | Where-Object { $_.Trim() -and ((ConvertTo-PathKey $_) -eq (ConvertTo-PathKey $AppPath)) })
    if ($present.Count -ne 1) { throw 'Could not add TAPING to your user PATH.' }

    $Installed = $true
    Write-Host "Installed to $AppPath" -ForegroundColor Green
    Write-Host 'Added to your user PATH. Open a NEW cmd or PowerShell window and run: taping about' -ForegroundColor Green
    Write-Host '(Windows that were already open do not see the new PATH.)'

    $first = Find-FirstTaping
    if ($first -and ((ConvertTo-PathKey (Split-Path -Parent $first)) -ne (ConvertTo-PathKey $AppPath))) {
        Write-Host ''
        Write-Host "Warning: another taping.exe comes first on your PATH: $first" -ForegroundColor Yellow
        Write-Host 'New windows will run that one. Delete it or remove its folder from the PATH (check with: where.exe taping).' -ForegroundColor Yellow
    }

    & (Join-Path $AppPath 'taping.exe') about
    if ($LASTEXITCODE -ne 0) { throw 'Installed executable failed smoke test.' }
}
catch {
    $Failure = $_.Exception.Message
}
finally {
    Remove-Item $TempDir -Recurse -Force -ErrorAction SilentlyContinue
}

if ($Failure) {
    Write-Host ''
    Write-Host 'TAPING installation failed.' -ForegroundColor Red
    Write-Host $Failure -ForegroundColor Yellow
    if (-not $Installed) {
        Write-Host ''
        Write-Host 'The installer stopped before it finished. Fix the problem above and run it again.'
    }
    exit 1
}
