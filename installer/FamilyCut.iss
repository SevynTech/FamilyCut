; FamilyCut installer (Inno Setup 6). Built by build_dist.py from the files in dist\FamilyCut:
;   ISCC /DAppVersion=<version> /DProfMuteVersion=<version> /DProfMuteSetup=<path>
;        /DSubSyncVersion=<version> /DSubSyncSetup=<path> installer\FamilyCut.iss
;
; It installs for the current user only, without administrator rights, because FamilyCut writes next to its own
; exe: the Python environment, the scan results, the logs and the settings.
;
; ProfMute (which cleans the language) comes with it: its own installer is inside this one and runs silently when
; ProfMute is missing or older than the version inside. It stays a program of its own, with its own Start menu
; entry. When FamilyCut installed it, FamilyCut's uninstaller offers to remove it too (unticked).
; SubSync (which puts the subtitles in step before a scan) comes the same way. ProfMute's installer carries it too, so
; it is only installed here when ProfMute's did not just do it.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef ProfMuteVersion
  #define ProfMuteVersion "0.0.0"
#endif
#ifndef ProfMuteSetup
  #define ProfMuteSetup "..\..\ProfMute\dist\ProfMute-Setup-" + ProfMuteVersion + ".exe"
#endif
#ifndef SubSyncVersion
  #define SubSyncVersion "0.0.0"
#endif
#ifndef SubSyncSetup
  #define SubSyncSetup "..\..\SubSync\dist\SubSync-Setup-" + SubSyncVersion + ".exe"
#endif

