#pragma once
#include "cpu.h"
#include <string>
#include <unordered_map>

struct LoadedModule {
    std::string name;
    u8* base = nullptr;
    size_t size = 0;
    u64 phdr = 0; int phnum = 0;
    std::unordered_map<std::string, u64> exports;
    std::vector<u64> init_array, fini_array;
    u64 sym(const std::string& n) const { auto it = exports.find(n); return it == exports.end() ? 0 : it->second; }
};

// Resolver returns guest address for an imported symbol (function or data).
using ImportResolver = std::function<u64(const std::string& name, bool is_func)>;

bool elf_load(const std::string& path, LoadedModule& out, const ImportResolver& resolve);
void elf_run_init(LoadedModule& m);
const LoadedModule* elf_module_for(u64 addr);
extern std::vector<LoadedModule*> g_modules;
