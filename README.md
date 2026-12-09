# Cast Audio Win Control

Control an existing Chromecast Audio session using the normal Windows master
volume and mute controls. It runs in the Windows notification area and starts
at sign-in once startup has been enabled.

## Install

Download and run the Windows x64 installer from the
[releases page](https://github.com/chestnutbak/cast-audio-win-control/releases).
It includes Python and all dependencies; no separate Python installation or
administrator access is required. Starting at sign-in is enabled by default
and can be unchecked during installation.

The installer is not code-signed, so Windows SmartScreen may show a warning.
Release notes provide a SHA-256 checksum for verifying the download. Exit the
app using its tray menu before uninstalling it through Windows Settings.
Uninstall leaves the remembered device in `%APPDATA%\ChromecastVolume`.

If upgrading from the earlier source-based setup, exit the old app and remove
its **Chromecast Volume** shortcut from `shell:startup` before installing. This
avoids starting both copies at sign-in.

## Run from source

On Windows 10 or 11, install Python 3 with the Python launcher (`py`), then
double-click `run.bat`. The first run creates a local virtual environment and
downloads the dependencies. Subsequent runs work without installing again.
The PC and Chromecast must be on the same local network; allow local network
discovery through the Windows firewall if prompted.

To enable sign-in startup, run `install-startup.bat` once after `run.bat` has
installed the dependencies. Startup is registered only for the current Windows
user. The shortcut points to this folder, so reinstall it after moving the
project.

## Use

1. Launch the app from the Start menu or double-click its notification-area icon.
2. Wait for the scan, select a device, and choose **Connect**.
3. Use the Windows volume slider, keyboard volume keys, or mute control.
4. Minimize or close the window to keep it running in the notification area.
   Right-click the tray icon and choose **Exit** to stop it.

Use **Start when I sign in to Windows** in the window to turn automatic
startup on or off. This affects the current user's installed or source copy;
if you have both, configure each copy separately.

On future sign-ins the app starts hidden and reconnects to the last successfully
connected device, retrying every 30 seconds if needed. Choosing **Disconnect**
stops retries for the current run; the last device is still remembered for the
next sign-in. Scan also pauses automatic retries while you select a device.
Windows may place the icon behind the notification-area overflow arrow.

The icon has both colors and symbols: green check = connected, amber dots =
searching or retrying, gray dash = disconnected, red exclamation = error.
Hover for details, or double-click it to open the status window.

On connection, the Chromecast is immediately set to the current Windows
default output's volume and mute state. This also continues to change the
Windows output, so check the volume before connecting. If the Windows default
output changes, its volume and mute become the new source.

Sync is one-way: changes made directly on the Chromecast do not change
Windows. This app does not stream PC audio or create a Windows audio device;
it controls media already playing on the Chromecast. Volume and mute commands
do not start or stop playback. Some networks block multicast discovery; if no
devices appear, check that the PC and device can discover one another and
retry the scan. If the connection or an audio operation fails, the app shows
the error and retries the last connected device; use the status window to
choose another device. This is a per-user background app rather than a Windows
service, because Windows services cannot access the signed-in user's audio
session and notification area.

## Build the installer

On 64-bit Windows, install Python 3.13 and Inno Setup 6, then run:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
powershell -ExecutionPolicy Bypass -File .\build-installer.ps1 -Version 2026-12-09.1
```

The installer is written to `installer-output`. If Inno Setup is installed
elsewhere, pass its `ISCC.exe` path via `-InnoCompiler`. The release build is
unsigned; signing requires a trusted code-signing certificate.

## License

This project is licensed under the [GNU General Public License v3.0](LICENSE).
