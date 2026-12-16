#!/bin/sh
# Windows x64 cross build from Linux (zig cc, mingw-w64 target) -> build/windows/oac.exe + SDL2.dll
#   ./build-win.sh                    (RelWithDebInfo, no console window)
#   ./build-win.sh -DOAC_CONSOLE=ON   (console window with logs)
set -e
ROOT=$(cd "$(dirname "$0")" && pwd)
. "$ROOT/scripts/env.sh"
"$ROOT/scripts/fetch-deps.sh"
"$ROOT/scripts/build-dynarmic.sh" windows
cmake -S "$ROOT" -B "$ROOT/build/windows" -G Ninja -DCMAKE_BUILD_TYPE=${BUILD_TYPE:-RelWithDebInfo} \
  -DCMAKE_SYSTEM_NAME=Windows -DCMAKE_SYSTEM_PROCESSOR=x86_64 \
  -DCMAKE_C_COMPILER=zcc-win -DCMAKE_CXX_COMPILER=zc++-win -DCMAKE_AR="$DEPS/bin/zar" -DCMAKE_RANLIB="$DEPS/bin/zranlib" -DCMAKE_RC_COMPILER=zrc "$@" >/dev/null
ninja -C "$ROOT/build/windows"
