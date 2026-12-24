; Build only from the clean stage made by build.py.
#define AppVersion GetEnv("SNIPTILES_VERSION")
#if AppVersion == ""
  #error Set SNIPTILES_VERSION using build.py
#endif
[Setup]
AppId=SnipTiles.Desktop
AppName=SnipTiles
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\SnipTiles
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableDirPage=yes
DisableProgramGroupPage=yes
WizardStyle=modern
SetupIconFile=stage\SnipTiles.ico
UninstallDisplayIcon={app}\SnipTiles.ico
AppPublisher=SnipTiles contributors
AppPublisherURL=https://github.com/mshjooffice-bit/SnipTiles
OutputDir=out
OutputBaseFilename=SnipTiles-Setup
Compression=lzma2/normal
SolidCompression=yes
CloseApplications=yes
RestartApplications=no

[Files]
Source: "stage\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{userprograms}\SnipTiles"; Filename: "{app}\.windows\pythonw.exe"; Parameters: "-B -X utf8 -m sniptiles"; WorkingDir: "{app}"; IconFilename: "{app}\SnipTiles.ico"
Name: "{userdesktop}\SnipTiles"; Filename: "{app}\.windows\pythonw.exe"; Parameters: "-B -X utf8 -m sniptiles"; WorkingDir: "{app}"; IconFilename: "{app}\SnipTiles.ico"

[Run]
Filename: "{app}\.windows\pythonw.exe"; Parameters: "-B -X utf8 -m sniptiles"; WorkingDir: "{app}"; Description: "Open SnipTiles"; Flags: nowait postinstall skipifsilent
