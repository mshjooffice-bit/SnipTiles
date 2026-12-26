# Only on a disposable Windows runner with no existing SnipTiles installation.
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'Programs\SnipTiles'
$profileDir = Join-Path $env:LOCALAPPDATA 'SnipTiles'
$desktopLink = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'SnipTiles.lnk'
$startLink = Join-Path ([Environment]::GetFolderPath('Programs')) 'SnipTiles.lnk'
foreach ($path in @($root, $profileDir, $desktopLink, $startLink)) {
    if (Test-Path -LiteralPath $path) { throw "Expected clean runner: $path" }
}
function Invoke-Installer([string]$File) {
    $proc = Start-Process -FilePath $File -ArgumentList '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART' -Wait -PassThru
    if ($proc.ExitCode -ne 0) { throw "Installer failed: $($proc.ExitCode)" }
}
$setup = Join-Path $PSScriptRoot 'out\SnipTiles-Setup.exe'
Invoke-Installer $setup
$layout = Join-Path $profileDir 'layout.json'
New-Item -ItemType Directory -Path $profileDir -Force | Out-Null
Set-Content -LiteralPath $layout -Value 'preserve-me'
Invoke-Installer $setup
$wsh = New-Object -ComObject WScript.Shell
foreach ($file in @($desktopLink, $startLink)) {
    if (-not (Test-Path -LiteralPath $file)) { throw "Missing shortcut: $file" }
    $link = $wsh.CreateShortcut($file)
    if ($link.TargetPath -ne "$root\.windows\pythonw.exe" -or
        $link.WorkingDirectory -ne $root -or $link.Arguments -ne '-B -X utf8 -m sniptiles') {
        throw "Unexpected shortcut: $file"
    }
}
Push-Location $env:TEMP
try {
    $python = Join-Path $root '.windows\python.exe'
    & $python -B -X utf8 -m sniptiles --version
    if ($LASTEXITCODE -ne 0) { throw 'Installed entry point failed' }
    & $python -B -c "import sniptiles.desktop, sniptiles.wincapture, sniptiles.wininput, aiortc, aiohttp, qrcode, ifaddr"
    if ($LASTEXITCODE -ne 0) { throw 'Installed runtime imports failed' }
    $proc = Start-Process -FilePath $link.TargetPath -ArgumentList $link.Arguments -WorkingDirectory $root -PassThru
    try {
        for ($i = 0; $i -lt 60; $i++) {
            Start-Sleep -Seconds 1
            $proc.Refresh()
            if ($proc.HasExited) { throw 'Editor exited early' }
            if ($proc.MainWindowHandle -ne 0 -and $proc.Responding -and $proc.MainWindowTitle -like '*SnipTiles*') { break }
        }
        if ($i -eq 60) { throw 'No responsive editor window' }
    } finally {
        if (-not $proc.HasExited) {
            $null = $proc.CloseMainWindow()
            if (-not $proc.WaitForExit(15000)) { $proc.Kill(); throw 'Editor did not close' }
        }
    }
} finally {
    Pop-Location
}
Invoke-Installer (Join-Path $root 'unins000.exe')
foreach ($file in @($desktopLink, $startLink, "$root\.windows\pythonw.exe")) {
    if (Test-Path -LiteralPath $file) { throw "Uninstall left behind $file" }
}
if ((Get-Content -LiteralPath $layout) -ne 'preserve-me') { throw 'Saved layout changed' }
