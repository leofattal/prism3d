@echo off
rem Opens the live Moongate site in the DisplayXR Browser.
rem Double-click it. Do not "Run as administrator": Windows then ignores the runtime set below and the page is flat.
rem Use the DisplayXR runtime for this browser even when another one (Meta, SteamVR) is the PC default.
set "XR_RUNTIME_JSON=C:\Program Files\DisplayXR\Runtime\DisplayXR_win64.json"
set "DXR=C:\Program Files\DisplayXR\Browser\chrome.exe"
rem Its own profile, so it always starts a new browser. A browser that is already open would take the page and show it flat.
set "PROFILE=%LOCALAPPDATA%\Moongate\Browser"
if exist "%DXR%" (
  start "" "%DXR%" --user-data-dir="%PROFILE%" --no-first-run --no-default-browser-check %DXR_ARGS% --app=https://prism3d-moongate.vercel.app/moongate/ --start-fullscreen
) else (
  start "" https://prism3d-moongate.vercel.app/moongate/
)
