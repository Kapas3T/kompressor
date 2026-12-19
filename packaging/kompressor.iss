; Inno Setup script for the Kompressor installer.
; packaging/build.ps1 runs it as:  ISCC /DAppVersion=1.2.3 kompressor.iss
; It installs for the current user only, so it never asks for administrator rights.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "Kompressor"
#define AppExe "Kompressor.exe"
#define AppURL "https://github.com/Kapas3T/kompressor"

[Setup]
; Never change the AppId: Windows uses it to recognise upgrades of the same program.
AppId={{428F6DC9-9D7A-40EC-BC2F-97740A7156C3}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Kapas3T
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=KompressorSetup-{#AppVersion}
SetupIconFile=..\assets\kompressor.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Dirs]
; The folders the app works in. Uninstalling leaves them, and the recordings in them, alone.
Name: "{userdocs}\Kompressor\Input"; Flags: uninsneveruninstall
Name: "{userdocs}\Kompressor\Output"; Flags: uninsneveruninstall

[Files]
Source: "build\dist\Kompressor\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; files of an older version that a newer one no longer ships
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\Kompressor"; Filename: "{app}\{#AppExe}"
Name: "{group}\Kompressor input folder"; Filename: "{userdocs}\Kompressor\Input"
Name: "{group}\Kompressor output folder"; Filename: "{userdocs}\Kompressor\Output"
Name: "{autodesktop}\Kompressor"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
