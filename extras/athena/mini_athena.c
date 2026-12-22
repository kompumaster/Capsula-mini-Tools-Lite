/* Optional ALSA capture for Capsula Mini (AArch64, glibc).
 * check: report counters only. live: framed PCM to the parent pipe only.
 * Build with --export-dynamic so the plugin sees our forwarding function. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <string.h>
#include <signal.h>
#include <time.h>
#include <fcntl.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <errno.h>
#if !defined(__aarch64__) || __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error "This PulseAudio ABI and the packet format require little-endian AArch64"
#endif
enum { BLOCK = 256, BATCH = 13, CAP = 256 };
static int (*factory_get)(void *);
static unsigned produced, consumed, invalid;
static uint8_t bits[CAP];

/* ALSA loads single_plugin in this executable. Forward the normal query
 * to its original implementation and keep its decision for this block. */
__attribute__((visibility("default"))) int dios_ssp_vad_result_get(void *ctx) {
    int result = factory_get(ctx);
    if ((unsigned)result > 1 || produced - consumed >= CAP)
        invalid++;
    bits[produced++ % CAP] = (uint8_t)result;
    return result;
}
static int64_t millis(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}
static void *load(void *h, const char *sym) {
    void *p = h ? dlsym(h, sym) : NULL;
    if (!p) {
        fprintf(stderr, "unavailable: %s (%s)\n", sym, dlerror());
        exit(2);
    }
    return p;
}
/* PulseAudio source mute must continue to apply to this ALSA client.
 * Prefix of pa_source_info, Linux AArch64, PA_CHANNELS_MAX=32.
 * See src/pulse/{introspect,sample,channelmap,volume}.h. */
struct source_info {
    const char *name;
    uint32_t index;
    const char *description;
    struct {
        int format;
        uint32_t rate;
        uint8_t channels;
    } spec;
    struct {
        uint8_t channels;
        int positions[32];
    } map;
    uint32_t owner;
    struct {
        uint8_t channels;
        uint32_t values[32];
    } volume;
    int mute;
};
static void *loop, *ctx;
static int (*iterate)(void *, int, int *), (*state)(void *);
static void (*unref)(void *);
static void *(*query)(void *, const char *,
                      void (*)(void *, const struct source_info *, int, void *), void *);
static int pending, allowed, denied, subscribed;
static void info(void *c, const struct source_info *s, int end, void *arg) {
    (void)c;
    if (end < 0)
        denied = 1;
    if (end) {
        pending--;
        return;
    }
    if (!s || !s->name || s->mute || strcmp(s->name, arg))
        denied = 1;
    else
        allowed |= !strcmp(arg, "mics") ? 1 : 2;
}
static void changed(void *c, int type, uint32_t index, void *arg) {
    (void)type;
    (void)index;
    (void)arg;
    const char *names[] = {"mics", "speex"};
    for (int i = 0; i < 2; i++) {
        void *op = query(c, names[i], info, (void *)names[i]);
        if (!op) {
            denied = 1;
            return;
        }
        pending++;
        unref(op);
    }
}
static void ready(void *c, int ok, void *arg) {
    (void)c;
    (void)arg;
    subscribed = ok ? 1 : -1;
}
/* Subscribe before taking the initial snapshot. Fail closed if either
 * source is missing, muted, or the server disconnects. */
