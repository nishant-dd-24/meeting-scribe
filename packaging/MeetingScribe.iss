; Inno Setup script for MeetingScribe: a single-file, per-user installer (no UAC/admin prompt).
;
; CI compiles it with:
;   iscc /DMyAppVersion=1.0.0 /DSourceDir=<repo>\dist\MeetingScribe /DOutputDir=<repo>\Output packaging\MeetingScribe.iss
; SourceDir must contain MeetingScribe.exe, _internal\ and models\{small,medium,large-v3}.

#define MyAppName "MeetingScribe"
#define MyAppExeName "MeetingScribe.exe"
#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\MeetingScribe"
#endif
#ifndef OutputDir
  #define OutputDir "..\Output"
#endif

[Setup]
AppId={{9CE49F8C-3E1C-4028-9D02-218471E045DB}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppName}
VersionInfoVersion={#MyAppVersion}
; Per-user install: no admin rights, no UAC prompt.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\{#MyAppName}
DisableDirPage=yes
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
DisableReadyPage=yes
UsedUserAreasWarning=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; One self-contained MeetingScribe_Setup.exe (~2.7 GB, below the 4.2 GB no-spanning limit).
DiskSpanning=no
OutputDir={#OutputDir}
OutputBaseFilename=MeetingScribe_Setup
; lzma2/fast keeps CI fast; model weights are stored uncompressed (see [Files]) since
; quantized weights barely compress and would dominate build time.
Compression=lzma2/fast
SolidCompression=no
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=4
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
WizardStyle=modern
; Upgrades: close a running copy first (matches the app's single-instance mutex).
AppMutex=MeetingScribe.SingleInstance
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Excludes: "\models\*"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceDir}\models\*"; DestDir: "{app}\models"; Flags: ignoreversion recursesubdirs createallsubdirs nocompression

[InstallDelete]
; Clean out stale program files from an older version before copying the new ones.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Start {#MyAppName} now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{app}\crash.log"
Type: files; Name: "{app}\app.log"
Type: files; Name: "{app}\settings.json"
Type: dirifempty; Name: "{app}"
