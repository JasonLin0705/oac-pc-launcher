#pragma once
#include <cstddef>
#include <cstdint>
#ifdef _WIN32
#include <windows.h>
inline void* mem_alloc(size_t n) { return VirtualAlloc(nullptr, n, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE); }
inline void mem_free(void* p, size_t) { VirtualFree(p, 0, MEM_RELEASE); }
#else
#include <sys/mman.h>
inline void* mem_alloc(size_t n) {
    void* p = mmap(nullptr, n, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    return p == MAP_FAILED ? nullptr : p;
}
inline void mem_free(void* p, size_t n) { munmap(p, n); }
#endif
