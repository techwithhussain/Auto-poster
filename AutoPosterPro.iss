; Inno Setup Script for AutoPoster Pro
[Setup]
AppName=AutoPoster Pro
AppVersion=1.4.36
AppPublisher=AutoPoster Pro
DefaultDirName={localappdata}\AutoPoster Pro
DefaultGroupName=AutoPoster Pro
OutputDir=dist_installer
OutputBaseFilename=AutoPosterPro_Setup
SetupIconFile=assets\logo.ico
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Additional shortcuts:"

[Files]
Source: "dist\AutoPoster Pro\*"; DestDir: "{app}"; Excludes: ".env"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "dist\AutoPoster Pro\.env"; DestDir: "{app}"; Flags: onlyifdoesntexist
Source: "version.json"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\AutoPoster Pro"; Filename: "{app}\AutoPoster Pro.exe"
Name: "{autodesktop}\AutoPoster Pro"; Filename: "{app}\AutoPoster Pro.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\AutoPoster Pro.exe"; Description: "Launch AutoPoster Pro"; Flags: nowait postinstall skipifsilent

