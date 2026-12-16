#include "elf_loader.h"
#include "mem.h"
#include <cstdio>
#include <fstream>
#include <vector>

namespace {
struct Ehdr { u8 ident[16]; u16 type, machine; u32 version; u64 entry, phoff, shoff; u32 flags; u16 ehsize, phentsize, phnum, shentsize, shnum, shstrndx; };
struct Phdr { u32 type, flags; u64 offset, vaddr, paddr, filesz, memsz, align; };
struct Dyn { i64 tag; u64 val; };
struct Sym { u32 name; u8 info, other; u16 shndx; u64 value, size; };
struct Rela { u64 offset, info; i64 addend; };
enum { PT_LOAD = 1, PT_DYNAMIC = 2 };
enum { DT_NULL = 0, DT_NEEDED = 1, DT_PLTRELSZ = 2, DT_HASH = 4, DT_STRTAB = 5, DT_SYMTAB = 6, DT_RELA = 7, DT_RELASZ = 8,
       DT_STRSZ = 10, DT_JMPREL = 23, DT_INIT_ARRAY = 25, DT_FINI_ARRAY = 26, DT_INIT_ARRAYSZ = 27, DT_FINI_ARRAYSZ = 28,
       DT_INIT = 12, DT_GNU_HASH = 0x6ffffef5 };
enum { R_AARCH64_NONE = 0, R_AARCH64_ABS64 = 257, R_AARCH64_GLOB_DAT = 1025, R_AARCH64_JUMP_SLOT = 1026, R_AARCH64_RELATIVE = 1027 };
}

std::vector<LoadedModule*> g_modules;

const LoadedModule* elf_module_for(u64 a) {
    for (auto* m : g_modules) if (a >= (u64)m->base && a < (u64)m->base + m->size) return m;
    return nullptr;
}

bool elf_load(const std::string& path, LoadedModule& m, const ImportResolver& resolve) {
    std::ifstream f(path, std::ios::binary);
    if (!f) { logf("elf: cannot open %s", path.c_str()); return false; }
    std::vector<u8> file((std::istreambuf_iterator<char>(f)), {});
    auto* eh = reinterpret_cast<Ehdr*>(file.data());
    if (memcmp(eh->ident, "\x7f" "ELF", 4) || eh->machine != 183) { logf("elf: not aarch64 ELF"); return false; }
    auto* ph = reinterpret_cast<Phdr*>(file.data() + eh->phoff);
    u64 maxv = 0;
    for (int i = 0; i < eh->phnum; i++) if (ph[i].type == PT_LOAD) maxv = std::max(maxv, ph[i].vaddr + ph[i].memsz);
    m.size = (maxv + 0xffff) & ~0xffffull;
    m.base = static_cast<u8*>(mem_alloc(m.size));
    if (!m.base) return false;
    u64 dyn_off = 0;
    for (int i = 0; i < eh->phnum; i++) {
        if (ph[i].type == PT_LOAD) memcpy(m.base + ph[i].vaddr, file.data() + ph[i].offset, ph[i].filesz);
        if (ph[i].type == PT_DYNAMIC) dyn_off = ph[i].vaddr;
    }
    // keep program headers in guest memory for dl_iterate_phdr
    {
        size_t n = sizeof(Phdr) * eh->phnum;
        u8* p = static_cast<u8*>(mem_alloc(4096));
        memcpy(p, ph, n);
        m.phdr = (u64)p; m.phnum = eh->phnum;
    }
    u64 symtab = 0, strtab = 0, rela = 0, relasz = 0, jmprel = 0, pltrelsz = 0, hash = 0, ia = 0, iasz = 0, fa = 0, fasz = 0, init = 0;
    for (auto* d = reinterpret_cast<Dyn*>(m.base + dyn_off); d->tag != DT_NULL; d++) {
        switch (d->tag) {
        case DT_SYMTAB: symtab = d->val; break; case DT_STRTAB: strtab = d->val; break;
        case DT_RELA: rela = d->val; break; case DT_RELASZ: relasz = d->val; break;
        case DT_JMPREL: jmprel = d->val; break; case DT_PLTRELSZ: pltrelsz = d->val; break;
        case DT_HASH: hash = d->val; break;
        case DT_INIT_ARRAY: ia = d->val; break; case DT_INIT_ARRAYSZ: iasz = d->val; break;
        case DT_FINI_ARRAY: fa = d->val; break; case DT_FINI_ARRAYSZ: fasz = d->val; break;
        case DT_INIT: init = d->val; break;
        }
    }
    auto* syms = reinterpret_cast<Sym*>(m.base + symtab);
    const char* strs = reinterpret_cast<const char*>(m.base + strtab);
    u32 nsyms = hash ? reinterpret_cast<u32*>(m.base + hash)[1] : 0;
    for (u32 i = 1; i < nsyms; i++)
        if (syms[i].shndx != 0 && syms[i].value) m.exports[strs + syms[i].name] = (u64)m.base + syms[i].value;

    std::unordered_map<u32, u64> cache;
    auto symaddr = [&](u32 si, bool is_func) -> u64 {
        auto it = cache.find(si);
        if (it != cache.end()) return it->second;
        const Sym& s = syms[si];
        u64 a;
        if (s.shndx != 0) a = (u64)m.base + s.value;
        else {
            std::string n = strs + s.name;
            int type = s.info & 0xf;
            a = resolve(n, is_func || type == 2 /*STT_FUNC*/);
        }
        cache[si] = a;
        return a;
    };
    auto apply = [&](u64 start, u64 size, bool plt) {
        auto* r = reinterpret_cast<Rela*>(m.base + start);
        for (u64 i = 0; i < size / sizeof(Rela); i++) {
            u32 type = (u32)r[i].info, si = (u32)(r[i].info >> 32);
            u64* where = reinterpret_cast<u64*>(m.base + r[i].offset);
            switch (type) {
            case R_AARCH64_NONE: break;
            case R_AARCH64_RELATIVE: *where = (u64)m.base + r[i].addend; break;
            case R_AARCH64_ABS64: *where = symaddr(si, false) + r[i].addend; break;
            case R_AARCH64_GLOB_DAT: *where = symaddr(si, false) + r[i].addend; break;
            case R_AARCH64_JUMP_SLOT: *where = symaddr(si, true) + r[i].addend; break;
            default: logf("elf: unsupported reloc %u", type);
            }
        }
        (void)plt;
    };
    apply(rela, relasz, false);
    apply(jmprel, pltrelsz, true);
    if (init) m.init_array.push_back((u64)m.base + init);
    for (u64 i = 0; i < iasz / 8; i++) {
        u64 fn = reinterpret_cast<u64*>(m.base + ia)[i];
        if (fn && fn != ~0ull) m.init_array.push_back(fn);
    }
    for (u64 i = 0; i < fasz / 8; i++) m.fini_array.push_back(reinterpret_cast<u64*>(m.base + fa)[i]);
    m.name = path;
    g_modules.push_back(&m);
    logf("elf: loaded %s at %p (size %zx, %zu exports, %zu init)", path.c_str(), m.base, m.size, m.exports.size(), m.init_array.size());
    return true;
}

void elf_run_init(LoadedModule& m) {
    for (u64 fn : m.init_array) call_guest(fn);
}
