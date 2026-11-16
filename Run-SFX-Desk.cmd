@echo off
setlocal
if /I "%~d0"=="C:" (
  echo Please clone this project to a non-C drive before running it.
  pause
  exit /b 1
)
set "SFX_APP=%~dp0distribution\windows-x64\SFX Desk Personal.exe"
if not exist "%SFX_APP%" (
  echo The bundled program is missing. Run git lfs pull first.
  pause
  exit /b 1
)
set "SFX_DESK_DATA_ROOT=%~dp0local-data"
set "SFX_DESK_SOUNDSEEKER_CONFIG="
set "TEMP=%SFX_DESK_DATA_ROOT%\tmp"
set "TMP=%TEMP%"
set "XDG_CACHE_HOME=%SFX_DESK_DATA_ROOT%\cache"
set "HF_HOME=%SFX_DESK_DATA_ROOT%\cache\huggingface"
set "TORCH_HOME=%SFX_DESK_DATA_ROOT%\cache\torch"
if not exist "%TEMP%" mkdir "%TEMP%"
if not exist "%TEMP%" exit /b 1
start "" /D "%~dp0distribution\windows-x64" "%SFX_APP%"
