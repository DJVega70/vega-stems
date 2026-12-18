; Vega Stems installer (built by GitHub Actions)
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{4C1F2B7E-8D3A-4E55-9B6C-VEGA0STEMS01}
AppName=Vega Stems
AppVersion={#AppVersion}
AppVerName=Vega Stems {#AppVersion}
AppPublisher=Vega Productions (DJ Vega)
DefaultDirName={commonpf64}\Vega Productions\Vega Stems
DefaultGroupName=Vega Productions
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
OutputDir=output
OutputBaseFilename=VegaStems-Setup
SetupIconFile=assets\vega-stems.ico
UninstallDisplayIcon={app}\VegaStems.exe
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
WizardStyle=modern
UninstallDisplayName=Vega Stems

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "contextmenu"; Description: "Add ""Split with Vega Stems"" to the right-click menu for audio files"; GroupDescription: "Explorer:"

[Files]
Source: "dist\VegaStems\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Vega Stems"; Filename: "{app}\VegaStems.exe"
Name: "{autodesktop}\Vega Stems"; Filename: "{app}\VegaStems.exe"; Tasks: desktopicon

[Registry]
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.wav\shell\VegaStems"; ValueType: string; ValueName: ""; ValueData: "Split with Vega Stems"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.wav\shell\VegaStems"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\VegaStems.exe"; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.wav\shell\VegaStems\command"; ValueType: string; ValueName: ""; ValueData: """{app}\VegaStems.exe"" ""%1"""; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.mp3\shell\VegaStems"; ValueType: string; ValueName: ""; ValueData: "Split with Vega Stems"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.mp3\shell\VegaStems"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\VegaStems.exe"; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.mp3\shell\VegaStems\command"; ValueType: string; ValueName: ""; ValueData: """{app}\VegaStems.exe"" ""%1"""; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.flac\shell\VegaStems"; ValueType: string; ValueName: ""; ValueData: "Split with Vega Stems"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.flac\shell\VegaStems"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\VegaStems.exe"; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.flac\shell\VegaStems\command"; ValueType: string; ValueName: ""; ValueData: """{app}\VegaStems.exe"" ""%1"""; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.aiff\shell\VegaStems"; ValueType: string; ValueName: ""; ValueData: "Split with Vega Stems"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.aiff\shell\VegaStems"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\VegaStems.exe"; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.aiff\shell\VegaStems\command"; ValueType: string; ValueName: ""; ValueData: """{app}\VegaStems.exe"" ""%1"""; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.aif\shell\VegaStems"; ValueType: string; ValueName: ""; ValueData: "Split with Vega Stems"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.aif\shell\VegaStems"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\VegaStems.exe"; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.aif\shell\VegaStems\command"; ValueType: string; ValueName: ""; ValueData: """{app}\VegaStems.exe"" ""%1"""; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.m4a\shell\VegaStems"; ValueType: string; ValueName: ""; ValueData: "Split with Vega Stems"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.m4a\shell\VegaStems"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\VegaStems.exe"; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.m4a\shell\VegaStems\command"; ValueType: string; ValueName: ""; ValueData: """{app}\VegaStems.exe"" ""%1"""; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.ogg\shell\VegaStems"; ValueType: string; ValueName: ""; ValueData: "Split with Vega Stems"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.ogg\shell\VegaStems"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\VegaStems.exe"; Tasks: contextmenu
Root: HKLM; Subkey: "Software\Classes\SystemFileAssociations\.ogg\shell\VegaStems\command"; ValueType: string; ValueName: ""; ValueData: """{app}\VegaStems.exe"" ""%1"""; Tasks: contextmenu

[Run]
Filename: "{app}\VegaStems.exe"; Description: "Launch Vega Stems"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; downloaded AI models live in %LOCALAPPDATA%\Vega Productions\Vega Stems\models and are kept on purpose

[Messages]
FinishedLabel=Vega Stems is installed.%n%nThe first time you use each separation type, its AI model downloads once (100 MB - 800 MB). After that everything runs offline on your PC.
