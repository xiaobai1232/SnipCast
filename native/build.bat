@echo off
setlocal
cd /d "%~dp0.."
if not exist build mkdir build
if not exist dist\native mkdir dist\native
if not exist build\native-tools\ziglang\zig.exe (
  python -m pip install --target build\native-tools ziglang==0.13.0 || exit /b 1
)
set "ZIG_GLOBAL_CACHE_DIR=%CD%\build\zig-cache"
set "ZIG=build\native-tools\ziglang\zig.exe"
"%ZIG%" rc /fo build/native.res native/icon.rc || exit /b 1
"%ZIG%" c++ -std=c++17 -Os -s -DUNICODE -D_UNICODE -DNOMINMAX -municode -Wl,/subsystem:windows,/implib:build/SnipCast.lib native/main.cpp build/native.res -o dist/native/SnipCast.exe -luser32 -lgdi32 -lcomdlg32 -lshell32 -lole32 -ladvapi32 -ldwmapi -ld2d1 -ldwrite -lwindowscodecs -lmfplat -lmfreadwrite -lmfuuid -luuid -ld3d11 -ldxgi -lcomctl32
exit /b %errorlevel%
