; Inno Setup script for the Micro View installer.
;
; Author: David Libby
;
; Build, after PyInstaller has made dist\MicroView:
;     ISCC /DAppVersion=1.4.0 packaging\installer.iss
; The result is dist\MicroView-Setup-1.4.0.exe.
;
; The installer needs no administrator rights. By default it installs for the
; current user only, in the user's own program folder. The user's settings,
; pictures and projects are in other folders and are not touched, also not by
; the uninstaller.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
; AppId identifies the app for updates and for the uninstaller. Never change it.
AppId={{6E0B3C52-8A4F-4C1D-9B7E-2F5A1D3C7E90}
AppName=Micro View
AppVersion={#AppVersion}
AppPublisher=David Libby
AppPublisherURL=https://github.com/Jellono/MicroView
AppSupportURL=https://github.com/Jellono/MicroView/issues
AppUpdatesURL=https://github.com/Jellono/MicroView/releases
DefaultDirName={autopf}\MicroView
DefaultGroupName=Micro View
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LICENSE
SetupIconFile=..\microview\icon.ico
UninstallDisplayIcon={app}\MicroView.exe
UninstallDisplayName=Micro View
OutputDir=..\dist
OutputBaseFilename=MicroView-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a shortcut on the desktop"; Flags: unchecked

[Files]
Source: "..\dist\MicroView\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\Micro View"; Filename: "{app}\MicroView.exe"
Name: "{group}\Uninstall Micro View"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Micro View"; Filename: "{app}\MicroView.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\MicroView.exe"; Description: "Start Micro View"; Flags: nowait postinstall skipifsilent
; An update from inside the app runs this setup program without the wizard pages, and
; with /RELAUNCH=1 (see microview/update.py). The app is then started again at the end.
Filename: "{app}\MicroView.exe"; Flags: nowait skipifnotsilent runasoriginaluser; Check: Relaunch

[Code]
{ True when the app started this setup program for an update, with /RELAUNCH=1. }
function Relaunch: Boolean;
begin
  Result := ExpandConstant('{param:RELAUNCH|0}') = '1';
end;

{ True when MicroView.exe is in use. Windows does not let a program write to an .exe file
  that runs, so this also finds a window of a different user. The file stays as it is. }
function AppIsOpen: Boolean;
var
  Exe: String;
  F: TFileStream;
begin
  Result := False;
  Exe := ExpandConstant('{app}\MicroView.exe');
  if not FileExists(Exe) then
    Exit;
  try
    F := TFileStream.Create(Exe, fmOpenReadWrite or fmShareDenyNone);
    F.Free;
  except
    Result := True;
  end;
end;

{ The uninstaller calls this first. Windows cannot delete a program that runs, so most of the
  program files would stay. The user must close Micro View, or stop the removal.
  This is not done with AppMutex, because that also stops the setup program. An update from
  inside the app starts the setup program while the app is still closing.
  An uninstall with /SUPPRESSMSGBOXES cannot ask. It stops, and nothing is removed. }
function InitializeUninstall: Boolean;
var
  Tries: Integer;
begin
  Result := True;
  { A program that is just closing, or a virus scanner, can hold the file for a moment. }
  Tries := 0;
  while AppIsOpen and (Tries < 10) do
  begin
    Sleep(300);
    Tries := Tries + 1;
  end;
  while Result and AppIsOpen do
    Result := SuppressibleMsgBox('Micro View is open.' + #13#10#13#10 +
      'Close Micro View, and then click Retry.' + #13#10 +
      'Click Cancel to keep Micro View on this computer.',
      mbError, MB_RETRYCANCEL, IDCANCEL) = IDRETRY;
end;
