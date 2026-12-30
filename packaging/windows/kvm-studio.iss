; The Windows installer, compiled by build.py --installer (Inno Setup 7).
; AppName, AppVersion and Stage come from there.

[Setup]
AppId={{00948D65-F883-4C4C-A78A-8FE943696BAC}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppName}
AppPublisherURL=https://github.com/rm-networks/KVM-Studio
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
LicenseFile={#Stage}\LICENSE.txt
SetupIconFile={#Stage}\kvm-studio.ico
UninstallDisplayIcon={app}\kvm-studio.ico
OutputBaseFilename=kvm-studio-{#AppVersion}-x64-setup
; Program Files: only an administrator can change what everyone runs.
PrivilegesRequired=admin
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
; 64-bit as well, to ask the hypervisor's own library below.
SetupArchitecture=x64
; Version 1903: programs may ask for UTF-8 (qemu\*.manifest).
MinVersion=10.0.18362
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Closing QEMU would cut the VMs it runs: the check below asks instead.
CloseApplications=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Messages]
; Asked once, by the uninstaller itself.
en.ConfirmUninstall=The virtual machines and the settings are kept. To delete them, use "Erase the data of %1" in the Start menu first.%n%nRemove %1?
fr.ConfirmUninstall=Les machines virtuelles et les réglages sont conservés. Pour les supprimer, utilisez d'abord « Effacer les données de %1 » dans le menu Démarrer.%n%nRetirer %1 ?

[CustomMessages]
en.Hypervisor=Turn on the hypervisor of Windows (without it, virtual machines are very slow)
fr.Hypervisor=Activer l'hyperviseur de Windows (sans lui, les machines virtuelles sont très lentes)
en.HypervisorStatus=Turning on the hypervisor of Windows...
fr.HypervisorStatus=Activation de l'hyperviseur de Windows...
en.Preparing=Preparing the first start...
fr.Preparing=Préparation du premier démarrage...
en.StillRunning=%1 or a virtual machine is running. Shut the virtual machines down and close %1, then try again.
fr.StillRunning=%1 ou une machine virtuelle est en cours d'exécution. Éteignez les machines virtuelles et fermez %1, puis réessayez.
en.EraseData=Erase the data of %1
fr.EraseData=Effacer les données de %1
en.Already=%1 is already installed
fr.Already=%1 est déjà installé
en.AlreadyWhat=Version %1 is on this computer, this setup is version %2. What do you want to do?
fr.AlreadyWhat=La version %1 est sur cet ordinateur, ce programme installe la version %2. Que voulez-vous faire ?
en.AlreadyNewer=Version %1 is on this computer, newer than this setup (%2). It cannot be replaced by an older one.
fr.AlreadyNewer=La version %1 est sur cet ordinateur, plus récente que ce programme (%2). Une version plus ancienne ne peut pas la remplacer.
en.AlreadyKept=The virtual machines and the settings are kept in every case.
fr.AlreadyKept=Les machines virtuelles et les réglages sont conservés dans tous les cas.
en.Upgrade=Upgrade to version %1
fr.Upgrade=Mettre à jour vers la version %1
en.Repair=Repair: put every file of the application back
fr.Repair=Réparer : remettre en place tous les fichiers de l'application
en.Remove=Uninstall
fr.Remove=Désinstaller

[Tasks]
Name: "hypervisor"; Description: "{cm:Hypervisor}"; Check: HypervisorOff
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
; An update leaves no file of the version before.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\qemu"

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\python\{#AppName}.exe"; Parameters: "-m kvmstudio"; WorkingDir: "{app}"; IconFilename: "{app}\kvm-studio.ico"; AppUserModelID: "kvm-studio"
Name: "{group}\{cm:EraseData,{#AppName}}"; Filename: "{app}\python\{#AppName}.exe"; Parameters: "-m kvmstudio --uninstall-wizard"; WorkingDir: "{app}"; IconFilename: "{app}\kvm-studio.ico"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\python\{#AppName}.exe"; Parameters: "-m kvmstudio"; WorkingDir: "{app}"; IconFilename: "{app}\kvm-studio.ico"; AppUserModelID: "kvm-studio"; Tasks: desktopicon

[Run]
; Windows examines each new file when it is first read, which took minutes with no window
; to show for it: done here, under the progress bar.
Filename: "{app}\python\python.exe"; Parameters: "-c ""import kvmstudio.app, PyQt6.QtWebEngineWidgets"""; StatusMsg: "{cm:Preparing}"; Flags: runhidden
Filename: "{sys}\dism.exe"; Parameters: "/online /enable-feature /featurename:HypervisorPlatform /all /norestart /quiet"; StatusMsg: "{cm:HypervisorStatus}"; Flags: runhidden; Tasks: hypervisor
Filename: "{app}\python\{#AppName}.exe"; Parameters: "-m kvmstudio"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: postinstall nowait skipifsilent runasoriginaluser; Check: not NeedRestart
; Started by the application itself (backend\windows\updates.py): it opens again.
Filename: "{app}\python\{#AppName}.exe"; Parameters: "-m kvmstudio"; Flags: nowait runasoriginaluser; Check: Reopen

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\qemu"

[UninstallRun]
; Made by the application when a VM has scheduled backups or snapshots.
Filename: "{sys}\schtasks.exe"; Parameters: "/Delete /F /TN ""{#AppName}"""; Flags: runhidden; RunOnceId: "scheduled"

[Registry]
; Written by the application when a VM starts with the session.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "kvm-studio"; Flags: uninsdeletevalue dontcreatekey

[Code]
const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{00948D65-F883-4C4C-A78A-8FE943696BAC}_is1';

var
  // Shown only when the application is there already.
  Already: TInputOptionWizardPage;
  Leaving: Boolean;

procedure InitializeWizard;
var
  Version, What: String;
  Installed, Ours: Int64;
  Order: Integer;
begin
  if not RegQueryStringValue(HKLM, UninstallKey, 'DisplayVersion', Version) then
    Exit;
  Order := 1;
  if StrToVersion(Version, Installed) and StrToVersion('{#AppVersion}', Ours) then
    Order := ComparePackedVersion(Ours, Installed);
  What := 'AlreadyWhat';
  if Order < 0 then
    What := 'AlreadyNewer';
  Already := CreateInputOptionPage(wpWelcome, FmtMessage(CustomMessage('Already'), ['{#AppName}']), '',
    FmtMessage(CustomMessage(What), [Version, '{#AppVersion}']) + #13#10#13#10 + CustomMessage('AlreadyKept'), True, False);
  if Order > 0 then
    Already.Add(FmtMessage(CustomMessage('Upgrade'), ['{#AppVersion}']))
  else if Order = 0 then
    Already.Add(CustomMessage('Repair'));
  Already.Add(CustomMessage('Remove'));
  Already.SelectedValueIndex := 0;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := False;
  if Already <> nil then
    // A silent setup installs, as it always did; the licence was accepted before.
    Result := (PageID = wpLicense) or ((PageID = Already.ID) and WizardSilent);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Uninstaller: String;
  Code: Integer;
begin
  Result := True;
  if (Already = nil) or (CurPageID <> Already.ID) then
    Exit;
  // Uninstall is the last choice.
  if Already.SelectedValueIndex <> Already.CheckListBox.Items.Count - 1 then
    Exit;
  Result := False;
  if RegQueryStringValue(HKLM, UninstallKey, 'UninstallString', Uninstaller) and
     Exec(RemoveQuotes(Uninstaller), '', '', SW_SHOW, ewNoWait, Code) then begin
    Leaving := True;
    WizardForm.Close;
  end else
    MsgBox(SysErrorMessage(Code), mbError, MB_OK);
end;

procedure CancelButtonClick(CurPageID: Integer; var Cancel, Confirm: Boolean);
begin
  // The uninstaller took over: nothing to confirm here.
  Confirm := Confirm and not Leaving;
end;

function WHvGetCapability(Code: Cardinal; var Present: Cardinal; Size: Cardinal; var Written: Cardinal): HResult;
  external 'WHvGetCapability@{sys}\WinHvPlatform.dll stdcall delayload setuponly';

// The same question as the application's (win32.py). The library alone says
// nothing: Windows 10 ships it with the feature off.
function HypervisorOff: Boolean;
var
  Present, Written: Cardinal;
begin
  Result := True;
  Present := 0;
  try
    Result := (WHvGetCapability(0, Present, SizeOf(Present), Written) <> 0) or (Present = 0);
  except
    // No library: the feature was never there.
  end;
end;

function NeedRestart: Boolean;
begin
  Result := WizardIsTaskSelected('hypervisor');
end;

// Windows refuses to write to a program that runs.
function Busy(Name: String): Boolean;
var
  Stream: TFileStream;
begin
  Result := False;
  Name := ExpandConstant('{app}\') + Name;
  if FileExists(Name) then
    try
      Stream := TFileStream.Create(Name, fmOpenReadWrite or fmShareExclusive);
      Stream.Free;
    except
      Result := True;
    end;
end;

function AppRunning: Boolean;
begin
  Result := Busy('python\{#AppName}.exe') or Busy('python\kvm-studio-console.exe') or
    // Those of a version before 1.3.6, or a shortcut it left.
    Busy('python\pythonw.exe') or Busy('python\python.exe');
end;

function StillRunning: Boolean;
begin
  Result := AppRunning or Busy('qemu\qemu-system-x86_64.exe');
end;

function FindWindowEx(Parent, After, ClassName: HWND; Title: String): HWND;
  external 'FindWindowExW@user32.dll stdcall';
function GetClassName(Wnd: HWND; Name: String; Size: Integer): Integer;
  external 'GetClassNameW@user32.dll stdcall';
function SetForegroundWindow(Wnd: HWND): BOOL;
  external 'SetForegroundWindow@user32.dll stdcall';

// As its own close button does. A folder of that name is a window with the same title.
function AskToClose: Boolean;
var
  Wnd: HWND;
  Name: String;
begin
  Result := False;
  Wnd := FindWindowEx(0, 0, 0, '{#AppName}');
  while Wnd <> 0 do begin
    Name := StringOfChar(' ', 64);
    SetLength(Name, GetClassName(Wnd, Name, 64));
    if Pos('Qt', Name) = 1 then begin
      Result := PostMessage(Wnd, 16 {WM_CLOSE}, 0, 0) or Result;
      SetForegroundWindow(Wnd);
    end;
    Wnd := FindWindowEx(0, Wnd, 0, '{#AppName}');
  end;
end;

function Reopen: Boolean;
begin
  Result := ExpandConstant('{param:reopen|0}') = '1';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Tries, Alone: Integer;
  Asked, Shown: Boolean;
begin
  // It may ask about the virtual machines that run, in a window this one would hide,
  // then takes a moment to end. Just started, it has no window yet.
  Asked := False;
  Alone := 0;
  Shown := WizardForm.Visible;
  // Two minutes: it gives the virtual machines one to shut down.
  for Tries := 1 to 480 do begin
    if not StillRunning then
      Break;
    if not AppRunning then
      // Left on their own, the virtual machines go on: only those being cut end by themselves.
      Alone := Alone + 1
    else if not Asked then begin
      Asked := AskToClose;
      if Asked and Shown then
        WizardForm.Hide;
    end;
    if (Alone > 20) or (not Asked and (Tries > 40)) then
      Break;
    Sleep(250);
  end;
  if Shown then
    WizardForm.Show;
  if StillRunning then
    Result := FmtMessage(CustomMessage('StillRunning'), ['{#AppName}'])
  else
    Result := '';
end;

function InitializeUninstall: Boolean;
begin
  Result := not StillRunning;
  if not Result then
    SuppressibleMsgBox(FmtMessage(CustomMessage('StillRunning'), ['{#AppName}']), mbError, MB_OK, IDOK);
end;
