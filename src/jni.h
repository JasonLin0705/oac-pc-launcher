#pragma once
#include "cpu.h"
#include <string>
#include <unordered_map>
#include <vector>

struct JClass;
struct JObject { JClass* cls = nullptr; virtual ~JObject() = default; std::unordered_map<std::string, u64> fields; void* native = nullptr; };
struct JClass : JObject { std::string name; std::unordered_map<std::string, u64> sfields; };
struct JString : JObject { std::string utf8; std::u16string utf16; bool has16 = false; };
struct JArray : JObject { char elem = 'B'; size_t len = 0; std::vector<u8> data; std::vector<JObject*> objs; };

struct JArg { u64 i = 0; double d = 0; };
using JavaFn = std::function<u64(JObject* thiz, const std::vector<JArg>& a)>;

JClass* jclass_get(const std::string& name);
JString* jstr(const std::string& s);
std::string jstr_val(u64 obj);
JArray* jarray_new(char elem, size_t len);

// register host implementation of a Java method. key = "pkg/Class.name(sig)"
void java_reg(const std::string& cls, const std::string& name, const std::string& sig, JavaFn fn);
void java_register_all();

u64 jni_env();     // guest JNIEnv*
u64 jni_vm();      // guest JavaVM*
void jni_init();

// call a native exported by the guest library: Java_* function with (env, thiz/clazz, args...)
u64 jni_call_native(const std::string& sym, u64 thiz, std::initializer_list<u64> ints = {}, std::initializer_list<double> fl = {});
float as_float(const JArg& a);
