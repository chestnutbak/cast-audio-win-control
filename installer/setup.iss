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

[Code]
function IsStartupShortcutFor(const AppDir: String): Boolean;
var
  Shell, Shortcut: Variant;
  ShortcutPath: String;
begin
  Result := False;
  ShortcutPath := ExpandConstant('{userstartup}\Cast Audio Win Control.lnk');
  if FileExists(ShortcutPath) then begin
    Shell := CreateOleObject('WScript.Shell');
    Shortcut := Shell.CreateShortcut(ShortcutPath);
    Result := CompareText(Shortcut.TargetPath, AddBackslash(AppDir) + 'CastAudioWinControl.exe') = 0;
  end;
end;

function IsOurStartupShortcut: Boolean;
begin
  Result := IsStartupShortcutFor(ExpandConstant('{app}'));
end;

procedure InitializeWizard;
var
  PreviousDir: String;
begin
  if RegQueryStringValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{B0879D66-E257-4FD3-8589-D920A8B56D5F}_is1', 'InstallLocation', PreviousDir) and
     (Pos('/TASKS=', Uppercase(GetCmdTail)) = 0) and
     (Pos('/MERGETASKS=', Uppercase(GetCmdTail)) = 0) then begin
    if IsStartupShortcutFor(PreviousDir) then
      WizardSelectTasks('autostart')
    else
      WizardSelectTasks('!autostart');
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usUninstall) and IsOurStartupShortcut then
    if not DeleteFile(ExpandConstant('{userstartup}\Cast Audio Win Control.lnk')) then
      RaiseException('Could not remove the startup shortcut.');
end;
