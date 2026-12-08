; Inno Setup script for MeetingScribe: a small, per-user installer (no UAC/admin prompt) that
; downloads the offline speech models (~2.6 GB) from Hugging Face during installation.
;
; Build (CI does exactly this):
;   python scripts\gen_model_manifest.py          (writes packaging\generated\*.isi)
;   iscc /DMyAppVersion=1.1.0 /DSourceDir=<repo>\dist\MeetingScribe /DOutputDir=<repo>\Output packaging\MeetingScribe.iss
;
; How the models get installed:
;   1. PrepareToInstall downloads every model file into {tmp}, verifying each SHA-256
;      (interactive: download page with overall progress, speed, elapsed and time left;
;       silent: the same downloads without UI, progress written to the setup log).
;      Any failure stops Setup before anything is installed (exit code 7, clear message).
;   2. After the app files are installed (ssPostInstall) each model is moved into
;      {app}\models\<key>.new and then renamed to {app}\models\<key>, so a model folder
;      is either complete or absent.
;   Models already installed with matching hashes (re-install / upgrade) are not downloaded again.

#include "generated\models_defines.isi"

#define MyAppName "MeetingScribe"
#define MyAppExeName "MeetingScribe.exe"
#ifndef MyAppVersion
  #define MyAppVersion "1.1.0"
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
DisableWelcomePage=no
DisableReadyPage=yes
UsedUserAreasWarning=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#OutputDir}
OutputBaseFilename=MeetingScribe_Setup
Compression=lzma2
SolidCompression=yes
; The models are downloaded, not bundled, but they still need disk space.
ExtraDiskSpaceRequired={#ModelsTotalBytes}
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
WizardStyle=modern
SetupLogging=yes
; Upgrades: close a running copy first (matches the app's single-instance mutex).
AppMutex=MeetingScribe.SingleInstance
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
WelcomeLabel2=This will install [name/ver] on your computer.%n%nInternet is needed ONCE: setup will download about {#ModelsTotalGB} GB of offline speech models (this can take a while on a slow connection). Please stay connected until setup finishes.%n%nAfter that, MeetingScribe works completely offline - your meetings never leave this PC.

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Excludes: "\models\*"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Clean out stale program files from an older version before copying the new ones.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Start {#MyAppName} now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\models"
Type: files; Name: "{app}\crash.log"
Type: files; Name: "{app}\app.log"
Type: files; Name: "{app}\settings.json"
Type: dirifempty; Name: "{app}"

[Code]
function GetTickCount: DWord; external 'GetTickCount@kernel32.dll stdcall';

var
  // Model manifest (filled by RegisterModelFiles from the generated include).
  MKey, MName, MRel, MSha: array of String;
  MSize: array of Int64;
  MPending: array of Boolean;

  DownloadPage: TDownloadWizardPage;
  OverallLabel, StatsLabel: TNewStaticText;
  OverallBar: TNewProgressBar;

  // Progress statistics across all pending files.
  TotalPendingBytes, CurFileOffset, LastSampleBytes: Int64;
  CurFileName: String;
  CurFileIndex, PendingCount: Integer;
  StartTick, LastSampleTick, LastUiTick, LastLogTick: DWord;
  SpeedBps: Extended;

  ModelInstallError: String;

procedure AddModelFile(const Key, FileName, RelPath, Sha256: String; const Size: Int64);
var
  N: Integer;
begin
  N := GetArrayLength(MKey);
  SetArrayLength(MKey, N + 1);
  SetArrayLength(MName, N + 1);
  SetArrayLength(MRel, N + 1);
  SetArrayLength(MSha, N + 1);
  SetArrayLength(MSize, N + 1);
  SetArrayLength(MPending, N + 1);
  MKey[N] := Key;
  MName[N] := FileName;
  MRel[N] := RelPath;
  MSha[N] := Sha256;
  MSize[N] := Size;
  MPending[N] := True;
end;

#include "generated\models_files.isi"

// ---------------------------------------------------------------- helpers
function ModelsDir: String;
begin
  Result := ExpandConstant('{app}\models');
end;

function TmpName(const I: Integer): String;
begin
  Result := MKey[I] + '_' + MName[I];
end;

function ModelUrl(const I: Integer): String;
begin
  Result := '{#ModelBaseUrl}' + MRel[I];
end;

function FormatBytes(const Bytes: Int64): String;
var
  E: Extended;
begin
  E := Bytes;
  if E >= 1000000000.0 then
    Result := Format('%.2f GB', [E / 1000000000.0])
  else
    Result := Format('%.0f MB', [E / 1000000.0]);
end;

function Pad2(const N: Int64): String;
begin
  Result := IntToStr(N);
  if Length(Result) < 2 then
    Result := '0' + Result;
end;

function FormatDuration(const Seconds: Int64): String;
var
  T, H: Int64;
begin
  T := Seconds;
  if T < 0 then T := 0;
  H := T div 3600;
  if H > 0 then
    Result := IntToStr(H) + ':' + Pad2((T mod 3600) div 60) + ':' + Pad2(T mod 60)
  else
    Result := Pad2(T div 60) + ':' + Pad2(T mod 60);
end;

function FileMatches(const Path, Sha256: String): Boolean;
begin
  Result := False;
  if FileExists(Path) then
    try
      Result := CompareText(GetSHA256OfFile(Path), Sha256) = 0;
    except
      Result := False;
    end;
end;

// A model is downloaded again unless every one of its files is present with the right hash.
procedure MarkPendingFiles;
var
  I, J: Integer;
  KeyOk: Boolean;
begin
  for I := 0 to GetArrayLength(MKey) - 1 do begin
    KeyOk := True;
    for J := 0 to GetArrayLength(MKey) - 1 do
      if (MKey[J] = MKey[I]) and not FileMatches(ModelsDir + '\' + MKey[J] + '\' + MName[J], MSha[J]) then
        KeyOk := False;
    MPending[I] := not KeyOk;
    if KeyOk then
      Log('Model file already installed and verified, skipping: ' + TmpName(I));
  end;
end;

// ---------------------------------------------------------------- progress reporting
procedure ResetStats;
var
  I: Integer;
begin
  TotalPendingBytes := 0;
  PendingCount := 0;
  for I := 0 to GetArrayLength(MKey) - 1 do
    if MPending[I] then begin
      TotalPendingBytes := TotalPendingBytes + MSize[I];
      PendingCount := PendingCount + 1;
    end;
  CurFileName := '';
  CurFileIndex := 0;
  CurFileOffset := 0;
  LastSampleBytes := 0;
  SpeedBps := 0;
  StartTick := GetTickCount;
  LastSampleTick := StartTick;
  LastUiTick := 0;
  LastLogTick := StartTick;
end;

// Work out how many bytes of the pending set were finished before FileName started.
procedure TrackCurrentFile(const FileName: String);
var
  I, Ordinal: Integer;
  Offset: Int64;
begin
  if FileName = CurFileName then Exit;
  CurFileName := FileName;
  Offset := 0;
  Ordinal := 0;
  for I := 0 to GetArrayLength(MKey) - 1 do
    if MPending[I] then begin
      Ordinal := Ordinal + 1;
      if CompareText(TmpName(I), ExtractFileName(FileName)) = 0 then begin
        CurFileOffset := Offset;
        CurFileIndex := Ordinal;
        Exit;
      end;
      Offset := Offset + MSize[I];
    end;
end;

function OnDownloadProgress(const Url, FileName: String; const Progress, ProgressMax: Int64): Boolean;
var
  NowTick: DWord;
  Done, Remaining: Int64;
  ElapsedMs, SampleMs, Pct: Int64;
  Instant, Fraction: Extended;
  SpeedText, EtaText, OverallText, StatsText: String;
begin
  Result := True;
  if (DownloadPage <> nil) and DownloadPage.AbortedByUser then begin
    Result := False;
    Exit;
  end;

  TrackCurrentFile(FileName);
  Done := CurFileOffset + Progress;
  if Done > TotalPendingBytes then Done := TotalPendingBytes;
  NowTick := GetTickCount;
  ElapsedMs := NowTick - StartTick;

  // Smoothed speed from ~1 second samples.
  SampleMs := NowTick - LastSampleTick;
  if SampleMs >= 1000 then begin
    Instant := (Done - LastSampleBytes) * 1000.0 / SampleMs;
    if Instant < 0 then Instant := 0;
    if SpeedBps <= 0 then
      SpeedBps := Instant
    else
      SpeedBps := 0.7 * SpeedBps + 0.3 * Instant;
    LastSampleTick := NowTick;
    LastSampleBytes := Done;
  end;

  Remaining := TotalPendingBytes - Done;
  if SpeedBps > 1 then begin
    SpeedText := Format('%.1f MB/s', [SpeedBps / 1000000.0]);
    EtaText := 'about ' + FormatDuration(Round(Remaining / SpeedBps));
  end else begin
    SpeedText := 'measuring...';
    EtaText := 'calculating...';
  end;

  if TotalPendingBytes > 0 then
    Fraction := Done * 1.0 / TotalPendingBytes
  else
    Fraction := 1.0;
  Pct := Round(Fraction * 100);
  OverallText := 'Overall: ' + FormatBytes(Done) + ' of ' + FormatBytes(TotalPendingBytes) +
    ' (' + IntToStr(Pct) + '%)  -  file ' + IntToStr(CurFileIndex) + ' of ' + IntToStr(PendingCount);
  StatsText := 'Speed: ' + SpeedText + '      Elapsed: ' + FormatDuration(ElapsedMs div 1000) +
    '      Time left: ' + EtaText;

  if not WizardSilent then begin
    if (LastUiTick = 0) or (NowTick - LastUiTick >= 250) or (Progress = ProgressMax) then begin
      OverallLabel.Caption := OverallText;
      StatsLabel.Caption := StatsText;
      OverallBar.Position := Round(Fraction * 1000);
      LastUiTick := NowTick;
    end;
  end else if (NowTick - LastLogTick >= 5000) or (Progress = ProgressMax) then begin
    Log('[' + ExtractFileName(FileName) + '] ' + OverallText + ' | ' + StatsText);
    LastLogTick := NowTick;
  end;
end;

// ---------------------------------------------------------------- wizard
procedure InitializeWizard;
var
  Top: Integer;
begin
  RegisterModelFiles;

  DownloadPage := CreateDownloadPage(
    'Downloading offline speech models',
    'About {#ModelsTotalGB} GB, one time only. Internet is needed only for this step; afterwards MeetingScribe works completely offline.',
    @OnDownloadProgress);
  DownloadPage.ShowBaseNameInsteadOfUrl := True;

  // Our own overall progress, speed, elapsed and remaining time, below the built-in
  // per-file label, progress bar and Stop button.
  Top := ScaleY(110);
  OverallLabel := TNewStaticText.Create(DownloadPage);
  OverallLabel.Parent := DownloadPage.Surface;
  OverallLabel.AutoSize := False;
  OverallLabel.Top := Top;
  OverallLabel.Width := DownloadPage.SurfaceWidth;
  OverallLabel.Height := ScaleY(16);
  OverallLabel.Caption := 'Connecting to the download server...';

  OverallBar := TNewProgressBar.Create(DownloadPage);
  OverallBar.Parent := DownloadPage.Surface;
  OverallBar.Top := Top + ScaleY(20);
  OverallBar.Width := DownloadPage.SurfaceWidth;
  OverallBar.Height := ScaleY(21);
  OverallBar.Min := 0;
  OverallBar.Max := 1000;
  OverallBar.Position := 0;

  StatsLabel := TNewStaticText.Create(DownloadPage);
  StatsLabel.Parent := DownloadPage.Surface;
  StatsLabel.AutoSize := False;
  StatsLabel.Top := Top + ScaleY(48);
  StatsLabel.Width := DownloadPage.SurfaceWidth;
  StatsLabel.Height := ScaleY(16);
  StatsLabel.Caption := 'Speed: measuring...      Elapsed: 00:00      Time left: calculating...';
end;

function DownloadFailedMessage(const Detail: String): String;
begin
  Result := 'MeetingScribe could not download its offline speech models.' + #13#10#13#10 +
    'Problem: ' + Detail + #13#10#13#10 +
    'Please check your internet connection and run setup again. ' +
    'Internet is only needed during setup; MeetingScribe itself works offline.';
end;

function DownloadWithPage: String;
var
  I: Integer;
begin
  Result := '';
  DownloadPage.Clear;
  for I := 0 to GetArrayLength(MKey) - 1 do
    if MPending[I] then
      DownloadPage.Add(ModelUrl(I), TmpName(I), MSha[I]);
  ResetStats;
  DownloadPage.Show;
  try
    try
      DownloadPage.Download;
    except
      if DownloadPage.AbortedByUser then
        Result := 'The download of the speech models was cancelled. MeetingScribe needs them to work - please run setup again when you have a good internet connection.'
      else
        Result := DownloadFailedMessage(ExtractFileName(CurFileName) + ': ' + GetExceptionMessage);
    end;
  finally
    DownloadPage.Hide;
  end;
end;

function DownloadSilently: String;
var
  I: Integer;
begin
  Result := '';
  ResetStats;
  for I := 0 to GetArrayLength(MKey) - 1 do
    if MPending[I] then begin
      Log('Downloading ' + TmpName(I) + ' (' + FormatBytes(MSize[I]) + ') from ' + ModelUrl(I));
      try
        DownloadTemporaryFile(ModelUrl(I), TmpName(I), MSha[I], @OnDownloadProgress);
      except
        Result := DownloadFailedMessage(TmpName(I) + ': ' + GetExceptionMessage);
        Exit;
      end;
    end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  I: Integer;
  Any: Boolean;
begin
  if GetArrayLength(MKey) = 0 then
    RegisterModelFiles;
  MarkPendingFiles;
  Any := False;
  for I := 0 to GetArrayLength(MKey) - 1 do
    if MPending[I] then Any := True;
  if not Any then begin
    Log('All speech models are already installed; nothing to download.');
    Result := '';
    Exit;
  end;

  if WizardSilent then
    Log('Downloading speech models from {#ModelRepo}@{#ModelRevision} (silent mode)')
  else
    Log('Downloading speech models from {#ModelRepo}@{#ModelRevision} (with progress page)');
  if WizardSilent then
    Result := DownloadSilently
  else
    Result := DownloadWithPage;

  if Result <> '' then
    Log('Model download failed: ' + Result)
  else
    Log('All model files downloaded and verified in ' + FormatDuration((GetTickCount - StartTick) div 1000) + '.');
end;

// ---------------------------------------------------------------- install the downloaded models
function MoveIntoPlace(const Src, Dst: String): Boolean;
begin
  Result := RenameFile(Src, Dst);
  if not Result then
    Result := FileCopy(Src, Dst, False);
end;

procedure InstallModelKey(const Key: String);
var
  I: Integer;
  Stage, Final, Dst: String;
begin
  Final := ModelsDir + '\' + Key;
  Stage := Final + '.new';
  DelTree(Stage, True, True, True);
  if not ForceDirectories(Stage) then begin
    ModelInstallError := 'Could not create ' + Stage;
    Exit;
  end;
  for I := 0 to GetArrayLength(MKey) - 1 do
    if (MKey[I] = Key) then begin
      Dst := Stage + '\' + MName[I];
      if not MoveIntoPlace(ExpandConstant('{tmp}\') + TmpName(I), Dst) then begin
        ModelInstallError := 'Could not place ' + Dst;
        Exit;
      end;
    end;
  if DirExists(Final) then
    DelTree(Final, True, True, True);
  if not RenameFile(Stage, Final) then
    ModelInstallError := 'Could not rename ' + Stage + ' to ' + Final
  else
    Log('Installed model ' + Key + ' into ' + Final);
end;

procedure InstallDownloadedModels;
var
  I, J: Integer;
  Seen: Boolean;
begin
  ForceDirectories(ModelsDir);
  for I := 0 to GetArrayLength(MKey) - 1 do begin
    if not MPending[I] then Continue;
    Seen := False;
    for J := 0 to I - 1 do
      if MKey[J] = MKey[I] then Seen := True;
    if Seen then Continue;
    WizardForm.StatusLabel.Caption := 'Installing the ' + MKey[I] + ' speech model...';
    InstallModelKey(MKey[I]);
    if ModelInstallError <> '' then Break;
  end;
  if ModelInstallError <> '' then begin
    Log('Model install failed: ' + ModelInstallError);
    SuppressibleMsgBox('MeetingScribe could not install its speech models:' + #13#10 + ModelInstallError +
      #13#10#13#10 + 'Please run setup again.', mbCriticalError, MB_OK, IDOK);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    InstallDownloadedModels;
end;

function GetCustomSetupExitCode: Integer;
begin
  if ModelInstallError <> '' then
    Result := 10
  else
    Result := 0;
end;
