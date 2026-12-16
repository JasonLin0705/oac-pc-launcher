#!/bin/sh
# Builds the dynarmic static libraries for one target: linux | windows
# Output: build/dynarmic-<target>/
set -e
ROOT=$(cd "$(dirname "$0")/.." && pwd)
. "$ROOT/scripts/env.sh"
TARGET=${1:-linux}
OUT=$ROOT/build/dynarmic-$TARGET
case $TARGET in
    linux)   CC=zcc;     CXX=zc++;     EXTRA="" ;;
    windows) CC=zcc-win; CXX=zc++-win; EXTRA="-DCMAKE_SYSTEM_NAME=Windows -DCMAKE_SYSTEM_PROCESSOR=x86_64 -DCMAKE_RC_COMPILER=zrc" ;;
    *) echo "usage: $0 linux|windows" >&2; exit 1 ;;
esac
[ -f "$OUT/src/dynarmic/libdynarmic.a" ] && [ -z "$FORCE" ] && exit 0
cmake -S "$ROOT/external/dynarmic" -B "$OUT" -G Ninja -DCMAKE_BUILD_TYPE=Release $EXTRA \
    -DCMAKE_C_COMPILER=$CC -DCMAKE_CXX_COMPILER=$CXX -DCMAKE_AR="$DEPS/bin/zar" -DCMAKE_RANLIB="$DEPS/bin/zranlib" \
    -DCMAKE_CXX_FLAGS="-include cstdlib -include cstring -include cstdio" \
    -DBoost_INCLUDE_DIR="$DEPS/boost-1.93.0" \
    -DDYNARMIC_FRONTENDS=A64 -DDYNARMIC_TESTS=OFF -DDYNARMIC_USE_BUNDLED_EXTERNALS=ON \
    -DDYNARMIC_WARNINGS_AS_ERRORS=OFF -DDYNARMIC_USE_PRECOMPILED_HEADERS=OFF >/dev/null
ninja -C "$OUT" dynarmic
