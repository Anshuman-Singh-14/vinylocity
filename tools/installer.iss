; Made by tools/build.py --installer. Installs for one user, so it needs no administrator.
#define Version "0.2.0"
[Setup]
AppId={{6B0B5C1E-3F0B-4A53-9B1C-5D1D2E7A9C41}
AppName=Vinylocity
AppVersion={#Version}
AppPublisher=Anshuman Singh
DefaultDirName={localappdata}\Programs\Vinylocity
DefaultGroupName=Vinylocity
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.22000
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=VinylocitySetup
SetupIconFile=..\build\music.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
[Tasks]
Name: video; Description: "Also add the video app (Cinelocity) to the Start menu"
Name: desktop; Description: "Put icons on the desktop"; Flags: unchecked
[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
; The first test builds also held Cinelocity, which has its own installer now.
Type: files; Name: "{autoprograms}\Cinelocity.lnk"; Check: OldCinelocity
Type: files; Name: "{autodesktop}\Cinelocity.lnk"; Check: OldCinelocity
Type: files; Name: "{app}\Cinelocity.exe"
[Files]
Source: "..\dist\app\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
[Icons]
Name: "{autoprograms}\Vinylocity"; Filename: "{app}\Vinylocity.exe"
Name: "{autoprograms}\Cinelocity"; Filename: "{app}\Cinelocity.exe"; Tasks: video
Name: "{autodesktop}\Vinylocity"; Filename: "{app}\Vinylocity.exe"; Tasks: desktop
Name: "{autodesktop}\Cinelocity"; Filename: "{app}\Cinelocity.exe"; Tasks: desktop and video
[Run]
Filename: "{app}\Vinylocity.exe"; Description: "Open Vinylocity"; Flags: nowait postinstall skipifsilent
[Code]
function OldCinelocity: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\Cinelocity.exe'))
    and not FileExists(ExpandConstant('{localappdata}\Programs\Cinelocity\Cinelocity.exe'));
end;
