// Guest-ABI (bionic LP64) versions of libc functions whose host signature or
// struct layout is not the same on every host: long is 64-bit, wchar_t is
// 32-bit, struct tm has tm_gmtoff/tm_zone, timeval/timespec are {i64,i64}.
// Used on Linux and Windows alike, so the Windows build runs the same code
// that is tested on Linux.
#include "hle.h"
#include <chrono>
#include <cerrno>
#include <climits>
#include <cmath>
#include <ctime>
#include <cwctype>
#include <mutex>
#include <thread>

using gwchar = u32;

// ------------------------------------------------------------------ integers
static i64 g_strtol(const char* s, char** e, int b) { return strtoll(s, e, b); }
static u64 g_strtoul(const char* s, char** e, int b) { return strtoull(s, e, b); }
static i64 g_atol(const char* s) { return strtoll(s, nullptr, 10); }
static i64 g_labs(i64 v) { return v < 0 ? -v : v; }

// ------------------------------------------------------------------ UTF-8 <-> UTF-32
static size_t utf8_decode(const u8* s, size_t n, u32* out) {   // returns bytes used, 0 on error/incomplete
    if (!n) return 0;
    u8 c = s[0];
    if (c < 0x80) { *out = c; return 1; }
    int len = (c & 0xE0) == 0xC0 ? 2 : (c & 0xF0) == 0xE0 ? 3 : (c & 0xF8) == 0xF0 ? 4 : 0;
    if (!len || (size_t)len > n) return 0;
    u32 v = c & (0xFF >> (len + 1));
    for (int i = 1; i < len; i++) { if ((s[i] & 0xC0) != 0x80) return 0; v = (v << 6) | (s[i] & 0x3F); }
    *out = v; return (size_t)len;
}
static size_t utf8_encode(u32 v, char* o) {
    if (v < 0x80) { o[0] = (char)v; return 1; }
    if (v < 0x800) { o[0] = (char)(0xC0 | (v >> 6)); o[1] = (char)(0x80 | (v & 0x3F)); return 2; }
    if (v < 0x10000) { o[0] = (char)(0xE0 | (v >> 12)); o[1] = (char)(0x80 | ((v >> 6) & 0x3F)); o[2] = (char)(0x80 | (v & 0x3F)); return 3; }
    if (v < 0x110000) { o[0] = (char)(0xF0 | (v >> 18)); o[1] = (char)(0x80 | ((v >> 12) & 0x3F)); o[2] = (char)(0x80 | ((v >> 6) & 0x3F)); o[3] = (char)(0x80 | (v & 0x3F)); return 4; }
    return 0;
}
static std::string w2u(const gwchar* w) { std::string s; char b[4]; for (; w && *w; w++) s.append(b, utf8_encode(*w, b)); return s; }

// ------------------------------------------------------------------ wide strings (32-bit)
static size_t g_wcslen(const gwchar* s) { size_t n = 0; while (s[n]) n++; return n; }
static gwchar* g_wcscpy(gwchar* d, const gwchar* s) { gwchar* r = d; while ((*d++ = *s++)) {} return r; }
static gwchar* g_wcsncpy(gwchar* d, const gwchar* s, size_t n) { size_t i = 0; for (; i < n && s[i]; i++) d[i] = s[i]; for (; i < n; i++) d[i] = 0; return d; }
static gwchar* g_wcscat(gwchar* d, const gwchar* s) { g_wcscpy(d + g_wcslen(d), s); return d; }
static int g_wcscmp(const gwchar* a, const gwchar* b) { while (*a && *a == *b) { a++; b++; } return *a < *b ? -1 : *a > *b ? 1 : 0; }
static const gwchar* g_wcsstr(const gwchar* h, const gwchar* n) {
    if (!*n) return h;
    size_t nl = g_wcslen(n);
    for (; *h; h++) if (memcmp(h, n, nl * 4) == 0) return h;
    return nullptr;
}
static const gwchar* g_wmemchr(const gwchar* s, gwchar c, size_t n) { for (size_t i = 0; i < n; i++) if (s[i] == c) return s + i; return nullptr; }
static int g_wmemcmp(const gwchar* a, const gwchar* b, size_t n) { for (size_t i = 0; i < n; i++) if (a[i] != b[i]) return a[i] < b[i] ? -1 : 1; return 0; }
static gwchar* g_wmemcpy(gwchar* d, const gwchar* s, size_t n) { memcpy(d, s, n * 4); return d; }
static gwchar* g_wmemmove(gwchar* d, const gwchar* s, size_t n) { memmove(d, s, n * 4); return d; }
static gwchar* g_wmemset(gwchar* d, gwchar c, size_t n) { for (size_t i = 0; i < n; i++) d[i] = c; return d; }
static int g_wcscoll_l(const gwchar* a, const gwchar* b, void*) { return g_wcscmp(a, b); }
static size_t g_wcsxfrm_l(gwchar* d, const gwchar* s, size_t n, void*) { size_t l = g_wcslen(s); if (n) { size_t k = std::min(l, n - 1); memcpy(d, s, k * 4); d[k] = 0; } return l; }

