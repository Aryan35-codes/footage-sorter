; Inno Setup script: builds FootageSorter-Setup-<version>-Windows.exe from dist\FootageSorter
; Installs for the current user (no admin rights needed).
#define AppVersion GetEnv("APP_VERSION")

[Setup]
AppId={{8F3A2C4E-5B6D-4E7F-9A1B-2C3D4E5F6A7B}
AppName=Footage Sorter
AppVersion={#AppVersion}
AppPublisher=Vistaar Media and Events Pvt. Ltd.
DefaultDirName={localappdata}\Programs\Footage Sorter
DefaultGroupName=Footage Sorter
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=FootageSorter-Setup-{#AppVersion}-Windows
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\FootageSorter.exe
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\FootageSorter\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; remove files of an older version before installing the new one
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\Footage Sorter"; Filename: "{app}\FootageSorter.exe"
Name: "{autodesktop}\Footage Sorter"; Filename: "{app}\FootageSorter.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\FootageSorter.exe"; Description: "Open Footage Sorter now"; Flags: nowait postinstall skipifsilent
