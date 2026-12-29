@echo off
setlocal EnableExtensions
set "TARGET=%LOCALAPPDATA%\PiNowPlaying"
if not exist "%TARGET%\venv\Scripts\python.exe" (
  echo The companion is not installed yet. Run install.bat first.
  pause
  exit /b 1
)
echo Is the companion running?
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*-m pinowplaying*' -and $_.ExecutablePath -like '*PiNowPlaying*' }; if ($p) { '  Yes (pid ' + (($p | ForEach-Object ProcessId) -join ', ') + ')' } else { '  No' }"
echo.
echo Last log lines (%TARGET%\logs\companion.log):
echo ------------------------------------------------
powershell -NoProfile -ExecutionPolicy Bypass -Command "if (Test-Path '%TARGET%\logs\companion.log') { Get-Content '%TARGET%\logs\companion.log' -Tail 25 } else { '  (no log yet)' }"
echo ------------------------------------------------
echo.
echo Note: while the background companion is running it holds the Pi's COM port,
echo so the port test below may report the Pi as not found. "Connected to Pi" in the log means it works.
echo.
cd /d "%TARGET%"
"%TARGET%\venv\Scripts\python.exe" -m pinowplaying --check
echo.
pause
exit /b 0