template <class T, class F> static T wide_num(const gwchar* s, gwchar** end, F conv) {
    std::string n; const gwchar* p = s;
    for (; *p && *p < 128; p++) n += (char)*p;
    char* e = nullptr; T v = conv(n.c_str(), &e);
    if (end) *end = (gwchar*)(s + (e - n.c_str()));
    return v;
}
static i64 g_wcstol(const gwchar* s, gwchar** e, int b) { return wide_num<i64>(s, e, [b](const char* n, char** x) { return strtoll(n, x, b); }); }
static u64 g_wcstoul(const gwchar* s, gwchar** e, int b) { return wide_num<u64>(s, e, [b](const char* n, char** x) { return strtoull(n, x, b); }); }
static double g_wcstod(const gwchar* s, gwchar** e) { return wide_num<double>(s, e, [](const char* n, char** x) { return strtod(n, x); }); }

// multibyte conversions: the guest "C" locale is UTF-8 (bionic)
static size_t g_mbrtowc(gwchar* pwc, const char* s, size_t n, void*) {
    if (!s) return 0;
    if (!n) return (size_t)-2;
    u32 v; size_t k = utf8_decode((const u8*)s, n, &v);
    if (!k) {
        u8 c = (u8)s[0]; int len = (c & 0xE0) == 0xC0 ? 2 : (c & 0xF0) == 0xE0 ? 3 : (c & 0xF8) == 0xF0 ? 4 : 0;
        if (len && (size_t)len > n) return (size_t)-2;
        errno = EILSEQ; return (size_t)-1;
    }
    if (pwc) *pwc = v;
    return v ? k : 0;
}
static int g_mbtowc(gwchar* pwc, const char* s, size_t n) { if (!s) return 0; size_t r = g_mbrtowc(pwc, s, n, nullptr); return r > 4 ? -1 : (int)r; }
static size_t g_mbrlen(const char* s, size_t n, void*) { return g_mbrtowc(nullptr, s, n, nullptr); }
static size_t g_wcrtomb(char* s, gwchar wc, void*) { char b[4]; if (!s) return 1; size_t k = utf8_encode(wc, b); if (!k) { errno = EILSEQ; return (size_t)-1; } memcpy(s, b, k); return k; }
static size_t g_mbsnrtowcs(gwchar* d, const char** src, size_t nms, size_t len, void*) {
    const char* s = *src; size_t cnt = 0, used = 0;
    while (used < nms && (!d || cnt < len)) {
        u32 v; size_t k = utf8_decode((const u8*)s + used, nms - used, &v);
        if (!k) { if (d) *src = s + used; errno = EILSEQ; return (size_t)-1; }
        if (d) d[cnt] = v;
        if (!v) { if (d) *src = nullptr; return cnt; }
        used += k; cnt++;
    }
    if (d) *src = s + used;
    return cnt;
}
static size_t g_mbsrtowcs(gwchar* d, const char** src, size_t len, void* ps) { return g_mbsnrtowcs(d, src, (size_t)-1 / 2, len, ps); }
static size_t g_wcsnrtombs(char* d, const gwchar** src, size_t nwc, size_t len, void*) {
    const gwchar* s = *src; size_t out = 0;
    for (size_t i = 0; i < nwc; i++) {
        char b[4]; size_t k = s[i] ? utf8_encode(s[i], b) : 1;
        if (!s[i]) b[0] = 0;
        if (!k) { if (d) *src = s + i; errno = EILSEQ; return (size_t)-1; }
        if (d) { if (out + k > len) { *src = s + i; return out; } memcpy(d + out, b, k); }
        if (!s[i]) { if (d) *src = nullptr; return out; }
        out += k;
    }
    if (d) *src = s + nwc;
    return out;
}
static size_t g_wcstombs(char* d, const gwchar* s, size_t n) { const gwchar* p = s; return g_wcsnrtombs(d, &p, (size_t)-1 / 8, d ? n : (size_t)-1, nullptr); }
static u32 g_btowc(int c) { return c >= 0 && c < 128 ? (u32)c : (u32)-1; }
static int g_wctob(u32 c) { return c < 128 ? (int)c : -1; }

