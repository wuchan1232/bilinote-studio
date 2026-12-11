; Tauri's default macro kills processes by filename, including other installations.
; Replace it with a stop-and-retry requirement for install and uninstall.
!ifmacrodef CheckIfAppIsRunning
  !macroundef CheckIfAppIsRunning
!endif
;
; The in-app updater starts this installer and exits the app right after, so
; the app may still be shutting down when this check runs. Wait up to about
; 10 seconds for it to exit before asking the user to quit it from the tray.
!macro CheckIfAppIsRunning executableName productName
  Push $R1
  StrCpy $R1 0
  ${Do}
    !if "${INSTALLMODE}" == "currentUser"
      nsis_tauri_utils::FindProcessCurrentUser "${executableName}"
    !else
      nsis_tauri_utils::FindProcess "${executableName}"
    !endif
    Pop $R0
    ${If} $R0 <> 0
      ${Break}
    ${EndIf}
    IntOp $R1 $R1 + 1
    ${If} $R1 >= 20
      SetErrorLevel 2
      Abort "请先从托盘退出 ${productName}，再重新运行安装或卸载程序。"
    ${EndIf}
    Sleep 500
  ${Loop}
  Pop $R1
!macroend
