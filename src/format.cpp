// printf / scanf implementations that pull arguments from guest registers or
// a guest AArch64 va_list.
#include "hle.h"
#include <cstdio>
#include <cwchar>
#include <string>

static void append_utf8(std::string& out, u32 cp) {
    if (cp < 0x80) out += (char)cp;
    else if (cp < 0x800) { out += (char)(0xC0 | (cp >> 6)); out += (char)(0x80 | (cp & 0x3F)); }
    else if (cp < 0x10000) { out += (char)(0xE0 | (cp >> 12)); out += (char)(0x80 | ((cp >> 6) & 0x3F)); out += (char)(0x80 | (cp & 0x3F)); }
    else { out += (char)(0xF0 | (cp >> 18)); out += (char)(0x80 | ((cp >> 12) & 0x3F)); out += (char)(0x80 | ((cp >> 6) & 0x3F)); out += (char)(0x80 | (cp & 0x3F)); }
}

std::string guest_format(const char* fmt, VaSource& va) {
    std::string out;
    if (!fmt) return out;
    char spec[64], buf[512];
    for (const char* p = fmt; *p; p++) {
        if (*p != '%') { out += *p; continue; }
        const char* start = p++;
        if (*p == '%') { out += '%'; continue; }
        std::string sp = "%";
        while (*p && strchr("-+ #0'", *p)) { if (*p != '\'') sp += *p; p++; }
        if (*p == '*') { sp += std::to_string((int)va.next_int()); p++; }
        else while (*p >= '0' && *p <= '9') sp += *p++;
        if (*p == '.') {
            sp += *p++;
            if (*p == '*') { sp += std::to_string((int)va.next_int()); p++; }
            else while (*p >= '0' && *p <= '9') sp += *p++;
        }
        int lng = 0;  // 0 none, 1 h, 2 hh, 3 l, 4 ll, 5 L, 6 z/t/j
        for (;;) {
            if (*p == 'h') { lng = (lng == 1) ? 2 : 1; p++; }
            else if (*p == 'l') { lng = (lng == 3) ? 4 : 3; p++; }
            else if (*p == 'q') { lng = 4; p++; }
            else if (*p == 'L') { lng = 5; p++; }
            else if (*p == 'z' || *p == 't' || *p == 'j') { lng = 6; p++; }
            else break;
        }
        char cv = *p;
        if (!cv) { out.append(start); break; }
        switch (cv) {
        case 'd': case 'i': case 'u': case 'x': case 'X': case 'o': {
            u64 v = va.next_int();
            bool sgn = (cv == 'd' || cv == 'i');
            if (lng == 3 || lng == 4 || lng == 6) { snprintf(spec, sizeof spec, "%sll%c", sp.c_str(), cv); snprintf(buf, sizeof buf, spec, sgn ? (long long)v : (unsigned long long)v); }
            else {
                long long sv; unsigned long long uv;
                if (lng == 2) { sv = (signed char)v; uv = (unsigned char)v; }
                else if (lng == 1) { sv = (short)v; uv = (unsigned short)v; }
                else { sv = (int)v; uv = (unsigned)v; }
                snprintf(spec, sizeof spec, "%sll%c", sp.c_str(), cv);
                snprintf(buf, sizeof buf, spec, sgn ? sv : (long long)uv);
            }
            out += buf; break;
        }
        case 'f': case 'F': case 'e': case 'E': case 'g': case 'G': case 'a': case 'A': {
            double v = va.next_double();
            snprintf(spec, sizeof spec, "%s%c", sp.c_str(), cv);
            snprintf(buf, sizeof buf, spec, v);
            out += buf; break;
        }
        case 'c': {
            u64 v = va.next_int();
            if (lng == 3) { std::string s; append_utf8(s, (u32)v); out += s; }
            else { snprintf(spec, sizeof spec, "%sc", sp.c_str()); snprintf(buf, sizeof buf, spec, (int)v); out += buf; }
            break;
        }
        case 's': {
            u64 v = va.next_int();
            std::string s;
            if (!v) s = "(null)";
            else if (lng == 3) { for (const u32* w = (const u32*)v; *w; w++) append_utf8(s, *w); }
            else s = (const char*)v;
            snprintf(spec, sizeof spec, "%ss", sp.c_str());
            int n = snprintf(nullptr, 0, spec, s.c_str());
            std::string tmp(n + 1, '\0');
            snprintf(tmp.data(), n + 1, spec, s.c_str());
            tmp.resize(n); out += tmp; break;
        }
        case 'p': { u64 v = va.next_int(); snprintf(buf, sizeof buf, "0x%llx", (unsigned long long)v); out += buf; break; }
        case 'n': { u64 v = va.next_int(); if (v) *(int*)v = (int)out.size(); break; }
        default: out.append(start, p + 1); break;
        }
    }
    return out;
}

