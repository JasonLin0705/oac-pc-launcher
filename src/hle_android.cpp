// libandroid / OpenSL ES placeholders
#include "hle.h"
static u8 g_window_dummy[64];

void hle_register_android() {
    hle_reg("ANativeWindow_fromSurface", [](JitCtx& c) { c.ret((u64)g_window_dummy); });
    hle_reg("ANativeWindow_release", [](JitCtx&) {});
}
