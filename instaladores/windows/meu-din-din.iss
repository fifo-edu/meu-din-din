; Instalador do Meu Din Din para Windows (Inno Setup 6).
; Gere antes o programa com o PyInstaller (dist\MeuDinDin) e rode, na raiz do projeto:
;   iscc /DVersao=0.1.2 instaladores\windows\meu-din-din.iss

#define Nome "Meu Din Din"
; A versão vem de meu_din_din/__init__.py (o workflow passa /DVersao=...).
#ifndef Versao
  #define Versao "0.0.0"
#endif
#define Editora "Big Service Soluções em Informática Ltda"

[Setup]
AppId={{6E3C1D2A-6F0B-4C55-9B7E-2D1F7A0C9B41}
AppName={#Nome}
AppVersion={#Versao}
AppVerName={#Nome} {#Versao}
AppPublisher={#Editora}
AppCopyright=© 2026 {#Editora}
VersionInfoCompany={#Editora}
VersionInfoVersion={#Versao}
DefaultDirName={autopf}\{#Nome}
DefaultGroupName={#Nome}
DisableProgramGroupPage=yes
; Instala só para o usuário, sem pedir senha de administrador.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\..\dist\instaladores
OutputBaseFilename=MeuDinDin-{#Versao}-windows-instalador
SetupIconFile=..\icone.ico
UninstallDisplayIcon={app}\MeuDinDin.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "atalho"; Description: "Criar atalho na área de trabalho"; GroupDescription: "Atalhos:"
Name: "iniciar"; Description: "Abrir o Meu Din Din quando o Windows iniciar"; GroupDescription: "Atalhos:"; Flags: unchecked

[Files]
Source: "..\..\dist\MeuDinDin\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#Nome}"; Filename: "{app}\MeuDinDin.exe"
Name: "{group}\Pasta de extratos"; Filename: "{%USERPROFILE}\{#Nome}\Importar"
Name: "{autodesktop}\{#Nome}"; Filename: "{app}\MeuDinDin.exe"; Tasks: atalho
Name: "{userstartup}\{#Nome}"; Filename: "{app}\MeuDinDin.exe"; Tasks: iniciar

[Dirs]
Name: "{%USERPROFILE}\{#Nome}\Importar"; Flags: uninsneveruninstall

[Run]
Filename: "{app}\MeuDinDin.exe"; Description: "Abrir o Meu Din Din agora"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM MeuDinDin.exe /F"; Flags: runhidden; RunOnceId: "FecharMDD"

; O cofre (em %LOCALAPPDATA%\Meu Din Din) e os extratos ficam no computador depois de desinstalar.
