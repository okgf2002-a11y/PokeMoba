; Installer di PokéVictoria (Inno Setup 6).
; Lo crea la GitHub Action (.github/workflows/release.yml) dopo l'exe:
;   iscc /DAppVersion=3.0.N installer\PokeVictoria.iss
; In locale: crea_installer.bat (serve Inno Setup 6 installato).
;
; Installazione PER UTENTE in %LOCALAPPDATA%\Programs\PokeVictoria (chi aveva gia' PokéMoba
; resta nella sua cartella), senza permessi
; di amministratore: l'aggiornamento automatico (game/updater.py) sostituisce
; l'exe nella sua cartella, quindi deve poterci scrivere (in Program Files
; non potrebbe). Profilo e impostazioni restano in %APPDATA%\PokeMoba e non si
; toccano disinstallando.

#ifndef AppVersion
  #define AppVersion "3.0 dev"
#endif
; Numero per le proprieta' del file: "3.0.N" -> "3.0.N.0" ("3.0 dev" -> "0.0.0.0");
; le hotfix "3.4.0.1" hanno gia' quattro numeri.
#if Pos(" ", AppVersion) > 0
  #define FileVersion "0.0.0.0"
#elif Len(AppVersion) - Len(StringChange(AppVersion, ".", "")) >= 3
  #define FileVersion AppVersion
#else
  #define FileVersion AppVersion + ".0"
#endif

; Exe da impacchettare (di solito quello appena creato in dist). Le Release lo chiamano
; PokeMoba.exe per l'aggiornamento automatico; installato diventa PokeVictoria.exe.
#ifndef SourceExe
  #define SourceExe "..\dist\PokeMoba.exe"
#endif

#define AppName "PokéVictoria"
#define AppExe "PokeVictoria.exe"

[Setup]
; AppId fisso: non cambiarlo, o Windows vedrebbe un'altra applicazione.
AppId={{0C9E9176-62A4-451F-85CD-829548767599}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=PokéVictoria
AppPublisherURL=https://github.com/okgf2002-a11y/PokeMoba
AppSupportURL=https://github.com/okgf2002-a11y/PokeMoba/issues
AppUpdatesURL=https://github.com/okgf2002-a11y/PokeMoba/releases
VersionInfoVersion={#FileVersion}
DefaultDirName={localappdata}\Programs\PokeVictoria
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=PokeVictoria-Setup
SetupIconFile=..\assets\ui\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Se il gioco e' aperto, l'installer chiede di chiuderlo.
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Reinstallando sopra PokéMoba (nome fino alla 3.4.2): via exe e collegamenti vecchi.
Type: files; Name: "{app}\PokeMoba.exe"
Type: files; Name: "{autodesktop}\PokéMoba.lnk"
Type: files; Name: "{autoprograms}\PokéMoba\PokéMoba.lnk"
Type: files; Name: "{group}\PokéMoba.lnk"

[Files]
Source: "{#SourceExe}"; DestDir: "{app}"; DestName: "{#AppExe}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Resti di un aggiornamento automatico interrotto.
Type: files; Name: "{app}\{#AppExe}.new"
Type: files; Name: "{app}\{#AppExe}.part"
Type: files; Name: "{app}\{#AppExe}.old"
