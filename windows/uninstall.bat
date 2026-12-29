@echo off
setlocal EnableExtensions
echo ================================================
echo  Pi Now-Playing companion - uninstall
echo ================================================
echo.

set "TARGET=%LOCALAPPDATA%\PiNowPlaying"
set "LINK=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Pi Now-Playing.lnk"

echo Stopping the companion ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$root = Join-Path $env:LOCALAPPDATA 'PiNowPlaying'; $app = @(Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*.exe' -and $_.CommandLine -like '*-m pinowplaying*' }); $ids = @($app | Where-Object { $_.ExecutablePath -like ($root + '\*') } | ForEach-Object { $_.ProcessId }); $kids = @($app | Where-Object { $ids -contains $_.ParentProcessId } | ForEach-Object { $_.ProcessId }); foreach ($id in @($kids + $ids)) { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }" >nul 2>nul

echo Removing startup entry ...
if exist "%LINK%" del /f /q "%LINK%"

echo Removing the On-Off shortcuts ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) { if ($dir) { $lnk = Join-Path $dir 'Pi Now-Playing On-Off.lnk'; if (Test-Path -LiteralPath $lnk) { Remove-Item -LiteralPath $lnk -Force -ErrorAction SilentlyContinue } } }" >nul 2>nul

echo Removing program files ...
cd /d "%TEMP%"
if exist "%TARGET%" rmdir /s /q "%TARGET%"

echo.
echo Uninstalled. Python itself was left installed.
echo.
pause
exit /b 0
