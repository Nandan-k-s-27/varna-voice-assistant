; VARNA - Inno Setup installer script
;
; Build it with:  python build.py --installer
; which passes the version and the PyInstaller output folder.

#ifndef AppVersion
  #error Build with "python build.py --installer"
#endif

[Setup]
; Keeps upgrades in the folder of the existing installation
AppId=VARNA Voice Assistant
; Same name as MUTEX_NAME in single_instance.py: asks to close a running VARNA
AppMutex=VARNA_Voice_Assistant_SingleInstance
CloseApplications=yes
AppName=VARNA Voice Assistant
AppVersion={#AppVersion}
AppVerName=VARNA v{#AppVersion}
AppPublisher=Nandan K S
AppPublisherURL=https://github.com/Nandan-k-s-27/varna-voice-assistant
AppSupportURL=https://github.com/Nandan-k-s-27/varna-voice-assistant/issues
DefaultDirName={autopf}\VARNA
DefaultGroupName=VARNA Voice Assistant
AllowNoIcons=yes
LicenseFile=LICENSE
OutputDir=installer_output
OutputBaseFilename=VARNA_Setup_v{#AppVersion}
SetupIconFile=assets\varna_logo.ico
UninstallDisplayIcon={app}\_internal\assets\varna_logo.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "startmenu"; Description: "Create Start Menu shortcut"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Versions up to 2.3 shipped an app list from the developer's PC
Type: files; Name: "{app}\_internal\apps.json"

[Files]
; Copy the entire PyInstaller output folder
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\VARNA Voice Assistant"; Filename: "{app}\VARNA.exe"; IconFilename: "{app}\_internal\assets\varna_logo.ico"; Tasks: startmenu
Name: "{group}\Uninstall VARNA"; Filename: "{uninstallexe}"
Name: "{autodesktop}\VARNA Voice Assistant"; Filename: "{app}\VARNA.exe"; IconFilename: "{app}\_internal\assets\varna_logo.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\VARNA.exe"; Description: "Launch VARNA Voice Assistant"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Macros and settings in %LOCALAPPDATA%\VARNA are the user's and stay
Type: filesandordirs; Name: "{localappdata}\VARNA\logs"
Type: files; Name: "{localappdata}\VARNA\apps.json"
Type: filesandordirs; Name: "{app}\models"
