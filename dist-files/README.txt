Order & Chaos Online 4.2.5 for PC (Linux / Windows)
===================================================

A launcher that runs the original Android client (ARM64 libGame.so) on a PC:
ARM64 code is translated to x86-64 at run time (dynarmic) and Android itself
(libc, OpenGL ES, OpenSL ES audio, JNI/Java) is emulated on top of SDL2.

SETUP
1. Put these two game files in the "gamedata" folder:
     - the 4.2.5 APK (e.g. "Order and Chaos.apk")
     - the OBB: main.42321.com.gameloft.android.ANMP.GloftMMHM.obb
2. Run oac.exe (Windows) or ./oac (Linux, needs SDL2: libsdl2-2.0-0 or sdl2-compat).
libGame.so and the fonts are extracted from the APK on first start.

SERVER
Gameloft's servers no longer accept this client version, so the game stops at
"No Internet connection". To use a private server, copy
gamedata/hosts.txt.example to gamedata/hosts.txt and point the Gameloft host
names at your server.

CONTROLS: the mouse acts as a finger (click = tap, drag = swipe).
DEBUG: OAC_VERBOSE=1 (full log; on Windows oac.log), OAC_DESKTOP_GL=1, OAC_NETLOG=1.
