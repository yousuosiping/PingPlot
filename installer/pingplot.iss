; ============================================================
;  PingPlot 飞行试验曲线查看器 —— Inno Setup 安装包脚本
;  用法：build_installer.bat（会自动从 curveview.py 读取版本号并传参）
;        或 "ISCC.exe" /DMyAppVersion=1.0.0 installer\curveview.iss
;  前置：先跑 build_exe.bat 生成 ..\dist\PingPlot
;  产物：..\dist_installer\PingPlot_setup_<版本>.exe
;
;  版本号唯一来源是 curveview.py 的 APP_VERSION；本脚本下面的 #define
;  只是直接调 ISCC 时的兜底值，正常走 build_installer.bat 会被覆盖。
; ============================================================

#ifndef MyAppVersion
#define MyAppVersion "1.0.0"
#endif
#ifndef MyAppVersion4
#define MyAppVersion4 "1.0.0.0"
#endif

#define MyAppName "PingPlot"
#define MyAppFullName "PingPlot 飞行试验曲线查看器"
#define MyAppExeName "PingPlot.exe"
; PyInstaller onedir 产物目录（相对本 .iss 所在目录）
#define MySourceDir "..\dist\PingPlot"

[Setup]
; AppId 决定"同一个程序"的身份：改名字不改身份，升级时才会替换而不是并存。
; 一旦发布就不要再改，否则控制面板里会出现两个条目。
AppId={{7C4E1B2A-9F3D-4A86-B5E1-2D6C8A0F4B73}
AppName={#MyAppFullName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppFullName} {#MyAppVersion}
AppPublisher=PingPlot
DefaultDirName={autopf}\PingPlot
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
; lowest + dialog：默认"仅为我安装"（免管理员，适合权限受限的试飞机），
; 安装时可切到"为所有用户安装"。飞试现场机器常锁管理员权限，故默认最低权限。
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist_installer
OutputBaseFilename=PingPlot_setup_{#MyAppVersion}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppFullName}
VersionInfoVersion={#MyAppVersion4}
VersionInfoProductName={#MyAppFullName}
VersionInfoDescription={#MyAppFullName} 安装程序
; 安装程序自身的图标：与程序同源，任务栏/资源管理器里一眼认得
SetupIconFile=..\assets\pingplot.ico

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
; 显式指定图标文件，不依赖 exe 图标缓存：exe 换了图标后 Windows 可能仍显示旧的
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent
