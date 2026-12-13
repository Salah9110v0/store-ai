; Script generated for Store AI Manager (مساعد المدير الذكي)
; 100% Offline Standalone Installer
#define MyAppName "مساعد المدير الذكي (Store AI)"
#define MyAppVersion "3.7.1"
#define MyAppPublisher "Store AI Technologies"
#define MyAppExeName "StoreAI.exe"

[Setup]
AppId={{D1A39D4C-7E4A-4A8E-98DF-B32386E45E7A}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\Store AI Manager
DefaultGroupName=Store AI Manager
DisableProgramGroupPage=yes
OutputDir=dist_installer
OutputBaseFilename=StoreAI_Offline_Installer
SetupIconFile=web_ui\assets\app_icon.ico
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Languages]
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; Base Application binaries, Web UI & embedded demo dataset
Source: "dist\StoreAI\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Offline AI Model (Qwen 3 4B GGUF)
Source: "models\qwen3-4b.gguf"; DestDir: "{app}\models"; Flags: ignoreversion uninsneveruninstall

[InstallDelete]
; Files of an older version of the app itself. The user's data is in %LOCALAPPDATA%\StoreAI and is not touched
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\models\qwen2.5-3b.gguf"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\_internal\web_ui\assets\app_icon.ico"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\_internal\web_ui\assets\app_icon.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
