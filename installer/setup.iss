; EPANET Auto-Sizer: one-file installer (EN / FR), for the current user, without administrator rights.
; Built by:  python build_dist.py --installer
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef BundleDir
  #define BundleDir "..\dist\EPANET-AutoSizer"
#endif
#ifndef OutDir
  #define OutDir "..\dist"
#endif
; Author, AuthorEmail and AuthorPage come from engine/about.py, through build_dist.py
#define AppName "EPANET Auto-Sizer"
#define ExeName "EPANET-AutoSizer.exe"

[Setup]
AppId={{82859CBB-1CA5-483D-BD0D-5F3B65FF1AD2}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#Author}
AppContact={#AuthorEmail}
AppPublisherURL={#AuthorPage}
AppCopyright=Copyright (C) {#Author}
VersionInfoVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\EPANET-AutoSizer
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DisableDirPage=yes
DisableProgramGroupPage=yes
ShowLanguageDialog=yes
WizardStyle=modern
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#ExeName}
UninstallDisplayName={#AppName}
CloseApplications=no
OutputDir={#OutDir}
OutputBaseFilename=EPANET-AutoSizer-Setup
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[CustomMessages]
en.TaskStartup=Start with Windows, so the Auto-Size button appears beside EPANET
fr.TaskStartup=Démarrer avec Windows, pour afficher le bouton Dimensionner à côté d'EPANET
en.OpenNow=Open EPANET Auto-Sizer now
fr.OpenNow=Ouvrir EPANET Auto-Sizer maintenant
en.ReadGuide=Read the beginner's guide
fr.ReadGuide=Lire le guide du débutant
en.GuideName=EPANET Auto-Sizer - Beginner's guide
fr.GuideName=EPANET Auto-Sizer - Guide du débutant
en.ButtonName=EPANET Auto-Sizer - Button beside EPANET
fr.ButtonName=EPANET Auto-Sizer - Bouton à côté d'EPANET
en.WindowOpen=An EPANET Auto-Sizer window is open.%n%nSave your work, close the window, then click Retry.
fr.WindowOpen=Une fenêtre d'EPANET Auto-Sizer est ouverte.%n%nEnregistrez votre travail, fermez la fenêtre, puis cliquez sur Réessayer.
en.StillOpen=EPANET Auto-Sizer is still open. Close it, then try again.
fr.StillOpen=EPANET Auto-Sizer est encore ouvert. Fermez-le, puis recommencez.
en.NoEpanet=EPANET 2.2 was not found on this computer.%n%nEPANET Auto-Sizer works, but you need EPANET 2.2 to draw your networks. It is free.%n%nOpen the official download page now?
fr.NoEpanet=EPANET 2.2 est introuvable sur cet ordinateur.%n%nEPANET Auto-Sizer fonctionne, mais il vous faut EPANET 2.2 pour dessiner vos réseaux. Il est gratuit.%n%nOuvrir la page de téléchargement officielle maintenant ?

[Tasks]
Name: "startup"; Description: "{cm:TaskStartup}"
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
; An update must not leave files of the old version behind
Type: filesandordirs; Name: "{app}\_internal"
; Their names depend on the language chosen
Type: files; Name: "{autoprograms}\{#AppName}\*.lnk"

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Excludes: "Install_*.bat,Uninstall_*.bat,README.txt"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\EPANET_AutoSizer_Beginner_Guide.pdf"; DestDir: "{app}\Guide"; DestName: "Guide_en.pdf"; Flags: ignoreversion
Source: "..\EPANET_AutoSizer_Guide_Debutant_FR.pdf"; DestDir: "{app}\Guide"; DestName: "Guide_fr.pdf"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}\{#AppName}"; Filename: "{app}\{#ExeName}"; Parameters: "--gui"
Name: "{autoprograms}\{#AppName}\{cm:ButtonName}"; Filename: "{app}\{#ExeName}"
Name: "{autoprograms}\{#AppName}\{cm:GuideName}"; Filename: "{app}\Guide\Guide_{language}.pdf"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#ExeName}"; Parameters: "--gui"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "EPANETAutoSizer"; ValueData: """{app}\{#ExeName}"""; Tasks: startup
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "EPANETAutoSizer"; Flags: deletevalue; Tasks: not startup

[Run]
Filename: "{app}\{#ExeName}"; Flags: nowait; Tasks: startup
Filename: "{app}\{#ExeName}"; Parameters: "--gui"; Description: "{cm:OpenNow}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Guide\Guide_{language}.pdf"; Description: "{cm:ReadGuide}"; Flags: shellexec nowait postinstall skipifsilent unchecked skipifdoesntexist

[UninstallDelete]
Type: filesandordirs; Name: "{userappdata}\EPANET-AutoSizer"

[Code]
const
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';
  EpanetPage = 'https://www.epa.gov/water-research/epanet';

{ The user closes any window with work in it; the small button beside EPANET is closed for them. }
function CloseTool: Boolean;
var
  Code: Integer;
begin
  while FindWindowByWindowName('{#AppName}') <> 0 do
    if SuppressibleMsgBox(CustomMessage('WindowOpen'), mbError, MB_RETRYCANCEL, IDCANCEL) <> IDRETRY then
    begin
      Result := False;
      Exit;
    end;
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM {#ExeName}', '', SW_HIDE, ewWaitUntilTerminated, Code);
  if Code = 0 then
    Sleep(1500);
  Result := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  if CloseTool then
    Result := ''
  else
    Result := CustomMessage('StillOpen');
end;

function EpanetFound: Boolean;
begin
  Result := FileExists(ExpandConstant('{commonpf32}\EPANET 2.2\Epanet2w.exe'))
    or FileExists(ExpandConstant('{commonpf64}\EPANET 2.2\Epanet2w.exe'))
    or FileExists(ExpandConstant('{commonpf32}\EPANET2\Epanet2w.exe'))
    or (GetEnv('EPANET2W_EXE') <> '');
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Settings: String;
  Code: Integer;
begin
  if CurStep = ssInstall then
  begin
    { The tool opens in the language chosen here, unless the user already chose one in the tool }
    Settings := ExpandConstant('{userappdata}\EPANET-AutoSizer');
    if not FileExists(Settings + '\settings.json') and ForceDirectories(Settings) then
      SaveStringToFile(Settings + '\settings.json', '{"language": "' + ActiveLanguage + '"}', False);
  end;
  if (CurStep = ssPostInstall) and not EpanetFound then
    if SuppressibleMsgBox(CustomMessage('NoEpanet'), mbInformation, MB_YESNO, IDNO) = IDYES then
      ShellExecAsOriginalUser('open', EpanetPage, '', '', SW_SHOWNORMAL, ewNoWait, Code);
end;

function InitializeUninstall: Boolean;
begin
  Result := CloseTool;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Command: String;
begin
  { Only our own start-up entry: another copy (the ZIP version) may have written this value since }
  if CurUninstallStep = usUninstall then
    if RegQueryStringValue(HKCU, RunKey, 'EPANETAutoSizer', Command) then
      if Pos(Lowercase(ExpandConstant('{app}')), Lowercase(Command)) > 0 then
        RegDeleteValue(HKCU, RunKey, 'EPANETAutoSizer');
end;
