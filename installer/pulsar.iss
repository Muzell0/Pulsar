; Pulsar-Setup.exe: a normal Windows installer for Pulsar (same pattern as Parallax).
; Build it with installer\build.ps1 (needs Inno Setup 6). Output: dist\Pulsar-Setup.exe
;
; What it does: asks where to install (default %LOCALAPPDATA%\Programs\Pulsar, no admin needed),
; copies Pulsar (built with PyInstaller into dist\Pulsar, so no Python or Git needed), adds a Start
; menu entry and (optional) desktop and start-with-Windows shortcuts, and registers an uninstaller
; in Settings > Apps that asks before deleting your library and settings (%APPDATA%\Pulsar).
;
; Pulsar's own updater (pulsar/updater.py) runs this same setup silently:
;   Pulsar-Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART [/NOLAUNCH]
; and it reopens Pulsar afterwards unless /NOLAUNCH (Pulsar was quitting).

#ifndef AppVer
  #define AppVer "0.0.0"
#endif

[Setup]
; Same AppId as the 0.12.0 PulsarSetup.exe, so this installs over it.
AppId={{6F3A8C1E-2B7D-4E59-9A1C-5D2E8B4F7A30}
AppName=Pulsar
AppVersion={#AppVer}
AppVerName=Pulsar {#AppVer}
AppPublisher=Muzell0
AppPublisherURL=https://github.com/Muzell0/Pulsar
AppComments=One music app for YouTube Music, SoundCloud, Spotify and your own files
VersionInfoVersion={#AppVer}
DefaultDirName={userpf}\Pulsar
UsePreviousAppDir=yes
DirExistsWarning=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=Pulsar-Setup
SetupIconFile=..\pulsar\web\icons\pulsar.ico
UninstallDisplayIcon={app}\Pulsar.exe
UninstallDisplayName=Pulsar
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
; Pulsar keeps playing in the tray, so the setup closes it itself (StopPulsar below).
CloseApplications=no

[Messages]
WelcomeLabel2=This sets up Pulsar, your music player for YouTube Music, SoundCloud, your Spotify library and your own music files.%n%nEverything it needs comes with it: no Python, Git or admin rights. Your library and settings are kept in your user folder, so installing again or updating never touches them.%n%nWhen it's done you can delete this setup file.

[Tasks]
Name: "desktopicon"; Description: "Put a shortcut on the desktop"; GroupDescription: "Shortcuts:"
Name: "startup"; Description: "Start Pulsar with Windows (quietly, in the tray)"; GroupDescription: "Shortcuts:"; Flags: unchecked

[InstallDelete]
; files from the previous version that the new one no longer has
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Pulsar\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; Same names as install.bat's shortcuts, so those get replaced instead of doubled.
Name: "{userprograms}\Pulsar"; Filename: "{app}\Pulsar.exe"; WorkingDir: "{app}"; Comment: "Pulsar music player"
Name: "{userdesktop}\Pulsar"; Filename: "{app}\Pulsar.exe"; WorkingDir: "{app}"; Comment: "Pulsar music player"; Tasks: desktopicon
Name: "{userstartup}\Pulsar"; Filename: "{app}\Pulsar.exe"; Parameters: "--tray"; WorkingDir: "{app}"; Comment: "Pulsar music player"; Tasks: startup

[Registry]
; "Open with > Pulsar" on music files, and a place in Windows' Default apps. It never takes a file type over by itself.
Root: HKCU; Subkey: "Software\Classes\Pulsar.Music"; ValueType: string; ValueData: "Music"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Pulsar.Music\DefaultIcon"; ValueType: string; ValueData: "{app}\Pulsar.exe,0"
Root: HKCU; Subkey: "Software\Classes\Pulsar.Music\shell\open\command"; ValueType: string; ValueData: """{app}\Pulsar.exe"" ""%1"""
Root: HKCU; Subkey: "Software\Pulsar\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "Pulsar"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Pulsar\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Pulsar music player"
Root: HKCU; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "Pulsar"; ValueData: "Software\Pulsar\Capabilities"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\.mp3\OpenWithProgids"; ValueType: string; ValueName: "Pulsar.Music"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Pulsar\Capabilities\FileAssociations"; ValueType: string; ValueName: ".mp3"; ValueData: "Pulsar.Music"
Root: HKCU; Subkey: "Software\Classes\.flac\OpenWithProgids"; ValueType: string; ValueName: "Pulsar.Music"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Pulsar\Capabilities\FileAssociations"; ValueType: string; ValueName: ".flac"; ValueData: "Pulsar.Music"
Root: HKCU; Subkey: "Software\Classes\.m4a\OpenWithProgids"; ValueType: string; ValueName: "Pulsar.Music"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Pulsar\Capabilities\FileAssociations"; ValueType: string; ValueName: ".m4a"; ValueData: "Pulsar.Music"
Root: HKCU; Subkey: "Software\Classes\.aac\OpenWithProgids"; ValueType: string; ValueName: "Pulsar.Music"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Pulsar\Capabilities\FileAssociations"; ValueType: string; ValueName: ".aac"; ValueData: "Pulsar.Music"
Root: HKCU; Subkey: "Software\Classes\.ogg\OpenWithProgids"; ValueType: string; ValueName: "Pulsar.Music"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Pulsar\Capabilities\FileAssociations"; ValueType: string; ValueName: ".ogg"; ValueData: "Pulsar.Music"
Root: HKCU; Subkey: "Software\Classes\.opus\OpenWithProgids"; ValueType: string; ValueName: "Pulsar.Music"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Pulsar\Capabilities\FileAssociations"; ValueType: string; ValueName: ".opus"; ValueData: "Pulsar.Music"
Root: HKCU; Subkey: "Software\Classes\.wav\OpenWithProgids"; ValueType: string; ValueName: "Pulsar.Music"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Pulsar\Capabilities\FileAssociations"; ValueType: string; ValueName: ".wav"; ValueData: "Pulsar.Music"
Root: HKCU; Subkey: "Software\Classes\.m4b\OpenWithProgids"; ValueType: string; ValueName: "Pulsar.Music"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Pulsar\Capabilities\FileAssociations"; ValueType: string; ValueName: ".m4b"; ValueData: "Pulsar.Music"

[Run]
Filename: "{app}\Pulsar.exe"; WorkingDir: "{app}"; Description: "Open Pulsar now"; Flags: postinstall nowait skipifsilent
; after a silent update from inside Pulsar, open the new version (unless Pulsar was quitting: /NOLAUNCH)
Filename: "{app}\Pulsar.exe"; WorkingDir: "{app}"; Flags: nowait; Check: ReopenAfterUpdate

[UninstallDelete]
; Only ever a folder that was empty or already Pulsar (checked on the folder page).
Type: filesandordirs; Name: "{app}"
Type: files; Name: "{userstartup}\Pulsar.lnk"

[Code]
function ReopenAfterUpdate: Boolean;
begin
  Result := WizardSilent and (Pos('/NOLAUNCH', Uppercase(GetCmdTail)) = 0);
end;

function IsPulsarOrEmpty(Dir: String): Boolean;
var
  F: TFindRec;
begin
  Result := True;
  if not DirExists(Dir) then exit;
  if FileExists(AddBackslash(Dir) + 'Pulsar.exe') then exit;
  if FindFirst(AddBackslash(Dir) + '*', F) then
  try
    repeat
      if (F.Name <> '.') and (F.Name <> '..') then begin
        Result := False;
        exit;
      end;
    until not FindNext(F);
  finally
    FindClose(F);
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = wpSelectDir) and not IsPulsarOrEmpty(WizardDirValue) then begin
    MsgBox('That folder already has other things in it. Pick an empty folder, or the folder Pulsar is already in.',
      mbError, MB_OK);
    Result := False;
  end;
end;

{ Pulsar keeps running in the tray, so close the copy in this folder before changing it. Only
  Pulsar.exe in that folder is matched, never this setup or another copy of Pulsar. }
procedure StopPulsar(Dir: String);
var
  Code: Integer;
begin
  Exec('powershell.exe', '-NoProfile -NonInteractive -Command "$exe=''' + AddBackslash(Dir) + 'Pulsar.exe''; ' +
    'Get-Process Pulsar -ErrorAction SilentlyContinue | Where-Object { $_.Path -ieq $exe } ' +
    '| Stop-Process -Force -ErrorAction SilentlyContinue; Start-Sleep -Milliseconds 500"',
    '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopPulsar(ExpandConstant('{app}'));
  Result := '';
end;

function InitializeUninstall(): Boolean;
begin
  StopPulsar(ExpandConstant('{app}'));
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Data: String;
begin
  if CurUninstallStep = usPostUninstall then begin
    Data := ExpandConstant('{userappdata}\Pulsar');
    if DirExists(Data) and not UninstallSilent then
      if MsgBox('Also delete Pulsar''s saved data?' + #13#10 + Data + #13#10#13#10 +
          'That''s your library, playlists, downloaded songs, sign-ins and settings. ' +
          'Keep it if you might install Pulsar again. Your own music folders are never touched.',
          mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(Data, True, True, True);
  end;
end;
