# Installs the app for this Windows user. Run it again to repair the installation.
param([string]$Folder = (Join-Path $env:LOCALAPPDATA 'WickedlyOverlay'))
$ErrorActionPreference = 'Stop'
$repository = 'https://github.com/solo-evolutionis/wickedly-overlay.git'

function Install-Tool([string]$Command, [string]$Package) {
    if (Get-Command $Command -ErrorAction SilentlyContinue) { return }
    winget install --id $Package --exact --source winget
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
    if (-not (Get-Command $Command -ErrorAction SilentlyContinue)) { throw "$Command was not installed. Open a new PowerShell window and run this script again." }
}

Install-Tool 'git' 'Git.Git'
Install-Tool 'uv' 'astral-sh.uv'

$webview = 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
if (-not (Test-Path "HKLM:\SOFTWARE\WOW6432Node\$webview", "HKLM:\SOFTWARE\$webview", "HKCU:\SOFTWARE\$webview").Contains($true)) {
    winget install --id Microsoft.EdgeWebView2Runtime --exact --source winget
}

if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot 'start.pyw'))) {
    $Folder = $PSScriptRoot
} elseif (-not (Test-Path (Join-Path $Folder 'start.pyw'))) {
    git clone $repository $Folder
    if ($LASTEXITCODE -ne 0) { throw 'The app could not be downloaded. Check your internet connection and run this script again.' }
}

# The app brings its own Python, whatever the uv settings of this PC are.
$env:UV_PYTHON_PREFERENCE = 'managed'
$env:UV_PYTHON_DOWNLOADS = 'automatic'
uv sync --frozen --no-dev --project $Folder
if ($LASTEXITCODE -ne 0) { throw 'The packages of the app could not be installed.' }

$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Wickedly Overlay.lnk'))
$shortcut.TargetPath = Join-Path $Folder '.venv\Scripts\pythonw.exe'
$shortcut.Arguments = "`"$(Join-Path $Folder 'start.pyw')`""
$shortcut.WorkingDirectory = $Folder
$shortcut.IconLocation = Join-Path $Folder 'app\wicked_app\app.ico'
$shortcut.Save()

Write-Host "Ready. Start the app with 'Wickedly Overlay' on your desktop."
