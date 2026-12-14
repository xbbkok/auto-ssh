# -*- coding: utf-8 -*-
"""Render the NSIS installer script.

The script is kept in Python so it can be written as UTF-8 with a BOM, which
makensis needs to read the Chinese UI strings correctly under `Unicode true`.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

TEMPLATE = r"""
Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"
!include "x64.nsh"

!define APP_NAME "auto-ssh"
!define APP_DISPLAY "SSH 免密配置工具"
!define APP_VERSION "@@VERSION@@"
!define APP_VERSION4 "@@VERSION4@@"
!define APP_EXE "auto-ssh.exe"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\auto-ssh"

Name "${APP_DISPLAY} ${APP_VERSION}"
OutFile "..\dist\auto-ssh-${APP_VERSION}-setup.exe"
InstallDir "$LOCALAPPDATA\Programs\auto-ssh"
InstallDirRegKey HKCU "Software\auto-ssh" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 32
BrandingText "auto-ssh ${APP_VERSION}"
ShowInstDetails show
ShowUninstDetails show

VIProductVersion "${APP_VERSION4}"
VIAddVersionKey "ProductName" "auto-ssh"
VIAddVersionKey "FileDescription" "auto-ssh installer"
VIAddVersionKey "FileVersion" "${APP_VERSION}"
VIAddVersionKey "ProductVersion" "${APP_VERSION}"
VIAddVersionKey "LegalCopyright" ""

!define MUI_ICON "auto-ssh.ico"
!define MUI_UNICON "auto-ssh.ico"
!define MUI_ABORTWARNING
!define MUI_COMPONENTSPAGE_SMALLDESC

!define MUI_WELCOMEPAGE_TITLE "欢迎安装 ${APP_DISPLAY}"
!define MUI_WELCOMEPAGE_TEXT "这个工具会把本机 SSH 公钥装到远端主机，之后 ssh 登录不再需要密码。$\r$\n$\r$\n安装到当前用户目录，不需要管理员权限；卸载时不会动你的 ~/.ssh。"
!define MUI_FINISHPAGE_TITLE "安装完成"
!define MUI_FINISHPAGE_TEXT "${APP_DISPLAY} ${APP_VERSION} 已安装。$\r$\n可以从开始菜单启动，也可以在命令行运行 auto-ssh。"
!define MUI_FINISHPAGE_RUN "$INSTDIR\${APP_EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "启动 ${APP_DISPLAY}"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "SimpChinese"
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  ${If} ${RunningX64}
  ${Else}
    MessageBox MB_ICONSTOP "auto-ssh 需要 64 位 Windows（Windows 10/11）。"
    Abort
  ${EndIf}
  SetShellVarContext current
FunctionEnd

Function un.onInit
  SetShellVarContext current
FunctionEnd

Section "核心程序（必需）" SecCore
  SectionIn RO
  SetOutPath "$INSTDIR"
  File "..\dist\${APP_EXE}"
  File "auto-ssh.ico"
  File "path.ps1"

  WriteUninstaller "$INSTDIR\Uninstall.exe"

  CreateDirectory "$SMPROGRAMS\auto-ssh"
  CreateShortcut "$SMPROGRAMS\auto-ssh\SSH 免密配置工具.lnk" "$INSTDIR\${APP_EXE}" "--gui" "$INSTDIR\auto-ssh.ico"
  CreateShortcut "$SMPROGRAMS\auto-ssh\SSH 免密配置工具（命令行）.lnk" "$INSTDIR\${APP_EXE}" "--cli" "$INSTDIR\auto-ssh.ico"
  CreateShortcut "$SMPROGRAMS\auto-ssh\卸载 auto-ssh.lnk" "$INSTDIR\Uninstall.exe"

  WriteRegStr HKCU "Software\auto-ssh" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${APP_DISPLAY}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "auto-ssh"
  WriteRegStr HKCU "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\auto-ssh.ico"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNINST_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1

  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNINST_KEY}" "EstimatedSize" "$0"
SectionEnd

Section "桌面快捷方式" SecDesktop
  CreateShortcut "$DESKTOP\${APP_DISPLAY}.lnk" "$INSTDIR\${APP_EXE}" "--gui" "$INSTDIR\auto-ssh.ico"
SectionEnd

Section "加入 PATH（任意终端可直接运行 auto-ssh）" SecPath
  DetailPrint "正在更新当前用户的 PATH ..."
  nsExec::ExecToStack `powershell -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\path.ps1" -Action add -Dir "$INSTDIR"`
  Pop $0
  Pop $1
  DetailPrint "PATH: $1"
SectionEnd

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecCore} "主程序、开始菜单快捷方式和卸载程序。"
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} "在桌面放一个快捷方式。"
  !insertmacro MUI_DESCRIPTION_TEXT ${SecPath} "把安装目录写进当前用户 PATH，之后可在任意终端输入 auto-ssh。"
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Section "Uninstall"
  DetailPrint "正在清理用户 PATH ..."
  nsExec::ExecToStack `powershell -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\path.ps1" -Action remove -Dir "$INSTDIR"`
  Pop $0
  Pop $1

  Delete "$SMPROGRAMS\auto-ssh\*.lnk"
  RMDir "$SMPROGRAMS\auto-ssh"
  Delete "$DESKTOP\${APP_DISPLAY}.lnk"

  Delete "$INSTDIR\${APP_EXE}"
  Delete "$INSTDIR\auto-ssh.ico"
  Delete "$INSTDIR\path.ps1"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"

  DeleteRegKey HKCU "${UNINST_KEY}"
  DeleteRegKey HKCU "Software\auto-ssh"
SectionEnd
"""


def main() -> int:
    version = sys.argv[1] if len(sys.argv) > 1 else "1.0.0"
    if not version.count(".") == 2:
        raise SystemExit(f"版本号应为 x.y.z，收到: {version!r}")
    text = (TEMPLATE
            .replace("@@VERSION4@@", version + ".0")
            .replace("@@VERSION@@", version))
    out = HERE / "installer.generated.nsi"
    out.write_text(text, encoding="utf-8-sig")
    print(f"installer script written: {out} ({version})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
