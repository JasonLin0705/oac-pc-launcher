// Fake JNI environment: JNIEnv / JavaVM function tables live in guest-visible
// memory and point at HLE stubs.
#include "jni.h"
#include "hle.h"
#include "elf_loader.h"
#include <atomic>
#include <mutex>

static const char* kJniNames[] = {
#define X(n) #n,
#include "../gen/jni_names.inc"
#undef X
};
static const char* kJvmNames[] = {
#define X(n) #n,
#include "../gen/jvm_names.inc"
#undef X
};
static constexpr size_t kNJni = sizeof(kJniNames) / sizeof(kJniNames[0]);
static constexpr size_t kNJvm = sizeof(kJvmNames) / sizeof(kJvmNames[0]);

static u64 g_env_table[kNJni];
static u64 g_vm_table[kNJvm];
static u64 g_env_obj = (u64)g_env_table;
static u64 g_vm_obj = (u64)g_vm_table;
u64 jni_env() { return (u64)&g_env_obj; }
u64 jni_vm() { return (u64)&g_vm_obj; }

static std::recursive_mutex g_jmtx;
static std::unordered_map<std::string, JClass*> g_classes;
JClass* jclass_get(const std::string& n) {
    std::lock_guard<std::recursive_mutex> lk(g_jmtx);
    auto& c = g_classes[n];
    if (!c) { c = new JClass(); c->name = n; c->cls = c; }
    return c;
}
JString* jstr(const std::string& s) { auto* j = new JString(); j->cls = jclass_get("java/lang/String"); j->utf8 = s; return j; }
std::string jstr_val(u64 o) { if (!o) return {}; auto* s = dynamic_cast<JString*>((JObject*)o); return s ? s->utf8 : std::string(); }
JArray* jarray_new(char e, size_t n) {
    auto* a = new JArray(); a->elem = e; a->len = n;
    a->cls = jclass_get(std::string("[") + e);
    size_t es = (e == 'Z' || e == 'B') ? 1 : (e == 'C' || e == 'S') ? 2 : (e == 'I' || e == 'F') ? 4 : 8;
    if (e == 'L') a->objs.assign(n, nullptr); else a->data.assign(n * es + 1, 0);
    return a;
}
static size_t elem_size(char e) { return (e == 'Z' || e == 'B') ? 1 : (e == 'C' || e == 'S') ? 2 : (e == 'I' || e == 'F') ? 4 : 8; }

float as_float(const JArg& a) { return (float)a.d; }

// ----------------------------------------------------------- Java method registry
static std::unordered_map<std::string, JavaFn> g_java;
void java_reg(const std::string& cls, const std::string& name, const std::string& sig, JavaFn fn) {
    g_java[cls + "." + name + sig] = std::move(fn);
}

struct JMethod { JClass* cls; std::string name, sig; bool is_static; std::vector<char> args; char ret; };
struct JField { JClass* cls; std::string name, sig; bool is_static; };

static void parse_sig(const std::string& s, std::vector<char>& args, char& ret) {
    size_t i = 1;
    while (i < s.size() && s[i] != ')') {
        char c = s[i];
        if (c == '[') { while (s[i] == '[') i++; if (s[i] == 'L') i = s.find(';', i); i++; args.push_back('L'); continue; }
        if (c == 'L') { i = s.find(';', i) + 1; args.push_back('L'); continue; }
        args.push_back(c); i++;
    }
    ret = i + 1 < s.size() ? s[i + 1] : 'V';
    if (ret == '[') ret = 'L';
}

