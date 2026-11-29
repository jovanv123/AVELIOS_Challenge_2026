@echo off
rem One entry point for the Windows launch scripts in this folder (see run.sh for macOS/Linux):
rem   launch\run game ^| launch\run showcase ^| launch\run android [-Wifi] [-Showcase]      (add -Port 8010 for another port)
set "mode=%~1"
if "%mode%"=="" goto usage
if /i not "%mode%"=="game" if /i not "%mode%"=="showcase" if /i not "%mode%"=="android" goto unknown
shift
set "rest="
:collect
if "%~1"=="" goto launch
set "rest=%rest% %1"
shift
goto collect
:launch
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0%mode%.ps1"%rest%
exit /b %errorlevel%
:unknown
echo Unknown mode: %mode%
:usage
echo Usage: launch\run game ^| launch\run showcase ^| launch\run android [-Wifi] [-Showcase]   (add -Port 8010 for another port)
if "%mode%"=="" (exit /b 0) else (exit /b 1)