// wide ctype: ASCII exact, the rest via the host (BMP only on Windows)
static bool host_wc(u32 c) { return c <= 0xFFFF || sizeof(wchar_t) == 4; }
#define WCT(name, fn) static int name(u32 c, void*) { return host_wc(c) ? (fn((wint_t)c) ? 1 : 0) : 0; }
WCT(g_iswalpha, iswalpha) WCT(g_iswblank, iswblank) WCT(g_iswcntrl, iswcntrl) WCT(g_iswdigit, iswdigit) WCT(g_iswlower, iswlower)
WCT(g_iswprint, iswprint) WCT(g_iswpunct, iswpunct) WCT(g_iswspace, iswspace) WCT(g_iswupper, iswupper) WCT(g_iswxdigit, iswxdigit)
static u32 g_towlower(u32 c, void*) { return host_wc(c) ? (u32)towlower((wint_t)c) : c; }
static u32 g_towupper(u32 c, void*) { return host_wc(c) ? (u32)towupper((wint_t)c) : c; }

static void hle_wcstold(JitCtx& c);

// ------------------------------------------------------------------ time
struct GTm { i32 sec, min, hour, mday, mon, year, wday, yday, isdst, pad; i64 gmtoff; const char* zone; };
static_assert(sizeof(GTm) == 56);
struct GTimeval { i64 sec, usec; };
struct GTimespec { i64 sec, nsec; };

