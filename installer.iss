#define MyAppName "pinhelper"
#define MyAppVersion "1.1-dev"
#define MyAppExeName "pinhelper.exe"

[Setup]
AppId={{A7D2E9F1-3C4B-4F6A-9B21-5E7C8D9F0A11}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={pf}\pinhelper
DisableDirPage=no
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
OutputDir=dist
OutputBaseFilename=pinhelper_setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Ярлыки:"; Flags: checkedonce

[Files]
Source: "dist\pinhelper\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\pinhelper\??????_????.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Parameters: "--place-shortcut"; Tasks: desktopicon; Flags: runhidden waituntilterminated runasoriginaluser
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent runasoriginaluser
