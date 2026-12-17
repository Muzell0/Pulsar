; PulsarSetup.exe: installs Pulsar for this Windows user (no admin needed).
; Built by .github/workflows/release.yml after PyInstaller makes dist\Pulsar.
; Build by hand: set PULSAR_VERSION=0.12.0, then ISCC installer\pulsar.iss
;
; Updates run this same installer silently (pulsar/updater.py). Your library and
; settings live in %APPDATA%\Pulsar, outside the install folder, so installing,
; updating and uninstalling never touch them.

#define AppVersion GetEnv("PULSAR_VERSION")
#if AppVersion == ""
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F3A8C1E-2B7D-4E59-9A1C-5D2E8B4F7A30}
AppName=Pulsar
AppVersion={#AppVersion}
AppVerName=Pulsar {#AppVersion}
AppPublisher=Pulsar
AppPublisherURL=https://github.com/Muzell0/Pulsar
AppSupportURL=https://github.com/Muzell0/Pulsar/issues
VersionInfoVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\Pulsar
DisableDirPage=auto
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=PulsarSetup
SetupIconFile=..\pulsar\web\icons\pulsar.ico
UninstallDisplayIcon={app}\Pulsar.exe
UninstallDisplayName=Pulsar
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; An update closes Pulsar first; this is the safety net if it's still running.
CloseApplications=force
RestartApplications=no

[Tasks]
Name: desktopicon; Description: "Put Pulsar on the desktop"; GroupDescription: "Shortcuts:"

[InstallDelete]
; files from the previous version that the new one no longer has
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Pulsar\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; same name as install.bat's shortcuts, so those get replaced instead of doubled
Name: "{userprograms}\Pulsar"; Filename: "{app}\Pulsar.exe"; Comment: "Pulsar music player"
Name: "{userdesktop}\Pulsar"; Filename: "{app}\Pulsar.exe"; Comment: "Pulsar music player"; Tasks: desktopicon

[Run]
Filename: "{app}\Pulsar.exe"; Description: "Open Pulsar"; Flags: nowait postinstall skipifsilent
; after a silent update, open the new version (unless Pulsar was quitting: /NOLAUNCH)
Filename: "{app}\Pulsar.exe"; Flags: nowait; Check: ReopenAfterUpdate

[UninstallRun]
Filename: "{cmd}"; Parameters: "/c taskkill /im Pulsar.exe /f"; Flags: runhidden; RunOnceId: "StopPulsar"

[Code]
function ReopenAfterUpdate: Boolean;
begin
  Result := WizardSilent and (Pos('/NOLAUNCH', Uppercase(GetCmdTail)) = 0);
end;