static void to_host_tm(const GTm* g, struct tm* h) {
    memset(h, 0, sizeof *h);
    h->tm_sec = g->sec; h->tm_min = g->min; h->tm_hour = g->hour; h->tm_mday = g->mday; h->tm_mon = g->mon;
    h->tm_year = g->year; h->tm_wday = g->wday; h->tm_yday = g->yday; h->tm_isdst = g->isdst;
}
static const char* zone_name(bool utc, int isdst) { (void)isdst; return utc ? "UTC" : "LOC"; }
static void to_guest_tm(const struct tm* h, GTm* g, bool utc, i64 gmtoff) {
    memset(g, 0, sizeof *g);
    g->sec = h->tm_sec; g->min = h->tm_min; g->hour = h->tm_hour; g->mday = h->tm_mday; g->mon = h->tm_mon;
    g->year = h->tm_year; g->wday = h->tm_wday; g->yday = h->tm_yday; g->isdst = h->tm_isdst;
    g->gmtoff = gmtoff; g->zone = zone_name(utc, h->tm_isdst);
}
static bool host_localtime(time_t t, struct tm* o) {
#ifdef _WIN32
    return localtime_s(o, &t) == 0;
#else
    return localtime_r(&t, o) != nullptr;
#endif
}
static bool host_gmtime(time_t t, struct tm* o) {
#ifdef _WIN32
    return gmtime_s(o, &t) == 0;
#else
    return gmtime_r(&t, o) != nullptr;
#endif
}
static i64 host_timegm(struct tm* h) {
#ifdef _WIN32
    return _mkgmtime(h);
#else
    return timegm(h);
#endif
}
static i64 local_gmtoff(time_t t) {
    struct tm l, u;
    if (!host_localtime(t, &l) || !host_gmtime(t, &u)) return 0;
    l.tm_isdst = 0;
    return host_timegm(&l) - host_timegm(&u);
}
static GTm* g_localtime_r(const i64* t, GTm* out) {
    struct tm h; if (!t || !host_localtime((time_t)*t, &h)) return nullptr;
    to_guest_tm(&h, out, false, local_gmtoff((time_t)*t)); return out;
}
static GTm* g_gmtime_r(const i64* t, GTm* out) {
    struct tm h; if (!t || !host_gmtime((time_t)*t, &h)) return nullptr;
    to_guest_tm(&h, out, true, 0); return out;
}
static thread_local GTm tl_tm;
static GTm* g_localtime(const i64* t) { return g_localtime_r(t, &tl_tm); }
static GTm* g_gmtime(const i64* t) { return g_gmtime_r(t, &tl_tm); }
static i64 g_mktime(GTm* g) {
    struct tm h; to_host_tm(g, &h);
    time_t r = mktime(&h);
    if (r != (time_t)-1) to_guest_tm(&h, g, false, local_gmtoff(r));
    return (i64)r;
}
static i64 g_timegm(GTm* g) { struct tm h; to_host_tm(g, &h); i64 r = host_timegm(&h); to_guest_tm(&h, g, true, 0); return r; }
static i64 g_time(i64* t) {
    i64 v = std::chrono::duration_cast<std::chrono::seconds>(std::chrono::system_clock::now().time_since_epoch()).count();
    if (t) *t = v;
    return v;
}
static double g_difftime(i64 a, i64 b) { return (double)(a - b); }
static size_t g_strftime(char* s, size_t m, const char* f, const GTm* g) {
    struct tm h; to_host_tm(g, &h);
    // expand the specifiers some hosts lack, keep the rest for the host
    std::string ff;
    for (const char* p = f; *p; p++) {
        if (*p != '%' || !p[1]) { ff += *p; continue; }
        char c = *++p;
        char b[64];
        switch (c) {
        case 'z': { i64 o = g->gmtoff; snprintf(b, sizeof b, "%c%02d%02d", o < 0 ? '-' : '+', (int)(std::llabs(o) / 3600), (int)(std::llabs(o) / 60 % 60)); ff += b; break; }
        case 'Z': ff += g->zone ? g->zone : "UTC"; break;
        case 's': { struct tm t2 = h; snprintf(b, sizeof b, "%lld", (long long)mktime(&t2)); ff += b; break; }
        case 'e': snprintf(b, sizeof b, "%2d", g->mday); ff += b; break;
        case 'k': snprintf(b, sizeof b, "%2d", g->hour); ff += b; break;
        case 'l': snprintf(b, sizeof b, "%2d", g->hour % 12 ? g->hour % 12 : 12); ff += b; break;
        case 'P': ff += g->hour < 12 ? "am" : "pm"; break;
        case 'E': case 'O': ff += '%'; break;   // modifier: let the next char through
        default: ff += '%'; ff += c;
        }
    }
    return strftime(s, m, ff.c_str(), &h);
}
static size_t g_strftime_l(char* s, size_t m, const char* f, const GTm* g, void*) { return g_strftime(s, m, f, g); }
static thread_local char tl_asc[64];
static char* g_asctime(const GTm* g) {
    static const char* wd[] = {"Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"};
    static const char* mo[] = {"Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"};
    snprintf(tl_asc, sizeof tl_asc, "%.3s %.3s%3d %.2d:%.2d:%.2d %d\n", wd[(unsigned)g->wday % 7], mo[(unsigned)g->mon % 12], g->mday, g->hour, g->min, g->sec, 1900 + g->year);
    return tl_asc;
}
static char* g_ctime(const i64* t) { GTm g; return g_localtime_r(t, &g) ? g_asctime(&g) : nullptr; }

