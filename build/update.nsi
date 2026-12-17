; Обновление уже установленного TenderBot: меняет только папку app (код программы).
; Python, приложение для телефона и ваши данные (Документы\TenderBot) не трогаются.
; Сборка: build/make_update.sh
Unicode true
!include "MUI2.nsh"
!define APP "TenderBot"
!ifndef VER
  !define VER "0"
!endif
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\TenderBot"

Name "${APP} ${VER}"
Caption "Обновление ${APP} до ${VER}"
BrandingText "${APP} ${VER}"
OutFile "TenderBot_Update.exe"
InstallDir "$LOCALAPPDATA\Programs\TenderBot"
InstallDirRegKey HKCU "Software\TenderBot" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma

!define MUI_ICON "TenderBot.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "Обновление TenderBot до ${VER}"
!define MUI_WELCOMEPAGE_TEXT "Будет заменён только код программы. Ваши данные, документы и настройки останутся на месте.$\r$\n$\r$\nTenderBot закроется на время обновления.$\r$\n$\r$\nНажмите «Далее»."
!define MUI_FINISHPAGE_TITLE "TenderBot обновлён до ${VER}"
!define MUI_FINISHPAGE_TEXT "Готово."
!define MUI_FINISHPAGE_RUN "$INSTDIR\TenderBot.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Запустить TenderBot"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_LANGUAGE "Russian"

Section "Update"
  IfFileExists "$INSTDIR\python\*.*" +3 0
    MessageBox MB_ICONSTOP "TenderBot не найден в папке $INSTDIR.$\r$\nСначала установите программу полным установщиком."
    Abort
  DetailPrint "Закрываю запущенную копию TenderBot…"
  nsExec::Exec 'taskkill /F /T /IM tenderbot-engine.exe'
  nsExec::Exec 'powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-Process | Where-Object { $$_.Path -and ($$_.Path.StartsWith(\"$INSTDIR\", [StringComparison]::OrdinalIgnoreCase) -or ($$_.Name -eq \"cloudflared\" -and $$_.Path -like \"*TenderBot*\")) } | Stop-Process -Force -ErrorAction SilentlyContinue"'
  Sleep 1500
  RMDir /r "$INSTDIR\app_prev"
  Rename "$INSTDIR\app" "$INSTDIR\app_prev"
  SetOutPath "$INSTDIR"
  File /r "upd\app"
  IfFileExists "$INSTDIR\app\server.py" +3 0
    RMDir /r "$INSTDIR\app"
    Rename "$INSTDIR\app_prev" "$INSTDIR\app"
  RMDir /r "$INSTDIR\app_prev"
  WriteRegStr HKCU "${UNKEY}" "DisplayVersion" "${VER}"
  ; тихое обновление кнопкой «Обновить» в программе (или с телефона): страницы «Готово» нет — запускаем программу сами
  IfSilent 0 +2
    Exec '"$INSTDIR\TenderBot.exe"'
SectionEnd
