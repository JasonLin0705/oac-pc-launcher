#pragma once
#include "elf_loader.h"
int platform_run(LoadedModule& game);
void platform_swap();                    // GameRenderer.swapEGLBuffers
void platform_get_size(int& w, int& h);
extern const char* kPkg;                 // "com/gameloft/android/ANMP/GloftMMHM"

void platform_message(const char* title, const char* text);   // native message box (no window needed)
