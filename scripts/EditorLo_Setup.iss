; CAedit v3.1 - 1-Click All-in-One Windows Installer (Inno Setup, supports x64 and Native ARM64)
; Auto-installs: CAedit app + embedded Python AI + FFmpeg + llama-server.exe + Oswald & iCiel Panton fonts + WebView2 & VC++ Runtime

#ifndef AppVersion
  #define AppVersion "3.3.0"
#endif

#ifndef AppArch
  #define AppArch "x64"
#endif

#if AppArch == "arm64"
  #define OutputName "EditorLo-v" + AppVersion + "-Windows-arm64-Setup"
  #define ArchAllow "arm64"
  #define Arch64Mode "arm64"
#else
  #define OutputName "EditorLo-v" + AppVersion + "-Windows-Setup"
  #define ArchAllow "x64compatible"
  #define Arch64Mode "x64compatible"
#endif

[Setup]
AppId={{9F2E6C3D-5A8B-4E24-8D92-ED1700020000}
AppName=Editor Lo
AppVersion={#AppVersion}
AppPublisher=ReviewOS
AppPublisherURL=https://github.com/vuachuotpro/CAedit
DefaultDirName={localappdata}\EditorLo
DefaultGroupName=Editor Lo
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename={#OutputName}
SetupIconFile=..\Windows\EditorLo.ico
Uninstallable=yes
CreateUninstallRegKey=yes
UninstallDisplayName=Editor Lo {#AppVersion} ({#AppArch})
UninstallDisplayIcon={app}\EditorLo.exe
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed={#ArchAllow}
ArchitecturesInstallIn64BitMode={#Arch64Mode}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a Desktop shortcut for Editor Lo"; GroupDescription: "Additional icons:"; Flags: checkedonce

[Files]
; Full All-in-One CAedit app bundle (EditorLo.exe, _internal, python_env, bin/ffmpeg, bin/llama, Engine, Workspace, Windows/ui, redist)
Source: "..\dist\EditorLo-Windows-{#AppArch}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Auto-install Oswald & iCiel Panton fonts directly into user Fonts so CapCut & Windows display Vietnamese perfectly
Source: "..\Workspace\Shared_Assets\Fonts\Oswald-Bold.ttf"; DestDir: "{userfonts}"; FontInstall: "Oswald Bold"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "..\Workspace\Shared_Assets\Fonts\Oswald-SemiBold.ttf"; DestDir: "{userfonts}"; FontInstall: "Oswald SemiBold"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "..\Workspace\Shared_Assets\Fonts\icielpanton-black.otf"; DestDir: "{userfonts}"; FontInstall: "iCiel Panton Black"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "..\Workspace\Shared_Assets\Fonts\icielpanton-blackitalic.otf"; DestDir: "{userfonts}"; FontInstall: "iCiel Panton Black Italic"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "..\Workspace\Shared_Assets\Fonts\icielpanton-light.otf"; DestDir: "{userfonts}"; FontInstall: "iCiel Panton Light"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "..\Workspace\Shared_Assets\Fonts\icielpanton-lightitalic.otf"; DestDir: "{userfonts}"; FontInstall: "iCiel Panton Light Italic"; Flags: onlyifdoesntexist uninsneveruninstall

[Icons]
Name: "{group}\Editor Lo"; Filename: "{app}\EditorLo.exe"; IconFilename: "{app}\EditorLo.exe"
Name: "{group}\Uninstall Editor Lo"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Editor Lo"; Filename: "{app}\EditorLo.exe"; IconFilename: "{app}\EditorLo.exe"; Tasks: desktopicon

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python_env"
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\Engine"
Type: filesandordirs; Name: "{app}\Windows"
Type: filesandordirs; Name: "{app}\Workspace"
Type: filesandordirs; Name: "{app}\Skills"
Type: filesandordirs; Name: "{app}\bin"
Type: filesandordirs; Name: "{app}\redist"

[Run]
; Silently install Microsoft Edge WebView2 Runtime if not already present
Filename: "{app}\redist\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "Checking & installing Microsoft Edge WebView2 Runtime..."; Flags: runhidden waituntilterminated skipifdoesntexist; Check: NeedsWebView2
; Silently install VC++ Redistributable x64 (for GUI shell & x64 builds) if missing
Filename: "{app}\redist\vc_redist.x64.exe"; Parameters: "/install /quiet /norestart"; StatusMsg: "Checking & installing Visual C++ Runtime (x64)..."; Flags: runhidden waituntilterminated skipifdoesntexist; Check: NeedsVCRedistX64
#if AppArch == "arm64"
; Silently install VC++ Redistributable ARM64 (for Native ARM64 Python & llama-server.exe) if missing
Filename: "{app}\redist\vc_redist.arm64.exe"; Parameters: "/install /quiet /norestart"; StatusMsg: "Checking & installing Visual C++ Runtime (ARM64)..."; Flags: runhidden waituntilterminated skipifdoesntexist; Check: NeedsVCRedistArm64
#endif
; Launch CAedit right after install
Filename: "{app}\EditorLo.exe"; Description: "Launch Editor Lo now"; Flags: nowait postinstall skipifsilent

[Code]
function NeedsWebView2(): Boolean;
var
  pv: String;
begin
  Result := True;
  if RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', pv) and (pv <> '') and (pv <> '0.0.0.0') then
    Result := False
  else if RegQueryStringValue(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', pv) and (pv <> '') and (pv <> '0.0.0.0') then
    Result := False
  else if RegQueryStringValue(HKCU, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', pv) and (pv <> '') and (pv <> '0.0.0.0') then
    Result := False;
end;

function NeedsVCRedistX64(): Boolean;
var
  installed: Cardinal;
begin
  Result := True;
  if RegQueryDWordValue(HKLM, 'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64', 'Installed', installed) and (installed = 1) then
    Result := False;
end;

function NeedsVCRedistArm64(): Boolean;
var
  installed: Cardinal;
begin
  Result := True;
  if RegQueryDWordValue(HKLM, 'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\ARM64', 'Installed', installed) and (installed = 1) then
    Result := False;
end;