// minimal strptime (formats used by networking code: %Y %m %d %H %M %S %y %b %a %j %Z %z %T %D %e and literals)
static const char* g_strptime(const char* s, const char* f, GTm* g) {
    static const char* mo[] = {"jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"};
    static const char* wd[] = {"sun", "mon", "tue", "wed", "thu", "fri", "sat"};
    auto num = [&](int maxd, int& out) { int v = 0, d = 0; while (d < maxd && *s >= '0' && *s <= '9') { v = v * 10 + (*s++ - '0'); d++; } out = v; return d > 0; };
    for (; *f; f++) {
        if (isspace((u8)*f)) { while (isspace((u8)*s)) s++; continue; }
        if (*f != '%') { if (*s != *f) return nullptr; s++; continue; }
        f++;
        while (isspace((u8)*s) && *f != 'n' && *f != 't') s++;
        int v;
        switch (*f) {
        case 'Y': if (!num(4, v)) return nullptr; g->year = v - 1900; break;
        case 'y': if (!num(2, v)) return nullptr; g->year = v < 69 ? v + 100 : v; break;
        case 'm': if (!num(2, v)) return nullptr; g->mon = v - 1; break;
        case 'd': case 'e': if (!num(2, v)) return nullptr; g->mday = v; break;
        case 'H': if (!num(2, v)) return nullptr; g->hour = v; break;
        case 'M': if (!num(2, v)) return nullptr; g->min = v; break;
        case 'S': if (!num(2, v)) return nullptr; g->sec = v; break;
        case 'j': if (!num(3, v)) return nullptr; g->yday = v - 1; break;
        case 'T': if (!(s = g_strptime(s, "%H:%M:%S", g))) return nullptr; break;
        case 'D': if (!(s = g_strptime(s, "%m/%d/%y", g))) return nullptr; break;
        case 'b': case 'B': case 'h': case 'a': case 'A': {
            const char** tbl = (*f == 'a' || *f == 'A') ? wd : mo; int n = (*f == 'a' || *f == 'A') ? 7 : 12, hit = -1;
            for (int i = 0; i < n; i++) if (strncasecmp(s, tbl[i], 3) == 0) { hit = i; break; }
            if (hit < 0) return nullptr;
            s += 3; while (isalpha((u8)*s)) s++;
            if (tbl == mo) g->mon = hit; else g->wday = hit;
            break;
        }
        case 'Z': while (isalpha((u8)*s)) s++; break;
        case 'z': if (*s == '+' || *s == '-') s++; while (isdigit((u8)*s) || *s == ':') s++; break;
        case 'n': case 't': while (isspace((u8)*s)) s++; break;
        case '%': if (*s != '%') return nullptr; s++; break;
        default: return nullptr;
        }
    }
    return s;
}

static auto g_start = std::chrono::steady_clock::now();
static i64 g_clock() { return std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now() - g_start).count(); }  // CLOCKS_PER_SEC = 1e6
static i64 g_times(i64* t) {
    i64 ticks = std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - g_start).count() / 10;   // CLK_TCK 100
    if (t) { t[0] = ticks; t[1] = 0; t[2] = 0; t[3] = 0; }
    return ticks + 100000;
}
static int g_gettimeofday(GTimeval* tv, void* tz) {
    if (tv) {
        auto us = std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::system_clock::now().time_since_epoch()).count();
        tv->sec = us / 1000000; tv->usec = us % 1000000;
    }
    if (tz) memset(tz, 0, 8);
    return 0;
}
static int g_clock_gettime(int clk, GTimespec* ts) {
    i64 ns;
    switch (clk) {
    case 0: case 5: case 8:   // REALTIME, REALTIME_COARSE, REALTIME_ALARM
        ns = std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::system_clock::now().time_since_epoch()).count(); break;
    default:                  // MONOTONIC, *_CPUTIME, MONOTONIC_RAW/COARSE, BOOTTIME
        ns = std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now().time_since_epoch()).count(); break;
    }
    if (ts) { ts->sec = ns / 1000000000; ts->nsec = ns % 1000000000; }
    return 0;
}
static int g_clock_getres(int, GTimespec* ts) { if (ts) { ts->sec = 0; ts->nsec = 1000; } return 0; }
static int g_nanosleep(const GTimespec* req, GTimespec* rem) {
    if (req) std::this_thread::sleep_for(std::chrono::seconds(req->sec) + std::chrono::nanoseconds(req->nsec));
    if (rem) { rem->sec = 0; rem->nsec = 0; }
    return 0;
}

// struct utsname: 6 x 65 chars on bionic
static int g_uname(char* u) {
    memset(u, 0, 6 * 65);
    strcpy(u, "Linux"); strcpy(u + 65, "localhost"); strcpy(u + 130, "4.9.0"); strcpy(u + 195, "#1 SMP"); strcpy(u + 260, "aarch64");
    return 0;
}

