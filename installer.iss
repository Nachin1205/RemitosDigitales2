[Setup]
AppName=Renombrar Remitos
AppVersion=1.0.0
DefaultDirName={pf}\Renombrar Remitos
DefaultGroupName=Renombrar Remitos
OutputDir=installer
OutputBaseFilename=RenombrarRemitosSetup
Compression=lzma
SolidCompression=yes
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64

[Files]
Source: "dist\RenombrarRemitos\*"; DestDir: "{app}"; Flags: recursesubdirs

[Icons]
Name: "{group}\Renombrar Remitos"; Filename: "{app}\RenombrarRemitos.exe"
Name: "{commondesktop}\Renombrar Remitos"; Filename: "{app}\RenombrarRemitos.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Crear acceso directo en el escritorio"; GroupDescription: "Accesos directos:"; Flags: unchecked

[Run]
Filename: "{app}\RenombrarRemitos.exe"; Description: "Abrir Renombrar Remitos"; Flags: nowait postinstall skipifsilent