static std::unordered_map<std::string, int> g_unimpl_count;
static u64 invoke_java(JMethod* m, JObject* thiz, std::vector<JArg>& a) {
    std::string key = m->cls->name + "." + m->name + m->sig;
    auto it = g_java.find(key);
    if (it == g_java.end() && thiz && thiz->cls && thiz->cls != m->cls) it = g_java.find(thiz->cls->name + "." + m->name + m->sig);
    if (it == g_java.end()) it = g_java.find("*." + m->name + m->sig);
    static bool jlog = getenv("OAC_JAVALOG") != nullptr;
    if (it != g_java.end()) {
        u64 r = it->second(thiz, a);
        if (jlog) { auto* s = (r && m->sig.size() > 18 && m->sig.compare(m->sig.size() - 18, 18, "Ljava/lang/String;") == 0) ? (JString*)r : nullptr; logf("JAVA %s -> %s", key.c_str(), s ? ("\"" + s->utf8 + "\"").c_str() : std::to_string(r).c_str()); }
        return r;
    }
    if (g_unimpl_count[key]++ < 3) {
        std::string as;
        for (size_t i = 0; i < a.size(); i++) {
            char t = m->args[i];
            if (t == 'F' || t == 'D') as += std::to_string(a[i].d);
            else if (t == 'L') { auto* s = dynamic_cast<JString*>((JObject*)a[i].i); as += s ? ("\"" + s->utf8 + "\"") : std::to_string(a[i].i); }
            else as += std::to_string((i64)a[i].i);
            as += ",";
        }
        logf("JAVA UNIMPL %s (%s)", key.c_str(), as.c_str());
    }
    std::string rt = m->sig.substr(m->sig.find(')') + 1);
    if (rt == "Ljava/lang/String;") return (u64)jstr("");
    if (rt.size() == 2 && rt[0] == '[') return (u64)jarray_new(rt[1], 0);
    return 0;
}

static void read_args(JMethod* m, VaSource* va, const u64* jv, std::vector<JArg>& out) {
    out.resize(m->args.size());
    for (size_t i = 0; i < m->args.size(); i++) {
        char t = m->args[i];
        if (jv) {
            if (t == 'F') { float f; memcpy(&f, &jv[i], 4); out[i].d = f; }
            else if (t == 'D') memcpy(&out[i].d, &jv[i], 8);
            else out[i].i = jv[i];
        } else {
            if (t == 'F' || t == 'D') out[i].d = va->next_double();
            else out[i].i = va->next_int();
        }
        switch (t) { case 'Z': out[i].i &= 0xff; break; case 'B': out[i].i = (u64)(i64)(i8)out[i].i; break;
            case 'C': out[i].i &= 0xffff; break; case 'S': out[i].i = (u64)(i64)(int16_t)out[i].i; break;
            case 'I': out[i].i = (u64)(i64)(i32)out[i].i; break; }
    }
}

static void set_jret(JitCtx& c, char r, u64 v) {
    if (r == 'F') { float f; u32 b = (u32)v; memcpy(&f, &b, 4); c.set_s(0, f); }
    else if (r == 'D') { double d; memcpy(&d, &v, 8); c.set_d(0, d); }
    else c.ret(v);
}

// Java handlers return float/double as raw bits (float in low 32 bits)
static std::unordered_map<std::string, std::function<void(JitCtx&)>> make_jni_impls();

// ------------------------------------------------------------ natives table
static std::unordered_map<std::string, u64> g_natives;   // "Class.name" -> guest fn

u64 jni_call_native(const std::string& sym, u64 thiz, std::initializer_list<u64> ints, std::initializer_list<double> fl) {
    u64 fn = 0;
    for (auto* m : g_modules) if ((fn = m->sym(sym))) break;
    if (!fn) { auto it = g_natives.find(sym); if (it != g_natives.end()) fn = it->second; }
    if (!fn) { logf("native %s not found", sym.c_str()); return 0; }
    std::vector<u64> a{jni_env(), thiz};
    a.insert(a.end(), ints);
    if (a.size() > 8) fatal("too many args for %s", sym.c_str());
    switch (a.size()) {
    case 2: return call_guest(fn, {a[0], a[1]}, fl);
    case 3: return call_guest(fn, {a[0], a[1], a[2]}, fl);
    case 4: return call_guest(fn, {a[0], a[1], a[2], a[3]}, fl);
    case 5: return call_guest(fn, {a[0], a[1], a[2], a[3], a[4]}, fl);
    case 6: return call_guest(fn, {a[0], a[1], a[2], a[3], a[4], a[5]}, fl);
    case 7: return call_guest(fn, {a[0], a[1], a[2], a[3], a[4], a[5], a[6]}, fl);
    default: return call_guest(fn, {a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7]}, fl);
    }
}

// ------------------------------------------------------------ JNI functions
#define ENV_FN(name) impl[#name] = [](JitCtx& c)

static JObject* O(u64 v) { return (JObject*)v; }

static void call_method(JitCtx& c, int mode /*0 var,1 V,2 A*/, bool is_static, bool nonvirt) {
    JObject* obj = O(c.x(1));
    int midx = nonvirt ? 3 : 2;
    auto* m = (JMethod*)c.x(midx);
    std::vector<JArg> args;
    if (mode == 0) { RegVa va(c, midx + 1); read_args(m, &va, nullptr, args); }
    else if (mode == 1) { ListVa va(c.x(midx + 1)); read_args(m, &va, nullptr, args); }
    else read_args(m, nullptr, (const u64*)c.x(midx + 1), args);
    u64 r = invoke_java(m, is_static ? nullptr : obj, args);
    set_jret(c, m->ret, r);
}

static std::unordered_map<std::string, std::function<void(JitCtx&)>> make_jni_impls() {
    std::unordered_map<std::string, std::function<void(JitCtx&)>> impl;
    ENV_FN(GetVersion) { c.ret(0x00010006); };
    ENV_FN(FindClass) { c.ret((u64)jclass_get((const char*)c.x(1))); };
    ENV_FN(GetSuperclass) { c.ret((u64)jclass_get("java/lang/Object")); };
    ENV_FN(IsAssignableFrom) { c.ret(1); };
    ENV_FN(Throw) { c.ret(0); };
    ENV_FN(ThrowNew) { logf("JNI ThrowNew %s", (const char*)c.x(2)); c.ret(0); };
    ENV_FN(ExceptionOccurred) { c.ret(0); };
    ENV_FN(ExceptionDescribe) {};
    ENV_FN(ExceptionClear) {};
    ENV_FN(ExceptionCheck) { c.ret(0); };
    ENV_FN(FatalError) { fatal("JNI FatalError: %s", (const char*)c.x(1)); };
    ENV_FN(PushLocalFrame) { c.ret(0); };
    ENV_FN(PopLocalFrame) { c.ret(c.x(1)); };
    ENV_FN(NewGlobalRef) { c.ret(c.x(1)); };
    ENV_FN(DeleteGlobalRef) {};
    ENV_FN(DeleteLocalRef) {};
    ENV_FN(DeleteWeakGlobalRef) {};
    ENV_FN(NewWeakGlobalRef) { c.ret(c.x(1)); };
    ENV_FN(IsSameObject) { c.ret(c.x(1) == c.x(2)); };
    ENV_FN(NewLocalRef) { c.ret(c.x(1)); };
    ENV_FN(EnsureLocalCapacity) { c.ret(0); };
    ENV_FN(GetObjectRefType) { c.ret(1); };
    ENV_FN(AllocObject) { auto* o = new JObject(); o->cls = (JClass*)c.x(1); c.ret((u64)o); };
    auto new_obj = [](JitCtx& c, int mode) {
        auto* cls = (JClass*)c.x(1); auto* m = (JMethod*)c.x(2);
        JObject* o;
        if (cls->name == "java/lang/String") o = jstr(""); else { o = new JObject(); o->cls = cls; }
        std::vector<JArg> args;
        if (mode == 0) { RegVa va(c, 3); read_args(m, &va, nullptr, args); }
        else if (mode == 1) { ListVa va(c.x(3)); read_args(m, &va, nullptr, args); }
        else read_args(m, nullptr, (const u64*)c.x(3), args);
        invoke_java(m, o, args);
        c.ret((u64)o);
    };
    impl["NewObject"] = [new_obj](JitCtx& c) { new_obj(c, 0); };
    impl["NewObjectV"] = [new_obj](JitCtx& c) { new_obj(c, 1); };
    impl["NewObjectA"] = [new_obj](JitCtx& c) { new_obj(c, 2); };
    ENV_FN(GetObjectClass) { JObject* o = O(c.x(1)); c.ret(o && o->cls ? (u64)o->cls : (u64)jclass_get("java/lang/Object")); };
    ENV_FN(IsInstanceOf) { JObject* o = O(c.x(1)); auto* k = (JClass*)c.x(2); c.ret(o && (o->cls == k || k->name == "java/lang/Object")); };
    auto get_mid = [](JitCtx& c, bool st) {
        auto* m = new JMethod{(JClass*)c.x(1), (const char*)c.x(2), (const char*)c.x(3), st, {}, 'V'};
        parse_sig(m->sig, m->args, m->ret);
        c.ret((u64)m);
    };
    impl["GetMethodID"] = [get_mid](JitCtx& c) { get_mid(c, false); };
    impl["GetStaticMethodID"] = [get_mid](JitCtx& c) { get_mid(c, true); };
    const char* types[] = {"Object", "Boolean", "Byte", "Char", "Short", "Int", "Long", "Float", "Double", "Void"};
    for (const char* t : types) {
        std::string T = t;
        impl["Call" + T + "Method"] = [](JitCtx& c) { call_method(c, 0, false, false); };
        impl["Call" + T + "MethodV"] = [](JitCtx& c) { call_method(c, 1, false, false); };
        impl["Call" + T + "MethodA"] = [](JitCtx& c) { call_method(c, 2, false, false); };
        impl["CallNonvirtual" + T + "Method"] = [](JitCtx& c) { call_method(c, 0, false, true); };
        impl["CallNonvirtual" + T + "MethodV"] = [](JitCtx& c) { call_method(c, 1, false, true); };
        impl["CallNonvirtual" + T + "MethodA"] = [](JitCtx& c) { call_method(c, 2, false, true); };
        impl["CallStatic" + T + "Method"] = [](JitCtx& c) { call_method(c, 0, true, false); };
        impl["CallStatic" + T + "MethodV"] = [](JitCtx& c) { call_method(c, 1, true, false); };
        impl["CallStatic" + T + "MethodA"] = [](JitCtx& c) { call_method(c, 2, true, false); };
        if (T == "Void") continue;
        char sigc = T == "Object" ? 'L' : T == "Boolean" ? 'Z' : T == "Byte" ? 'B' : T == "Char" ? 'C' : T == "Short" ? 'S' : T == "Int" ? 'I' : T == "Long" ? 'J' : T == "Float" ? 'F' : 'D';
        impl["Get" + T + "Field"] = [sigc](JitCtx& c) {
            JObject* o = O(c.x(1)); auto* f = (JField*)c.x(2);
            u64 v = o ? o->fields[f->name] : 0;
            if (!o || !o->fields.count(f->name)) logf("JNI GetField %s.%s (unset)", f->cls->name.c_str(), f->name.c_str());
            set_jret(c, sigc, v);
        };
        impl["Set" + T + "Field"] = [sigc](JitCtx& c) {
            JObject* o = O(c.x(1)); auto* f = (JField*)c.x(2);
            u64 v = c.x(3);
            if (sigc == 'F') { float fl = c.s(0); u32 b; memcpy(&b, &fl, 4); v = b; }
            if (sigc == 'D') { double d = c.d(0); memcpy(&v, &d, 8); }
            if (o) o->fields[f->name] = v;
        };
        impl["GetStatic" + T + "Field"] = [sigc](JitCtx& c) {
            auto* f = (JField*)c.x(2);
            auto it = f->cls->sfields.find(f->name);
            if (it == f->cls->sfields.end()) {
                logf("JNI GetStaticField %s.%s %s (unset)", f->cls->name.c_str(), f->name.c_str(), f->sig.c_str());
                set_jret(c, sigc, 0); return;
            }
            set_jret(c, sigc, it->second);
        };
        impl["SetStatic" + T + "Field"] = [sigc](JitCtx& c) {
            auto* f = (JField*)c.x(2); u64 v = c.x(3);
            if (sigc == 'F') { float fl = c.s(0); u32 b; memcpy(&b, &fl, 4); v = b; }
            if (sigc == 'D') { double d = c.d(0); memcpy(&v, &d, 8); }
            f->cls->sfields[f->name] = v;
        };
    }
    auto get_fid = [](JitCtx& c, bool st) { c.ret((u64) new JField{(JClass*)c.x(1), (const char*)c.x(2), (const char*)c.x(3), st}); };
    impl["GetFieldID"] = [get_fid](JitCtx& c) { get_fid(c, false); };
    impl["GetStaticFieldID"] = [get_fid](JitCtx& c) { get_fid(c, true); };

    // strings
    ENV_FN(NewString) {
        const u16* s = (const u16*)c.x(1); size_t n = c.x(2);
        std::string u; for (size_t i = 0; i < n; i++) { u32 cp = s[i];
            if (cp >= 0xD800 && cp < 0xDC00 && i + 1 < n) { cp = 0x10000 + ((cp - 0xD800) << 10) + (s[++i] - 0xDC00); }
            if (cp < 0x80) u += (char)cp; else if (cp < 0x800) { u += (char)(0xC0 | (cp >> 6)); u += (char)(0x80 | (cp & 0x3F)); }
            else if (cp < 0x10000) { u += (char)(0xE0 | (cp >> 12)); u += (char)(0x80 | ((cp >> 6) & 0x3F)); u += (char)(0x80 | (cp & 0x3F)); }
            else { u += (char)(0xF0 | (cp >> 18)); u += (char)(0x80 | ((cp >> 12) & 0x3F)); u += (char)(0x80 | ((cp >> 6) & 0x3F)); u += (char)(0x80 | (cp & 0x3F)); } }
        auto* j = jstr(u); j->utf16.assign((const char16_t*)s, n); j->has16 = true; c.ret((u64)j);
    };
    auto to16 = [](JString* s) {
        if (s->has16) return;
        const std::string& u = s->utf8; s->utf16.clear();
        for (size_t i = 0; i < u.size();) {
            u32 cp = (u8)u[i]; int n = cp < 0x80 ? 1 : cp < 0xE0 ? 2 : cp < 0xF0 ? 3 : 4;
            if (n > 1) { cp &= (0xFF >> (n + 1)); for (int k = 1; k < n && i + k < u.size(); k++) cp = (cp << 6) | (u[i + k] & 0x3F); }
            i += n;
            if (cp >= 0x10000) { cp -= 0x10000; s->utf16 += (char16_t)(0xD800 + (cp >> 10)); s->utf16 += (char16_t)(0xDC00 + (cp & 0x3FF)); }
            else s->utf16 += (char16_t)cp;
        }
        s->has16 = true;
    };
    impl["GetStringLength"] = [to16](JitCtx& c) { auto* s = (JString*)c.x(1); if (!s) { c.ret(0); return; } to16(s); c.ret(s->utf16.size()); };
    impl["GetStringChars"] = [to16](JitCtx& c) { auto* s = (JString*)c.x(1); to16(s); if (c.x(2)) *(u8*)c.x(2) = 0; c.ret((u64)s->utf16.c_str()); };
    impl["GetStringRegion"] = [to16](JitCtx& c) { auto* s = (JString*)c.x(1); to16(s); memcpy((void*)c.x(4), s->utf16.data() + c.x(2), c.x(3) * 2); };
    impl["GetStringCritical"] = impl["GetStringChars"];
    ENV_FN(ReleaseStringChars) {};
    ENV_FN(ReleaseStringCritical) {};
    ENV_FN(NewStringUTF) { c.ret(c.x(1) ? (u64)jstr((const char*)c.x(1)) : 0); };
    ENV_FN(GetStringUTFLength) { auto* s = (JString*)c.x(1); c.ret(s ? s->utf8.size() : 0); };
    ENV_FN(GetStringUTFChars) { auto* s = (JString*)c.x(1); if (c.x(2)) *(u8*)c.x(2) = 0; c.ret(s ? (u64)s->utf8.c_str() : 0); };
    ENV_FN(ReleaseStringUTFChars) {};
    ENV_FN(GetStringUTFRegion) { auto* s = (JString*)c.x(1); memcpy((void*)c.x(4), s->utf8.data() + c.x(2), c.x(3)); ((char*)c.x(4))[c.x(3)] = 0; };
    // arrays
    ENV_FN(GetArrayLength) { auto* a = (JArray*)c.x(1); c.ret(a ? a->len : 0); };
    ENV_FN(NewObjectArray) { auto* a = jarray_new('L', c.x(1)); for (auto& o : a->objs) o = O(c.x(3)); c.ret((u64)a); };
    ENV_FN(GetObjectArrayElement) { auto* a = (JArray*)c.x(1); size_t i = c.x(2); c.ret(i < a->objs.size() ? (u64)a->objs[i] : 0); };
    ENV_FN(SetObjectArrayElement) { auto* a = (JArray*)c.x(1); size_t i = c.x(2); if (i < a->objs.size()) a->objs[i] = O(c.x(3)); };
    const std::pair<const char*, char> prims[] = {{"Boolean", 'Z'}, {"Byte", 'B'}, {"Char", 'C'}, {"Short", 'S'}, {"Int", 'I'}, {"Long", 'J'}, {"Float", 'F'}, {"Double", 'D'}};
    for (auto& [n, e] : prims) {
        std::string T = n; char el = e;
        impl["New" + T + "Array"] = [el](JitCtx& c) { c.ret((u64)jarray_new(el, c.x(1))); };
        impl["Get" + T + "ArrayElements"] = [](JitCtx& c) { auto* a = (JArray*)c.x(1); if (c.x(2)) *(u8*)c.x(2) = 0; c.ret((u64)a->data.data()); };
        impl["Release" + T + "ArrayElements"] = [](JitCtx&) {};
        impl["Get" + T + "ArrayRegion"] = [el](JitCtx& c) { auto* a = (JArray*)c.x(1); size_t es = elem_size(el); memcpy((void*)c.x(4), a->data.data() + c.x(2) * es, c.x(3) * es); };
        impl["Set" + T + "ArrayRegion"] = [el](JitCtx& c) { auto* a = (JArray*)c.x(1); size_t es = elem_size(el); memcpy(a->data.data() + c.x(2) * es, (void*)c.x(4), c.x(3) * es); };
    }
    ENV_FN(GetPrimitiveArrayCritical) { auto* a = (JArray*)c.x(1); if (c.x(2)) *(u8*)c.x(2) = 0; c.ret((u64)a->data.data()); };
    ENV_FN(ReleasePrimitiveArrayCritical) {};
    ENV_FN(RegisterNatives) {
        auto* cls = (JClass*)c.x(1); u64 m = c.x(2); int n = (int)c.x(3);
        for (int i = 0; i < n; i++) {
            const char* name = *(const char**)(m + i * 24); const char* sig = *(const char**)(m + i * 24 + 8); u64 fn = *(u64*)(m + i * 24 + 16);
            g_natives[cls->name + "." + name] = fn;
            logf("RegisterNatives %s.%s%s -> %llx", cls->name.c_str(), name, sig, (unsigned long long)fn);
        }
        c.ret(0);
    };
    ENV_FN(UnregisterNatives) { c.ret(0); };
    ENV_FN(MonitorEnter) { c.ret(0); };
    ENV_FN(MonitorExit) { c.ret(0); };
    ENV_FN(GetJavaVM) { *(u64*)c.x(1) = jni_vm(); c.ret(0); };
    ENV_FN(NewDirectByteBuffer) { auto* a = jarray_new('B', 0); a->native = (void*)c.x(1); a->len = c.x(2); c.ret((u64)a); };
    ENV_FN(GetDirectBufferAddress) { auto* a = (JArray*)c.x(1); c.ret((u64)a->native); };
    ENV_FN(GetDirectBufferCapacity) { auto* a = (JArray*)c.x(1); c.ret(a->len); };
    return impl;
}

void jni_init() {
    auto impl = make_jni_impls();
    for (size_t i = 0; i < kNJni; i++) {
        std::string n = kJniNames[i];
        auto it = impl.find(n);
        if (it != impl.end()) g_env_table[i] = hle_make_stub("JNI:" + n, it->second);
        else g_env_table[i] = hle_make_stub("JNI:" + n, [n](JitCtx& c) { logf("JNI UNIMPLEMENTED %s", n.c_str()); c.ret(0); });
    }
    for (size_t i = 0; i < kNJvm; i++) {
        std::string n = kJvmNames[i];
        HleFn f;
        if (n == "GetEnv" || n == "AttachCurrentThread" || n == "AttachCurrentThreadAsDaemon") f = [](JitCtx& c) { *(u64*)c.x(1) = jni_env(); c.ret(0); };
        else f = [](JitCtx& c) { c.ret(0); };
        g_vm_table[i] = hle_make_stub("JVM:" + n, f);
    }
}
