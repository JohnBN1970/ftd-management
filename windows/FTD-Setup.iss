[Setup]
AppId=FTD.Management.2027
AppName=FTD Management
AppVersion=0.16.0
DefaultDirName={localappdata}\Programs\FTD Management
DefaultGroupName=FTD Management
PrivilegesRequired=lowest
OutputDir=output
OutputBaseFilename=FTD-Management-Setup
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\FTD-Management.exe
[Files]
Source: "dist\FTD-Management\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{group}\FTD Management"; Filename: "{app}\FTD-Management.exe"
Name: "{userdesktop}\FTD Management"; Filename: "{app}\FTD-Management.exe"
[Run]
Filename: "{app}\FTD-Management.exe"; Description: "FTD Management starten"; Flags: nowait postinstall skipifsilent unchecked