static int mute_guard(void) {
    void *pa = dlopen("libpulse.so.0", RTLD_NOW | RTLD_LOCAL);
    void *(*create)(void) = load(pa, "pa_mainloop_new");
    void *(*api)(void *) = load(pa, "pa_mainloop_get_api");
    void *(*context)(void *, const char *) = load(pa, "pa_context_new");
    int (*connect_pa)(void *, const char *, int, void *) = load(pa, "pa_context_connect");
    void (*listen)(void *, void (*)(void *, int, uint32_t, void *), void *) =
        load(pa, "pa_context_set_subscribe_callback");
    void *(*subscribe)(void *, int, void (*)(void *, int, void *), void *) =
        load(pa, "pa_context_subscribe");
    iterate = load(pa, "pa_mainloop_iterate");
    state = load(pa, "pa_context_get_state");
    query = load(pa, "pa_context_get_source_info_by_name");
    unref = load(pa, "pa_operation_unref");
    loop = create();
    if (!loop || !(ctx = context(api(loop), "Athena microphone")) ||
        connect_pa(ctx, NULL, 1, NULL) < 0)
        return 0;
    while (state(ctx) < 4)
        if (iterate(loop, 1, NULL) < 0)
            return 0;
    if (state(ctx) != 4)
        return 0;
    listen(ctx, changed, NULL);
    void *op = subscribe(ctx, 2, ready, NULL);
    if (!op)
        return 0;
    unref(op);
    changed(ctx, 0, 0, NULL);
    while ((pending || !subscribed) && !denied && state(ctx) == 4)
        if (iterate(loop, 1, NULL) < 0)
            return 0;
    return subscribed == 1 && state(ctx) == 4 && allowed == 3 && !denied;
}
static int unmuted(void) {
    for (int i = 0; i < 3 || pending; i++)
        if (denied || state(ctx) != 4 || iterate(loop, pending != 0, NULL) < 0)
            return 0;
    return !denied && state(ctx) == 4;
}
int main(int argc, char **argv) {
    struct rlimit zero = {0, 0};
    setrlimit(RLIMIT_CORE, &zero);
    if (argc != 2) {
        fprintf(stderr, "usage: mini-athena check|live\n");
        return 1;
    }
    int live = !strcmp(argv[1], "live"), out = -1;
    if (!live && strcmp(argv[1], "check"))
        return 1;
    alarm(3);
    if (live) {
        struct stat st;
        if (prctl(PR_SET_PDEATHSIG, SIGTERM) || getppid() == 1 || fstat(1, &st) ||
            !S_ISFIFO(st.st_mode) || (out = dup(1)) < 0 || dup2(2, 1) < 0 ||
            fcntl(out, F_SETFL, O_NONBLOCK) < 0)
            return 1;
    }
    if (!mute_guard()) {
        fprintf(stderr, "muted or unavailable\n");
        return 6;
    }
    if (!dlopen("libm.so.6", RTLD_NOW | RTLD_GLOBAL))
        return 2;
    void *ah = dlopen("/usr/lib/libathena.so", RTLD_NOW | RTLD_LOCAL);
    factory_get = load(ah, "dios_ssp_vad_result_get");
    if (factory_get == dios_ssp_vad_result_get)
        return 2;
    void *alsa = dlopen("libasound.so.2", RTLD_NOW | RTLD_GLOBAL);
    int (*open_pcm)(void **, const char *, int, int) = load(alsa, "snd_pcm_open");
    int (*params)(void *, int, int, unsigned, unsigned, int, unsigned) =
        load(alsa, "snd_pcm_set_params");
    long (*read_pcm)(void *, void *, unsigned long) = load(alsa, "snd_pcm_readi");
    int (*close_pcm)(void *) = load(alsa, "snd_pcm_close");
    const char *(*error)(int) = load(alsa, "snd_strerror");
    void *pcm = NULL;
    int rc = open_pcm(&pcm, "single_plugin", 1, 0);
    if (rc < 0) {
        fprintf(stderr, "open: %s\n", error(rc));
        return 3;
    }
    /* S16_LE, RW_INTERLEAVED, mono 16 kHz, no rate conversion. */
    rc = params(pcm, 2, 3, 1, 16000, 0, 160000);
    if (rc < 0) {
        fprintf(stderr, "params: %s\n", error(rc));
        close_pcm(pcm);
        return 4;
    }
    int64_t start = millis();
    struct {
        uint32_t tag;
        int16_t block[BLOCK];
    } packet;
    _Static_assert(sizeof packet == 516, "invalid packet layout");
    unsigned active = 0, nonzero = 0, primer = 0, run = 0, longest = 0;
    for (uint64_t i = 0; live || i < 250; i++) {
        alarm(3);
        long n = read_pcm(pcm, packet.block, BLOCK);
        if (n != BLOCK) {
            fprintf(stderr, "read %ld: %s\n", n, n < 0 ? error((int)n) : "short block");
            rc = 5;
            break;
        }
        if (!unmuted()) {
            rc = 6;
            break;
        }
        /* single_plugin processes batches of 3328 samples. Its first
           batch is padding. Never silently shift flags on an underrun. */
        if (invalid || produced - consumed != (i < BATCH ? 0 : BATCH - i % BATCH)) {
            fprintf(stderr, "unexpected VAD cadence\n");
            rc = 7;
            break;
        }
        if (i < BATCH) {
            for (unsigned j = 0; j < BLOCK; j++)
                primer += packet.block[j] != 0;
            if (primer) {
                rc = 7;
                break;
            }
            continue;
        }
        unsigned bit = bits[consumed++ % CAP];
        if (live) {
            /* One write below PIPE_BUF. Never block the DSP while the
             * agent is busy. Sequence gaps invalidate an active question. */
            packet.tag = ((uint32_t)i << 1) | bit;
            ssize_t len = write(out, &packet, sizeof packet);
            if (len < 0 && errno == EAGAIN)
                continue;
            if (len != sizeof packet) {
                rc = 8;
                break;
            }
        } else {
            active += bit;
            run = bit ? run + 1 : 0;
            if (run > longest)
                longest = run;
            for (unsigned j = 0; j < BLOCK; j++)
                nonzero += packet.block[j] != 0;
        }
    }
    if (!rc && (!produced || invalid || (!live && !nonzero)))
        rc = 7;
    if (!live)
        printf("elapsed=%ld pairs=%u vad=%u active=%u longest=%u bad=%u primer=%u nonzero=%u "
               "rc=%d\n",
               (long)(millis() - start), consumed, produced, active, longest, invalid, primer,
               nonzero, rc);
    close_pcm(pcm);
    return rc;
}
