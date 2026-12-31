; Builds Eos-Setup.exe from dist\Eos (see .github/workflows/build-exe.yml).
;   ISCC /DAppVersion=1.3.0 installer\eos.iss
;
; Installs for the current user only, so it never needs admin rights. Running a newer
; setup updates Eos in place. Settings live in %APPDATA%\Eos and are never touched.
;
; The Update button inside Eos runs it as:
;   Eos-Setup.exe /SILENT /SUPPRESSMSGBOXES /NORESTART "/RELAUNCH=<the Eos.exe that was running>"
; Eos starts again afterwards: the new one, or that old one if the update failed.

#ifndef AppVersion
  #error Pass the version: ISCC /DAppVersion=1.2.3 installer\eos.iss
#endif
#define Repo "https://github.com/SmolTheMole/Eos-Break-Reminder"

[Setup]
AppId={{6B0E6C52-3C0B-4C56-9B2F-7A1E05D1E0A5}
AppName=Eos
AppVersion={#AppVersion}
AppVerName=Eos {#AppVersion}
AppPublisher=SmolTheMole
AppPublisherURL={#Repo}
AppUpdatesURL={#Repo}/releases
VersionInfoVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\Eos
PrivilegesRequired=lowest
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; [Code] closes Eos itself
CloseApplications=no
SourceDir=..
OutputDir=dist
OutputBaseFilename=Eos-Setup
SetupIconFile=eos\assets\eos.ico
UninstallDisplayIcon={app}\Eos.exe
UninstallDisplayName=Eos
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes

[Tasks]
Name: "desktopicon"; Description: "Put a shortcut on the desktop"; Flags: unchecked

[InstallDelete]
; libraries of the previous version
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\Eos\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\Eos"; Filename: "{app}\Eos.exe"; WorkingDir: "{app}"; Comment: "Eos break reminder"; AppUserModelID: "Eos.BreakReminder"
Name: "{userdesktop}\Eos"; Filename: "{app}\Eos.exe"; WorkingDir: "{app}"; Comment: "Eos break reminder"; AppUserModelID: "Eos.BreakReminder"; Tasks: desktopicon

[Registry]
; Eos writes this itself when "Start with Windows" is on; only clean it up when uninstalling
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Eos"; Flags: dontcreatekey uninsdeletevalue

[Run]
Filename: "{app}\Eos.exe"; Description: "Start Eos"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Eos.exe"; Flags: nowait; Check: WizardSilent

[Code]
const
  EosMutex = 'Local\Eos.SingleInstance';

var
  Installed: Boolean;

{ True once Eos is gone. When Eos started this update it is already quitting, so give it time first. }
function CloseEos(GraceMs: Integer): Boolean;
var
  Waited, Code: Integer;
begin
  Waited := 0;
  while CheckForMutexes(EosMutex) and (Waited < GraceMs) do begin
    Sleep(200);
    Waited := Waited + 200;
  end;
  if CheckForMutexes(EosMutex) then begin
    Log('Eos is still running; ending it');
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM Eos.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
    Waited := 0;
    while CheckForMutexes(EosMutex) and (Waited < 5000) do begin
      Sleep(200);
      Waited := Waited + 200;
    end;
  end;
  Result := not CheckForMutexes(EosMutex);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Grace: Integer;
begin
  Result := '';
  Grace := 0;
  if WizardSilent then
    Grace := 20000;
  if not CloseEos(Grace) then
    Result := 'Eos is still running. Quit it from its icon in the tray (the ^ next to the clock), then try again.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    Installed := True;
end;

{ An update that failed must not leave you without Eos. }
procedure DeinitializeSetup();
var
  Old: String;
  Code: Integer;
begin
  Old := ExpandConstant('{param:relaunch|}');
  if (not Installed) and (Old <> '') and FileExists(Old) then begin
    Log('update failed; starting the previous Eos again');
    Exec(Old, '', ExtractFileDir(Old), SW_SHOWNORMAL, ewNoWait, Code);
  end;
end;

function InitializeUninstall(): Boolean;
begin
  Result := CloseEos(0);
  if not Result then
    SuppressibleMsgBox('Eos is still running. Quit it from its icon in the tray, then uninstall again.',
      mbError, MB_OK, IDOK);
end;
