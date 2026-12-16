// OpenSL ES (subset) implemented on top of SDL audio.
#include "hle.h"
#include <SDL.h>
#include <algorithm>
#include <deque>
#include <mutex>
#include <vector>

enum { SL_RESULT_SUCCESS = 0, SL_RESULT_PARAMETER_INVALID = 2, SL_RESULT_FEATURE_UNSUPPORTED = 12 };
enum { SL_PLAYSTATE_STOPPED = 1, SL_PLAYSTATE_PAUSED = 2, SL_PLAYSTATE_PLAYING = 3 };
enum { SL_OBJECT_STATE_UNREALIZED = 1, SL_OBJECT_STATE_REALIZED = 2 };

static u8 g_iid_data[5][16];
static u64 g_iid_ptr[5];
enum { IID_ANDROIDSBQ = 0, IID_BQ, IID_ENGINE, IID_PLAY, IID_RECORD };

struct SLObj;
struct Itf { u64 vtbl; SLObj* owner; };   // guest sees &itf.vtbl
struct SLObj {
    Itf obj{}, engine{}, play{}, bq{};
    int kind = 0;        // 0 engine, 1 output mix, 2 player
    u32 state = SL_OBJECT_STATE_UNREALIZED;
    // player
    u32 channels = 2, rate = 44100, bits = 16;
    u32 playstate = SL_PLAYSTATE_STOPPED;
    struct Buf { const u8* p; u32 n; };
    std::deque<Buf> queue;
    u32 pos = 0;            // byte position in front buffer
    double frac = 0;        // resampling phase
    u64 cb = 0, cb_ctx = 0;
    u64 play_cb = 0, play_cb_ctx = 0;
    u32 played_count = 0;
};

static std::recursive_mutex g_mix_m;
static std::vector<SLObj*> g_players;
static SDL_AudioDeviceID g_dev = 0;
static int g_dev_rate = 44100;

static u64 vt_object[10], vt_engine[15], vt_play[12], vt_bq[4];
static SLObj* self_obj(u64 itf) { return reinterpret_cast<Itf*>(itf)->owner; }

static void audio_cb(void*, Uint8* stream, int len) {
    int frames = len / 4;
    std::vector<int> mix(frames * 2, 0);
    std::vector<std::pair<u64, std::pair<u64, u64>>> fire;
    {
        std::lock_guard<std::recursive_mutex> lk(g_mix_m);
        for (SLObj* p : g_players) {
            if (p->playstate != SL_PLAYSTATE_PLAYING || p->bits != 16) continue;
            double step = (double)p->rate / g_dev_rate;
            u32 fsz = p->channels * 2;
            for (int f = 0; f < frames && !p->queue.empty(); f++) {
                auto& b = p->queue.front();
                const int16_t* s = (const int16_t*)(b.p + p->pos);
                int l = s[0], r = p->channels > 1 ? s[1] : s[0];
                mix[f * 2] += l; mix[f * 2 + 1] += r;
                p->frac += step;
                while (p->frac >= 1.0) {
                    p->frac -= 1.0; p->pos += fsz;
                    if (p->pos + fsz > b.n) {
                        p->queue.pop_front(); p->pos = 0;
                        if (p->cb) fire.push_back({p->cb, {(u64)&p->bq.vtbl, p->cb_ctx}});
                        if (p->queue.empty()) break;
                    }
                }
            }
        }
    }
    int16_t* out = (int16_t*)stream;
    for (int i = 0; i < frames * 2; i++) out[i] = (int16_t)std::clamp(mix[i], -32768, 32767);
    for (auto& f : fire) call_guest(f.first, {f.second.first, f.second.second});
}

