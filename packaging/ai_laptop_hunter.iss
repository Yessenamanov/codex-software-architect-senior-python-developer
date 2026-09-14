#ifndef AppVersion
  #error AppVersion must be supplied by the build script
#endif

#ifndef SourceDir
  #error SourceDir must be supplied by the build script
#endif

#define AppName "AI Laptop Hunter"
#define AppExeName "AI Laptop Hunter.exe"
#define AppIdValue "{{5E32976D-A559-4B32-89EF-D5235C6B36D7}"

[Setup]
AppId={#AppIdValue}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
VersionInfoDescription={#AppName} installer
#ifdef DefaultInstallDir
DefaultDirName={#DefaultInstallDir}
#else
DefaultDirName={%LOCALAPPDATA}\Programs\{#AppName}
#endif
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
OutputBaseFilename=ai-laptop-hunter-setup-{#AppVersion}-windows-x64
#ifdef SmokeTestMode
Compression=none
SolidCompression=no
CreateUninstallRegKey=no
#else
Compression=lzma2/ultra64
SolidCompression=yes
#endif
WizardStyle=modern
SetupIconFile=..\resources\icons\app_icon.ico
SetupLogging=yes
CloseApplications=yes
CloseApplicationsFilter={#AppExeName}
RestartApplications=no
UninstallDisplayIcon={app}\{#AppExeName}
ChangesAssociations=no
ChangesEnvironment=no
UsePreviousAppDir=yes
UsePreviousGroup=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\{#AppExeName}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

#ifndef SmokeTestMode
[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon
#endif

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(AppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
