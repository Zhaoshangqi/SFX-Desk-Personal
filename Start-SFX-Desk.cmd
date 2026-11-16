@echo off
setlocal
set "SFX_APP=F:\SFX-Desk-Personal\app-library-controls-v31\SFX Desk Personal.exe"
set "SFX_DESK_DATA_ROOT="
if not exist "%SFX_APP%" (
  echo SFX Desk SSD package is missing. Check F:\SFX-Desk-Personal\app-library-controls-v31.
  pause
  exit /b 1
)
start "" "%SFX_APP%"
