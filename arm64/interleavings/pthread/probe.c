// SPDX-License-Identifier: Apache-2.0
// Native corroboration for the pinned DSO and Linux syscall arguments.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <errno.h>
#include <string.h>
#include <unistd.h>

struct job {
    _Atomic unsigned go;
    pid_t tid;
    uint64_t value;
    int discard;
    int pause;
};

static void *worker(void *opaque) {
    struct job *j = opaque;
    j->tid = gettid();
    while (!atomic_load_explicit(&j->go, memory_order_acquire))
        sched_yield();
    struct timespec delay = { .tv_nsec = 50000000 };
    if (j->pause && nanosleep(&delay, NULL)) abort();
    j->value = UINT64_C(0x1122334455667788);
    return j->discard ? NULL : j;
}

static void symbol(void *p, uintptr_t address) {
    Dl_info d;
    if (!dladdr(p, &d) || ((uintptr_t)p - (uintptr_t)d.dli_fbase != address))
        abort();
    printf("symbol %s offset=%#" PRIxPTR " dso=%s\n", d.dli_sname, address, d.dli_fname);
}

int main(int argc, char **argv) {
    if (argc != 3) return 1;
    symbol((void *)pthread_create, 0x85940);
    symbol((void *)pthread_join, 0x86ff0);
    const char *mode = argv[1];
    int expect = atoi(argv[2]);
    if (!strcmp(mode, "self")) {
        int rc = pthread_join(pthread_self(), NULL);
        printf("self=%d\n", rc);
        return rc != EDEADLK;
    }
    int fast = !strcmp(mode, "fast");
    int race = !strcmp(mode, "race");
    int count = race ? 32 : !strcmp(mode, "fallback") || fast ? 2 : 1;
    for (int i = 0; i < count; ++i) {
        struct job j = {.discard = i % 2, .pause = !fast && !race};
        pthread_t thread;
        int rc = pthread_create(&thread, NULL, worker, &j);
        if (!strcmp(mode, "refused")) {
            printf("create=%d\n", rc);
            return rc != expect;
        }
        if (rc) abort();
        uintptr_t word = (uintptr_t)thread + 208;
        atomic_store_explicit(&j.go, 1, memory_order_release);
        // Diagnostic only for this exact pinned glibc implementation.
        if (fast)
            while (__atomic_load_n((int *)word, __ATOMIC_ACQUIRE) != 0)
                sched_yield();
        void *out = NULL;
        rc = pthread_join(thread, j.discard ? NULL : &out);
        if (rc != expect) abort();
        if (expect && pthread_join(thread, j.discard ? NULL : &out)) abort();
        if (out != (j.discard ? NULL : &j) || j.value != UINT64_C(0x1122334455667788))
            abort();
        printf("joined discard=%d initial=%d tid=%d word=%#" PRIxPTR " value=%#" PRIx64 "\n",
               j.discard, rc, j.tid, word, j.value);
    }
    return 0;
}
