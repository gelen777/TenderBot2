Unicode true
Name "TenderBot"
OutFile "stage\TenderBot.exe"
Icon "stage\TenderBot.ico"
SilentInstall silent
RequestExecutionLevel user
VIProductVersion "1.0.0.0"
VIAddVersionKey "ProductName" "TenderBot"
VIAddVersionKey "FileDescription" "TenderBot — поиск тендеров"
VIAddVersionKey "FileVersion" "1.0.0"
VIAddVersionKey "LegalCopyright" "TenderBot"
Section
  SetOutPath "$EXEDIR"
  Exec '"$EXEDIR\python\tenderbot-engine.exe" "$EXEDIR\app\server.py"'
SectionEnd
