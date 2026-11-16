#ifndef Payload
  #error Payload must be supplied
#endif
#ifndef Output
  #error Output must be supplied
#endif

[Setup]
AppId={{43C3A42A-4E77-4D38-9174-132995571B28}
AppName=SFX Desk Personal
AppVersion=0.1.34
AppPublisher=SFX Desk Personal
DefaultDirName={localappdata}\SFX Desk Personal
DefaultGroupName=SFX Desk Personal 安装版
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#Output}
OutputBaseFilename=SFX-Desk-Personal-0.1.34-win-x64-Setup
Compression=lzma2/fast
SolidCompression=yes
LZMADictionarySize=8192
LZMANumBlockThreads=4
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
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if FileExists(ExpandConstant('{app}\data-location.json')) then
    Result := '此目录使用独立数据目录配置，不适用于纯净安装版覆盖。请选择新目录，以保留原版数据配置。';
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Directory: String;
begin
  Result := True;
  if CurPageID = wpSelectDir then begin
    Directory := ExpandFileName(WizardDirValue);
    if Copy(Directory, 1, 2) = '\\' then begin
      MsgBox('请选择本地可写目录，不支持网络共享。', mbError, MB_OK);
      Result := False;
    end;
  end;
end;
