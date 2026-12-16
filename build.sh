#!/bin/sh
# Linux x64 build -> build/linux/oac
#   ./build.sh            (RelWithDebInfo)
#   BUILD_TYPE=Release ./build.sh
set -e
ROOT=$(cd "$(dirname "$0")" && pwd)
. "$ROOT/scripts/env.sh"
"$ROOT/scripts/fetch-deps.sh"
"$ROOT/scripts/build-dynarmic.sh" linux
cmake -S "$ROOT" -B "$ROOT/build/linux" -G Ninja -DCMAKE_BUILD_TYPE=${BUILD_TYPE:-RelWithDebInfo} \
  -DCMAKE_C_COMPILER=zcc -DCMAKE_CXX_COMPILER=zc++ -DCMAKE_AR="$DEPS/bin/zar" -DCMAKE_RANLIB="$DEPS/bin/zranlib" "$@" >/dev/null
ninja -C "$ROOT/build/linux"