void hle_register_abi() {
#define R(n, f) hle_regw(n, f)
    R("strtol", g_strtol); R("strtoul", g_strtoul); R("atol", g_atol); R("labs", g_labs);
    R("strtoll", g_strtol); R("strtoull", g_strtoul); R("atoll", g_atol); R("llabs", g_labs);
    R("wcslen", g_wcslen); R("wcscpy", g_wcscpy); R("wcsncpy", g_wcsncpy); R("wcscat", g_wcscat); R("wcscmp", g_wcscmp);
    R("wcsstr", g_wcsstr); R("wmemchr", g_wmemchr); R("wmemcmp", g_wmemcmp); R("wmemcpy", g_wmemcpy); R("wmemmove", g_wmemmove);
    R("wmemset", g_wmemset); R("wcscoll_l", g_wcscoll_l); R("wcsxfrm_l", g_wcsxfrm_l);
    R("wcstol", g_wcstol); R("wcstoll", g_wcstol); R("wcstoul", g_wcstoul); R("wcstoull", g_wcstoul); R("wcstod", g_wcstod);
    R("mbrtowc", g_mbrtowc); R("mbtowc", g_mbtowc); R("mbrlen", g_mbrlen); R("wcrtomb", g_wcrtomb);
    R("mbsnrtowcs", g_mbsnrtowcs); R("mbsrtowcs", g_mbsrtowcs); R("wcsnrtombs", g_wcsnrtombs); R("wcstombs", g_wcstombs);
    R("btowc", g_btowc); R("wctob", g_wctob);
    R("iswalpha_l", g_iswalpha); R("iswblank_l", g_iswblank); R("iswcntrl_l", g_iswcntrl); R("iswdigit_l", g_iswdigit);
    R("iswlower_l", g_iswlower); R("iswprint_l", g_iswprint); R("iswpunct_l", g_iswpunct); R("iswspace_l", g_iswspace);
    R("iswupper_l", g_iswupper); R("iswxdigit_l", g_iswxdigit); R("towlower_l", g_towlower); R("towupper_l", g_towupper);
    hle_reg("wcstold", hle_wcstold);
    R("localtime", g_localtime); R("localtime_r", g_localtime_r); R("gmtime", g_gmtime); R("gmtime_r", g_gmtime_r);
    R("mktime", g_mktime); R("timegm", g_timegm); R("time", g_time); R("difftime", g_difftime);
    R("strftime", g_strftime); R("strftime_l", g_strftime_l); R("strptime", g_strptime); R("asctime", g_asctime); R("ctime", g_ctime);
    R("clock", g_clock); R("times", g_times); R("gettimeofday", g_gettimeofday); R("clock_gettime", g_clock_gettime);
    R("clock_getres", g_clock_getres); R("nanosleep", g_nanosleep); R("uname", g_uname);
#undef R
}

// long double result in q0
std::array<u64, 2> abi_dbl_to_quad(double d);
static void hle_wcstold(JitCtx& c) { double d = g_wcstod((const gwchar*)c.x(0), (gwchar**)c.x(1)); c.set_vec(0, abi_dbl_to_quad(d)); }
std::string abi_w2u(const u32* w) { return w2u(w); }

// ---------------------------------------------------------------- leaked SIOCGIFCONF probe sockets
static std::mutex g_probe_m;
static std::unordered_map<int, u64> g_sock_site;      // dgram fd -> guest call site of socket()
static std::unordered_map<int, u64> g_probe;          // fd used for SIOCGIFCONF -> call site
std::vector<int> hle_probe_socket_created(int fd, bool dgram) {
    std::vector<int> stale;
    if (fd < 0) return stale;
    u64 site = cur_thread()->last_lr;
    std::lock_guard<std::mutex> lk(g_probe_m);
    for (auto it = g_probe.begin(); it != g_probe.end();) {
        if (it->second == site && it->first != fd) { stale.push_back(it->first); g_sock_site.erase(it->first); it = g_probe.erase(it); }
        else ++it;
    }
    g_probe.erase(fd);
    if (dgram) g_sock_site[fd] = site; else g_sock_site.erase(fd);
    return stale;
}
void hle_probe_ioctl(int fd, unsigned long req) {
    if (req != 0x8912) return;   // SIOCGIFCONF
    std::lock_guard<std::mutex> lk(g_probe_m);
    auto it = g_sock_site.find(fd);
    if (it != g_sock_site.end()) g_probe[fd] = it->second;
}
void hle_probe_closed(int fd) {
    std::lock_guard<std::mutex> lk(g_probe_m);
    g_sock_site.erase(fd); g_probe.erase(fd);
}
