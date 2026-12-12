; Script generated for Store AI Manager (مساعد المدير الذكي)
; 100% Offline Standalone Installer
#define MyAppName "مساعد المدير الذكي (Store AI)"
#define MyAppVersion "3.6"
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
; Offline AI Model (Qwen 2.5 3B GGUF)
Source: "models\qwen2.5-3b.gguf"; DestDir: "{app}\models"; Flags: ignoreversion uninsneveruninstall

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\web_ui\assets\app_icon.ico"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\web_ui\assets\app_icon.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
