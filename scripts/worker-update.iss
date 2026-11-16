[Setup]
AppId=SFXDeskPersonalScanPatch20260929
AppName=SFX Desk Personal 0.1.32 扫描更新补丁
AppVersion=2026.09.29
DefaultDirName={code:OriginalDirectory}
UsePreviousAppDir=no
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
Uninstallable=no
CloseApplications=no
RestartApplications=no
OutputDir={#Output}
OutputBaseFilename=SFX-Desk-Personal-0.1.32-Scan-Update-20260929
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes

[Languages]
Name: chinesesimp; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: english; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: restore; Description: "回退本次补丁，恢复已备份的 0.1.32 后端（首次升级不要勾选）"; Flags: unchecked

[Files]
Source: "{#Payload}\resources\*"; DestDir: "{tmp}\sfx-patch\resources"; Flags: ignoreversion recursesubdirs
Source: "{#Payload}\package-manifest.json"; DestDir: "{tmp}\sfx-patch"; Flags: ignoreversion

[Code]
type
  TEntry = record
    Name, OldHash, NewHash: String;
  end;
var
  Checks, Changes: array of TEntry;
  AppLock: THandle;
  Failed: Boolean;

function CreateFileW(Name: String; Access, Share: Cardinal; Security: Integer; Creation, Flags: Cardinal; Template: THandle): THandle;
external 'CreateFileW@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): Boolean;
external 'CloseHandle@kernel32.dll stdcall';
function GetFileAttributesW(Name: String): Cardinal;
external 'GetFileAttributesW@kernel32.dll stdcall';

function OriginalDirectory(Param: String): String;
begin
  if not RegQueryStringValue(HKCU64, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{43C3A42A-4E77-4D38-9174-132995571B28}_is1', 'Inno Setup: App Path', Result) then
    Result := ExpandConstant('{localappdata}\SFX Desk Personal');
end;

procedure Ordinary(Name: String);
var Attr: Cardinal; Parent: String;
begin
  if Copy(Name,1,2) = '\\' then RaiseException('不支持网络安装目录。');
  while Length(Name) > 3 do begin
    Attr := GetFileAttributesW(Name);
    if (Attr <> $FFFFFFFF) and ((Attr and $400) <> 0) then RaiseException('不支持链接或重定向目录：' + Name);
    Parent := ExtractFileDir(Name);
    if Parent = Name then break;
    Name := Parent;
  end;
end;

procedure AddCheck(Name, OldHash, NewHash: String);
var Count: Integer;
begin
  Count := GetArrayLength(Checks); SetArrayLength(Checks, Count+1);
  Checks[Count].Name:=Name; Checks[Count].OldHash:=OldHash; Checks[Count].NewHash:=NewHash;
end;

procedure AddChange(Name, OldHash, NewHash: String);
var Count: Integer;
begin
  Count := GetArrayLength(Changes); SetArrayLength(Changes, Count+1);
  Changes[Count].Name:=Name; Changes[Count].OldHash:=OldHash; Changes[Count].NewHash:=NewHash;
end;

#include AddBackslash(Payload) + "entries.iss"

function BackupRoot: String;
begin Result := ExpandConstant('{app}\scan-patch-backup-20260929'); end;

procedure CheckHash(Name, Expected: String);
begin
  Ordinary(Name);
  if not FileExists(Name) then RaiseException('缺少必要文件：' + Name);
  if Lowercase(GetSHA256OfFile(Name)) <> Expected then RaiseException('版本不匹配或文件已修改，未更新：' + Name);
end;

function Changed(Name: String): Boolean;
var Index: Integer;
begin
  Result:=False;
  for Index:=0 to GetArrayLength(Changes)-1 do
    if Changes[Index].Name=Name then Result:=True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var Index: Integer; Name: String; Probe: THandle;
begin
  Result := '';
  if AppLock <> 0 then begin CloseHandle(AppLock); AppLock:=0; end;
  try
    Ordinary(ExpandConstant('{app}'));
    Ordinary(BackupRoot);
    for Index:=0 to GetArrayLength(Checks)-1 do begin
      Name:=ExpandConstant('{app}\')+Checks[Index].Name;
      Ordinary(Name);
      if not (WizardIsTaskSelected('restore') and Changed(Checks[Index].Name)) then
        CheckHash(Name,Checks[Index].OldHash);
    end;
    for Index:=0 to GetArrayLength(Changes)-1 do begin
      if WizardIsTaskSelected('restore') or DirExists(BackupRoot) then CheckHash(BackupRoot+'\'+Changes[Index].Name,Changes[Index].OldHash);
      Name:=ExpandConstant('{app}\')+Changes[Index].Name;
      if FileExists(Name) then begin
        Probe:=CreateFileW(Name,$C0000000,0,0,3,0,0);
        if Probe=THandle(-1) then RaiseException('请先完全退出 SFX Desk Personal，并确认安装目录可写：'+Name);
        CloseHandle(Probe);
      end;
    end;
    AppLock:=CreateFileW(ExpandConstant('{app}\SFX Desk Personal.exe'),$80000000,0,0,3,0,0);
    if AppLock=THandle(-1) then begin AppLock:=0; RaiseException('请先完全退出 SFX Desk Personal。'); end;
  except Result:=GetExceptionMessage; end;
end;

procedure CopyChecked(Source, Target, Expected: String);
begin
  CheckHash(Source,Expected); Ordinary(Target);
  if not ForceDirectories(ExtractFileDir(Target)) then RaiseException('无法创建目录：'+Target);
  if not FileCopy(Source,Target,False) then RaiseException('写入失败：'+Target);
  CheckHash(Target,Expected);
end;

procedure RestoreFiles;
var Index: Integer;
begin
  for Index:=0 to GetArrayLength(Changes)-1 do
    CopyChecked(BackupRoot+'\'+Changes[Index].Name,ExpandConstant('{app}\')+Changes[Index].Name,Changes[Index].OldHash);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var Index: Integer; Reason: String;
begin
  if CurStep<>ssPostInstall then exit;
  try
    if WizardIsTaskSelected('restore') then begin
      RestoreFiles;
      WizardForm.FinishedLabel.Caption:='已恢复原版后端。数据、模型和索引未改动。备份保留。';
    end else begin
      for Index:=0 to GetArrayLength(Changes)-1 do
        CheckHash(ExpandConstant('{tmp}\sfx-patch\')+Changes[Index].Name,Changes[Index].NewHash);
      if not DirExists(BackupRoot) then
        for Index:=0 to GetArrayLength(Changes)-1 do
          CopyChecked(ExpandConstant('{app}\')+Changes[Index].Name,BackupRoot+'\'+Changes[Index].Name,Changes[Index].OldHash);
      try
        for Index:=0 to GetArrayLength(Changes)-1 do begin
          CopyChecked(ExpandConstant('{tmp}\sfx-patch\')+Changes[Index].Name,ExpandConstant('{app}\')+Changes[Index].Name,Changes[Index].NewHash);
#ifdef QAFAILURE
          if Index=0 then RaiseException('QA injected failure after first replacement');
#endif
        end;
      except
        Reason:=GetExceptionMessage;
        RestoreFiles;
        RaiseException(Reason+'；已恢复原文件。');
      end;
      WizardForm.FinishedLabel.Caption:='扫描优化补丁已安装。请从原快捷方式启动。素材库、索引和模型未覆盖；如需回退，再次运行本补丁并勾选回退选项。';
    end;
  except
    Failed:=True;
    RaiseException(GetExceptionMessage);
  end;
end;

function InitializeSetup: Boolean;
begin InitEntries; Result:=True; end;

function GetCustomSetupExitCode: Integer;
begin if Failed then Result:=1 else Result:=0; end;

procedure DeinitializeSetup;
begin if AppLock<>0 then CloseHandle(AppLock); end;
