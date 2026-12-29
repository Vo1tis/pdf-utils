#ifndef PayloadDir
  #error Run build_installer.py to supply the portable app files.
#endif

#define AppVersion "0.5.0"
#define IconName "PDF-Utils-" + Copy(GetSHA256OfFile(SourcePath + "..\assets\PDF-Utils.ico"), 1, 12) + ".ico"
#define ProductId "{202231D2-092A-4E95-A6CD-B2D154D05107}"

[Setup]
AppId={{#ProductId}
AppName=PDF Utils
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\PDF Utils
DefaultGroupName=PDF Utils
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
UninstallDisplayIcon={app}\PDF-Utils.exe
SetupIconFile=..\assets\PDF-Utils.ico
OutputBaseFilename=PDF-Utils-windows-x64-setup
Compression=lzma2/fast
WizardStyle=modern
ArchiveExtraction=full
UsePreviousTasks=no
SetupLogging=yes

[Tasks]
Name: "cad"; Description: "Install CAD support (DWG and DXF)"; Flags: unchecked

Name: "office"; Description: "Enable Office to PDF (set up LibreOffice on first launch if needed)"; Flags: unchecked
Name: "ocr"; Description: "Searchable PDF (Experimental) - set up OCR on first launch"; Flags: unchecked

[Files]
Source: "..\assets\PDF-Utils.ico"; DestDir: "{app}\assets"; DestName: "{#IconName}"; Flags: ignoreversion
Source: "{#PayloadDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{tmp}\pdf-utils-librecad\*"; DestDir: "{app}\cad-tools\librecad"; Flags: external ignoreversion recursesubdirs createallsubdirs uninsneveruninstall; AfterInstall: RecordPrivateTool; Check: InstallLibreCAD
Source: "{tmp}\pdf-utils-libredwg\libredwg-0.dll"; DestDir: "{app}\cad-tools\libredwg"; Flags: external ignoreversion uninsneveruninstall; AfterInstall: RecordPrivateTool; Check: InstallLibreDWG
Source: "{tmp}\pdf-utils-libredwg\libiconv-2.dll"; DestDir: "{app}\cad-tools\libredwg"; Flags: external ignoreversion uninsneveruninstall; AfterInstall: RecordPrivateTool; Check: InstallLibreDWG
Source: "{tmp}\pdf-utils-libredwg\README.txt"; DestDir: "{app}\cad-tools\libredwg"; Flags: external ignoreversion uninsneveruninstall; AfterInstall: RecordPrivateTool; Check: InstallLibreDWG
Source: "{tmp}\pdf-utils-libredwg\dwg2dxf.exe"; DestDir: "{app}\cad-tools\libredwg"; Flags: external ignoreversion uninsneveruninstall; AfterInstall: RecordPrivateTool; Check: InstallLibreDWG
Source: "{tmp}\librecad-path.txt"; DestDir: "{app}\cad-tools"; Flags: external ignoreversion; Check: ConfigureLibreCAD

Source: "{tmp}\pdf-utils-addon\cad-tools\*"; DestDir: "{app}\cad-tools"; Flags: external ignoreversion recursesubdirs createallsubdirs; Check: InstallAddon

[UninstallDelete]
Type: files; Name: "{app}\office.request"
Type: files; Name: "{app}\ocr.request"

[Icons]
Name: "{group}\PDF Utils"; Filename: "{app}\PDF-Utils.exe"; IconFilename: "{app}\assets\{#IconName}"

[Run]
Filename: "{app}\PDF-Utils.exe"; Description: "Open PDF Utils"; Flags: postinstall nowait skipifsilent; Check: CanLaunchApp

[Code]
const
  AddonName = 'Addon-CAD-windows-x64.zip';
  AddonHash = '{#CADHash}';
  AddonURL = 'https://github.com/Vo1tis/pdf-utils/releases/download/v{#AppVersion}/';
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#ProductId}_is1';
  VcRuntimeURL = 'https://download.visualstudio.microsoft.com/download/pr/c5d455ba-0384-409f-a5c4-c8faba4b0205/7ACA0477C32519E54D888102ECF02495C8C05F83D61858A73BF75958DDC29835/VC_redist.x64.exe';
  VcRuntimeHash = '7ACA0477C32519E54D888102ECF02495C8C05F83D61858A73BF75958DDC29835';
  LibreCADURL = 'https://github.com/LibreCAD/LibreCAD/releases/download/v2.2.1.6/LibreCAD-v2.2.1.6-win64-msvc.exe';
  LibreCADHash = '0CD876D0E3FBFCDCDB85E5019080ACA243908F4AD5C3B3C93A55EE9BA154F95B';
  LibreCADExeHash = '2B375DCAE17DA11F95C207ABAF81BEE9D571CB535B5B8B18DA966859F4681D00';
  LibreDWGURL = 'https://github.com/LibreDWG/libredwg/releases/download/0.15/libredwg-0.15-win64.zip';
  LibreDWGHash = 'D1470A554DF855D6ADC6423E6E6DC564FF1AC64506D552C34816CE6B454E23DA';
  SevenZipURL = 'https://github.com/ip7z/7zip/releases/download/26.06/7z2606-x64.exe';
  SevenZipHash = '9B697F65ECC2D9B0152F5EE96D72DDE522A7827690349D9307935DACF40F42EC';

var
  DesktopShortcut: TNewCheckListBox;
  DownloadPage: TDownloadWizardPage;
  RestartPending: Boolean;
  LibreCADPrepared: Boolean;
  LibreDWGPrepared: Boolean;
  LibreCADConfigured: Boolean;
  CADProblem: String;
  AddonPrepared: Boolean;
  UpdateFrom: String;

function InitializeSetup: Boolean;
var
  Installed, Directory, ProgramPath: String;
  ExistingVersion, SetupVersion: Int64;
  Choice, ExitCode: Integer;
begin
  Result := True;
  if not RegQueryStringValue(HKCU, UninstallKey, 'DisplayVersion', Installed) or
     not RegQueryStringValue(HKCU, UninstallKey, 'InstallLocation', Directory) or
     (Directory = '') then
    Exit;
  ProgramPath := AddBackslash(Directory) + 'PDF-Utils.exe';
  if not FileExists(ProgramPath) then
    Exit;
  if not StrToVersion(Installed, ExistingVersion) or
     not StrToVersion('{#AppVersion}', SetupVersion) then
    Exit;

  Log('Found PDF Utils ' + Installed + ' at ' + Directory);
  if ComparePackedVersion(ExistingVersion, SetupVersion) < 0 then
  begin
    UpdateFrom := Installed;
    Exit;
  end;

  Result := False;
  if ComparePackedVersion(ExistingVersion, SetupVersion) > 0 then
  begin
    Log('A newer version is installed. Skipping automatic downgrade.');
    if not WizardSilent then
      Result := TaskDialogMsgBox('PDF Utils ' + Installed + ' is newer than this installer.',
        'Going back to {#AppVersion} will replace the installed program.',
        mbConfirmation, MB_YESNO, ['Keep ' + Installed, 'Downgrade to {#AppVersion}'], 0) = IDNO;
    Exit;
  end;

  Log('PDF Utils {#AppVersion} is already installed.');
  if WizardSilent then
    Exit;
  Choice := TaskDialogMsgBox('PDF Utils {#AppVersion} is already installed.',
    'You can reinstall to repair the app or add CAD support.', mbConfirmation,
    MB_YESNOCANCEL, ['Open PDF Utils', 'Reinstall', 'Cancel'], 0);
  if Choice = IDNO then
    Result := True
  else if Choice = IDYES then
    if not Exec(ProgramPath, '', Directory, SW_SHOWNORMAL, ewNoWait, ExitCode) then
      MsgBox('Could not open PDF Utils. Run Setup again and choose Reinstall.', mbError, MB_OK);
end;

procedure InitializeWizard;
begin
  DownloadPage := CreateDownloadPage('Getting setup files', 'Please wait while Setup downloads the tools you need.', nil);
  DownloadPage.ShowBaseNameInsteadOfUrl := True;
end;

function Fetch(const URL, FileName, ExpectedHash: String): String;
begin
  DownloadPage.Clear;
  DownloadPage.Add(URL, FileName, ExpectedHash);
  DownloadPage.Show;
  try
    DownloadPage.Download;
    Result := ExpandConstant('{tmp}\') + FileName;
  finally
    DownloadPage.Hide;
  end;
end;

function RuntimeFileReady(const Name: String): Boolean;
var
  Version: Int64;
begin
  Result := False;
  if GetPackedVersion(ExpandConstant('{sys}\') + Name, Version) then
    Result := ComparePackedVersion(Version, PackVersionComponents(14, 44, 35211, 0)) >= 0;
end;

function RuntimeReady: Boolean;
begin
  Result := RuntimeFileReady('msvcp140.dll') and RuntimeFileReady('vcruntime140.dll') and
    RuntimeFileReady('vcruntime140_1.dll');
end;

function PrepareRuntime(var NeedsRestart: Boolean): String;
var
  Installer: String;
  ExitCode: Integer;
begin
  Result := '';
  if RuntimeReady then
  begin
    Log('A compatible x64 Visual C++ runtime is already present.');
    Exit;
  end;

  try
    Installer := Fetch(VcRuntimeURL, 'vc_redist.x64.exe', VcRuntimeHash);
    if not ShellExec('runas', Installer, '/install /quiet /norestart', '', SW_SHOWNORMAL, ewWaitUntilTerminated, ExitCode) then
      RaiseException('Windows could not start the Microsoft installer. Approve its permission prompt and try again.');
    Log(Format('Visual C++ installer returned %d.', [ExitCode]));
    RestartPending := ExitCode = 3010;
    if RuntimeReady then
      Exit;
    if RestartPending then
    begin
      NeedsRestart := True;
      Result := 'Restart Windows to finish installing Visual C++, then run PDF Utils Setup again.';
    end
    else
      Result := Format('The x64 Visual C++ runtime is still missing after setup (code %d).', [ExitCode]);
  except
    Result := 'Could not set up the x64 Visual C++ runtime. ' + GetExceptionMessage;
  end;
end;

function CompatibleLibreCAD(const FileName: String): Boolean;
begin
  Result := False;
  if FileExists(FileName) then
    Result := CompareText(GetSHA256OfFile(FileName), LibreCADExeHash) = 0;
end;

function FindLibreCAD: String;
var
  Candidate, InstallDir: String;
begin
  Result := '';
  Candidate := ExpandConstant('{app}\cad-tools\librecad\LibreCAD.exe');
  if not CompatibleLibreCAD(Candidate) then
    Candidate := FileSearch('LibreCAD.exe', GetEnv('PATH'));
  if not CompatibleLibreCAD(Candidate) then
    Candidate := ExpandConstant('{commonpf64}\LibreCAD\LibreCAD.exe');
  if not CompatibleLibreCAD(Candidate) then
    if RegQueryStringValue(HKLM64, 'Software\LibreCAD', '', InstallDir) and (InstallDir <> '') then
      Candidate := AddBackslash(InstallDir) + 'LibreCAD.exe';
  if CompatibleLibreCAD(Candidate) then
    Result := Candidate;
end;

procedure PrepareLibreCAD;
var
  Candidate, PackageFile, Extractor, Destination, ScratchLibreCAD: String;
  ExitCode: Integer;
begin
  Candidate := FindLibreCAD;
  if Candidate = '' then
  begin
    if DirExists(ExpandConstant('{app}\cad-tools\librecad')) then
      RaiseException('The local LibreCAD directory already exists. Move it aside before retrying.');
    PackageFile := Fetch(LibreCADURL, 'LibreCAD-v2.2.1.6-win64-msvc.exe', LibreCADHash);
    Extractor := Fetch(SevenZipURL, '7z2606-x64.exe', SevenZipHash);
    MapArchiveExtensions('.exe', '.7z');
    ExtractArchive(Extractor, ExpandConstant('{tmp}\pdf-utils-7zip'), '', True, nil);

    Destination := ExpandConstant('{tmp}\pdf-utils-librecad');
    if not ForceDirectories(Destination) then
      RaiseException('Could not create the LibreCAD staging folder.');
    if not Exec(ExpandConstant('{tmp}\pdf-utils-7zip\7z.exe'),
      'x -y -bb0 -bso0 -bsp0 -xr!$* -x!Uninstall.exe -o' + AddQuotes(Destination) + ' ' + AddQuotes(PackageFile),
      '', SW_HIDE, ewWaitUntilTerminated, ExitCode) then
      RaiseException('Could not start the LibreCAD extractor.');
    if ExitCode <> 0 then
      RaiseException(Format('Could not extract LibreCAD (code %d).', [ExitCode]));
    ScratchLibreCAD := AddBackslash(Destination) + 'LibreCAD.exe';
    if not CompatibleLibreCAD(ScratchLibreCAD) then
      RaiseException('The extracted LibreCAD executable did not match the tested version.');
    Candidate := ExpandConstant('{app}\cad-tools\librecad\LibreCAD.exe');
    LibreCADPrepared := True;
    Log('Prepared an app-local copy of LibreCAD.');
  end
  else
    Log('Reusing the tested LibreCAD version at ' + Candidate);

  if not SaveStringToFile(ExpandConstant('{tmp}\librecad-path.txt'), UTF8Encode(Candidate), False) then
    RaiseException('Could not save the LibreCAD path.');
  LibreCADConfigured := True;
end;

function HasLibreDWGFiles(const Directory: String): Boolean;
begin
  Result := FileExists(Directory + '\dwg2dxf.exe') and FileExists(Directory + '\libredwg-0.dll') and
    FileExists(Directory + '\libiconv-2.dll');
end;

procedure PrepareLibreDWG;
var
  PackageFile, Destination: String;
begin
  if HasLibreDWGFiles(ExpandConstant('{app}\cad-tools\libredwg')) or
    HasLibreDWGFiles(ExpandConstant('{app}\libredwg')) or (FileSearch('dwg2dxf.exe', GetEnv('PATH')) <> '') then
  begin
    Log('Reusing the available LibreDWG helper.');
    Exit;
  end;
  if DirExists(ExpandConstant('{app}\cad-tools\libredwg')) then
    RaiseException('The local LibreDWG directory already exists. Move it aside before retrying.');
  PackageFile := Fetch(LibreDWGURL, 'libredwg-0.15-win64.zip', LibreDWGHash);
  Destination := ExpandConstant('{tmp}\pdf-utils-libredwg');
  ExtractArchive(PackageFile, Destination, '', True, nil);
  if not HasLibreDWGFiles(Destination) or not FileExists(Destination + '\README.txt') then
    RaiseException('The LibreDWG archive did not contain the expected files.');
  LibreDWGPrepared := True;
  Log('Prepared an app-local copy of the LibreDWG helper.');
end;

function InstallAddon: Boolean;
begin
  Result := AddonPrepared;
end;

procedure PrepareAddon;
var
  PackageFile, Destination: String;
begin
  PackageFile := ExpandConstant('{src}\') + AddonName;
  if not FileExists(PackageFile) then
    PackageFile := Fetch(AddonURL + AddonName, AddonName, AddonHash);
  if CompareText(GetSHA256OfFile(PackageFile), AddonHash) <> 0 then
    RaiseException('The CAD add-on does not match this installer.');
  Destination := ExpandConstant('{tmp}\pdf-utils-addon');
  ExtractArchive(PackageFile, Destination, '', True, nil);
  if not FileExists(Destination + '\cad-tools\PDF-Utils-CAD-v1.exe') then
    RaiseException('The CAD add-on is missing its drawing converter.');
  AddonPrepared := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  LibreCADPrepared := False;
  LibreDWGPrepared := False;
  LibreCADConfigured := False;
  AddonPrepared := False;
  CADProblem := '';
  Result := PrepareRuntime(NeedsRestart);
  if (Result <> '') or not WizardIsTaskSelected('cad') then
    Exit;

  try
    PrepareAddon;
    PrepareLibreCAD;
    PrepareLibreDWG;
  except
    CADProblem := GetExceptionMessage;
    Log('Optional CAD setup could not finish: ' + CADProblem);
  end;
end;

function InstallLibreCAD: Boolean;
begin
  Result := LibreCADPrepared;
end;

function InstallLibreDWG: Boolean;
begin
  Result := LibreDWGPrepared;
end;

function ConfigureLibreCAD: Boolean;
begin
  Result := LibreCADConfigured;
end;

function NeedRestart: Boolean;
begin
  Result := RestartPending;
end;

function CanLaunchApp: Boolean;
begin
  Result := not RestartPending;
end;

function DesktopLink: String;
begin
  Result := ExpandConstant('{userdesktop}\PDF Utils.lnk');
end;

procedure SHChangeNotify(Event, Flags: LongWord; Path: String; Unused: Integer);
  external 'SHChangeNotify@shell32.dll stdcall';

procedure RefreshDesktopIcon;
var
  Shell, Link: Variant;
begin
  if not FileExists(DesktopLink) then
    Exit;
  try
    Shell := CreateOleObject('WScript.Shell');
    Link := Shell.CreateShortcut(DesktopLink);
    if CompareText(Link.TargetPath, ExpandConstant('{app}\PDF-Utils.exe')) <> 0 then
      Exit;
    Link.IconLocation := ExpandConstant('{app}\assets\{#IconName}') + ',0';
    Link.Save;
    { SHCNE_UPDATEITEM, SHCNF_PATHW }
    SHChangeNotify($2000, $5, DesktopLink, 0);
  except
    Log('Could not refresh the desktop icon: ' + GetExceptionMessage);
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpReady) and (UpdateFrom <> '') then
  begin
    WizardForm.ReadyLabel.Caption := 'Update PDF Utils from ' + UpdateFrom + ' to {#AppVersion}.';
    WizardForm.NextButton.Caption := '&Update';
  end;
  if (CurPageID <> wpFinished) or WizardSilent then
    Exit;

  { Inno's postinstall list is populated only when the finished page is shown. }
  DesktopShortcut := TNewCheckListBox.Create(WizardForm);
  DesktopShortcut.Parent := WizardForm.FinishedPage;
  DesktopShortcut.BorderStyle := bsNone;
  DesktopShortcut.Color := WizardForm.RunList.Color;
  DesktopShortcut.AddCheckBox('Create shortcut', '', 0, False, True, False, False, nil);
  DesktopShortcut.Left := WizardForm.RunList.Left;
  DesktopShortcut.Width := WizardForm.RunList.Width;
  DesktopShortcut.Height := ScaleY(22);
  DesktopShortcut.Top := WizardForm.RunList.Top;
  if WizardForm.RunList.Visible then
  begin
    WizardForm.RunList.Height := ScaleY(24);
    DesktopShortcut.Top := WizardForm.RunList.Top + WizardForm.RunList.Height;
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  ProgramPath: String;
begin
  Result := True;
  if (CurPageID <> wpFinished) or (DesktopShortcut = nil) then
    Exit;
  if not DesktopShortcut.Checked[0] or FileExists(DesktopLink) then
    Exit;
  ProgramPath := ExpandConstant('{app}\PDF-Utils.exe');
  try
    CreateShellLink(DesktopLink, 'PDF Utils', ProgramPath, '', ExpandConstant('{app}'),
      ExpandConstant('{app}\assets\{#IconName}'), 0, SW_SHOWNORMAL);
  except
    SuppressibleMsgBox('Could not create the desktop shortcut.' + #13#10 + GetExceptionMessage,
      mbInformation, MB_OK, IDOK);
  end;
end;

// Only record copies created here. Reused installations and Browse paths are never inputs.
procedure RecordPrivateTool;
var
  Base, Relative: String;
begin
  Base := ExpandConstant('{app}\cad-tools\');
  if CompareText(Copy(CurrentFileName, 1, Length(Base)), Base) <> 0 then
    RaiseException('Unexpected add-on destination.');
  Relative := Copy(CurrentFileName, Length(Base) + 1, MaxInt);
  if not SaveStringToFile(Base + '.pdf-utils-cad-files',
      UTF8Encode(GetSHA256OfFile(CurrentFileName) + '|' + Relative + #13#10), True) then
    RaiseException('Could not record the private CAD files.');
end;

function ToolAttributes(Name: String): Integer;
  external 'GetFileAttributesW@kernel32.dll stdcall';

function PlainPath(Name: String): Boolean;
var
  Attr: Integer;
begin
  Attr := ToolAttributes(Name);
  Result := (Attr <> -1) and ((Attr and $400) = 0);
end;

function OwnedPath(const Base, Relative: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  if (Relative = '') or (Pos('..', Relative) > 0) or (Pos(':', Relative) > 0) or
     (Pos('/', Relative) > 0) or (Pos('\\', Relative) > 0) or
     (Pos('.\', Relative) > 0) or (Pos(' \', Relative) > 0) then Exit;
  if CompareText(ExtractFileName(Base), 'office-tools') = 0 then begin
    if Pos('runtime\', Lowercase(Relative)) <> 1 then Exit;
  end else if CompareText(ExtractFileName(Base), 'ocr-tools') = 0 then begin
    if (Pos('runtime\', Lowercase(Relative)) <> 1) and
       (Pos('data\', Lowercase(Relative)) <> 1) then Exit;
  end else if (Pos('librecad\', Lowercase(Relative)) <> 1) and
     (Pos('libredwg\', Lowercase(Relative)) <> 1) and
     (Relative <> 'PDF-Utils-CAD-v1.exe') then Exit;
  if not PlainPath(ExtractFileDir(Base)) or not PlainPath(Base) then Exit;
  for I := 1 to Length(Relative) do
    if Relative[I] = '\' then
      if not PlainPath(Base + '\' + Copy(Relative, 1, I-1)) then Exit;
  Result := PlainPath(Base + '\' + Relative);
end;

procedure OfferToolCleanup(const Base: String);
var
  Receipt, Relative, Target, Folder, Names: String;
  Lines: TArrayOfString;
  I: Integer;
  CAD, DWG, Helper, Leftovers: Boolean;
begin
  if ExtractFileName(Base) = 'office-tools' then
    Receipt := Base + '\.pdf-utils-office-files'
  else if ExtractFileName(Base) = 'ocr-tools' then
    Receipt := Base + '\.pdf-utils-ocr-files'
  else
    Receipt := Base + '\.pdf-utils-cad-files';
  if not PlainPath(Base) or not PlainPath(Receipt) then Exit;
  if not LoadStringsFromFile(Receipt, Lines) then Exit;
  CAD := False;
  DWG := False;
  Helper := False;
  for I := 0 to GetArrayLength(Lines)-1 do begin
    Relative := Copy(Lines[I], 66, MaxInt);
    if (Copy(Lines[I], 65, 1) = '|') and OwnedPath(Base, Relative) then begin
      if Pos('librecad\', Lowercase(Relative)) = 1 then CAD := True
      else if Pos('libredwg\', Lowercase(Relative)) = 1 then DWG := True
      else Helper := True;
    end;
  end;
  Names := '';
  if CAD then Names := Names + #13#10 + '  - LibreCAD';
  if DWG then Names := Names + #13#10 + '  - LibreDWG';
  if Helper then Names := Names + #13#10 + '  - PDF Utils CAD helper';
  if Helper and (ExtractFileName(Base) = 'office-tools') then Names := 'LibreOffice (Office to PDF)';
  if Helper and (ExtractFileName(Base) = 'ocr-tools') then Names := 'Tesseract and OCR language files';
  if Names = '' then Exit;
  if MsgBox('Also remove these private tools installed by PDF Utils?' + #13#10 + Names +
     '' + #13#10#13#10 + Base + #13#10#13#10 +
     'Only unchanged files are eligible. Other installations and shared runtimes are kept.',
     mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then Exit;
  Leftovers := False;
  for I := GetArrayLength(Lines)-1 downto 0 do begin
    Relative := Copy(Lines[I], 66, MaxInt);
    Target := Base + '\' + Relative;
    if (Copy(Lines[I], 65, 1) = '|') and OwnedPath(Base, Relative) then begin
      try
        if CompareText(GetSHA256OfFile(Target), Copy(Lines[I], 1, 64)) = 0 then begin
          if DeleteFile(Target) then begin
            Folder := ExtractFileDir(Target);
            while (CompareText(Folder, Base) <> 0) and (Length(Folder) > Length(Base)) do begin
              if not RemoveDir(Folder) then Break;
              Folder := ExtractFileDir(Folder);
            end;
          end else Leftovers := True;
        end else Leftovers := True;
      except
        Leftovers := True;
      end;
    end;
  end;
  if Leftovers then
    MsgBox('Some files changed or were in use. They were kept in ' + Base, mbInformation, MB_OK)
  else begin
    DeleteFile(Receipt);
    RemoveDir(Base);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Shell, Link: Variant;
begin
  if CurUninstallStep <> usUninstall then Exit;
  if not UninstallSilent then begin
    OfferToolCleanup(ExpandConstant('{userappdata}\PDF Image Converter\office-tools'));
    OfferToolCleanup(ExpandConstant('{userappdata}\PDF Image Converter\ocr-tools'));
    OfferToolCleanup(ExpandConstant('{app}\cad-tools'));
    OfferToolCleanup(ExpandConstant('{userappdata}\PDF Image Converter\cad-tools'));
  end;
  if not FileExists(DesktopLink) then
    Exit;
  try
    Shell := CreateOleObject('WScript.Shell');
    Link := Shell.CreateShortcut(DesktopLink);
    if CompareText(Link.TargetPath, ExpandConstant('{app}\PDF-Utils.exe')) = 0 then
      DeleteFile(DesktopLink);
  except
    Log('Could not verify the desktop shortcut target. Leaving the link in place.');
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then begin
    RefreshDesktopIcon;
    if WizardIsTaskSelected('office') then
      SaveStringToFile(ExpandConstant('{app}\office.request'), '1', False);
    if WizardIsTaskSelected('ocr') then
      SaveStringToFile(ExpandConstant('{app}\ocr.request'), '1', False);
  end;
  if (CurStep = ssPostInstall) and (CADProblem <> '') then
    SuppressibleMsgBox('PDF Utils is installed. CAD setup did not finish.' + #13#10 + #13#10 +
      CADProblem + #13#10 + #13#10 + 'Run Setup again and select CAD support to retry.',
      mbInformation, MB_OK, IDOK);
end;
