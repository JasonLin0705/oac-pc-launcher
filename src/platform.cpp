// SDL2 window / GLES2 context / input, and the Android lifecycle sequence
// that the Java side normally drives.
#include "platform.h"
#include "hle.h"
#include "jni.h"
#include <SDL.h>
#include <chrono>
#include <thread>
#include <vector>

const char* kPkg = "com/gameloft/android/ANMP/GloftMMHM";
static SDL_Window* g_win = nullptr;
static SDL_GLContext g_gl = nullptr;
static int g_w = 1280, g_h = 720;
void gles_set_desktop(bool desktop);

void platform_message(const char* title, const char* text) { SDL_ShowSimpleMessageBox(SDL_MESSAGEBOX_ERROR, title, text, nullptr); }
void platform_swap() { SDL_GL_SwapWindow(g_win); }
void platform_get_size(int& w, int& h) { w = g_w; h = g_h; }

static std::string N(const char* cls, const char* m) {
    std::string s = std::string("Java_") + kPkg + "_" + cls + "_" + m;
    for (auto& ch : s) if (ch == '/') ch = '_';
    return s;
}
static u64 inst(const char* cls) {
    auto* o = new JObject(); o->cls = jclass_get(std::string(kPkg) + "/" + cls); return (u64)o;
}

