# Order & Chaos Online 4.2.5 — PC launcher (Linux / Windows)

A launcher that runs the **original Android client** of Order & Chaos Online 4.2.5
(`libGame.so`, ARM64) on a PC, without an Android emulator:

- ARM64 code is translated to x86-64 at run time with [dynarmic](https://github.com/azahar-emu/dynarmic);
- the parts of Android the game uses (bionic libc, pthreads, OpenGL ES 2, OpenSL ES audio,
  JNI and the Java classes it calls) are reimplemented on top of [SDL2](https://libsdl.org).

**This repository contains only source code and build scripts.** It contains no game
files: no APK, no OBB, no `libGame.so`, no textures, fonts or other assets. You need your
own copy of the game (see *Running*).

## Building

Everything is built from Linux x86-64 (the Windows `.exe` is cross-compiled). The scripts
download their own toolchain (zig as C/C++ compiler, cmake/ninja if missing, Boost headers,
SDL2, miniz) into `deps/`, so no compiler or root access is needed. Requirements: `git`,
`curl`, `tar`, `python3`, and for the Linux build the system SDL2 library
(`sudo apt install libsdl2-2.0-0` or `sdl2-compat`).

```sh
git clone --recursive https://github.com/feulalorenzo/oac-pc-launcher.git
cd oac-pc-launcher
./build.sh        # Linux   -> build/linux/oac
./build-win.sh    # Windows -> build/windows/oac.exe + SDL2.dll
./package.sh      # both, stripped, ready-to-run folders + archives in dist/
```

If you cloned without `--recursive`, the scripts fetch the dynarmic submodule themselves.
`scripts/fetch-deps.sh` verifies every download with SHA-256; set `DL_CACHE=<dir>` to reuse
archives you already have.

Useful options: `BUILD_TYPE=Release ./build.sh`, `./build-win.sh -DOAC_CONSOLE=ON`
(Windows build with a console window showing the log).

## Running

1. Next to the executable create a folder `gamedata/` and put in it **your own** copy of:
   - the 4.2.5 APK (any file name ending in `.apk`);
   - the OBB `main.42321.com.gameloft.android.ANMP.GloftMMHM.obb`.
2. Start `oac` (Linux) or `oac.exe` (Windows 10+).

On first start the launcher extracts `libGame.so` and the fonts from your APK into
`gamedata/`. Saves and settings also live in `gamedata/` (`data/`, `sdcard/`, `prefs.txt`).

Controls: the mouse acts as a finger (click = tap, drag = swipe).

### Server

Gameloft's official servers no longer accept this client version, so the game stops at
*"No Internet connection"*. To use a private server, copy `dist-files/hosts.txt.example`
to `gamedata/hosts.txt` and point the Gameloft host names at your server; the launcher
redirects those names when the game resolves them.

### Debug environment variables

| Variable | Effect |
|---|---|
| `OAC_VERBOSE=1` | full log (on Windows written to `oac.log` next to `oac.exe`) |
| `OAC_DESKTOP_GL=1` | force desktop OpenGL instead of OpenGL ES |
| `OAC_NETLOG=1` | log network connections |
| `OAC_NETTRACE=1` | trace DNS resolution |
| `OAC_JAVALOG=1` | log every call from native code into the emulated Java side |
| `OAC_SHOT_EVERY=N` | dump every N-th frame as `.rgba` (convert with `tools/rgba2png.py`) |

## Layout

| Path | Contents |
|---|---|
| `src/` | the launcher: ELF loader, CPU (dynarmic), HLE of libc/pthread/stdio/GLES/OpenSL ES/Android, JNI + Java classes, SDL2 platform layer |
| `gen/` | JNI header and generated JNI function tables |
| `scripts/` | dependency download and dynarmic build |
| `external/dynarmic` | git submodule |
| `dist-files/` | text files shipped next to the executable (readme, hosts example) |
| `tools/` | small analysis helpers (disassembly, cross-references) that work on your own `libGame.so` |

## License

The launcher's own code is released under the GNU General Public License v3.0
(see `LICENSE`). Copyright (C) 2026 feulalorenzo. The license covers this code only,
not the game.

## Legal

Order & Chaos Online is a trademark of Gameloft. This project is not affiliated with or
endorsed by Gameloft. It does not distribute any part of the game: you must own a copy
of the game files and supply them yourself.

Third-party code is fetched at build time under its own license: dynarmic (0BSD), SDL2
(zlib), miniz (MIT), Boost (BSL-1.0). `gen/jni.h` is the OpenJDK JNI header
(GPL-2.0 with Classpath Exception).
