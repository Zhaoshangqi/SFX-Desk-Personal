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
function RejectedDestination(Directory: String): String;
begin
  Result := '';
  Directory := ExpandFileName(Directory);
  if Copy(Directory, 1, 2) = '\\' then
    Result := '请选择本地可写目录，不支持网络共享。';
#ifdef NonSystemInstall
  if CompareText(Copy(Directory, 1, 2), 'C:') = 0 then
    Result := '请选择 D、E 或其他本地数据盘；程序配置和缓存不会写到 C 盘。';
#endif
  if (Result = '') and FileExists(AddBackslash(Directory) + 'data-location.json') then
    Result := '此目录使用独立数据目录配置，不适用于纯净安装版覆盖。请选择新目录，以保留原版数据配置。';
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
      MsgBox(Rejection, mbError, MB_OK);
      Result := False;
    end;
  end;
end;
