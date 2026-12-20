@echo off
rem Opens the live Moongate site in the DisplayXR Browser.
rem Double-click it. Do not "Run as administrator": Windows then ignores the runtime set below and the page is flat.
rem Use the DisplayXR runtime for this browser even when another one (Meta, SteamVR) is the PC default.
set "XR_RUNTIME_JSON=C:\Program Files\DisplayXR\Runtime\DisplayXR_win64.json"
set "DXR=C:\Program Files\DisplayXR\Browser\chrome.exe"
if exist "%DXR%" (
  start "" "%DXR%" %DXR_ARGS% --app=https://prism3d-moongate.vercel.app/moongate/ --start-fullscreen
) else (
  start "" https://prism3d-moongate.vercel.app/moongate/
)
