#ifndef Root
  #error Root must be supplied
#endif
#ifndef Output
  #error Output must be supplied
#endif
#ifndef FromVersion
  #error FromVersion must be supplied
#endif
#ifndef ToVersion
  #error ToVersion must be supplied
#endif
#ifdef BoundInstall
  #define BoundSuffix "-bound"
#else
  #define BoundSuffix ""
#endif

[Setup]
AppId=SFXDeskPersonalUpdate-{#FromVersion}-{#ToVersion}{#BoundSuffix}
AppName=SFX Desk Personal {#FromVersion} 到 {#ToVersion} 更新
AppVersion={#ToVersion}
AppPublisher=SFX Desk Personal
DefaultDirName={code:OriginalDirectory}
UsePreviousAppDir=no
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
Uninstallable=no
CreateUninstallRegKey=no
CloseApplications=no
RestartApplications=no
SetupMutex=SFXDeskPersonalPatch
OutputDir={#Output}
OutputBaseFilename=SFX-Desk-Personal-{#FromVersion}-to-{#ToVersion}-Update{#BoundSuffix}-win-x64
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
InfoBeforeFile={#Root}\update-info.txt

[Languages]
Name: chinesesimp; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: english; MessagesFile: "compiler:Default.isl"

[Files]
Source: "{#Root}\staging\*"; DestDir: "{tmp}\sfx-update"; Flags: ignoreversion recursesubdirs createallsubdirs

[Code]
const
  MainExe = 'SFX Desk Personal.exe';
  PackageManifest = 'package-manifest.json';
  InstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{43C3A42A-4E77-4D38-9174-132995571B28}_is1';

type
  TEntry = record
    Name, OldHash, NewHash: String;
  end;
  TEntries = array of TEntry;

var
  Checks, Changes: TEntries;
  AlreadyUpdated, Failed: Boolean;

function CreateFileW(Name: String; Access, Share: Cardinal; Security: Integer;
  Creation, Flags: Cardinal; Template: THandle): THandle;
  external 'CreateFileW@kernel32.dll stdcall setuponly';
function CloseHandle(Handle: THandle): Boolean;
  external 'CloseHandle@kernel32.dll stdcall setuponly';
function GetFileAttributesW(Name: String): Cardinal;
  external 'GetFileAttributesW@kernel32.dll stdcall setuponly';
function GetDriveTypeW(Root: String): Cardinal;
  external 'GetDriveTypeW@kernel32.dll stdcall setuponly';
function OpenProcess(Access: Cardinal; Inherit: Boolean; Pid: Cardinal): THandle;
  external 'OpenProcess@kernel32.dll stdcall setuponly';
function QueryFullProcessImageNameW(Process: THandle; Flags: Cardinal; Image: String; var Size: Cardinal): Boolean;
  external 'QueryFullProcessImageNameW@kernel32.dll stdcall setuponly';
function WaitForSingleObject(Handle: THandle; Milliseconds: Cardinal): Cardinal;
  external 'WaitForSingleObject@kernel32.dll stdcall setuponly';

function RegisteredDirectory: String;
begin
  Result := '';
  RegQueryStringValue(HKCU64, InstallKey, 'Inno Setup: App Path', Result);
  if Result <> '' then Result := RemoveBackslashUnlessRoot(ExpandFileName(Result));
end;

function OriginalDirectory(Param: String): String;
begin
  Result := RegisteredDirectory;
  if Result = '' then Result := 'E:\SFX Desk Personal';
end;

function ProgramRoot: String;
begin Result := RemoveBackslashUnlessRoot(ExpandFileName(ExpandConstant('{app}'))); end;

function BackupRoot: String;
begin Result := AddBackslash(ProgramRoot) + '.sfx-update-{#FromVersion}-to-{#ToVersion}'; end;

function OriginalFiles: String;
begin Result := BackupRoot + '\original\'; end;

function StagedFiles: String;
begin Result := ExpandConstant('{tmp}\sfx-update\'); end;

procedure Ordinary(Name: String);
var Attr: Cardinal; Parent: String;
begin
  if Copy(Name, 1, 2) = '\\' then RaiseException('不支持网络安装目录。');
  while Name <> '' do begin
    Attr := GetFileAttributesW(Name);
    if (Attr <> $FFFFFFFF) and ((Attr and $400) <> 0) then
      RaiseException('不支持链接或重定向路径：' + Name);
    Parent := ExtractFileDir(RemoveBackslashUnlessRoot(Name));
    if CompareText(Parent, Name) = 0 then Break;
    Name := Parent;
  end;
end;

procedure AppendEntry(var Entries: TEntries; Name, OldHash, NewHash: String);
var Index: Integer;
begin
  Index := GetArrayLength(Entries);
  SetArrayLength(Entries, Index + 1);
  Entries[Index].Name := Name;
  Entries[Index].OldHash := OldHash;
  Entries[Index].NewHash := NewHash;
end;

procedure AddCheck(Name, OldHash, NewHash: String);
begin AppendEntry(Checks, Name, OldHash, NewHash); end;

procedure AddChange(Name, OldHash, NewHash: String);
begin AppendEntry(Changes, Name, OldHash, NewHash); end;

#include AddBackslash(Root) + "entries.iss"

procedure CheckHash(Name, Expected: String);
begin
  Ordinary(Name);
  if not FileExists(Name) then RaiseException('缺少必要的程序文件：' + Name);
  if Lowercase(GetSHA256OfFile(Name)) <> Expected then
    RaiseException('不是匹配的官方版本，或程序文件已改动：' + Name);
end;

procedure CheckDirectory;
var Name: String;
begin
  Name := ProgramRoot;
#ifndef BoundInstall
  if (RegisteredDirectory = '') or (CompareText(Name, RegisteredDirectory) <> 0) then
    RaiseException('请选择本用户已登记的官方完整版安装目录。');
#endif
  if (Length(Name) < 4) or (CompareText(Copy(Name, 1, 2), 'C:') = 0) or
     (GetDriveTypeW(Copy(Name, 1, 3)) <> 3) then
    RaiseException('仅支持非 C 盘的本地固定磁盘上的安装。');
  Ordinary(Name);
  Ordinary(BackupRoot);
#ifdef BoundInstall
  Ordinary(AddBackslash(Name) + 'data-location.json');
  if not FileExists(AddBackslash(Name) + 'data-location.json') then
    RaiseException('此补丁需要独立数据目录配置。');
#else
  if FileExists(AddBackslash(Name) + 'data-location.json') then
    RaiseException('此目录使用独立数据配置，不是支持的完整版安装。');
#endif
end;

procedure WaitForDesktop(Pid: Integer);
var Handle: THandle; Size: Cardinal; Image: String;
begin
  if Pid <= 0 then Exit;
  Handle := OpenProcess($101000, False, Pid);
  if Handle = 0 then Exit;
  try
    if WaitForSingleObject(Handle, 0) = 0 then Exit;
    Size := 32768;
    SetLength(Image, Size);
    if not QueryFullProcessImageNameW(Handle, 0, Image, Size) then begin
      if WaitForSingleObject(Handle, 0) = 0 then Exit;
      RaiseException('无法验证正在退出的桌面程序。');
    end;
    SetLength(Image, Size);
    if CompareText(Image, AddBackslash(ProgramRoot) + MainExe) <> 0 then
      RaiseException('更新请求与安装目录不一致。');
    if WaitForSingleObject(Handle, 60000) <> 0 then
      RaiseException('等待桌面程序退出超时；未更新任何文件。');
  finally
    CloseHandle(Handle);
  end;
end;

procedure CheckInstalled(UseNew: Boolean);
var Index: Integer; Expected: String;
begin
  for Index := 0 to GetArrayLength(Checks) - 1 do begin
    Expected := Checks[Index].OldHash;
    if UseNew then Expected := Checks[Index].NewHash;
    CheckHash(AddBackslash(ProgramRoot) + Checks[Index].Name, Expected);
  end;
end;

function IsAlreadyUpdated: Boolean;
var Index: Integer; Name: String;
begin
  Result := False;
  Name := AddBackslash(ProgramRoot) + PackageManifest;
  Ordinary(Name);
  if not FileExists(Name) then Exit;
  for Index := 0 to GetArrayLength(Changes) - 1 do
    if Changes[Index].Name = PackageManifest then begin
      Result := Lowercase(GetSHA256OfFile(Name)) = Changes[Index].NewHash;
      Exit;
    end;
end;

procedure CheckWritable(Name: String; var Retries: Integer);
var Probe: THandle; ErrorCode: Integer; Logged: Boolean;
begin
  Ordinary(Name);
  if not FileExists(Name) then Exit;
  Logged := False;
  repeat
    Probe := CreateFileW(Name, $C0000000, 0, 0, 3, 0, 0);
    if Probe <> THandle(-1) then Break;
    ErrorCode := DLLGetLastError;
    if (Retries = 0) or ((ErrorCode <> 32) and (ErrorCode <> 33)) then
      RaiseException('请完全退出 SFX Desk，并确认文件可写：' + Name);
    if not Logged then Log('Waiting for the old process to release an update file: ' + Name);
    Logged := True;
    Retries := Retries - 1;
    Sleep(200);
  until False;
  CloseHandle(Probe);
end;

procedure CheckNotRunning(Retries: Integer);
var Index: Integer;
begin
  for Index := 0 to GetArrayLength(Changes) - 1 do
    CheckWritable(AddBackslash(ProgramRoot) + Changes[Index].Name, Retries);
end;

procedure CopyChecked(Source, Target, Expected: String);
begin
  CheckHash(Source, Expected);
  Ordinary(Target);
  if not ForceDirectories(ExtractFileDir(Target)) then RaiseException('无法创建程序备份目录。');
  if not FileCopy(Source, Target, False) then RaiseException('无法写入程序文件：' + Target);
  CheckHash(Target, Expected);
end;

procedure RecoverInterrupted;
var Index, CheckIndex: Integer; Main, Gate, Name: String; Changed: Boolean;
begin
  Main := AddBackslash(ProgramRoot) + MainExe;
  Gate := BackupRoot + '\previous-main.exe';
  Ordinary(Gate);
  Ordinary(Main);
  if FileExists(Main) or not FileExists(Gate) then Exit;
  for Index := 0 to GetArrayLength(Changes) - 1 do begin
    Name := Changes[Index].Name;
    if Name = MainExe then CheckHash(Gate, Changes[Index].OldHash);
    CheckHash(OriginalFiles + Name, Changes[Index].OldHash);
  end;
  for CheckIndex := 0 to GetArrayLength(Checks) - 1 do begin
    Name := Checks[CheckIndex].Name;
    Changed := False;
    for Index := 0 to GetArrayLength(Changes) - 1 do
      if Changes[Index].Name = Name then Changed := True;
    if not Changed then CheckHash(AddBackslash(ProgramRoot) + Name, Checks[CheckIndex].OldHash);
  end;
  CheckNotRunning(0);
  for Index := 0 to GetArrayLength(Changes) - 1 do begin
    Name := Changes[Index].Name;
    if Name <> MainExe then
      CopyChecked(OriginalFiles + Name, AddBackslash(ProgramRoot) + Name, Changes[Index].OldHash);
  end;
  if not RenameFile(Gate, Main) then RaiseException('无法恢复原程序入口；请保留程序备份。');
  Log('Recovered interrupted update from verified original files.');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var Pid, Retries: Integer;
begin
  Result := '';
  try
    CheckDirectory;
    Pid := StrToIntDef(ExpandConstant('{param:SFXWAITPID|0}'), 0);
    WaitForDesktop(Pid);
    RecoverInterrupted;
    AlreadyUpdated := IsAlreadyUpdated;
    CheckInstalled(AlreadyUpdated);
    // The worker can hold a file briefly after the desktop itself exits.
    Retries := 0;
    if Pid > 0 then Retries := 50;
    if not AlreadyUpdated then CheckNotRunning(Retries);
  except
    Result := GetExceptionMessage;
  end;
end;

procedure ProtectMain(Name, Gate: String);
var Handle: THandle;
begin
  Ordinary(Name);
  Ordinary(Gate);
  if FileExists(Gate) then RaiseException('上次更新未结束；请保留程序备份以便恢复。');
  Handle := CreateFileW(Name, $C0000000, 4, 0, 3, 0, 0);
  if Handle = THandle(-1) then RaiseException('请先完全退出 SFX Desk。');
  try
    if not RenameFile(Name, Gate) then RaiseException('无法暂时关闭旧程序入口，请退出后重试。');
  finally
    CloseHandle(Handle);
  end;
end;

procedure ApplyUpdate;
var Index, Count, MainIndex: Integer; Name, Main, Gate, Ready, Reason: String;
begin
  CheckDirectory;
  CheckInstalled(False);
  CheckNotRunning(0);
  Main := AddBackslash(ProgramRoot) + MainExe;
  Gate := BackupRoot + '\previous-main.exe';
  Ready := BackupRoot + '\next-main.exe';
  MainIndex := -1;
  for Index := 0 to GetArrayLength(Changes) - 1 do begin
    Name := Changes[Index].Name;
    CheckHash(StagedFiles + Name, Changes[Index].NewHash);
    if Name = MainExe then MainIndex := Index;
  end;
  if MainIndex < 0 then RaiseException('补丁不完整：缺少程序入口。');
  for Index := 0 to GetArrayLength(Changes) - 1 do begin
    Name := Changes[Index].Name;
    Ordinary(OriginalFiles + Name);
    if FileExists(OriginalFiles + Name) then
      CheckHash(OriginalFiles + Name, Changes[Index].OldHash)
    else
      CopyChecked(AddBackslash(ProgramRoot) + Name, OriginalFiles + Name, Changes[Index].OldHash);
  end;
  CopyChecked(StagedFiles + MainExe, Ready, Changes[MainIndex].NewHash);
  ProtectMain(Main, Gate);
  Count := 0;
  try
    for Index := 0 to GetArrayLength(Changes) - 1 do begin
      Name := Changes[Index].Name;
      if Name <> MainExe then begin
        Count := Index + 1;
        CopyChecked(StagedFiles + Name, AddBackslash(ProgramRoot) + Name, Changes[Index].NewHash);
#ifdef QAFAILURE
        if Name = 'resources\worker\sfx-worker.pkg' then RaiseException('QA injected failure after writing worker archive');
#endif
      end;
    end;
    Main := AddBackslash(ProgramRoot) + MainExe;
    if not RenameFile(Ready, Main) then RaiseException('无法启用新程序入口。');
  except
    Reason := GetExceptionMessage;
    try
      for Index := 0 to Count - 1 do begin
        Name := Changes[Index].Name;
        if Name <> MainExe then
          CopyChecked(OriginalFiles + Name, AddBackslash(ProgramRoot) + Name, Changes[Index].OldHash);
      end;
      if not RenameFile(Gate, Main) then RaiseException('无法恢复原程序入口。');
      if FileExists(Ready) then DeleteFile(Ready);
    except
      RaiseException(Reason + '；自动回退未能完成，旧文件仍保存在：' + OriginalFiles +
                     '。请不要删除数据或备份。');
    end;
    RaiseException(Reason + '；已恢复原程序。数据目录未改动。');
  end;
  if not DeleteFile(Gate) then Log('The restored-executable copy remains in the backup directory.');
end;

procedure RestartDesktop;
var ExitCode: Integer;
begin
  if ExpandConstant('{param:SFXRESTART|0}') = '1' then begin
    if not Exec(AddBackslash(ProgramRoot) + MainExe, '', ProgramRoot, SW_SHOWNORMAL, ewNoWait, ExitCode) then
      Log('SFX Desk could not be reopened. Windows error: ' + IntToStr(ExitCode));
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep <> ssPostInstall then Exit;
  if AlreadyUpdated then begin
    Log('The destination already matches v{#ToVersion}. No program or data files written.');
    WizardForm.FinishedLabel.Caption := '已是 {#ToVersion}，无需更新。';
    RestartDesktop;
    Exit;
  end;
  try
    ApplyUpdate;
    CheckInstalled(True);
    WizardForm.FinishedLabel.Caption :=
      '已更新到 {#ToVersion}。素材、索引和设置未覆盖。';
    RestartDesktop;
  except
    Failed := True;
    RaiseException(GetExceptionMessage);
  end;
end;

function InitializeSetup: Boolean;
begin InitEntries; Result := True; end;

function GetCustomSetupExitCode: Integer;
begin if Failed then Result := 1 else Result := 0; end;
