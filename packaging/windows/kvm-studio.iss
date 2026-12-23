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
; Local sockets with a file name, and the hypervisor platform, came by then.
MinVersion=10.0.17763
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Closing QEMU would cut the VMs it runs: the check below asks instead.
CloseApplications=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[CustomMessages]
en.Hypervisor=Turn on the hypervisor of Windows (without it, virtual machines are very slow)
fr.Hypervisor=Activer l'hyperviseur de Windows (sans lui, les machines virtuelles sont très lentes)
en.HypervisorStatus=Turning on the hypervisor of Windows...
fr.HypervisorStatus=Activation de l'hyperviseur de Windows...
en.StillRunning=%1 or a virtual machine is running. Shut the virtual machines down and close %1, then try again.
fr.StillRunning=%1 ou une machine virtuelle est en cours d'exécution. Éteignez les machines virtuelles et fermez %1, puis réessayez.
en.EraseData=Erase the data of %1
fr.EraseData=Effacer les données de %1
en.Kept=The virtual machines and the settings are kept. To delete them, use "Erase the data of %1" in the Start menu first.%n%nRemove %1?
fr.Kept=Les machines virtuelles et les réglages sont conservés. Pour les supprimer, utilisez d'abord « Effacer les données de %1 » dans le menu Démarrer.%n%nRetirer %1 ?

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
Name: "{group}\{#AppName}"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m kvmstudio"; WorkingDir: "{app}"; IconFilename: "{app}\kvm-studio.ico"; AppUserModelID: "kvm-studio"
Name: "{group}\{cm:EraseData,{#AppName}}"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m kvmstudio --uninstall-wizard"; WorkingDir: "{app}"; IconFilename: "{app}\kvm-studio.ico"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m kvmstudio"; WorkingDir: "{app}"; IconFilename: "{app}\kvm-studio.ico"; AppUserModelID: "kvm-studio"; Tasks: desktopicon

[Run]
Filename: "{sys}\dism.exe"; Parameters: "/online /enable-feature /featurename:HypervisorPlatform /all /norestart /quiet"; StatusMsg: "{cm:HypervisorStatus}"; Flags: runhidden; Tasks: hypervisor
Filename: "{app}\python\pythonw.exe"; Parameters: "-m kvmstudio"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: postinstall nowait skipifsilent runasoriginaluser; Check: not NeedRestart

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\qemu"

[Registry]
; Written by the application when a VM starts with the session.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "kvm-studio"; Flags: uninsdeletevalue dontcreatekey

[Code]
// The library is there only once the feature is on.
function HypervisorOff: Boolean;
begin
  Result := not FileExists(ExpandConstant('{sys}\WinHvPlatform.dll'));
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

function StillRunning: Boolean;
begin
  Result := Busy('qemu\qemu-system-x86_64.exe') or Busy('python\pythonw.exe') or Busy('python\python.exe');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  if StillRunning then
    Result := FmtMessage(CustomMessage('StillRunning'), ['{#AppName}'])
  else
    Result := '';
end;

function InitializeUninstall: Boolean;
begin
  Result := not StillRunning;
  if not Result then
    SuppressibleMsgBox(FmtMessage(CustomMessage('StillRunning'), ['{#AppName}']), mbError, MB_OK, IDOK)
  else
    Result := SuppressibleMsgBox(FmtMessage(CustomMessage('Kept'), ['{#AppName}']), mbConfirmation, MB_YESNO, IDYES) = IDYES;
end;
