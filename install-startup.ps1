$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
$app = Join-Path $PSScriptRoot 'app.py'
if (-not (Test-Path -LiteralPath $python) -or -not (Test-Path -LiteralPath $app)) {
    throw 'Run run.bat first to install the app dependencies.'
}

$startup = [Environment]::GetFolderPath('Startup')
$shortcutPath = Join-Path $startup 'Chromecast Volume.lnk'
$shell = New-Object -ComObject WScript.Shell
if (Test-Path -LiteralPath $shortcutPath) {
    $existing = $shell.CreateShortcut($shortcutPath)
    if ($existing.TargetPath -ne $python) {
        throw "A different shortcut already exists at $shortcutPath. It was not changed."
    }
}
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $python
$shortcut.Arguments = "`"$app`" --minimized"
$shortcut.WorkingDirectory = $PSScriptRoot
$shortcut.Description = 'Sync Windows volume to Chromecast'
$shortcut.Save()
Write-Output "Startup shortcut installed: $shortcutPath"