[Setup]
AppId={{9B4D7E21-5C3A-4F8B-A6E2-3D1F0C9B7A54}
AppName=FamilyCut
AppVersion={#AppVersion}
AppPublisher=SevynTech
AppPublisherURL=https://github.com/SevynTech/FamilyCut
AppSupportURL=https://github.com/SevynTech/FamilyCut/issues
DefaultDirName={autopf}\FamilyCut
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
; held by every open FamilyCut window (familycut.mark_running): setup and uninstall ask to close FamilyCut first
AppMutex=SevynTech.FamilyCut
; (see ProfMute's installer: uv makes a folder link for Python, which Redirection Guard would refuse)
RedirectionGuard=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=FamilyCut-Setup-{#AppVersion}
SetupIconFile=..\familycut.ico
UninstallDisplayIcon={app}\FamilyCut.exe
UninstallDisplayName=FamilyCut
VersionInfoVersion={#AppVersion}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
; Python and the libraries downloaded at the end (FamilyCut's own; ProfMute's and SubSync's are counted by theirs)
ExtraDiskSpaceRequired=300000000

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut for FamilyCut"; GroupDescription: "Shortcuts:"
Name: "profmuteicon"; Description: "Create a desktop shortcut for &ProfMute too (it can also be used on its own)"; GroupDescription: "Shortcuts:"; Check: ProfMuteNeeded
Name: "subsyncicon"; Description: "Create a desktop shortcut for &SubSync too (it can also be used on its own)"; GroupDescription: "Shortcuts:"; Check: SubSyncNeeded

[Files]
Source: "..\dist\FamilyCut\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "{#ProfMuteSetup}"; DestDir: "{tmp}"; DestName: "ProfMute-Setup.exe"; Flags: deleteafterinstall; Check: ProfMuteNeeded
Source: "{#SubSyncSetup}"; DestDir: "{tmp}"; DestName: "SubSync-Setup.exe"; Flags: deleteafterinstall; Check: SubSyncNeeded

[Icons]
Name: "{autoprograms}\FamilyCut"; Filename: "{app}\FamilyCut.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\FamilyCut"; Filename: "{app}\FamilyCut.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[InstallDelete]
; installing over an older version: make the step below check the libraries again
Type: files; Name: "{app}\.venv\familycut-ready"

[Run]
Filename: "{tmp}\ProfMute-Setup.exe"; Parameters: "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART {code:ProfMuteTasks}"; StatusMsg: "Installing ProfMute {#ProfMuteVersion}, which cleans the language. It downloads about 4.7 GB of libraries, which takes several minutes..."; Flags: waituntilterminated; Check: ProfMuteNeeded; BeforeInstall: Downloading(True); AfterInstall: ProfMuteInstalled
Filename: "{tmp}\SubSync-Setup.exe"; Parameters: "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART {code:SubSyncTasks}"; StatusMsg: "Installing SubSync {#SubSyncVersion}, which puts subtitles in step with their movie. It downloads about 1.5 GB of libraries, which takes a few minutes..."; Flags: waituntilterminated; Check: SubSyncNeeded; BeforeInstall: Downloading(True); AfterInstall: SubSyncInstalled
Filename: "{app}\FamilyCut.exe"; Parameters: "--setup"; StatusMsg: "Downloading Python and the libraries FamilyCut uses, about 100 MB..."; Flags: waituntilterminated; BeforeInstall: Downloading(True); AfterInstall: Downloading(False)
Filename: "{sys}\cmd.exe"; Parameters: "/c winget install --id Gyan.FFmpeg -e --silent --accept-source-agreements --accept-package-agreements"; StatusMsg: "Installing ffmpeg, the free video tool FamilyCut and ProfMute use..."; Flags: waituntilterminated runhidden; Check: FfmpegMissing
Filename: "{app}\FamilyCut.exe"; Description: "Open FamilyCut now"; Flags: nowait postinstall skipifsilent

[Code]
const
  ProfMuteKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{6E1C0B7A-93D4-4F5E-8A27-51B9C2D7E4A3}_is1';
  SubSyncKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{DC677040-BD60-4974-AA40-88BB3B43C18D}_is1';
  OwnKey = 'Software\SevynTech\FamilyCut';

var
  ProfMuteBefore: String;      // the ProfMute version installed before this installer ran ('' = none)
  SubSyncBefore: String;       // the same for SubSync
  RemoveResults, RemoveProfMute, RemoveSubSync: Boolean;

function ProfMuteVersionNow(): String;
begin
  if not RegQueryStringValue(HKCU, ProfMuteKey, 'DisplayVersion', Result) then
    Result := '';
end;

function SubSyncVersionNow(): String;
begin
  if not RegQueryStringValue(HKCU, SubSyncKey, 'DisplayVersion', Result) then
    Result := '';
end;

// "1.7.0" < "1.8.0": compared part by part, as numbers
function OlderThan(A, B: String): Boolean;
var
  X, Y: Integer;
  PA, PB: String;
begin
  Result := False;
  while (A <> '') or (B <> '') do
  begin
    X := Pos('.', A); if X = 0 then begin PA := A; A := ''; end else begin PA := Copy(A, 1, X - 1); Delete(A, 1, X); end;
    Y := Pos('.', B); if Y = 0 then begin PB := B; B := ''; end else begin PB := Copy(B, 1, Y - 1); Delete(B, 1, Y); end;
    if StrToIntDef(PA, 0) < StrToIntDef(PB, 0) then begin Result := True; Exit; end;
    if StrToIntDef(PA, 0) > StrToIntDef(PB, 0) then Exit;
  end;
end;

function InitializeSetup(): Boolean;
begin
  ProfMuteBefore := ProfMuteVersionNow();
  SubSyncBefore := SubSyncVersionNow();
  Result := True;
end;

function ProfMuteNeeded(): Boolean;
begin
  Result := (ProfMuteBefore = '') or OlderThan(ProfMuteBefore, '{#ProfMuteVersion}');
end;

// asked when it is needed, not once at the start: ProfMute's installer, run just before, may have put it in
function SubSyncNeeded(): Boolean;
var
  Now: String;
begin
  Now := SubSyncVersionNow();
  Result := (Now = '') or OlderThan(Now, '{#SubSyncVersion}');
end;

// ProfMute's installer also puts SubSync in when it is missing, so it is told about SubSync's shortcut too
function ProfMuteTasks(Param: String): String;
var
  T: String;
begin
  T := '';
  if WizardIsTaskSelected('profmuteicon') then
    T := 'desktopicon';
  if WizardIsTaskSelected('subsyncicon') then
  begin
    if T <> '' then T := T + ',';
    T := T + 'subsyncicon';
  end;
  Result := '/TASKS="' + T + '"';         // always said, even when empty: its own defaults would differ
end;

function SubSyncTasks(Param: String): String;
begin
  if WizardIsTaskSelected('subsyncicon') then
    Result := '/TASKS="desktopicon"'
  else
    Result := '';
end;

function FfmpegMissing(): Boolean;
begin
  Result := (FileSearch('ffmpeg.exe', GetEnv('PATH')) = '') and
            not FileExists(ExpandConstant('{localappdata}\Microsoft\WinGet\Links\ffmpeg.exe'));
end;

// The downloads report no percentage: keep the bar moving so it does not look stuck.
procedure Downloading(Busy: Boolean);
begin
  if Busy then
    WizardForm.ProgressGauge.Style := npbstMarquee
  else
    WizardForm.ProgressGauge.Style := npbstNormal;
end;

// ProfMute was not on this PC before: FamilyCut installed it, so FamilyCut's uninstaller may offer to remove it.
procedure ProfMuteInstalled();
begin
  Downloading(False);
  if (ProfMuteBefore = '') and (ProfMuteVersionNow() <> '') then
    RegWriteStringValue(HKCU, OwnKey, 'InstalledProfMute', '1');
  if (SubSyncBefore = '') and (SubSyncVersionNow() <> '') then
    RegWriteStringValue(HKCU, OwnKey, 'InstalledSubSync', '1');
end;

// SubSync was not on this PC before (FamilyCut's installer, or ProfMute's run by it, put it in): FamilyCut's
// uninstaller may offer to remove it.
procedure SubSyncInstalled();
begin
  Downloading(False);
  if (SubSyncBefore = '') and (SubSyncVersionNow() <> '') then
    RegWriteStringValue(HKCU, OwnKey, 'InstalledSubSync', '1');
end;

// ---- uninstalling: asked right after Windows' own "Are you sure?", before anything is removed
function AskUninstallChoices(OfferProfMute, OfferSubSync: Boolean): Boolean;
var
  Form: TSetupForm;
  Intro, Note1, Note2, Note3: TNewStaticText;
  Box1, Box2, Box3: TNewCheckBox;
  OkButton: TNewButton;
  H, Y: Integer;
begin
  H := 200;
  if OfferProfMute then H := H + 80;
  if OfferSubSync then H := H + 72;
  Form := CreateCustomForm(ScaleX(480), ScaleY(H), False, True);
  try
    Form.Caption := 'Uninstall FamilyCut';
    Intro := TNewStaticText.Create(Form);
    Intro.Parent := Form;
    Intro.AutoSize := False;
    Intro.WordWrap := True;
    Intro.SetBounds(ScaleX(16), ScaleY(14), Form.ClientWidth - ScaleX(32), ScaleY(44));
    Intro.Caption := 'FamilyCut and what it downloaded into its folder will be removed. Your scans, your choices '
      + 'and your settings are kept, so installing FamilyCut again picks them up.';
    Box1 := TNewCheckBox.Create(Form);
    Box1.Parent := Form;
    Box1.SetBounds(ScaleX(16), ScaleY(66), Form.ClientWidth - ScaleX(32), ScaleY(20));
    Box1.Caption := 'Also remove my scans, choices and settings';
    Box1.Checked := False;
    Note1 := TNewStaticText.Create(Form);
    Note1.Parent := Form;
    Note1.AutoSize := False;
    Note1.WordWrap := True;
    Note1.SetBounds(ScaleX(34), ScaleY(88), Form.ClientWidth - ScaleX(50), ScaleY(40));
    Note1.Caption := 'Your FamilyCut Editions and ProfMute Editions are never removed.';
    Box2 := TNewCheckBox.Create(Form);
    if OfferProfMute then
    begin
      Box2.Parent := Form;
      Box2.SetBounds(ScaleX(16), ScaleY(134), Form.ClientWidth - ScaleX(32), ScaleY(20));
      Box2.Caption := 'Also remove ProfMute';
      Box2.Checked := False;
      Note2 := TNewStaticText.Create(Form);
      Note2.Parent := Form;
      Note2.AutoSize := False;
      Note2.WordWrap := True;
      Note2.SetBounds(ScaleX(34), ScaleY(156), Form.ClientWidth - ScaleX(50), ScaleY(60));
      Note2.Caption := 'FamilyCut installed ProfMute, which also works on its own. Leave this unticked to keep '
        + 'using ProfMute. Its word list and settings are kept either way.';
    end;
    Y := 134;
    if OfferProfMute then Y := 214;
    Box3 := TNewCheckBox.Create(Form);
    if OfferSubSync then
    begin
      Box3.Parent := Form;
      Box3.SetBounds(ScaleX(16), ScaleY(Y), Form.ClientWidth - ScaleX(32), ScaleY(20));
      Box3.Caption := 'Also remove SubSync';
      Box3.Checked := False;
      Note3 := TNewStaticText.Create(Form);
      Note3.Parent := Form;
      Note3.AutoSize := False;
      Note3.WordWrap := True;
      Note3.SetBounds(ScaleX(34), ScaleY(Y + 22), Form.ClientWidth - ScaleX(50), ScaleY(44));
      Note3.Caption := 'FamilyCut installed SubSync, which also works on its own (ProfMute uses it too). Leave '
        + 'this unticked to keep using it.';
    end;
    OkButton := TNewButton.Create(Form);
    OkButton.Parent := Form;
    OkButton.Caption := 'Continue';
    OkButton.ModalResult := mrOk;
    OkButton.Default := True;
    OkButton.Cancel := True;
    OkButton.SetBounds(Form.ClientWidth - ScaleX(96), Form.ClientHeight - ScaleY(36), ScaleX(80), ScaleY(25));
    Form.ActiveControl := OkButton;
    Form.ShowModal();
    RemoveResults := Box1.Checked;
    RemoveProfMute := OfferProfMute and Box2.Checked;
    RemoveSubSync := OfferSubSync and Box3.Checked;
    Result := True;
  finally
    Form.Free();
  end;
end;

// Only what the program itself writes, by name, and then its folder if nothing else is in it: the folder was chosen
// by the user, so it may hold things of theirs (an edition saved there, say).
procedure RemoveOwnFiles();
var
  App: String;
begin
  App := AddBackslash(ExpandConstant('{app}'));
  DelTree(App + 'work', True, True, True);
  DelTree(App + 'log', True, True, True);
  DeleteFile(App + 'familycut_settings.json');
  RemoveDir(ExpandConstant('{app}'));
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Mark, Uninstaller: String;
  Code: Integer;
begin
  if CurUninstallStep = usUninstall then
  begin
    RemoveResults := False;
    RemoveProfMute := False;
    RemoveSubSync := False;
    if not UninstallSilent then
      AskUninstallChoices(RegQueryStringValue(HKCU, OwnKey, 'InstalledProfMute', Mark) and (Mark = '1')
                          and (ProfMuteVersionNow() <> ''),
                          RegQueryStringValue(HKCU, OwnKey, 'InstalledSubSync', Mark) and (Mark = '1')
                          and (SubSyncVersionNow() <> ''));
  end;
  if CurUninstallStep <> usPostUninstall then
    Exit;
  if RemoveResults then
    RemoveOwnFiles();
  if RemoveProfMute and RegQueryStringValue(HKCU, ProfMuteKey, 'UninstallString', Uninstaller) then
    Exec(RemoveQuotes(Uninstaller), '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, Code);
  if RemoveSubSync and RegQueryStringValue(HKCU, SubSyncKey, 'UninstallString', Uninstaller) then
    Exec(RemoveQuotes(Uninstaller), '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, Code);
  if (RemoveProfMute or (ProfMuteVersionNow() = '')) and (RemoveSubSync or (SubSyncVersionNow() = '')) then
    RegDeleteKeyIncludingSubkeys(HKCU, OwnKey);
end;

[UninstallDelete]
; what FamilyCut downloaded or wrote by itself. Kept: the work folder (scans and choices), the logs and the
; settings; "Also remove my scans, choices and settings" removes those too (see [Code]).
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\models"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\launcher\__pycache__"
Type: files; Name: "{app}\setup-log.txt"
Type: files; Name: "{app}\checked-files.json"
