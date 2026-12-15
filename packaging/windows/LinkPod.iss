#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{8E4D2C1A-7B3F-4D92-B5E1-3A9F6C2D1108}
AppName=LinkPod
AppVersion={#AppVersion}
AppVerName=LinkPod {#AppVersion} — Tải video từ mọi trang web
AppPublisher=LinkPod Contributors (MIT License)
AppPublisherURL=https://github.com/phuclt093/LinkPod
DefaultDirName={autopf}\LinkPod
DefaultGroupName=LinkPod
AllowNoIcons=yes
LicenseFile=..\..\LICENSE
OutputDir=..\..\dist
OutputBaseFilename=LinkPod-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
SetupIconFile=..\..\platform\windows\linkpod.ico
UninstallDisplayName=LinkPod — Tải video siêu tốc
UninstallDisplayIcon={app}\LinkPod.exe

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Tạo biểu tượng LinkPod trên màn hình nền (Desktop)"; GroupDescription: "Biểu tượng lối tắt:"; Flags: checkedonce

[Files]
Source: "..\..\build-win\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\LinkPod"; Filename: "{app}\LinkPod.exe"
Name: "{group}\Gỡ cài đặt LinkPod"; Filename: "{uninstallexe}"
Name: "{autodesktop}\LinkPod"; Filename: "{app}\LinkPod.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\LinkPod.exe"; Description: "Mở LinkPod ngay bây giờ"; Flags: nowait postinstall skipifsilent runasoriginaluser
Filename: "{app}\LinkPod.exe"; Flags: nowait postinstall skipifnotsilent runasoriginaluser
