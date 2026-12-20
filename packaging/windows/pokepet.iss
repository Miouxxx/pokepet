; Inno Setup 6 installer script for Pokepet (per-user, no admin required)
; Compiles dist\Pokepet\ into dist\Pokepet-Setup.exe

#define MyAppName "Pokepet"
#define MyAppVersion "2.0.0"
#define MyAppPublisher "Max Launay-Tronchet"
#define MyAppURL "https://github.com/maxlt/pokepet"
#define MyAppExeName "Pokepet.exe"

[Setup]
AppId={{8E2F4C1B-5A91-4B2C-A4D7-7F8B9C10D205}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile=..\..\LICENSE
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\..\dist
OutputBaseFilename=Pokepet-Setup
SetupIconFile=pokepet.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ChangesEnvironment=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Créer un raccourci sur le &Bureau"; GroupDescription: "Raccourcis :"; Flags: unchecked
Name: "autostart"; Description: "Lancer Pokepet automatiquement au démarrage de &Windows"; GroupDescription: "Démarrage :"; Flags: checkedonce
Name: "addtopath"; Description: "Ajouter Pokepet au &PATH utilisateur (commandes CLI `Pokepet.exe`)"; GroupDescription: "Système :"; Flags: checkedonce

[Files]
Source: "..\..\dist\Pokepet\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
; Clean per-user Windows Startup entry when user checked "Lancer au démarrage de Windows"
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Pokepet"; ValueData: """{app}\{#MyAppExeName}"" --autostart"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Lancer {#MyAppName} maintenant"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\{#MyAppExeName}"; Parameters: "stop"; Flags: runhidden; RunOnceId: "StopPokepetBeforeUninstall"

[Code]
const
  EnvKey = 'Environment';

procedure AddToUserPath(const DirPath: string);
var
  CurPath: string;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, EnvKey, 'Path', CurPath) then
    CurPath := '';
  if Pos(';' + Uppercase(DirPath) + ';', ';' + Uppercase(CurPath) + ';') > 0 then
    Exit;
  if (CurPath <> '') and (CurPath[Length(CurPath)] <> ';') then
    CurPath := CurPath + ';';
  CurPath := CurPath + DirPath;
  RegWriteExpandStringValue(HKEY_CURRENT_USER, EnvKey, 'Path', CurPath);
end;

procedure RemoveFromUserPath(const DirPath: string);
var
  CurPath, UpperCur, UpperTarget, NewPath: string;
  P: Integer;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, EnvKey, 'Path', CurPath) then
    Exit;
  UpperCur := ';' + Uppercase(CurPath) + ';';
  UpperTarget := ';' + Uppercase(DirPath) + ';';
  P := Pos(UpperTarget, UpperCur);
  if P = 0 then
    Exit;
  NewPath := Copy(CurPath, 1, P - 1) + Copy(CurPath, P + Length(DirPath) + 1, MaxInt);
  while (Length(NewPath) > 0) and (NewPath[1] = ';') do
    Delete(NewPath, 1, 1);
  while (Length(NewPath) > 0) and (NewPath[Length(NewPath)] = ';') do
    Delete(NewPath, Length(NewPath), 1);
  StringChangeEx(NewPath, ';;', ';', True);
  RegWriteExpandStringValue(HKEY_CURRENT_USER, EnvKey, 'Path', NewPath);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('addtopath') then
    AddToUserPath(ExpandConstant('{app}'));
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RemoveFromUserPath(ExpandConstant('{app}'));
end;
