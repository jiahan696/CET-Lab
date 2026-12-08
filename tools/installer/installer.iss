; CET Glass Lab (TeleAgent) 安装脚本 —— Inno Setup 6
; 构建：powershell -ExecutionPolicy Bypass -File build_setup.ps1
;
; 约定（与技能 references/desktop-app.md 对齐）：
;   * 免管理员：PrivilegesRequired=lowest，装到 {localappdata}\Programs\CETForTheTele；
;   * 用户数据 %APPDATA%\CETGlassLab 不随安装/卸载删除；
;   * 覆盖升级同目录，旧 v1.1.0 自定义安装器遗留的卸载项（无 _is1 后缀）自动清理。

#define AppName "CET Glass Lab"
#define AppDisplay "CET Glass Lab (TeleAgent)"
#define AppVersion "1.4.1"
#define AppPublisher "CET Glass Lab"
#define AppURL "https://github.com/jiahan696/CETForTheTeleagent"
#define AppExe "CET-Glass-Lab.exe"

[Setup]
AppId=CETForTheTele
AppName={#AppDisplay}
AppVersion={#AppVersion}
AppVerName={#AppDisplay} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
AppUpdatesURL={#AppURL}
DefaultDirName={localappdata}\Programs\CETForTheTele
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=CETForTheTele-Setup-{#AppVersion}
SetupIconFile=..\..\assets\app.ico
UninstallDisplayIcon={app}\app.ico
UninstallDisplayName={#AppDisplay}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
VersionInfoVersion={#AppVersion}.0
VersionInfoCompany={#AppPublisher}
VersionInfoDescription={#AppDisplay} 安装程序
VersionInfoProductName={#AppDisplay}
VersionInfoProductVersion={#AppVersion}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
; —— 安装向导界面中文（未列出的次要消息回退英文默认） ——
SetupAppTitle=安装程序
SetupWindowTitle=安装 - %1
UninstallAppTitle=卸载
UninstallAppFullTitle=卸载 %1
InformationTitle=信息
ConfirmTitle=确认
ErrorTitle=错误
ButtonBack=< 上一步(&B)
ButtonNext=下一步(&N) >
ButtonInstall=安装(&I)
ButtonCancel=取消
ButtonFinish=完成(&F)
ButtonBrowse=浏览(&B)...
ButtonYes=是(&Y)
ButtonNo=否(&N)
ButtonOK=确定
WelcomeLabel1=欢迎使用 [name] 安装向导
WelcomeLabel2=这将在你的电脑上安装 [name/ver]。%n%n建议关闭其他正在运行的程序后继续，然后点击「下一步」。
WizardSelectDir=选择安装位置
SelectDirDesc=将 [name] 安装到哪里？
SelectDirLabel3=安装程序将把 [name] 安装到下面的文件夹中。
SelectDirBrowseLabel=点击「下一步」继续；如需选择其他文件夹，请点击「浏览」。
DiskSpaceMBLabel=至少需要 [mb] MB 的磁盘空间。
WizardSelectTasks=选择附加任务
SelectTasksDesc=需要执行哪些附加任务？
SelectTasksLabel2=请选择安装 [name] 时要执行的附加任务，然后点击「下一步」。
WizardReady=准备安装
ReadyLabel1=安装程序已准备好，即将开始安装 [name]。
ReadyLabel2a=点击「安装」开始安装；如需检查或更改设置，请点击「上一步」。
ReadyLabel2b=点击「安装」开始安装。
PreparingDesc=正在准备安装 [name]……
WizardInstalling=正在安装
InstallingLabel=正在安装 [name]，请稍候……
FinishedHeadingLabel=[name] 安装完成
FinishedLabel=安装程序已完成 [name] 的安装。%n%n可以从「开始」菜单或桌面快捷方式启动本程序；卸载请到「设置 → 应用」中搜索 CET Glass Lab。
FinishedLabelNoIcons=安装程序已完成 [name] 的安装。
ClickFinish=点击「完成」退出安装向导。
StatusExtractFiles=正在解压文件……
StatusCreateIcons=正在创建快捷方式……
StatusCreateRegistryEntries=正在写入注册表项……
StatusRollback=正在回滚更改……
ExitSetupTitle=退出安装
ExitSetupMessage=安装尚未完成。现在退出将不会安装本程序。%n%n确定要退出安装吗？
ConfirmUninstall=确定要完全卸载 %1 及其所有组件吗？%n%n用户数据（成绩、错题本、导入的试卷）保存在个人目录中，不会被删除。
UninstallAppRunningError=无法卸载：%1 正在运行，请先关闭它。
UninstallStatusLabel=正在卸载 %1，请稍候……
UninstalledAll=%1 已成功从你的电脑上卸载。
UninstalledMost=%1 卸载完成。%n%n部分文件或文件夹需要手动删除。
UninstalledAndNeedsRestart=要完成 %1 的卸载，需要重启电脑。%n%n现在重启吗？
UninstallNotFound=文件“%1”不存在，无法卸载。
UninstallUnsupportedVer=卸载程序无法识别该版本安装信息，无法自动卸载。

[CustomMessages]
CreateDesktopIcon=创建桌面快捷方式(&D)
AdditionalIcons=附加图标：

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: checkedonce

[Files]
Source: "..\..\dist\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\assets\app.ico"; DestDir: "{app}"; Flags: ignoreversion
; 随包内置 ASR 模型（base.en）：装到 exe 同级 models/，开箱即用永不联网下载
Source: "..\..\models\faster-whisper-base.en\*"; DestDir: "{app}\models\faster-whisper-base.en"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; IconFilename: "{app}\app.ico"; Comment: "大学英语四六级全真模考系统"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; IconFilename: "{app}\app.ico"; Tasks: desktopicon; Comment: "大学英语四六级全真模考系统"

[Run]
Filename: "{app}\{#AppExe}"; Description: "立即启动 {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{app}\setup.log"
Type: files; Name: "{app}\shortcuts.txt"
Type: files; Name: "{app}\uninstall.ps1"
Type: dirifempty; Name: "{app}"

[Code]
{ v1.1.0 自定义安装器遗留的卸载项（键名无 _is1 后缀），升级时清理，避免应用列表出现两条 }
procedure CleanLegacyUninstallKey();
begin
  RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\CETForTheTele');
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    CleanLegacyUninstallKey();
  end;
end;

{ 安装前检查：目标目录已有程序时给出覆盖升级提示（不需要，Inno 覆盖安装已合理）；这里仅确保旧版文件不残留 }
function InitializeSetup(): Boolean;
begin
  Result := True;
end;