// Minimal scanf: supports d i u x o f e g s c [ ] n and length modifiers.
int guest_scan(const char* str, const char* fmt, VaSource& va) {
    int assigned = 0;
    const char* s = str;
    for (const char* p = fmt; *p; p++) {
        if (isspace((unsigned char)*p)) { while (isspace((unsigned char)*s)) s++; continue; }
        if (*p != '%') { if (*s != *p) return assigned; s++; continue; }
        p++;
        if (*p == '%') { if (*s != '%') return assigned; s++; continue; }
        bool suppress = false;
        if (*p == '*') { suppress = true; p++; }
        int width = 0;
        while (*p >= '0' && *p <= '9') width = width * 10 + (*p++ - '0');
        int lng = 0;
        for (;;) {
            if (*p == 'h') { lng = lng == 1 ? 2 : 1; p++; }
            else if (*p == 'l') { lng = lng == 3 ? 4 : 3; p++; }
            else if (*p == 'L' || *p == 'q') { lng = 4; p++; }
            else if (*p == 'z' || *p == 'j' || *p == 't') { lng = 4; p++; }
            else break;
        }
        char cv = *p;
        if (cv != 'c' && cv != '[' && cv != 'n') while (isspace((unsigned char)*s)) s++;
        if (!*s && cv != 'n') return assigned ? assigned : -1;
        std::string field;
        auto take = [&](auto pred) { int n = 0; while (*s && pred(*s) && (!width || n < width)) { field += *s++; n++; } };
        switch (cv) {
        case 'd': case 'i': case 'u': case 'x': case 'X': case 'o': {
            const char* b = s;
            char* e;
            int base = (cv == 'x' || cv == 'X') ? 16 : (cv == 'o') ? 8 : (cv == 'i') ? 0 : 10;
            std::string tmp = width ? std::string(s, strnlen(s, width)) : std::string(s);
            long long v = (cv == 'u' || cv == 'x' || cv == 'X' || cv == 'o') ? (long long)strtoull(tmp.c_str(), &e, base) : strtoll(tmp.c_str(), &e, base);
            size_t used = e - tmp.c_str();
            if (!used) return assigned;
            s = b + used;
            if (!suppress) {
                u64 a = va.next_int();
                if (lng == 2) *(int8_t*)a = (int8_t)v; else if (lng == 1) *(int16_t*)a = (int16_t)v;
                else if (lng >= 3) *(i64*)a = v; else *(i32*)a = (i32)v;
                assigned++;
            }
            break;
        }
        case 'f': case 'e': case 'g': case 'E': case 'G': case 'a': {
            std::string tmp = width ? std::string(s, strnlen(s, width)) : std::string(s);
            char* e; double v = strtod(tmp.c_str(), &e);
            size_t used = e - tmp.c_str();
            if (!used) return assigned;
            s += used;
            if (!suppress) { u64 a = va.next_int(); if (lng >= 3) *(double*)a = v; else *(float*)a = (float)v; assigned++; }
            break;
        }
        case 's': {
            take([](char c) { return !isspace((unsigned char)c); });
            if (!suppress) { char* d = (char*)va.next_int(); memcpy(d, field.c_str(), field.size() + 1); assigned++; }
            break;
        }
        case 'c': {
            int n = width ? width : 1;
            if ((int)strlen(s) < n) return assigned;
            if (!suppress) { char* d = (char*)va.next_int(); memcpy(d, s, n); assigned++; }
            s += n; break;
        }
        case '[': {
            p++;
            bool neg = false; if (*p == '^') { neg = true; p++; }
            std::string set;
            if (*p == ']') { set += ']'; p++; }
            while (*p && *p != ']') set += *p++;
            auto in = [&](char c) {
                for (size_t i = 0; i < set.size(); i++) {
                    if (i + 2 < set.size() && set[i + 1] == '-') { if (c >= set[i] && c <= set[i + 2]) return true; i += 2; }
                    else if (set[i] == c) return true;
                }
                return false;
            };
            take([&](char c) { return in(c) != neg; });
            if (field.empty()) return assigned;
            if (!suppress) { char* d = (char*)va.next_int(); memcpy(d, field.c_str(), field.size() + 1); assigned++; }
            break;
        }
        case 'n': if (!suppress) *(int*)va.next_int() = (int)(s - str); break;
        default: return assigned;
        }
    }
    return assigned;
}
