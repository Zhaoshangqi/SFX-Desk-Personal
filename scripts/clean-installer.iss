#ifndef Payload
  #error Payload must be supplied
#endif
#ifndef Output
  #error Output must be supplied
#endif
#ifndef ReleaseVersion
  #define ReleaseVersion "0.1.34"
#endif

[Setup]
AppId={{43C3A42A-4E77-4D38-9174-132995571B28}
AppName=SFX Desk Personal
AppVersion={#ReleaseVersion}
AppPublisher=SFX Desk Personal
#ifdef NonSystemInstall
DefaultDirName=E:\SFX Desk Personal
#else
DefaultDirName={localappdata}\SFX Desk Personal
#endif
DefaultGroupName=SFX Desk Personal 安装版
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#Output}
OutputBaseFilename=SFX-Desk-Personal-{#ReleaseVersion}-win-x64-Setup
SolidCompression=yes
LZMANumBlockThreads=4
#ifdef SpannedInstaller
Compression=lzma2/normal
LZMADictionarySize=32768
DiskSpanning=yes
DiskSliceSize=1550000000
SlicesPerDisk=1
#else
Compression=lzma2/fast
LZMADictionarySize=8192
#endif
WizardStyle=modern
SetupLogging=yes
CloseApplications=no
RestartApplications=no
UninstallDisplayIcon={app}\SFX Desk Personal.exe
InfoBeforeFile={#Payload}\START-HERE.md

[Languages]
Name: chinesesimp; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: english; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: desktopicon; Description: "创建桌面快捷方式"; Flags: unchecked

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\SFX Desk Personal 安装版"; Filename: "{app}\SFX Desk Personal.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\SFX Desk Personal 安装版"; Filename: "{app}\SFX Desk Personal.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\SFX Desk Personal.exe"; Description: "启动 SFX Desk Personal"; Flags: nowait postinstall skipifsilent unchecked

[Code]
#ifdef NonSystemInstall
function GetPathAttributes(FileName: String): LongWord;
  external 'GetFileAttributesW@kernel32.dll stdcall setuponly';

function GetLocalDriveType(Root: String): Integer;
  external 'GetDriveTypeW@kernel32.dll stdcall setuponly';

function HasRedirectedAncestor(Directory: String): Boolean;
var
  Attributes: LongWord;
  Parent: String;
begin
  Result := True;
  while Directory <> '' do begin
    Attributes := GetPathAttributes(Directory);
    if (Attributes <> $FFFFFFFF) and ((Attributes and $400) <> 0) then
      Exit;
    Parent := ExtractFileDir(RemoveBackslashUnlessRoot(Directory));
    if CompareText(Parent, Directory) = 0 then
      Break;
    Directory := Parent;
  end;
  Result := False;
end;
#endif

function RejectedDestination(Directory: String): String;
begin
  Result := '';
  Directory := ExpandFileName(Directory);
  if Copy(Directory, 1, 2) = '\\' then
    Result := '请选择本地可写目录，不支持网络共享。';
#ifdef NonSystemInstall
  if CompareText(Copy(Directory, 1, 2), 'C:') = 0 then
    Result := '请选择 D、E 或其他本地数据盘；程序配置和缓存不会写到 C 盘。';
  if (Result = '') and (GetLocalDriveType(Copy(Directory, 1, 3)) <> 3) then
    Result := '请选择本地固定磁盘，不能使用映射盘或网络路径。';
  if (Result = '') and HasRedirectedAncestor(Directory) then
    Result := '安装目录及其上级不能使用目录联接或符号链接。';
#endif
  if (Result = '') and FileExists(AddBackslash(Directory) + 'data-location.json') then
    Result := '此目录使用独立数据目录配置，不适用于纯净安装版覆盖。请选择新目录，以保留原版数据配置。';
#ifdef NonSystemInstall
  if (Result = '') and (GetPathAttributes(AddBackslash(Directory) + 'data') <> $FFFFFFFF) then
    Result := '此目录已存在数据目录。请选择新的安装目录，保留已有数据。';
#endif
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := RejectedDestination(ExpandConstant('{app}'));
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Rejection: String;
begin
  Result := True;
  if CurPageID = wpSelectDir then begin
    Rejection := RejectedDestination(WizardDirValue);
    if Rejection <> '' then begin
      SuppressibleMsgBox(Rejection, mbError, MB_OK, IDOK);
      Result := False;
    end;
  end;
end;
