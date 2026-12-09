#ifndef AppVersion
  #error AppVersion must be supplied by build-installer.ps1
#endif
#ifndef FileVersion
  #error FileVersion must be supplied by build-installer.ps1
#endif

[Setup]
AppId={{B0879D66-E257-4FD3-8589-D920A8B56D5F}
AppName=Cast Audio Win Control
AppVersion={#AppVersion}
AppPublisher=chestnutbak
AppPublisherURL=https://github.com/chestnutbak/cast-audio-win-control
VersionInfoVersion={#FileVersion}
DefaultDirName={localappdata}\Programs\Cast Audio Win Control
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
LicenseFile=..\LICENSE
OutputDir=..\installer-output
OutputBaseFilename=Cast-Audio-Win-Control-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\CastAudioWinControl.exe

[Tasks]
Name: "autostart"; Description: "Start Cast Audio Win Control when I sign in to Windows"; Flags: checkedonce

[Files]
Source: "..\dist\CastAudioWinControl\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\Cast Audio Win Control"; Filename: "{app}\CastAudioWinControl.exe"
Name: "{userstartup}\Cast Audio Win Control"; Filename: "{app}\CastAudioWinControl.exe"; Parameters: "--minimized"; Tasks: autostart

[Run]
Filename: "{app}\CastAudioWinControl.exe"; Description: "Launch Cast Audio Win Control"; Flags: nowait postinstall skipifsilent unchecked
