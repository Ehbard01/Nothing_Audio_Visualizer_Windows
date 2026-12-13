[Setup]
AppName=Nothing Audio Visualizer
AppVersion=1.0
AppPublisher=Nothing Audio
DefaultDirName={autopf}\NothingAudio
DefaultGroupName=Nothing Audio Visualizer
OutputDir=installer_out
OutputBaseFilename=NothingAudio_Setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\NothingAudio.exe
Compression=lzma2/ultra64
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\NothingAudio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Nothing Audio Visualizer"; Filename: "{app}\NothingAudio.exe"
Name: "{group}\Удалить Nothing Audio Visualizer"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Nothing Audio Visualizer"; Filename: "{app}\NothingAudio.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\NothingAudio.exe"; Description: "Запустить Nothing Audio Visualizer"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{userappdata}\NothingAudio"