param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^\d{1,5}[-.]\d{1,5}[-.]\d{1,5}([-.]\d{1,5})?$')]
    [string]$Version,
    [string]$Python,
    [string]$InnoCompiler = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not $Python) { $Python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe' }
$parts = $Version -split '[-.]'
if (@($parts | Where-Object { [int]$_ -gt 65535 }).Count -gt 0) {
    throw 'Each version component must be at most 65535.'
}
$fileParts = @($parts | ForEach-Object { [int]$_ })
if ($fileParts.Count -eq 3) { $fileParts += 0 }
$fileVersion = $fileParts -join '.'
if (-not (Test-Path -LiteralPath $Python)) { throw "Python not found: $Python" }
if (-not (Test-Path -LiteralPath $InnoCompiler)) { throw "Inno Setup compiler not found: $InnoCompiler" }

New-Item -ItemType Directory -Force -Path 'build' | Out-Null
& $Python -m PyInstaller --noconfirm --clean --windowed `
    --name CastAudioWinControl --specpath build `
    --collect-all pychromecast --collect-all pystray --collect-all zeroconf `
    --collect-all pycaw --recursive-copy-metadata pychromecast `
    --recursive-copy-metadata pycaw --recursive-copy-metadata pystray `
    --copy-metadata Pillow app.py
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }

& $InnoCompiler "/DAppVersion=$Version" "/DFileVersion=$fileVersion" 'installer\setup.iss'
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup compilation failed.' }
Write-Output "Installer created: $PSScriptRoot\installer-output\Cast-Audio-Win-Control-Setup-$Version.exe"
