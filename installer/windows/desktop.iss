#ifndef Stage
#error Define Stage and Translation before compiling
#endif
#if FileExists(Stage + "\resources\engine\runtime\Lib\site-packages\oasis\__init__.py")
#define Edition "Full"
#else
#define Edition "Writing"
#endif
[Setup]
#if Edition == "Writing"
AppId={{5A1FD958-806E-49ED-8A30-1C2A4E676D01}
DefaultDirName={localappdata}\Programs\FateLoom Writing
DefaultGroupName=FateLoom Writing
#else
AppId={{9D98B63D-85C4-4E26-8E8F-9284F8D19192}
DefaultDirName={localappdata}\Programs\FateLoom
DefaultGroupName=FateLoom
#endif
AppName=织命录 FateLoom {#Edition}
AppVersion={#DesktopVersion}
VersionInfoVersion={#DesktopVersion}.0
AppPublisher=FateLoom Contributors
DisableProgramGroupPage=yes
DisableDirPage=no
UsePreviousAppDir=no
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\FateLoom.exe
SetupIconFile={#Stage}\resources\engine\frontend\dist\favicon.ico
LicenseFile={#Stage}\LICENSE.txt
OutputBaseFilename=FateLoom-{#DesktopVersion}-{#Edition}-Windows-x64-Setup
Compression=lzma2/fast
SolidCompression=yes
LZMANumBlockThreads=3
CloseApplications=yes
RestartApplications=no
[Languages]
Name: "zhcn"; MessagesFile: "{#Translation}"
Name: "english"; MessagesFile: "compiler:Default.isl"
[CustomMessages]
zhcn.LaunchApp=打开织命录
english.LaunchApp=Start FateLoom
[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Excludes: "\resources\engine\runtime\Lib\site-packages\numpy\f2py\tests\src\assumed_shape\.f2py_f2cmap,\resources\engine\runtime\Lib\site-packages\numpy\f2py\tests\src\f2cmap\.f2py_f2cmap,\resources\engine\runtime\Lib\site-packages\openai\lib\.keep,\resources\engine\runtime\Lib\site-packages\sklearn\.libs\msvcp140.dll,\resources\engine\runtime\Lib\site-packages\sklearn\.libs\vcomp140.dll"; Flags: ignoreversion recursesubdirs createallsubdirs
; Explicit entries preserve dot files and scikit-learn DLLs when ISCC runs via Wine.
Source: "{#Stage}\resources\engine\runtime\Lib\site-packages\numpy\f2py\tests\src\assumed_shape\.f2py_f2cmap"; DestDir: "{app}\resources\engine\runtime\Lib\site-packages\numpy\f2py\tests\src\assumed_shape"; Flags: ignoreversion skipifsourcedoesntexist
Source: "{#Stage}\resources\engine\runtime\Lib\site-packages\numpy\f2py\tests\src\f2cmap\.f2py_f2cmap"; DestDir: "{app}\resources\engine\runtime\Lib\site-packages\numpy\f2py\tests\src\f2cmap"; Flags: ignoreversion skipifsourcedoesntexist
Source: "{#Stage}\resources\engine\runtime\Lib\site-packages\openai\lib\.keep"; DestDir: "{app}\resources\engine\runtime\Lib\site-packages\openai\lib"; Flags: ignoreversion
Source: "{#Stage}\resources\engine\runtime\Lib\site-packages\sklearn\.libs\msvcp140.dll"; DestDir: "{app}\resources\engine\runtime\Lib\site-packages\sklearn\.libs"; Flags: ignoreversion skipifsourcedoesntexist
Source: "{#Stage}\resources\engine\runtime\Lib\site-packages\sklearn\.libs\vcomp140.dll"; DestDir: "{app}\resources\engine\runtime\Lib\site-packages\sklearn\.libs"; Flags: ignoreversion skipifsourcedoesntexist
[Icons]
Name: "{group}\织命录 FateLoom {#Edition}"; Filename: "{app}\FateLoom.exe"
Name: "{group}\{cm:UninstallProgram,FateLoom}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\织命录 FateLoom {#Edition}"; Filename: "{app}\FateLoom.exe"; Tasks: desktopicon
[Run]
Filename: "{app}\FateLoom.exe"; Description: "{cm:LaunchApp}"; Flags: postinstall nowait skipifsilent
