; PicturePlayoff for Windows, as an installer made with NSIS (https://nsis.sourceforge.io).
; Don't compile this file by hand: `python installers/build.py windows` prepares the files to install and passes VERSION
; (with its MAJOR and MINOR numbers), STAGE (the folder to install), ART (installer pictures), OUTFILE, HOMEPAGE (the
; game's page) and COMPILED_KB (how much the compiled Python files add).
;
; It asks who the game is for and which folder or drive it goes to, and at the end whether to start it and to put it on
; the desktop:
; - Just me (the default) needs no administrator. The program goes to %LOCALAPPDATA%\Programs\PicturePlayoff.
; - Everyone who uses this computer needs one: this installer starts again as an administrator, after Windows has asked.
;   The program goes to Program Files, and Windows' firewall lets players on the private network in.
; Everyone's games stay in their own %APPDATA%\PicturePlayoff either way.
;
; Run again, it updates the copy that's there: in the same folder (or it moves it to another one), for the same people.
; It closes a running game first, and puts the old version back if something goes wrong.
;
; Without questions: Setup.exe /S [/AllUsers | /CurrentUser] [/D=D:\Games\PicturePlayoff]   (/D= last, without quotes)

Unicode true
ManifestDPIAware true
RequestExecutionLevel user
SetCompressor /SOLID lzma
AllowSkipFiles off  ; a file that can't be written: try again or stop, never leave it out

!ifndef VERSION | STAGE | ART | OUTFILE | COMPILED_KB
  !error "Build the installer with: python installers/build.py windows"
!endif

!define APP "PicturePlayoff"
!define APP_KEY "Software\${APP}"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP}"
!define UNINSTALLER "Uninstall ${APP}.exe"
!define PROGRAM "python\${APP}.exe"  ; Python's own program with the game's name and icon (installers/windows_program.py)
!define PROGRAM_ARGS "-I -m pictureplayoff --window"
!define MY_FOLDER "$LOCALAPPDATA\Programs\${APP}"

!ifdef SIGN_COMMAND
  !finalize '${SIGN_COMMAND} "%1"' = 0
  !uninstfinalize '${SIGN_COMMAND} "%1"' = 0
!endif

Name "${APP}"
OutFile "${OUTFILE}"
InstallDir "${MY_FOLDER}"
BrandingText "${APP} ${VERSION}"

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"
!include "WordFunc.nsh"
!include "WinVer.nsh"
!include "x64.nsh"
!include "nsDialogs.nsh"

Var Scope             ; who it's for: "me" or "all"
Var Admin             ; "1" when this installer runs as an administrator
Var StartedAgain      ; "1" in the installer that was started again as one: the first pages are done
Var SomeoneElse       ; "1" when that took another person's password: this installer runs as them
Var GivenFolder       ; the folder from the command line (/D=)
Var InstalledFolder   ; the copy that's there already ("" for none) and its version
Var InstalledVersion
Var Text              ; the words of the page being shown, which depend on what's there already
Var MeButton
Var AllButton
Var Changing          ; while the program's folders are being written: "new" for a first copy, "old" for one replaced
Var PythonAside       ; "1" once the old version's folder is put aside
Var AppAside
Var DataFolder        ; the uninstaller: the person's games, and whether they go too
Var DataBox
Var DeleteData

; ------------------------------------------------------------------ the pages
!define MUI_ICON "${STAGE}/PicturePlayoff.ico"
!define MUI_UNICON "${STAGE}/PicturePlayoff.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "${ART}/wizard.bmp"
!define MUI_ABORTWARNING

!define MUI_WELCOMEPAGE_TEXT "$Text"
!define MUI_PAGE_CUSTOMFUNCTION_PRE WelcomePage
!insertmacro MUI_PAGE_WELCOME

!define MUI_PAGE_CUSTOMFUNCTION_PRE LicensePage
!insertmacro MUI_PAGE_LICENSE "${STAGE}/LICENSE.txt"

Page custom ScopePage ScopePageLeave

!define MUI_DIRECTORYPAGE_TEXT_TOP "$Text"
!define MUI_PAGE_CUSTOMFUNCTION_PRE FolderPage
!define MUI_PAGE_CUSTOMFUNCTION_SHOW FolderPageShow
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE FolderPageLeave
!insertmacro MUI_PAGE_DIRECTORY

!insertmacro MUI_PAGE_INSTFILES

!define MUI_FINISHPAGE_TEXT "$Text"
!define MUI_FINISHPAGE_TEXT_LARGE  ; 7 lines instead of 5
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "$(StartNow)"
!define MUI_FINISHPAGE_RUN_FUNCTION StartGame
; The second check box on the last page makes the desktop shortcut, or takes it away.
!define MUI_FINISHPAGE_SHOWREADME
!define MUI_FINISHPAGE_SHOWREADME_TEXT "$(DesktopShortcut)"
!define MUI_FINISHPAGE_SHOWREADME_FUNCTION MakeDesktopShortcut
!define MUI_PAGE_CUSTOMFUNCTION_PRE FinishPage
!define MUI_PAGE_CUSTOMFUNCTION_SHOW FinishPageShow
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE FinishPageLeave
!insertmacro MUI_PAGE_FINISH

UninstPage custom un.ConfirmPage un.ConfirmPageLeave
!insertmacro MUI_UNPAGE_INSTFILES

; The installer speaks the language Windows uses, when it's one of the game's; English otherwise.
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "Spanish"
!insertmacro MUI_LANGUAGE "French"
!insertmacro MUI_LANGUAGE "German"
!insertmacro MUI_LANGUAGE "Russian"
!insertmacro MUI_LANGUAGE "SimpChinese"
!include "strings.nsh"

VIProductVersion "${VERSION}.0"
VIFileVersion "${VERSION}.0"
VIAddVersionKey /LANG=${LANG_ENGLISH} "ProductName" "${APP}"
VIAddVersionKey /LANG=${LANG_ENGLISH} "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=${LANG_ENGLISH} "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=${LANG_ENGLISH} "FileDescription" "${APP} installer"
VIAddVersionKey /LANG=${LANG_ENGLISH} "CompanyName" "${APP}"
VIAddVersionKey /LANG=${LANG_ENGLISH} "LegalCopyright" "MIT License"

; ------------------------------------------- shared with the uninstaller ("un.")
; $0 becomes "1" when the file is a running program's: nobody can write to it then.
!macro CHECK_IN_USE file
  ${If} ${FileExists} "${file}"
    ClearErrors
    FileOpen $1 "${file}" a
    ${If} ${Errors}
      StrCpy $0 1
    ${Else}
      FileClose $1
    ${EndIf}
  ${EndIf}
!macroend

!macro SHARED un
  ; Close the game if it runs from the folder $R1: its files can't be replaced or removed while it does.
  Function ${un}CloseGame
    Call ${un}IsRunning
    ${If} $0 == ""
      Return
    ${EndIf}
    MessageBox MB_OKCANCEL|MB_ICONEXCLAMATION "$(CloseIt)" /SD IDOK IDOK close
      Abort
    close:
    DetailPrint "$(Closing)"
    nsExec::Exec /TIMEOUT=30000 '"$R1\python\python.exe" -I -m pictureplayoff --stop'
    Pop $0  ; a version too old to be asked fails here, and someone has to close its window
    wait:
      StrCpy $2 0
      ${DoWhile} $2 < 20  ; it's gone a moment after it has stopped
        Call ${un}IsRunning
        ${If} $0 == ""
          Return
        ${EndIf}
        Sleep 250
        IntOp $2 $2 + 1
      ${Loop}
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "$(StillRunning)" /SD IDCANCEL IDRETRY wait
      Abort
  FunctionEnd

  ; $0 is "1" when the game runs from the folder $R1, "" otherwise. In a folder this person can't change, everything looks
  ; like a running program: that's not it (see CanWrite and un.onInit).
  Function ${un}IsRunning
    StrCpy $0 ""
    ClearErrors
    GetTempFileName $1 "$R1\python"
    ${If} ${Errors}
      Return
    ${EndIf}
    Delete "$1"
    !insertmacro CHECK_IN_USE "$R1\${PROGRAM}"
    !insertmacro CHECK_IN_USE "$R1\python\python.exe"
  FunctionEnd

  ; An installer started again as an administrator hears from the first one which language it spoke, and who started it.
  Function ${un}HearFirstOne
    ${${un}GetParameters} $R0
    ClearErrors
    ${${un}GetOptions} $R0 "/StartedAgain=" $0
    ${If} ${Errors}
      Return
    ${EndIf}
    StrCpy $StartedAgain 1
    StrCpy $LANGUAGE $0  ; the administrator's Windows may be in another one
    ${${un}GetOptions} $R0 "/Person=" $0
    UserInfo::GetName
    Pop $1
    ${If} $0 != $1
      StrCpy $SomeoneElse 1
    ${EndIf}
  FunctionEnd

  ; Take the program out of the folder $R1, and the folder itself unless something else is in it.
  Function ${un}RemoveProgram
    Call ${un}ForgetFirewallRule
    SetOutPath "$TEMP"  ; Windows keeps the folder this installer is in
    RMDir /r "$R1\python"
    RMDir /r "$R1\app"
    Delete "$R1\${APP}.ico"
    Delete "$R1\${APP}.lnk"
    Delete "$R1\LICENSE.txt"
    Delete "$R1\${UNINSTALLER}"
    RMDir "$R1"
  FunctionEnd

  ; Only an administrator can change the firewall, and only a copy for everyone has a rule of its own.
  Function ${un}ForgetFirewallRule
    ${If} $Scope == "all"
      nsExec::Exec '"$SYSDIR\netsh.exe" advfirewall firewall delete rule name="${APP}" program="$R1\${PROGRAM}"'
      Pop $0
    ${EndIf}
  FunctionEnd
!macroend
!insertmacro SHARED ""
!insertmacro SHARED "un."

; ---------------------------------------------------------------- the start
Function .onInit
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_OK|MB_ICONSTOP "$(NeedsWindows)" /SD IDOK
    SetErrorLevel 2
    Quit
  ${EndIf}
  SetRegView 64

  UserInfo::GetAccountType
  Pop $0
  ${If} $0 == "Admin"
    StrCpy $Admin 1
  ${EndIf}
  ${If} $INSTDIR != "${MY_FOLDER}"  ; NSIS puts /D= here
    StrCpy $GivenFolder $INSTDIR
  ${EndIf}

  ; For everyone when it already is, or when asked to; otherwise just for this person.
  StrCpy $Scope "me"
  ReadRegStr $0 HKCU "${APP_KEY}" "InstallDir"
  ReadRegStr $1 HKLM "${APP_KEY}" "InstallDir"
  ${If} $0 == ""
  ${AndIf} $1 != ""
    StrCpy $Scope "all"
  ${EndIf}
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/CurrentUser" $0
  ${IfNot} ${Errors}
    StrCpy $Scope "me"
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/AllUsers" $0
  ${IfNot} ${Errors}
    StrCpy $Scope "all"
  ${EndIf}
  Call HearFirstOne
  Call UseScope

  ${If} ${Silent}
    ${If} $Scope == "all"
    ${AndIf} $Admin != 1
      SetErrorLevel 740  ; ERROR_ELEVATION_REQUIRED
      Quit
    ${EndIf}
    Call ChooseOwnFolder  ; there's no folder page to do it
  ${EndIf}
FunctionEnd

; Where things go for $Scope, and the copy that's there already.
Function UseScope
  SetShellVarContext current
  StrCpy $INSTDIR "${MY_FOLDER}"
  ${If} $Scope == "all"
    SetShellVarContext all  ; the Start menu, desktop and registry (SHCTX) of everyone
    StrCpy $INSTDIR "$PROGRAMFILES64\${APP}"
  ${EndIf}
  ReadRegStr $InstalledFolder SHCTX "${APP_KEY}" "InstallDir"
  ReadRegStr $InstalledVersion SHCTX "${APP_KEY}" "Version"
  ${If} $InstalledFolder != ""
    ${If} ${FileExists} "$InstalledFolder\${UNINSTALLER}"
      StrCpy $INSTDIR $InstalledFolder
    ${Else}
      StrCpy $InstalledFolder ""  ; someone deleted it by hand
    ${EndIf}
  ${EndIf}
  ${If} $GivenFolder != ""
    StrCpy $INSTDIR $GivenFolder
  ${EndIf}
FunctionEnd

; For everyone, an administrator has to agree: Windows asks, and this installer starts again from the folder page.
Function BecomeAdministrator
  ${If} $Scope != "all"
  ${OrIf} $Admin == 1
    Return
  ${EndIf}
  StrCpy $0 ""
  ${If} $GivenFolder != ""
    StrCpy $0 " /D=$GivenFolder"  ; it has to come last
  ${EndIf}
  UserInfo::GetName
  Pop $1
  ask:
    ClearErrors
    ExecShell "runas" "$EXEPATH" "/AllUsers /StartedAgain=$LANGUAGE /Person=$1$0"
    ${IfNot} ${Errors}
      Quit
    ${EndIf}
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "$(NeedsAdministrator)" /SD IDCANCEL IDRETRY ask
FunctionEnd

; ------------------------------------------------------------------ each page
Function WelcomePage
  ${If} $StartedAgain == 1
    Abort  ; skips the page
  ${EndIf}
  ${If} $InstalledFolder == ""
    StrCpy $Text "$(WelcomeNew)"
  ${Else}
    ${VersionCompare} "$InstalledVersion" "${VERSION}" $0
    ${If} $0 == 0
      StrCpy $Text "$(WelcomeAgain)"
    ${ElseIf} $0 == 1
      StrCpy $Text "$(WelcomeOlder)"
    ${Else}
      StrCpy $Text "$(WelcomeUpdate)"
    ${EndIf}
  ${EndIf}
FunctionEnd

Function LicensePage
  ${If} $StartedAgain == 1
    Abort
  ${EndIf}
  SendMessage $mui.Button.Next ${BCM_SETSHIELD} 0 0  ; for whoever comes back from the next page
FunctionEnd

Function ScopePage
  ${If} $StartedAgain == 1
    Abort
  ${EndIf}
  ${If} $InstalledFolder != ""  ; an update stays with the people it's installed for
    Call BecomeAdministrator
    ${If} $Scope == "all"
    ${AndIf} $Admin != 1
      Quit  ; nobody agreed, and nothing has changed
    ${EndIf}
    Abort
  ${EndIf}
  !insertmacro MUI_HEADER_TEXT "$(ScopeTitle)" "$(ScopeSubtitle)"
  nsDialogs::Create 1018
  Pop $0
  ${NSD_CreateFirstRadioButton} 0 6u 100% 12u "$(ScopeMe)"
  Pop $MeButton
  ${NSD_OnClick} $MeButton ScopeClicked
  ${NSD_CreateLabel} 12u 20u -12u 34u "$(ScopeMeHint)"
  Pop $0
  ${NSD_CreateAdditionalRadioButton} 0 62u 100% 12u "$(ScopeAll)"
  Pop $AllButton
  ${NSD_OnClick} $AllButton ScopeClicked
  ${NSD_CreateLabel} 12u 76u -12u 50u "$(ScopeAllHint)"
  Pop $0
  ${If} $Scope == "all"
    ${NSD_Check} $AllButton
  ${Else}
    ${NSD_Check} $MeButton
  ${EndIf}
  Call ShowShield
  nsDialogs::Show
FunctionEnd

Function ScopeClicked
  Pop $0
  Call ShowShield
FunctionEnd

; Windows' shield on the Next button: clicking it asks for an administrator.
Function ShowShield
  ${NSD_GetState} $AllButton $0
  ${If} $0 != ${BST_CHECKED}
  ${OrIf} $Admin == 1
    StrCpy $0 0
  ${EndIf}
  GetDlgItem $1 $HWNDPARENT 1
  SendMessage $1 ${BCM_SETSHIELD} 0 $0
FunctionEnd

Function ScopePageLeave
  ${NSD_GetState} $AllButton $0
  ${If} $0 == ${BST_CHECKED}
    StrCpy $Scope "all"
  ${Else}
    StrCpy $Scope "me"
  ${EndIf}
  Call UseScope
  Call BecomeAdministrator
  ${If} $Scope == "all"
  ${AndIf} $Admin != 1
    Abort  ; stays on the page
  ${EndIf}
  GetDlgItem $1 $HWNDPARENT 1
  SendMessage $1 ${BCM_SETSHIELD} 0 0
FunctionEnd

Function FolderPage
  ${If} $InstalledFolder == ""
    StrCpy $Text "$(FolderNew)"
  ${Else}
    StrCpy $Text "$(FolderUpdate)"
  ${EndIf}
FunctionEnd

Function FolderPageShow
  ${If} $StartedAgain == 1  ; the pages before this one were the first installer's: Back would only close this one
    ShowWindow $mui.Button.Back ${SW_HIDE}
  ${EndIf}
FunctionEnd

Function FolderPageLeave
  Call ChooseOwnFolder
  ; Show the folder it comes to. It has to be in the box: NSIS reads that again after this function, over $INSTDIR.
  SendMessage $mui.DirectoryPage.Directory ${WM_SETTEXT} 0 "STR:$INSTDIR"
  Call CanWrite
  ${If} $0 == ""
    MessageBox MB_OK|MB_ICONEXCLAMATION "$(FolderReadOnly)" /SD IDOK
    Abort
  ${EndIf}
FunctionEnd

; The game never mixes with other files, which would go when it's uninstalled: in a folder that has some (D:\Games, say),
; it gets a folder of its own.
Function ChooseOwnFolder
  ${If} $InstalledFolder != ""  ; a folder inside the copy that's there would go with it: that copy stays where it is
    StrLen $0 "$InstalledFolder\"
    StrCpy $0 "$INSTDIR\" $0
    ${If} $0 == "$InstalledFolder\"
      StrCpy $INSTDIR $InstalledFolder
    ${EndIf}
  ${EndIf}
  ${DoUntil} ${FileExists} "$INSTDIR\${UNINSTALLER}"
    ${DirState} "$INSTDIR" $0  ; 1: there's something in it
    ${If} $0 != 1
      ${ExitDo}
    ${EndIf}
    MessageBox MB_OKCANCEL|MB_ICONQUESTION "$(FolderNotEmpty)" /SD IDOK IDOK inside
      Abort
    inside:
    StrCpy $INSTDIR "$INSTDIR\${APP}"
  ${Loop}
FunctionEnd

; $0 is "1" when Windows lets this installer write to $INSTDIR. It tries, and takes back the folders it made to try.
Function CanWrite
  StrCpy $1 ""  ; the topmost folder that isn't there yet
  StrCpy $2 $INSTDIR
  ${DoUntil} ${FileExists} "$2\*.*"
    StrCpy $1 $2
    ${GetParent} "$2" $2
    ${If} $2 == ""
      ${ExitDo}
    ${EndIf}
  ${Loop}
  StrCpy $0 ""
  ClearErrors
  CreateDirectory "$INSTDIR"
  GetTempFileName $3 "$INSTDIR"
  ${IfNot} ${Errors}
    StrCpy $0 1
    Delete "$3"
  ${EndIf}
  ${If} $1 != ""
    StrCpy $2 $INSTDIR
    ${Do}
      RMDir "$2"
      ${If} $2 == $1
        ${ExitDo}
      ${EndIf}
      ${GetParent} "$2" $2
    ${LoopUntil} $2 == ""
  ${EndIf}
FunctionEnd

Function FinishPage
  ${If} $Scope == "all"
    StrCpy $Text "$(FinishAll)"
  ${Else}
    StrCpy $Text "$(FinishMe)"
  ${EndIf}
FunctionEnd

Function FinishPageShow
  ${If} $InstalledFolder != ""  ; an update leaves the desktop as it is, unless someone ticks the box
  ${AndIfNot} ${FileExists} "$DESKTOP\${APP}.lnk"
    SendMessage $mui.FinishPage.ShowReadme ${BM_SETCHECK} ${BST_UNCHECKED} 0
  ${EndIf}
  ${If} $SomeoneElse == 1  ; this installer could only start the game as them, with their games
    SendMessage $mui.FinishPage.Run ${BM_SETCHECK} ${BST_UNCHECKED} 0
    ShowWindow $mui.FinishPage.Run ${SW_HIDE}
  ${EndIf}
FunctionEnd

Function FinishPageLeave
  SendMessage $mui.FinishPage.ShowReadme ${BM_GETCHECK} 0 0 $0
  ${If} $0 != ${BST_CHECKED}
    Delete "$DESKTOP\${APP}.lnk"
  ${EndIf}
FunctionEnd

!macro GAME_SHORTCUT path
  CreateShortCut "${path}" "$INSTDIR\${PROGRAM}" "${PROGRAM_ARGS}" "$INSTDIR\${APP}.ico" 0 SW_SHOWNORMAL "" "$(ShortcutComment)"
!macroend

Function MakeDesktopShortcut
  SetOutPath "$INSTDIR"  ; the shortcut's working folder
  !insertmacro GAME_SHORTCUT "$DESKTOP\${APP}.lnk"
FunctionEnd

Function StartGame
  ${If} $Admin == 1
    ; Not as the administrator this installer runs as: Explorer starts it as the person at the computer.
    Exec '"$WINDIR\explorer.exe" "$SMPROGRAMS\${APP}.lnk"'
  ${Else}
    ExecShell "" "$SMPROGRAMS\${APP}.lnk"
  ${EndIf}
FunctionEnd

; --------------------------------------------------------------- installing it
; Put one of the old version's folders aside, to bring back if something goes wrong. That's quick, and it needs every
; file in it to be free.
!macro PUT_ASIDE folder done
  again_${folder}:
  RMDir /r "$INSTDIR\${folder}.old"  ; what an update that was cut off may have left
  ${If} ${FileExists} "$INSTDIR\${folder}\*.*"
    ClearErrors
    Rename "$INSTDIR\${folder}" "$INSTDIR\${folder}.old"
    ${If} ${Errors}
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "$(FilesInUse)" /SD IDCANCEL IDRETRY again_${folder}
      Abort
    ${EndIf}
    StrCpy ${done} 1
  ${EndIf}
!macroend

!macro BRING_BACK folder done
  ${If} ${done} == 1
    RMDir /r "$INSTDIR\${folder}"
    Rename "$INSTDIR\${folder}.old" "$INSTDIR\${folder}"
  ${EndIf}
!macroend

Section "${APP}"
  SectionIn RO
  AddSize ${COMPILED_KB}

  StrCpy $R1 $INSTDIR
  Call CloseGame
  ${If} $InstalledFolder != ""
  ${AndIf} $InstalledFolder != $INSTDIR
    StrCpy $R1 $InstalledFolder
    Call CloseGame
  ${EndIf}

  StrCpy $Changing "new"
  ${If} ${FileExists} "$INSTDIR\${UNINSTALLER}"
    StrCpy $Changing "old"
    !insertmacro PUT_ASIDE "python" $PythonAside
    !insertmacro PUT_ASIDE "app" $AppAside
  ${EndIf}
  SetOutPath "$INSTDIR"
  File /r "${STAGE}/*"
  WriteUninstaller "$INSTDIR\${UNINSTALLER}"

  DetailPrint "$(Preparing)"
  nsExec::ExecToLog '"$INSTDIR\python\python.exe" -I -m compileall -q -j 0 "$INSTDIR\app" "$INSTDIR\python\Lib"'
  Pop $0

  ; The new version is in place: the old one can go.
  StrCpy $Changing ""
  RMDir /r "$INSTDIR\python.old"
  RMDir /r "$INSTDIR\app.old"

  SetOutPath "$INSTDIR"  ; the shortcuts' working folder
  !insertmacro GAME_SHORTCUT "$SMPROGRAMS\${APP}.lnk"
  !insertmacro GAME_SHORTCUT "$INSTDIR\${APP}.lnk"  ; for whoever looks for the game in the folder they picked
  ${If} ${FileExists} "$DESKTOP\${APP}.lnk"  ; it may still start an older version's console, or point to its old folder
    !insertmacro GAME_SHORTCUT "$DESKTOP\${APP}.lnk"
  ${EndIf}

  ${If} $Scope == "all"
    StrCpy $R1 $INSTDIR
    Call ForgetFirewallRule  ; the old version's
    nsExec::Exec '"$SYSDIR\netsh.exe" advfirewall firewall add rule name="${APP}" dir=in action=allow program="$INSTDIR\${PROGRAM}" profile=private,domain enable=yes'
    Pop $0
  ${EndIf}

  WriteRegStr SHCTX "${APP_KEY}" "InstallDir" "$INSTDIR"
  WriteRegStr SHCTX "${APP_KEY}" "Version" "${VERSION}"
  WriteRegStr SHCTX "${UNINSTALL_KEY}" "DisplayName" "${APP}"
  WriteRegStr SHCTX "${UNINSTALL_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegDWORD SHCTX "${UNINSTALL_KEY}" "VersionMajor" ${VERSION_MAJOR}
  WriteRegDWORD SHCTX "${UNINSTALL_KEY}" "VersionMinor" ${VERSION_MINOR}
  WriteRegStr SHCTX "${UNINSTALL_KEY}" "Publisher" "${APP}"
  WriteRegStr SHCTX "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\${APP}.ico"
  WriteRegStr SHCTX "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr SHCTX "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\${UNINSTALLER}"'
  WriteRegStr SHCTX "${UNINSTALL_KEY}" "QuietUninstallString" '"$INSTDIR\${UNINSTALLER}" /S'
  WriteRegDWORD SHCTX "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD SHCTX "${UNINSTALL_KEY}" "NoRepair" 1
  !if "${HOMEPAGE}" != ""
    WriteRegStr SHCTX "${UNINSTALL_KEY}" "URLInfoAbout" "${HOMEPAGE}"
    WriteRegStr SHCTX "${UNINSTALL_KEY}" "HelpLink" "${HOMEPAGE}#readme"
  !endif
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD SHCTX "${UNINSTALL_KEY}" "EstimatedSize" "$0"

  ; Moved to another folder: the old copy goes. The same folder under another name (a link, a short name) isn't an old
  ; copy: a file made in one shows up in the other.
  ${If} $InstalledFolder != ""
  ${AndIf} $InstalledFolder != $INSTDIR
    GetTempFileName $3 "$INSTDIR"
    ${GetFileName} "$3" $4
    ${IfNot} ${FileExists} "$InstalledFolder\$4"
      StrCpy $R1 $InstalledFolder
      Call RemoveProgram
    ${EndIf}
    Delete "$3"
  ${EndIf}
SectionEnd

; A file couldn't be written, and whoever installs gave up: the version that was there comes back, and a first one
; leaves nothing behind.
Function .onInstFailed
  ${If} $Changing == ""
    Return
  ${EndIf}
  SetOutPath "$TEMP"
  ${If} $Changing == "new"
    StrCpy $R1 $INSTDIR
    Call RemoveProgram
  ${Else}
    !insertmacro BRING_BACK "python" $PythonAside
    !insertmacro BRING_BACK "app" $AppAside
  ${EndIf}
FunctionEnd

; ------------------------------------------------------------- uninstalling it
Function un.onInit
  SetRegView 64
  Call un.HearFirstOne
  ${If} $SomeoneElse != 1  ; their games aren't the ones to ask about
    StrCpy $DataFolder "$APPDATA\${APP}"  ; this person's, whoever the program is for
  ${EndIf}

  ; A copy for everyone needs an administrator here too, and so does one in a folder that only they can change.
  StrCpy $Scope "me"
  StrCpy $R1 ""
  ReadRegStr $0 HKLM "${APP_KEY}" "InstallDir"
  ${If} $0 == $INSTDIR
    StrCpy $Scope "all"
    SetShellVarContext all
    StrCpy $R1 1
  ${EndIf}
  ClearErrors
  GetTempFileName $0 "$INSTDIR"
  ${If} ${Errors}
    StrCpy $R1 1
  ${Else}
    Delete "$0"
  ${EndIf}
  UserInfo::GetAccountType
  Pop $0
  ${If} $R1 != 1
  ${OrIf} $0 == "Admin"
    Return
  ${EndIf}
  ${If} ${Silent}
    SetErrorLevel 740  ; ERROR_ELEVATION_REQUIRED
    Quit
  ${EndIf}
  UserInfo::GetName
  Pop $1
  ask:
    ClearErrors
    ExecShell "runas" "$INSTDIR\${UNINSTALLER}" "/StartedAgain=$LANGUAGE /Person=$1"
    ${If} ${Errors}
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "$(RemoveNeedsAdministrator)" /SD IDCANCEL IDRETRY ask
    ${EndIf}
    Quit
FunctionEnd

Function un.ConfirmPage
  !insertmacro MUI_HEADER_TEXT "$(RemoveTitle)" "$(RemoveSubtitle)"
  nsDialogs::Create 1018
  Pop $0
  ${NSD_CreateLabel} 0 4u 100% 30u "$(RemoveFrom)"
  Pop $0
  ${If} $DataFolder != ""
  ${AndIf} ${FileExists} "$DataFolder\*.*"
    ${NSD_CreateCheckBox} 0 46u 100% 20u "$(RemoveData)"
    Pop $DataBox
    ${NSD_CreateLabel} 12u 68u -12u 44u "$(RemoveDataHint)"
    Pop $0
  ${EndIf}
  nsDialogs::Show
FunctionEnd

Function un.ConfirmPageLeave
  ${If} $DataBox != ""
    ${NSD_GetState} $DataBox $0
    ${If} $0 == ${BST_CHECKED}
      StrCpy $DeleteData 1
    ${Else}
      StrCpy $DeleteData ""
    ${EndIf}
  ${EndIf}
FunctionEnd

Section "Uninstall"
  StrCpy $R1 $INSTDIR
  Call un.CloseGame
  Delete "$SMPROGRAMS\${APP}.lnk"
  Delete "$DESKTOP\${APP}.lnk"
  Call un.RemoveProgram
  DeleteRegKey SHCTX "${UNINSTALL_KEY}"
  DeleteRegKey SHCTX "${APP_KEY}"
  ; The games are the player's: they stay unless the box was ticked (uninstalling without questions keeps them).
  ${If} $DeleteData == 1
  ${AndIf} $DataFolder != ""
    RMDir /r "$DataFolder"
  ${EndIf}
SectionEnd
