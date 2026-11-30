Unicode true
!include "MUI2.nsh"
!define APP "TenderBot"
!define VER "1.28.7"
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\TenderBot"

Name "${APP}"
Caption "Установка ${APP}"
BrandingText "${APP} ${VER}"
OutFile "TenderBot_Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\TenderBot"
InstallDirRegKey HKCU "Software\TenderBot" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 64
VIProductVersion "1.7.0.0"
VIAddVersionKey "ProductName" "TenderBot"
VIAddVersionKey "FileDescription" "Установка TenderBot"
VIAddVersionKey "FileVersion" "${VER}"
VIAddVersionKey "LegalCopyright" "TenderBot"

!define MUI_ICON "stage\TenderBot.ico"
!define MUI_UNICON "stage\TenderBot.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "Установка TenderBot"
!define MUI_WELCOMEPAGE_TEXT "TenderBot находит подходящие тендеры на портале zakupki.gov.kg и готовит пакет документов для участия: заявку, ценовое предложение, анкету, декларацию и другие.$\r$\n$\r$\nУстановка займёт около минуты. Права администратора не нужны.$\r$\n$\r$\nНажмите «Далее», чтобы продолжить."
!define MUI_DIRECTORYPAGE_TEXT_TOP "Папка, куда будет установлена программа. Обычно менять её не нужно.$\r$\nВаши данные и готовые документы будут храниться в папке Документы\TenderBot."
!define MUI_FINISHPAGE_TITLE "TenderBot установлен"
!define MUI_FINISHPAGE_TEXT "Ярлык TenderBot добавлен на рабочий стол и в меню «Пуск».$\r$\n$\r$\nПри первом запуске программа предложит заполнить данные компании — это займёт около 5 минут."
!define MUI_FINISHPAGE_RUN "$INSTDIR\TenderBot.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Запустить TenderBot"
!define MUI_FINISHPAGE_SHOWREADME "$INSTDIR\ИНСТРУКЦИЯ.txt"
!define MUI_FINISHPAGE_SHOWREADME_TEXT "Открыть инструкцию"
!define MUI_FINISHPAGE_SHOWREADME_NOTCHECKED

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Russian"

Section "TenderBot" SecMain
  SectionIn RO
  DetailPrint "Закрываю запущенную копию TenderBot…"
  nsExec::Exec 'taskkill /F /T /IM tenderbot-engine.exe'
  nsExec::Exec 'powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-Process | Where-Object { $$_.Path -and ($$_.Path.StartsWith(\"$INSTDIR\", [StringComparison]::OrdinalIgnoreCase) -or ($$_.Name -eq \"cloudflared\" -and $$_.Path -like \"*TenderBot*\")) } | Stop-Process -Force -ErrorAction SilentlyContinue"'
  Sleep 1500
  RMDir /r "$INSTDIR\python"
  nsExec::Exec 'taskkill /F /T /IM tenderbot-engine.exe'
  nsExec::Exec 'powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-Process | Where-Object { $$_.Path -and ($$_.Path.StartsWith(\"$INSTDIR\", [StringComparison]::OrdinalIgnoreCase) -or ($$_.Name -eq \"cloudflared\" -and $$_.Path -like \"*TenderBot*\")) } | Stop-Process -Force -ErrorAction SilentlyContinue"'
  Sleep 1500
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\python"
  SetOutPath "$INSTDIR"
  File /r "stage/*.*"
  WriteUninstaller "$INSTDIR\Удалить TenderBot.exe"

  CreateShortCut "$DESKTOP\TenderBot.lnk" "$INSTDIR\TenderBot.exe" "" "$INSTDIR\TenderBot.ico" 0 SW_SHOWNORMAL "" "Поиск тендеров и подготовка документов"
  CreateDirectory "$SMPROGRAMS\TenderBot"
  CreateShortCut "$SMPROGRAMS\TenderBot\TenderBot.lnk" "$INSTDIR\TenderBot.exe" "" "$INSTDIR\TenderBot.ico" 0
  CreateShortCut "$SMPROGRAMS\TenderBot\Инструкция.lnk" "$INSTDIR\ИНСТРУКЦИЯ.txt"
  CreateShortCut "$SMPROGRAMS\TenderBot\Мои документы TenderBot.lnk" "$DOCUMENTS\TenderBot"
  CreateDirectory "$DOCUMENTS\TenderBot\Документы_компании"
  CreateShortCut "$DESKTOP\Документы компании (TenderBot).lnk" "$DOCUMENTS\TenderBot\Документы_компании"
  CreateShortCut "$SMPROGRAMS\TenderBot\Удалить TenderBot.lnk" "$INSTDIR\Удалить TenderBot.exe"
  CreateDirectory "$DOCUMENTS\TenderBot"

  WriteRegStr HKCU "Software\TenderBot" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "TenderBot"
  WriteRegStr HKCU "${UNKEY}" "DisplayVersion" "${VER}"
  WriteRegStr HKCU "${UNKEY}" "Publisher" "TenderBot"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\TenderBot.ico"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\Удалить TenderBot.exe"'
  WriteRegStr HKCU "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegDWORD HKCU "${UNKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNKEY}" "NoRepair" 1
  WriteRegDWORD HKCU "${UNKEY}" "EstimatedSize" 170000
SectionEnd

Section "Uninstall"
  nsExec::Exec 'taskkill /F /T /IM tenderbot-engine.exe'
  nsExec::Exec 'powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-Process | Where-Object { $$_.Path -and ($$_.Path.StartsWith(\"$INSTDIR\", [StringComparison]::OrdinalIgnoreCase) -or ($$_.Name -eq \"cloudflared\" -and $$_.Path -like \"*TenderBot*\")) } | Stop-Process -Force -ErrorAction SilentlyContinue"'
  Sleep 1500
  Delete "$DESKTOP\TenderBot.lnk"
  Delete "$DESKTOP\Документы компании (TenderBot).lnk"
  RMDir /r "$SMPROGRAMS\TenderBot"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\python"
  Delete "$INSTDIR\TenderBot.exe"
  Delete "$INSTDIR\TenderBot.ico"
  Delete "$INSTDIR\TenderBot.apk"
  RMDir /r "$INSTDIR\app_backup"
  Delete "$INSTDIR\installed.flag"
  Delete "$INSTDIR\ИНСТРУКЦИЯ.txt"
  Delete "$INSTDIR\Удалить TenderBot.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNKEY}"
  DeleteRegKey HKCU "Software\TenderBot"
  MessageBox MB_ICONINFORMATION "TenderBot удалён.$\r$\n$\r$\nВаши данные и готовые пакеты сохранены в папке Документы\TenderBot — удалите её вручную, если она больше не нужна."
SectionEnd
