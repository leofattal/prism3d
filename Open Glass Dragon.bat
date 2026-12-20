@echo off
rem Starts the local server if needed and opens the look-around dragon in the DisplayXR Browser.
rem Double-click it. Do not "Run as administrator": Windows then ignores the runtime set below and the page is flat.
cd /d "%~dp0"
powershell -NoProfile -Command "if (-not (Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue)) { Start-Process -WindowStyle Minimized cmd -ArgumentList '/c npm run serve'; for ($i=0; $i -lt 60; $i++) { Start-Sleep -Milliseconds 500; if (Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue) { break } } }"
rem Use the DisplayXR runtime for this browser even when another one (Meta, SteamVR) is the PC default.
set "XR_RUNTIME_JSON=C:\Program Files\DisplayXR\Runtime\DisplayXR_win64.json"
set "DXR=C:\Program Files\DisplayXR\Browser\chrome.exe"
if exist "%DXR%" (
  start "" "%DXR%" %DXR_ARGS% --app=http://localhost:3000/lookaround --start-fullscreen
) else (
  start "" http://localhost:3000/lookaround
)
