; Inno Setup script - builds EmbroideryStudioSetup.exe from dist\EmbroideryStudio.exe
; Download Inno Setup from https://jrsoftware.org/isinfo.php, open this file, press Compile.
#define AppName "Embroidery Studio"
#define AppVersion "1.0.0"

[Setup]
AppId={{6E7A1B52-3C2D-4F7A-9A51-5B0E6B7C9D10}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
OutputDir=dist
OutputBaseFilename=EmbroideryStudioSetup
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\EmbroideryStudio.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequiredOverridesAllowed=dialog
ChangesAssociations=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "assoc"; Description: "Open .emb.json project files with {#AppName}"

[Files]
Source: "dist\EmbroideryStudio.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\EmbroideryStudio.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\EmbroideryStudio.exe"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\.json\OpenWithProgids"; ValueType: string; ValueName: "EmbroideryStudio.Project"; ValueData: ""; Flags: uninsdeletevalue; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\EmbroideryStudio.Project"; ValueType: string; ValueData: "Embroidery Studio project"; Flags: uninsdeletekey; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\EmbroideryStudio.Project\shell\open\command"; ValueType: string; ValueData: """{app}\EmbroideryStudio.exe"" ""%1"""; Tasks: assoc

[Run]
Filename: "{app}\EmbroideryStudio.exe"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent
