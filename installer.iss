; EasyDownloadManager 2.4 installer (Inno Setup 6)
#define AppName "EasyDownloadManager"
#define AppVersion "2.4.4"
#define AppPublisher "EDM"
#define NativeHostName "com.easydownloadmanager.host"
#define ExtensionOrigin "chrome-extension://glkfnenjhhebbojbmlilgdelmmndlohn/"

[Setup]
AppId={{7F3A2C1E-ED42-4B5A-9C1D-8E2F6A3B5C77}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
OutputDir=installer
OutputBaseFilename=EasyDownloadManager_Setup_{#AppVersion}
SetupIconFile=assets\app.ico
UninstallDisplayIcon={app}\EasyDownloadManager.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "chinesesimp"; MessagesFile: "assets\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: checkedonce
Name: "startup"; Description: "开机自动启动（驻留系统托盘）"; GroupDescription: "其他:"; Flags: unchecked

[Files]
Source: "dist\EasyDownloadManager\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "使用说明.md"; DestDir: "{app}"; Flags: ignoreversion isreadme
Source: "THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\EasyDownloadManager.exe"
Name: "{group}\卸载 {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\EasyDownloadManager.exe"; Tasks: desktopicon
Name: "{userstartup}\{#AppName}"; Filename: "{app}\EasyDownloadManager.exe"; Tasks: startup

[Registry]
Root: HKCU; Subkey: "Software\Classes\.edmtask"; ValueType: string; ValueData: "EDM.TaskFile"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\EDM.TaskFile"; ValueType: string; ValueData: "EDM 下载任务"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\EDM.TaskFile\DefaultIcon"; ValueType: string; ValueData: "{app}\EasyDownloadManager.exe,0"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\EDM.TaskFile\shell\open\command"; ValueType: string; ValueData: """{app}\EasyDownloadManager.exe"" ""%1"""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\.edmchain"; ValueType: string; ValueData: "EDM.ChainFile"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\EDM.ChainFile"; ValueType: string; ValueData: "EDM 动作链模板"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\EDM.ChainFile\DefaultIcon"; ValueType: string; ValueData: "{app}\EasyDownloadManager.exe,0"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\EDM.ChainFile\shell\open\command"; ValueType: string; ValueData: """{app}\EasyDownloadManager.exe"" ""%1"""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Google\Chrome\NativeMessagingHosts\{#NativeHostName}"; ValueType: string; ValueName: ""; ValueData: "{app}\{#NativeHostName}.json"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Microsoft\Edge\NativeMessagingHosts\{#NativeHostName}"; ValueType: string; ValueName: ""; ValueData: "{app}\{#NativeHostName}.json"; Flags: uninsdeletekey
; 右键“发送到手机”：文件与文件夹（Win11 在“显示更多选项”里）
Root: HKCU; Subkey: "Software\Classes\*\shell\EDMSendTo"; ValueType: string; ValueName: "MUIVerb"; ValueData: "发送到手机 (EDM)"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\*\shell\EDMSendTo"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\EasyDownloadManager.exe,0"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\*\shell\EDMSendTo\command"; ValueType: string; ValueData: """{app}\EasyDownloadManager.exe"" --send-to ""%1"""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Directory\shell\EDMSendTo"; ValueType: string; ValueName: "MUIVerb"; ValueData: "发送到手机 (EDM)"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Directory\shell\EDMSendTo"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\EasyDownloadManager.exe,0"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Directory\shell\EDMSendTo\command"; ValueType: string; ValueData: """{app}\EasyDownloadManager.exe"" --send-to ""%1"""; Flags: uninsdeletekey

[Run]
Filename: "{app}\EasyDownloadManager.exe"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "taskkill"; Parameters: "/F /IM EasyDownloadManager.exe"; Flags: runhidden skipifdoesntexist; RunOnceId: "KillEDM"

[UninstallDelete]
Type: files; Name: "{app}\{#NativeHostName}.json"

[Code]
const
  HexChars = '0123456789ABCDEF';

function JsonEscapedPath(const Value: String): String;
var
  I, Code: Integer;
begin
  Result := '';
  for I := 1 to Length(Value) do
  begin
    Code := Ord(Value[I]);
    if Code = 92 then
      Result := Result + '\\'
    else if Code < 128 then
      Result := Result + Value[I]
    else
      Result := Result + '\u' +
        Copy(HexChars, ((Code shr 12) and 15) + 1, 1) +
        Copy(HexChars, ((Code shr 8) and 15) + 1, 1) +
        Copy(HexChars, ((Code shr 4) and 15) + 1, 1) +
        Copy(HexChars, (Code and 15) + 1, 1);
  end;
end;

procedure CreateNativeHostManifest();
var
  ManifestPath, ExePath, JsonText: String;
begin
  ExePath := JsonEscapedPath(ExpandConstant('{app}\EasyDownloadManager.exe'));
  ManifestPath := ExpandConstant('{app}\{#NativeHostName}.json');
  JsonText := '{"name":"{#NativeHostName}","description":"EasyDownloadManager browser bridge",' +
              '"path":"' + ExePath + '","type":"stdio","allowed_origins":["{#ExtensionOrigin}"]}';
  SaveStringToFile(ManifestPath, JsonText, False);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    CreateNativeHostManifest();
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{userappdata}\EDM');
    if DirExists(DataDir) then
    begin
      if MsgBox('是否同时删除下载历史、配置和加密空间数据？' + #13#10 +
                '（选择"是"将永久删除 ' + DataDir + '，加密空间内的文件将无法恢复）',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DataDir, True, True, True);
    end;
  end;
end;