static void ensure_device() {
    if (g_dev) return;
    SDL_AudioSpec want{}, have{};
    want.freq = 44100; want.format = AUDIO_S16SYS; want.channels = 2; want.samples = 1024; want.callback = audio_cb;
    g_dev = SDL_OpenAudioDevice(nullptr, 0, &want, &have, 0);
    if (!g_dev) { logf("SDL audio open failed: %s", SDL_GetError()); return; }
    g_dev_rate = have.freq;
    SDL_PauseAudioDevice(g_dev, 0);
    logf("audio device %d Hz", g_dev_rate);
}

static SLObj* new_obj(int kind) {
    auto* o = new SLObj();
    o->kind = kind;
    o->obj = {(u64)vt_object, o}; o->engine = {(u64)vt_engine, o}; o->play = {(u64)vt_play, o}; o->bq = {(u64)vt_bq, o};
    return o;
}

static int iid_index(u64 iid) { for (int i = 0; i < 5; i++) if (iid == g_iid_ptr[i]) return i; return -1; }

void hle_register_sles() {
    const char* names[] = {"SL_IID_ANDROIDSIMPLEBUFFERQUEUE", "SL_IID_BUFFERQUEUE", "SL_IID_ENGINE", "SL_IID_PLAY", "SL_IID_RECORD"};
    static u64 ptr_vars[5];
    for (int i = 0; i < 5; i++) {
        for (int k = 0; k < 16; k++) g_iid_data[i][k] = (u8)(0xA0 + i * 16 + k);
        g_iid_ptr[i] = (u64)g_iid_data[i];
        ptr_vars[i] = g_iid_ptr[i];
        hle_reg_data(names[i], (u64)&ptr_vars[i]);
    }
    // --- SLObjectItf
    auto R = [](u64 v) { return [v](JitCtx& c) { c.ret(v); }; };
    vt_object[0] = hle_make_stub("SLObject::Realize", [](JitCtx& c) { self_obj(c.x(0))->state = SL_OBJECT_STATE_REALIZED; c.ret(0); });
    vt_object[1] = hle_make_stub("SLObject::Resume", R(0));
    vt_object[2] = hle_make_stub("SLObject::GetState", [](JitCtx& c) { *(u32*)c.x(1) = self_obj(c.x(0))->state; c.ret(0); });
    vt_object[3] = hle_make_stub("SLObject::GetInterface", [](JitCtx& c) {
        SLObj* o = self_obj(c.x(0)); int i = iid_index(c.x(1)); u64* out = (u64*)c.x(2);
        switch (i) {
        case IID_ENGINE: if (o->kind == 0) { *out = (u64)&o->engine.vtbl; c.ret(0); return; } break;
        case IID_PLAY: if (o->kind == 2) { *out = (u64)&o->play.vtbl; c.ret(0); return; } break;
        case IID_BQ: case IID_ANDROIDSBQ: if (o->kind == 2) { *out = (u64)&o->bq.vtbl; c.ret(0); return; } break;
        }
        logf("SL GetInterface: unsupported iid %d on kind %d", i, o->kind);
        c.ret(SL_RESULT_FEATURE_UNSUPPORTED);
    });
    vt_object[4] = hle_make_stub("SLObject::RegisterCallback", R(0));
    vt_object[5] = hle_make_stub("SLObject::AbortAsyncOperation", R(0));
    vt_object[6] = hle_make_stub("SLObject::Destroy", [](JitCtx& c) {
        SLObj* o = self_obj(c.x(0));
        std::lock_guard<std::recursive_mutex> lk(g_mix_m);
        g_players.erase(std::remove(g_players.begin(), g_players.end(), o), g_players.end());
        o->playstate = SL_PLAYSTATE_STOPPED; o->queue.clear(); o->cb = 0;   // leak object: guest may still hold it briefly
    });
    for (int i = 7; i < 10; i++) vt_object[i] = hle_make_stub("SLObject::misc", R(0));

    // --- SLEngineItf
    for (int i = 0; i < 15; i++) vt_engine[i] = hle_make_stub("SLEngine::unsupported", R(SL_RESULT_FEATURE_UNSUPPORTED));
    vt_engine[2] = hle_make_stub("SLEngine::CreateAudioPlayer", [](JitCtx& c) {
        u64* out = (u64*)c.x(1); u64* src = (u64*)c.x(2);
        auto* o = new_obj(2);
        u32* fmt = (u32*)src[1];
        if (fmt && fmt[0] == 2) {   // SL_DATAFORMAT_PCM
            o->channels = fmt[1]; o->rate = fmt[2] / 1000; o->bits = fmt[3];
        }
        logf("SL CreateAudioPlayer: %u ch %u Hz %u bit", o->channels, o->rate, o->bits);
        ensure_device();
        { std::lock_guard<std::recursive_mutex> lk(g_mix_m); g_players.push_back(o); }
        *out = (u64)&o->obj.vtbl; c.ret(0);
    });
    vt_engine[7] = hle_make_stub("SLEngine::CreateOutputMix", [](JitCtx& c) { *(u64*)c.x(1) = (u64)&new_obj(1)->obj.vtbl; c.ret(0); });
    vt_engine[3] = hle_make_stub("SLEngine::CreateAudioRecorder", R(SL_RESULT_FEATURE_UNSUPPORTED));

    // --- SLPlayItf
    for (int i = 0; i < 12; i++) vt_play[i] = hle_make_stub("SLPlay::misc", R(0));
    vt_play[0] = hle_make_stub("SLPlay::SetPlayState", [](JitCtx& c) {
        SLObj* o = self_obj(c.x(0)); std::lock_guard<std::recursive_mutex> lk(g_mix_m);
        o->playstate = (u32)c.x(1);
        if (o->playstate == SL_PLAYSTATE_STOPPED) { o->queue.clear(); o->pos = 0; }
        c.ret(0);
    });
    vt_play[1] = hle_make_stub("SLPlay::GetPlayState", [](JitCtx& c) { *(u32*)c.x(1) = self_obj(c.x(0))->playstate; c.ret(0); });
    vt_play[3] = hle_make_stub("SLPlay::GetPosition", [](JitCtx& c) { *(u32*)c.x(1) = 0; c.ret(0); });
    vt_play[2] = hle_make_stub("SLPlay::GetDuration", [](JitCtx& c) { *(u32*)c.x(1) = 0xFFFFFFFF; c.ret(0); });

    // --- SL(Android)BufferQueueItf: Enqueue, Clear, GetState, RegisterCallback
    vt_bq[0] = hle_make_stub("SLBQ::Enqueue", [](JitCtx& c) {
        SLObj* o = self_obj(c.x(0)); std::lock_guard<std::recursive_mutex> lk(g_mix_m);
        o->queue.push_back({(const u8*)c.x(1), (u32)c.x(2)});
        c.ret(0);
    });
    vt_bq[1] = hle_make_stub("SLBQ::Clear", [](JitCtx& c) { SLObj* o = self_obj(c.x(0)); std::lock_guard<std::recursive_mutex> lk(g_mix_m); o->queue.clear(); o->pos = 0; c.ret(0); });
    vt_bq[2] = hle_make_stub("SLBQ::GetState", [](JitCtx& c) {
        SLObj* o = self_obj(c.x(0)); std::lock_guard<std::recursive_mutex> lk(g_mix_m);
        u32* st = (u32*)c.x(1); st[0] = (u32)o->queue.size(); st[1] = o->played_count; c.ret(0);
    });
    vt_bq[3] = hle_make_stub("SLBQ::RegisterCallback", [](JitCtx& c) { SLObj* o = self_obj(c.x(0)); o->cb = c.x(1); o->cb_ctx = c.x(2); c.ret(0); });

    hle_reg("slCreateEngine", [](JitCtx& c) {
        auto* o = new_obj(0);
        *(u64*)c.x(0) = (u64)&o->obj.vtbl;
        logf("slCreateEngine -> %p", (void*)o);
        c.ret(0);
    });
}
