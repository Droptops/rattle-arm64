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
#include <unistd.h>

struct job {
    _Atomic unsigned go;
    pid_t tid;
    uint64_t value;
    int discard;
};

static void *worker(void *opaque) {
    struct job *j = opaque;
    j->tid = gettid();
    while (!atomic_load_explicit(&j->go, memory_order_acquire))
        sched_yield();
    struct timespec delay = { .tv_nsec = 50000000 };
    if (nanosleep(&delay, NULL)) abort();
    j->value = UINT64_C(0x1122334455667788);
    return j->discard ? NULL : j;
}

static void symbol(void *p, uintptr_t address) {
    Dl_info d;
    if (!dladdr(p, &d) || ((uintptr_t)p - (uintptr_t)d.dli_fbase != address))
        abort();
    printf("symbol %s offset=%#" PRIxPTR " dso=%s\n", d.dli_sname, address, d.dli_fname);
}

int main(void) {
    symbol((void *)pthread_create, 0x85940);
    symbol((void *)pthread_join, 0x86ff0);
    for (int discard = 0; discard <= 1; ++discard) {
        struct job j = {.discard = discard};
        pthread_t thread;
        if (pthread_create(&thread, NULL, worker, &j)) abort();
        uintptr_t tid_address = (uintptr_t)thread + 208;
        atomic_store_explicit(&j.go, 1, memory_order_release);
        void *out = NULL;
        int rc = pthread_join(thread, discard ? NULL : &out);
        if (rc || out != (discard ? NULL : &j) || j.value != UINT64_C(0x1122334455667788))
            abort();
        printf("joined discard=%d rc=%d tid=%d word=%#" PRIxPTR " value=%#" PRIx64 "\n",
               discard, rc, j.tid, tid_address, j.value);
    }
    return 0;
}
