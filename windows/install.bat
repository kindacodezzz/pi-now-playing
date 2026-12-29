@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ================================================
echo  Pi Now-Playing companion - install / update
echo ================================================
echo.

rem ---- Find a suitable Python (3.11 or newer) ----
set "PY="
where py >nul 2>nul && (
  py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PY=py -3"
)
if not defined PY (
  where python >nul 2>nul && (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PY=python"
  )
)
if not defined PY (
  echo Python 3.11 or newer was not found.
  echo.
  echo Please install Python from https://www.python.org/downloads/
  echo IMPORTANT: on the first installer screen, tick "Add python.exe to PATH".
  echo Then run install.bat again.
  echo.
  start "" https://www.python.org/downloads/
  pause
  exit /b 1
)
echo Using Python: %PY%

set "TARGET=%LOCALAPPDATA%\PiNowPlaying"
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "LINK=%STARTUP%\Pi Now-Playing.lnk"

rem ---- Stop a running copy before updating ----
call :stop_running

if not exist "%TARGET%" mkdir "%TARGET%"
if not exist "%TARGET%\logs" mkdir "%TARGET%\logs"

echo Copying files to %TARGET% ...
if exist "%TARGET%\pinowplaying" rmdir /s /q "%TARGET%\pinowplaying"
xcopy /e /i /q /y "pinowplaying" "%TARGET%\pinowplaying" >nul || goto :fail
copy /y "requirements.txt" "%TARGET%\requirements.txt" >nul || goto :fail
copy /y "uninstall.bat" "%TARGET%\uninstall.bat" >nul || goto :fail
if exist "README.md" copy /y "README.md" "%TARGET%\README.md" >nul
if exist "toggle.ico" copy /y "toggle.ico" "%TARGET%\toggle.ico" >nul
rem Copy the default config only if the user does not already have one.
if exist "config.ini" if not exist "%TARGET%\config.ini" copy /y "config.ini" "%TARGET%\config.ini" >nul

echo Creating private Python environment ...
if not exist "%TARGET%\venv\Scripts\python.exe" (
  %PY% -m venv "%TARGET%\venv" || goto :fail
)

echo Installing dependencies (needs internet, may take a minute) ...
"%TARGET%\venv\Scripts\python.exe" -m pip install --disable-pip-version-check --upgrade pip >nul
"%TARGET%\venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r "%TARGET%\requirements.txt" || goto :fail

rem An install or update always leaves the companion switched ON.
if exist "%TARGET%\disabled" del /f /q "%TARGET%\disabled"
if exist "%TARGET%\toggle.stamp" del /f /q "%TARGET%\toggle.stamp"

echo Adding to startup (current user only) ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s = (New-Object -ComObject WScript.Shell).CreateShortcut('%LINK%'); $s.TargetPath = '%TARGET%\venv\Scripts\pythonw.exe'; $s.Arguments = '-m pinowplaying'; $s.WorkingDirectory = '%TARGET%'; $s.WindowStyle = 7; $s.Description = 'Pi Now-Playing companion'; $s.Save()" || goto :fail

echo Creating the On-Off shortcuts ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $desk = [Environment]::GetFolderPath('Desktop'); $menu = [Environment]::GetFolderPath('Programs'); foreach ($dir in @($desk, $menu)) { if (-not $dir) { continue }; if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }; $s = $ws.CreateShortcut((Join-Path $dir 'Pi Now-Playing On-Off.lnk')); $s.TargetPath = '%TARGET%\venv\Scripts\pythonw.exe'; $s.Arguments = '-m pinowplaying --toggle'; $s.WorkingDirectory = '%TARGET%'; $s.WindowStyle = 7; $s.Description = 'Turn the Pi Now-Playing companion on or off'; if (Test-Path -LiteralPath '%TARGET%\toggle.ico') { $s.IconLocation = '%TARGET%\toggle.ico,0' }; $s.Save() }" || goto :fail

echo Starting the companion in the background ...
start "" /d "%TARGET%" "%TARGET%\venv\Scripts\pythonw.exe" -m pinowplaying

echo.
echo Done. The companion now runs hidden and will start automatically when you log in.
echo To turn it on or off, double-click "Pi Now-Playing On-Off" on your Desktop or in the Start Menu.
echo Log file: %TARGET%\logs\companion.log
echo To check it, run check.bat from this folder. To remove it, run uninstall.bat.
echo.
if /i "%~1"=="/nopause" exit /b 0
pause
exit /b 0

:fail
echo.
echo Installation failed. See the messages above.
if /i "%~1"=="/nopause" exit /b 1
pause
exit /b 1

:stop_running
powershell -NoProfile -ExecutionPolicy Bypass -Command "$root = Join-Path $env:LOCALAPPDATA 'PiNowPlaying'; $app = @(Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*.exe' -and $_.CommandLine -like '*-m pinowplaying*' }); $ids = @($app | Where-Object { $_.ExecutablePath -like ($root + '\*') } | ForEach-Object { $_.ProcessId }); $kids = @($app | Where-Object { $ids -contains $_.ParentProcessId } | ForEach-Object { $_.ProcessId }); foreach ($id in @($kids + $ids)) { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }" >nul 2>nul
exit /b 0
