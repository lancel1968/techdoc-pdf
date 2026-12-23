[Setup]
AppId=TechDocPDF
AppName=TechDoc PDF
AppVersion=0.1.0
DefaultDirName={localappdata}\Programs\TechDocPDF
DefaultGroupName=TechDoc PDF
PrivilegesRequired=lowest
OutputDir=installer-output
OutputBaseFilename=TechDoc-PDF-Setup
Compression=lzma2
SolidCompression=yes
[Files]
Source: "dist\TechDocPDF\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{userdesktop}\TechDoc PDF"; Filename: "{app}\TechDocPDF.exe"
Name: "{group}\TechDoc PDF"; Filename: "{app}\TechDocPDF.exe"
