; ============================================================
;  CurveView 曲线查看器 —— Inno Setup 安装包脚本
;  用法：build_installer.bat，或
;        "ISCC.exe" installer\curveview.iss
;  前置：先跑 build_exe.bat 生成 ..\dist\curveview
;  产物：..\dist_installer\curveview_setup_v90.exe
; ============================================================

#define MyAppName "曲线查看器"
#define MyAppFullName "CurveView 曲线查看器"
#define MyAppVersion "v90"
#define MyAppExeName "curveview.exe"
; PyInstaller onedir 产物目录（相对本 .iss 所在目录）
#define MySourceDir "..\dist\curveview"

[Setup]
; AppId 决定"同一个程序"的身份，升级时必须保持不变，否则会并存两份
AppId={{7C4E1B2A-9F3D-4A86-B5E1-2D6C8A0F4B73}
AppName={#MyAppFullName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppFullName} {#MyAppVersion}
AppPublisher=CurveView
DefaultDirName={autopf}\CurveView
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
; lowest + dialog：默认"仅为我安装"（免管理员，适合权限受限的试飞机），
; 安装时可切到"为所有用户安装"。飞试现场机器常锁管理员权限，故默认最低权限。
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist_installer
OutputBaseFilename=curveview_setup_v90
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppFullName}
VersionInfoVersion=0.90.0.0
VersionInfoProductName={#MyAppFullName}
VersionInfoDescription={#MyAppFullName} 安装程序

[Languages]
; 官方安装包不含简体中文，此文件取自 jrsoftware/issrc（6.5.0+ 消息集）
Name: "chinesesimp"; MessagesFile: "ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; 覆盖安装时整目录清掉旧的运行库：PyInstaller 升级可能删减 DLL，
; 残留旧文件会让新版本加载到错误版本的 Qt
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#MySourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent
