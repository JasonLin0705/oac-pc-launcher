// Host implementations of the Java methods that libGame.so calls through JNI.
#include "jni.h"
#include "hle.h"
#include "platform.h"
#include <fstream>
#include <map>
#include <mutex>
#include <random>
#include <sstream>
#include <filesystem>
#include "miniz.h"

static std::string P(const char* c) { return std::string(kPkg) + "/" + c; }
using A = std::vector<JArg>;
static u64 S(const std::string& s) { return (u64)jstr(s); }
static std::string sarg(const A& a, size_t i) { return i < a.size() ? jstr_val(a[i].i) : std::string(); }

static void set_static(const char* cls, const char* f, u64 v) { jclass_get(cls)->sfields[f] = v; }
static void set_static_str(const char* cls, const char* f, const char* v) { set_static(cls, f, (u64)jstr(v)); }

// any-class registration helper
static void J(const char* name, const char* sig, JavaFn fn) { java_reg("*", name, sig, std::move(fn)); }
static void Jstr(const char* name, std::string v) { J(name, "()Ljava/lang/String;", [v](JObject*, const A&) { return S(v); }); }
static void Jint(const char* name, i64 v) { J(name, "()I", [v](JObject*, const A&) { return (u64)v; }); }
static void Jbool(const char* name, bool v) { J(name, "()Z", [v](JObject*, const A&) { return (u64)v; }); }

// ------------------------------------------------------------- preferences
static std::mutex g_pref_m;
static std::map<std::string, std::string> g_prefs;
static std::string pref_file() { return g_root_dir + "/prefs.txt"; }
static void prefs_load() {
    std::ifstream f(pref_file()); std::string line;
    while (std::getline(f, line)) { auto e = line.find('='); if (e != std::string::npos) g_prefs[line.substr(0, e)] = line.substr(e + 1); }
}
static void prefs_save() {
    std::ofstream f(pref_file());
    for (auto& [k, v] : g_prefs) f << k << '=' << v << '\n';
}
static std::string pref_get(const std::string& file, const std::string& key, const std::string& def) {
    std::lock_guard<std::mutex> lk(g_pref_m);
    auto it = g_prefs.find(file + "/" + key);
    return it == g_prefs.end() ? def : it->second;
}
static void pref_set(const std::string& file, const std::string& key, const std::string& v) {
    std::lock_guard<std::mutex> lk(g_pref_m);
    g_prefs[file + "/" + key] = v; prefs_save();
}

static std::string hdidfv() {
    std::string v = pref_get("device", "hdidfv", "");
    if (v.empty()) {
        std::random_device rd; std::mt19937_64 g(rd());
        char b[40]; snprintf(b, sizeof b, "%08llx-%04llx-%04llx-%04llx-%012llx", (unsigned long long)(g() & 0xffffffff),
                             (unsigned long long)(g() & 0xffff), (unsigned long long)((g() & 0x0fff) | 0x4000), (unsigned long long)((g() & 0x3fff) | 0x8000),
                             (unsigned long long)(g() & 0xffffffffffffull));
        v = b; pref_set("device", "hdidfv", v);
    }
    return v;
}

static u64 bytes(const std::string& s) { auto* a = jarray_new('B', s.size()); memcpy(a->data.data(), s.data(), s.size()); return (u64)a; }
static u64 B64(const std::string& in) {
    static const char* t = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string o; int val = 0, bits = -6;
    for (u8 c : in) { val = (val << 8) + c; bits += 8; while (bits >= 0) { o += t[(val >> bits) & 0x3F]; bits -= 6; } }
    if (bits > -6) o += t[((val << 8) >> (bits + 8)) & 0x3F];
    while (o.size() % 4) o += '=';
    return bytes(o);
}

static const std::string kData = "/sdcard/Android/data/com.gameloft.android.ANMP.GloftMMHM/files";
static const std::string kObbDir = "/sdcard/Android/obb/com.gameloft.android.ANMP.GloftMMHM";
static const std::string kSave = "/data/data/com.gameloft.android.ANMP.GloftMMHM/files";

// ------------------------------------------------------------- APK assets
static bool apk_read(const std::string& name, std::string& out) {
    mz_zip_archive z{}; if (!mz_zip_reader_init_file(&z, g_apk_path.c_str(), 0)) return false;
    size_t n = 0; void* p = mz_zip_reader_extract_file_to_heap(&z, ("assets/" + name).c_str(), &n, 0);
    mz_zip_reader_end(&z); if (!p) return false;
    out.assign((const char*)p, n); mz_free(p); return true;
}
// MainActivity copies every asset (except snsconfig.json / api_key.txt) to the external files dir on start
static void copy_assets(const std::string& dst_guest) {
    namespace fs = std::filesystem;
    std::string dst = map_path(dst_guest.c_str()); fs::create_directories(dst);
    mz_zip_archive z{}; if (!mz_zip_reader_init_file(&z, g_apk_path.c_str(), 0)) { logf("assets: cannot open %s", g_apk_path.c_str()); return; }
    for (mz_uint i = 0; i < mz_zip_reader_get_num_files(&z); i++) {
        char fn[512]; mz_zip_reader_get_filename(&z, i, fn, sizeof fn);
        std::string n = fn; if (n.rfind("assets/", 0) != 0 || n.size() <= 7 || n.back() == '/') continue;
        n = n.substr(7); if (n.find('/') != std::string::npos || n == "snsconfig.json" || n == "api_key.txt") continue;
        std::string out = dst + "/" + n; mz_zip_archive_file_stat st; mz_zip_reader_file_stat(&z, i, &st);
        std::error_code ec; if (fs::exists(out, ec) && fs::file_size(out, ec) == st.m_uncomp_size) continue;
        if (!mz_zip_reader_extract_to_file(&z, i, out.c_str(), 0)) logf("assets: extract %s failed", n.c_str());
        else logf("assets: %s -> %s", n.c_str(), out.c_str());
    }
    mz_zip_reader_end(&z);
}

static u64 jint_array(std::initializer_list<i32> v) { auto* a = jarray_new('I', v.size()); memcpy(a->data.data(), v.begin(), v.size() * 4); return (u64)a; }

void java_register_all() {
    prefs_load();
    for (auto [f, v] : {std::pair{"MODEL", "PC"}, {"MANUFACTURER", "OaCPort"}, {"DEVICE", "pc"}, {"BRAND", "OaCPort"},
                        {"PRODUCT", "pc"}, {"BOARD", "pc"}, {"HARDWARE", "pc"}, {"FINGERPRINT", "oac/pc/pc:9/OAC/1:user/release-keys"},
                        {"SERIAL", "OACPC0001"}, {"ID", "OAC1"}, {"DISPLAY", "OAC1"}, {"CPU_ABI", "arm64-v8a"}, {"CPU_ABI2", ""},
                        {"HOST", "localhost"}, {"TAGS", "release-keys"}, {"TYPE", "user"}, {"USER", "oac"}})
        set_static_str("android/os/Build", f, v);
    set_static_str("android/os/Build$VERSION", "RELEASE", "9");
    set_static_str("android/os/Build$VERSION", "SDK", "28");
    set_static_str("android/os/Build$VERSION", "INCREMENTAL", "1");
    set_static("android/os/Build$VERSION", "SDK_INT", 28);

    // rendering / keyboard
    J("swapEGLBuffers", "()V", [](JObject*, const A&) { platform_swap(); return 0; });
    J("isKeyboardRequired", "()I", [](JObject*, const A&) { return (u64)platform_kb_active(); });
    J("isReturnkeyboard", "()I", [](JObject*, const A&) { return (u64)platform_kb_returned(); });
    J("getKeyboardText", "()Ljava/lang/String;", [](JObject*, const A&) { return S(platform_kb_text()); });
    J("setKeyboard", "(ILjava/lang/String;IIIIII)V", [](JObject*, const A& a) {
        i32 mode = (i32)a[0].i;
        if (mode != 0) platform_kb_open((i32)a[2].i, mode == 2); else platform_kb_close();
        return 0; });
    J("setKeyboardText", "(Ljava/lang/String;)V", [](JObject*, const A& a) { platform_kb_set_text(sarg(a, 0)); return 0; });

    // paths
    J("getObbFileName", "(I)Ljava/lang/String;", [](JObject*, const A& a) {
        const char* n[] = {"main", "patch"}; i64 i = (i64)a[0].i;
        if (i < 0 || i > 1) return (u64)0;
        return S(kObbDir + "/" + n[i] + ".42321.com.gameloft.android.ANMP.GloftMMHM.obb");
    });
    Jstr("getOBBFolder", kObbDir); Jstr("RetrieveObbPath", kObbDir);
    Jstr("getSDFolder", kData); Jstr("RetrieveDataPath", kData); Jstr("RetrieveSDCardPath", "/sdcard");
    Jstr("RetrieveSavePath", kSave); Jstr("RetrieveTempPath", "/data/data/com.gameloft.android.ANMP.GloftMMHM/cache");
    Jstr("RetrieveNativeLibraryPath", "/data/app/com.gameloft.android.ANMP.GloftMMHM/lib/arm64");
    Jstr("GetApkPath", "/data/app/com.gameloft.android.ANMP.GloftMMHM/base.apk");
    Jstr("getVersionGame", "4.2.5"); Jstr("getManifestVersion", "4.2.5a");
    Jint("isZeusDevices", 0); Jint("isNvidiaShield", 0); Jint("isChromebookDevice", 0);

    // device info
    Jstr("GetDeviceLanguage", "en"); Jstr("GetCountry", "US"); Jstr("GetDeviceModel", "PC"); Jstr("GetDeviceManufacturer", "OaCPort");
    Jstr("GetPhoneDevice", "pc"); Jstr("GetPhoneProduct", "pc"); Jstr("GetFirmware", "9"); Jint("GetSDKVersion", 28);
    Jstr("GetCPUAbi", "arm64-v8a"); Jstr("GetCPUSerial", "0"); Jstr("GetCarrierAgent", ""); Jstr("GetUserAgent", "Mozilla/5.0 (Linux; Android 9; PC)");
    Jstr("GetMacAddress", "02:00:00:00:00:00"); Jstr("getMacAddress", "02:00:00:00:00:00"); Jstr("GetDeviceIMEI", "");
    Jstr("GetAndroidID", "a1b2c3d4e5f60718"); Jstr("GetSerial", "OACPC0001"); Jstr("getSerialNo", "OACPC0001");
    J("GetHDIDFV", "()Ljava/lang/String;", [](JObject*, const A&) { return S(hdidfv()); });
    J("getBase64HDIDFV", "()[B", [](JObject*, const A&) { return B64(hdidfv()); });
    J("getBase64IMEI", "()[B", [](JObject*, const A&) { return B64("UNKOWN"); });
    J("getBase64MAC", "()[B", [](JObject*, const A&) { return B64("02:00:00:00:00:00"); });
    J("getBase64", "(Ljava/lang/String;)[B", [](JObject*, const A& a) { std::string s = sarg(a, 0); return B64(a[0].i ? s : "UNKOWN"); });
    J("GenerateUUID", "()Ljava/lang/String;", [](JObject*, const A&) { return S(hdidfv()); });
    Jstr("GetGameName", "MMHM"); Jstr("getHostName", "localhost"); Jstr("getIpAddress", "127.0.0.1");
    Jstr("GetGoogleAdId", ""); Jint("GetGoogleAdIdStatus", 0); Jstr("GetDeviceToken", "");
    J("GetXDpi", "()F", [](JObject*, const A&) { float f = 160; u32 b; memcpy(&b, &f, 4); return (u64)b; });
    J("GetYDpi", "()F", [](JObject*, const A&) { float f = 160; u32 b; memcpy(&b, &f, 4); return (u64)b; });
    J("GetDiskFreeSpace", "()J", [](JObject*, const A&) { return (u64)(8ull << 30); });
    J("GetDiskTotalSpace", "()J", [](JObject*, const A&) { return (u64)(64ull << 30); });
    Jint("IsWifiEnable", 1); Jint("IsWifiEnabled", 1); Jbool("IsWifiEnable", true); Jint("IsSimReady", 0);
    Jint("getNetworkType", 2); /* 2 = Wi-Fi, 1 = mobile */ Jint("IsDeviceInChina", 0); Jint("checkDeviceRooted", 0); Jint("checkAppDescrypted", 0);
    Jint("GetHeadphoneState", 0); Jint("IsMusicActive", 0); Jint("isExternalMusicActive", 0);

    // preferences: (key, file, default)
    J("GetPreferenceString", "(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;", [](JObject*, const A& a) {
        return S(pref_get(sarg(a, 1), sarg(a, 0), sarg(a, 2))); });
    J("GetPreferenceInt", "(Ljava/lang/String;Ljava/lang/String;I)I", [](JObject*, const A& a) {
        return (u64)std::stoll(pref_get(sarg(a, 1), sarg(a, 0), std::to_string((i64)a[2].i))); });
    J("GetPreferenceLong", "(Ljava/lang/String;Ljava/lang/String;J)J", [](JObject*, const A& a) {
        return (u64)std::stoll(pref_get(sarg(a, 1), sarg(a, 0), std::to_string((i64)a[2].i))); });
    J("GetPreferenceBool", "(Ljava/lang/String;Ljava/lang/String;Z)Z", [](JObject*, const A& a) {
        return (u64)std::stoll(pref_get(sarg(a, 1), sarg(a, 0), std::to_string((i64)a[2].i))); });
    J("SavePreferenceString", "(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)V", [](JObject*, const A& a) { pref_set(sarg(a, 1), sarg(a, 0), sarg(a, 2)); return 0; });
    J("SavePreferenceInt", "(Ljava/lang/String;Ljava/lang/String;I)V", [](JObject*, const A& a) { pref_set(sarg(a, 1), sarg(a, 0), std::to_string((i64)(i32)a[2].i)); return 0; });
    J("SavePreferenceLong", "(Ljava/lang/String;Ljava/lang/String;J)V", [](JObject*, const A& a) { pref_set(sarg(a, 1), sarg(a, 0), std::to_string((i64)a[2].i)); return 0; });
    J("SavePreferenceBool", "(Ljava/lang/String;Ljava/lang/String;Z)V", [](JObject*, const A& a) { pref_set(sarg(a, 1), sarg(a, 0), std::to_string((i64)a[2].i)); return 0; });

    // assets
    copy_assets(kData);
    J("GetAssetAsString", "(Ljava/lang/String;)[B", [](JObject*, const A& a) {
        std::string n = sarg(a, 0); if (!n.empty() && n[0] == '.') n = n.substr(1);
        std::string d; return apk_read(n, d) ? bytes(d) : (u64)0; });

    // shared values between Gameloft apps -> stored in prefs
    J("getSharedValue", "(Ljava/lang/String;)Ljava/lang/String;", [](JObject*, const A& a) {
        std::string v = pref_get("shared", sarg(a, 0), "\x01"); return S(v == "\x01" ? std::string() : v); });
    J("isSharedValue", "(Ljava/lang/String;)Z", [](JObject*, const A& a) { return (u64)(pref_get("shared", sarg(a, 0), "\x01") != "\x01"); });
    J("setSharedValue", "(Ljava/lang/String;Ljava/lang/String;)V", [](JObject*, const A& a) { pref_set("shared", sarg(a, 0), sarg(a, 1)); return 0; });
    J("deleteSharedValue", "(Ljava/lang/String;)V", [](JObject*, const A& a) { pref_set("shared", sarg(a, 0), "\x01"); return 0; });

    // misc AndroidUtils / MainActivity
    J("getUID", "()[B", [](JObject*, const A&) { std::string s = hdidfv(); return bytes(s); });
    J("retrieveBarrels", "()[I", [](JObject*, const A&) { return jint_array({}); });
    J("GetMetaDataValue", "(Ljava/lang/String;)Ljava/lang/String;", [](JObject*, const A&) { return S(""); });
    Jbool("AreNotificationsEnabled", false);
    J("SetEnable", "(Z)V", [](JObject*, const A&) { return 0; });
    Jstr("GetDefaultIGP", "MMHM"); Jstr("GetInjectedIGP", ""); Jstr("GetInjectedSerialKey", "");
    Jint("initCheckConnectionType", 1);
    J("initBatteryInfo", "()V", [](JObject*, const A&) { return 0; });
    J("showloading", "(I)V", [](JObject*, const A&) { return 0; });
    J("hideloading", "()V", [](JObject*, const A&) { return 0; });
    Jbool("InitPopUps", false);
    J("GetDeviceToken", "(I)I", [](JObject*, const A&) { return (u64)0; });
    Jstr("IsAppLaunchedFromPN", "");
}