int platform_run(LoadedModule& game) {
    if (SDL_Init(SDL_INIT_VIDEO | SDL_INIT_AUDIO | SDL_INIT_EVENTS | SDL_INIT_GAMECONTROLLER) != 0) fatal("SDL_Init: %s", SDL_GetError());
    if (getenv("OAC_ES_DRIVER")) SDL_SetHint(SDL_HINT_OPENGL_ES_DRIVER, "1");
    // Prefer a real GLES 2 context; fall back to desktop GL (compatibility profile) where the
    // driver offers no ES contexts (some Windows drivers, Wine). hle_gles adapts the calls.
    auto make_window = [&](bool es) -> bool {
        SDL_GL_ResetAttributes();
        if (es) {
            SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK, SDL_GL_CONTEXT_PROFILE_ES);
            SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION, 2);
            SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION, 0);
        } else {
            SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK, SDL_GL_CONTEXT_PROFILE_COMPATIBILITY);
            SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION, 2);
            SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION, 1);
        }
        SDL_GL_SetAttribute(SDL_GL_DEPTH_SIZE, 24);
        SDL_GL_SetAttribute(SDL_GL_STENCIL_SIZE, 8);
        SDL_GL_SetAttribute(SDL_GL_DOUBLEBUFFER, 1);
        g_win = SDL_CreateWindow("Order & Chaos Online", SDL_WINDOWPOS_CENTERED, SDL_WINDOWPOS_CENTERED, g_w, g_h,
                                 SDL_WINDOW_OPENGL | SDL_WINDOW_RESIZABLE | SDL_WINDOW_SHOWN);
        if (!g_win) { logf("SDL_CreateWindow (%s): %s", es ? "GLES2" : "desktop GL", SDL_GetError()); return false; }
        g_gl = SDL_GL_CreateContext(g_win);
        if (!g_gl) { logf("GL context (%s): %s", es ? "GLES2" : "desktop GL", SDL_GetError()); SDL_DestroyWindow(g_win); g_win = nullptr; return false; }
        return true;
    };
    bool desktop = getenv("OAC_DESKTOP_GL") != nullptr;
    if (desktop || !make_window(true)) {
        if (!make_window(false)) fatal("no usable OpenGL ES 2 or desktop OpenGL context");
        desktop = true;
    }
    gles_set_desktop(desktop);
    SDL_GL_SetSwapInterval(1);
    auto glGetString_ = (const char* (*)(unsigned))SDL_GL_GetProcAddress("glGetString");
    logf("GL: %s | %s | %s", glGetString_(0x1F00), glGetString_(0x1F01), glGetString_(0x1F02));

    u64 onload = game.sym("JNI_OnLoad");
    if (onload) { u64 v = call_guest(onload, {jni_vm(), 0}); logf("JNI_OnLoad -> %llx", (unsigned long long)v); }

    u64 activity = inst("MainActivity");
    u64 renderer = inst("GameRenderer");
    u64 cls_main = (u64)jclass_get(std::string(kPkg) + "/MainActivity");
    u64 cls_res = (u64)jclass_get(std::string(kPkg) + "/GLResLoader");
    u64 cls_rend = (u64)jclass_get(std::string(kPkg) + "/GameRenderer");

    // MainActivity.onStart -> JNIBridge
    u64 cls_bridge = (u64)jclass_get(std::string(kPkg) + "/PackageUtils/JNIBridge");
    jni_call_native(N("PackageUtils_JNIBridge", "NativeInit"), cls_bridge);
    jni_call_native(N("PackageUtils_JNIBridge", "SetConnectionType"), cls_bridge, {1});
    jni_call_native(N("PackageUtils_JNIBridge", "SetBatteryInfo"), cls_bridge, {1, 1, 0, 100});
    // AndroidUtils.onResume -> JNIBridge.NativeOnResume (fills device/APK path info)
    jni_call_native(N("PackageUtils_JNIBridge", "NativeOnResume"), cls_bridge);
    logf("JNIBridge init done");
    // onSurfaceCreated
    jni_call_native(N("GameRenderer", "nativeInit"), renderer);
    logf("GameRenderer.nativeInit done");
    jni_call_native(N("GLResLoader", "nativeInit"), cls_res);
    logf("GLResLoader.nativeInit done");
    jni_call_native(N("MainActivity", "nativeInit"), activity);
    logf("MainActivity.nativeInit done");
    jni_call_native(N("GameRenderer", "nativeStart"), cls_rend, {1, (u64)g_w, (u64)g_h, 0 /*language*/});
    logf("nativeStart done");
    jni_call_native(N("GameRenderer", "nativeResize"), cls_rend, {(u64)g_w, (u64)g_h});
    // MainActivity.onResume
    u64 view = inst("GameGLSurfaceView");
    jni_call_native(N("GameGLSurfaceView", "nativeResume"), view);
    jni_call_native(N("MainActivity", "nativeResumeVoxEngine"), activity);
    jni_call_native(N("MainActivity", "nativeResetActiveInAppBilling"), activity);
    jni_call_native(N("MainActivity", "nativeResetActiveWSCRM"), activity);
    logf("onResume natives done");

    auto glClear_ = (void (*)(unsigned))SDL_GL_GetProcAddress("glClear");
    auto glViewport_ = (void (*)(int, int, int, int))SDL_GL_GetProcAddress("glViewport");
    glViewport_(0, 0, g_w, g_h);
    bool running = true, mouse_down = false;
    u64 frame = 0;
    while (running) {
        SDL_Event e;
        while (SDL_PollEvent(&e)) {
            switch (e.type) {
            case SDL_QUIT: running = false; break;
            case SDL_MOUSEBUTTONDOWN:
                if (e.button.button == SDL_BUTTON_LEFT) { mouse_down = true; jni_call_native(N("MainActivity", "nativeTouchPressed"), activity, {(u64)e.button.x, (u64)e.button.y, 0}); }
                break;
            case SDL_MOUSEMOTION:
                if (mouse_down) jni_call_native(N("MainActivity", "nativeTouchMoved"), activity, {(u64)e.motion.x, (u64)e.motion.y, 0});
                break;
            case SDL_MOUSEBUTTONUP:
                if (e.button.button == SDL_BUTTON_LEFT) { mouse_down = false; jni_call_native(N("MainActivity", "nativeTouchReleased"), activity, {(u64)e.button.x, (u64)e.button.y, 0}); }
                break;
            case SDL_WINDOWEVENT:
                if (e.window.event == SDL_WINDOWEVENT_SIZE_CHANGED) {
                    g_w = e.window.data1; g_h = e.window.data2;
                    glViewport_(0, 0, g_w, g_h);
                    jni_call_native(N("GameRenderer", "nativeResize"), cls_rend, {(u64)g_w, (u64)g_h});
                }
                break;
            }
        }
        if (const char* at = getenv("OAC_AUTOTAP")) {
            int every = 0, tx = g_w / 2, ty = g_h / 2; sscanf(at, "%d,%d,%d", &every, &tx, &ty);
            if (every > 0 && frame > 0 && frame % every == 0) {
                logf("autotap at frame %llu (%d,%d)", (unsigned long long)frame, tx, ty);
                jni_call_native(N("MainActivity", "nativeTouchPressed"), activity, {(u64)tx, (u64)ty, 0});
            }
            if (every > 0 && frame > 5 && frame % every == 5) {
                jni_call_native(N("MainActivity", "nativeTouchReleased"), activity, {(u64)tx, (u64)ty, 0});
            }
        }
        // OAC_TAPS="frame:x,y;frame:x,y;..." taps at given frames (scripted tests)
        if (const char* taps = getenv("OAC_TAPS")) {
            for (const char* p = taps; *p;) {
                unsigned long long f; int tx, ty, n = 0;
                if (sscanf(p, "%llu:%d,%d%n", &f, &tx, &ty, &n) != 3) break;
                if (frame == f) { logf("tap at frame %llu (%d,%d)", f, tx, ty); jni_call_native(N("MainActivity", "nativeTouchPressed"), activity, {(u64)tx, (u64)ty, 0}); }
                if (frame == f + 5) jni_call_native(N("MainActivity", "nativeTouchReleased"), activity, {(u64)tx, (u64)ty, 0});
                p += n; while (*p == ';' || *p == ' ') p++;
            }
        }
        if (frame == 60) jni_call_native(N("PackageUtils_JNIBridge", "SetConnectionType"), cls_bridge, {1});
        auto t0 = std::chrono::steady_clock::now();
        glClear_(0x4000);
        jni_call_native(N("GameRenderer", "nativeRender"), cls_rend);
        if (const char* shot = getenv("OAC_SHOT_EVERY")) {
            if (frame % atoi(shot) == 0) {
                auto rp = (void (*)(int, int, int, int, unsigned, unsigned, void*))SDL_GL_GetProcAddress("glReadPixels");
                std::vector<u8> px(g_w * g_h * 4);
                rp(0, 0, g_w, g_h, 0x1908, 0x1401, px.data());
                std::string fn = g_root_dir + "/shot_" + std::to_string(frame) + ".rgba";
                FILE* f = fopen(fn.c_str(), "wb"); fwrite(&g_w, 4, 1, f); fwrite(&g_h, 4, 1, f); fwrite(px.data(), 1, px.size(), f); fclose(f);
            }
        }
        SDL_GL_SwapWindow(g_win);
        if (++frame % 300 == 0 && g_verbose) { logf("frame %llu", (unsigned long long)frame); hle_dump_stats(); }
        auto dt = std::chrono::steady_clock::now() - t0;
        auto target = std::chrono::milliseconds(33);
        if (dt < target) std::this_thread::sleep_for(target - dt);
    }
    (void)cls_main;
    SDL_Quit();
    return 0;
}
