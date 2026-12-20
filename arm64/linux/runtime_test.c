/* SPDX-License-Identifier: Apache-2.0 */
/* Native, standalone. Build with:
 * gcc -std=gnu11 -O2 -Wall -Wextra -Werror -pthread runtime.c runtime_test.c -o runtime_test
 */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "runtime.h"
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

typedef uint64_t word;

#define CHECK(condition) do {                                                   \
    if (!(condition)) {                                                         \
        fprintf(stderr, "%s:%d: %s failed\n", __FILE__, __LINE__, #condition);   \
        exit(EXIT_FAILURE);                                                     \
    }                                                                           \
} while (0)

enum { INCREMENT = 1, WAITER, SIGNAL_DONE, ECHO, ITERATIONS = 10000, WORKERS = 4 };

word rt_dispatch(word key, word arg) {
    CHECK(rt_tls_get(0) == 0 && rt_tls_get(63) == 0);
    rt_tls_set(0, arg);
    rt_tls_set(63, key);
    if (key == INCREMENT) {
        for (unsigned i = 0; i < ITERATIONS; ++i) rt_atomic_fetch_add(arg, 8, 1);
        CHECK(rt_tls_get(0) == arg && rt_tls_get(63) == INCREMENT);
        return (word)syscall(SYS_gettid);
    }
    if (key == WAITER) {
        rt_atomic_store(arg + 4, 4, 1);
        rt_wake(arg + 4, 1);
        while (!rt_atomic_load(arg, 4)) rt_wait(arg, 0);
        return rt_load(arg + 8, 8);
    }
    if (key == SIGNAL_DONE) {
        rt_atomic_store(arg, 4, 1);
        rt_wake(arg, UINT64_MAX);
        return 0;
    }
    CHECK(key == ECHO);
    return arg;
}

static void bad_access(unsigned which) {
    word p = rt_alloc(12, 4);
    CHECK(p);
    switch (which) {
        case 0: rt_load(p + 12, 1); break;
        case 1: rt_store(p + 8, 8, 3); break;
        case 2: rt_atomic_load(p + 2, 4); break;
        case 3: rt_store(p, 3, 0); break;
        case 4: rt_load(0, 4); break;
        case 5: rt_free(p + 4); break;
        case 6: rt_free(p); rt_free(p); break;
        case 7: rt_free(p); CHECK(rt_alloc(12, 4)); rt_load(p, 1); break;
        case 8: CHECK(rt_realloc(p, 16, 4)); rt_store(p, 1, 8); break;
        case 9: rt_unmap_pages(p, 16); break;
        case 10: rt_copy_nonoverlapping(p, p + 1, 8); break;
        case 11: rt_copy(p, UINT64_MAX - 2, 4); break;
        case 12: rt_fill(p, 0, UINT64_MAX); break;
        case 13: rt_atomic_cas(p + 12, 4, 0, 1); break;
        case 14: rt_join(0); break;
        case 15: rt_tls_set(64, 5); break;
        case 16: rt_tls_get(UINT64_MAX); break;
        case 17: rt_load(p + 1, 2); break;
        case 18: rt_wait(p + 9, 1); break;
        case 19: {
            word h = rt_spawn(ECHO, 123);
            CHECK(h && rt_join(h) == 123);
            rt_join(h);
            break;
        }
        default: exit(EXIT_FAILURE);
    }
}

static void invalid_tests(void) {
    for (unsigned i = 0; i < 20; ++i) {
        pid_t pid = fork();
        CHECK(pid >= 0);
        if (!pid) {
            /* Also disable piped core handlers that ignore RLIMIT_CORE. */
            CHECK(prctl(PR_SET_DUMPABLE, 0L, 0L, 0L, 0L) == 0);
            alarm(3);
            bad_access(i);
            _Exit(0);
        }
        int status;
        CHECK(waitpid(pid, &status, 0) == pid);
        CHECK(WIFSIGNALED(status) && WTERMSIG(status) == SIGTRAP);
    }
    puts("PASS 20 invalid operations trapped, including stale addresses and duplicate joins");
}

static void memory_tests(void) {
    CHECK(!rt_alloc(0, 16) && !rt_alloc(1, 0) && !rt_alloc(8, 3));
    CHECK(!rt_alloc(UINT64_MAX, 16) && !rt_alloc(8, UINT64_C(1) << 63));
    rt_free(0);
    word p = rt_realloc(0, 4097, 65536);
    CHECK(p && p % 65536 == 0 && rt_load(p + 4096, 1) == 0);
    rt_store(p + 4096, 1, 0x1ff);
    CHECK(rt_load(p + 4096, 1) == 255);
    rt_store_unaligned(p + 1, 8, UINT64_C(0x8070605040302010));
    CHECK(rt_load_unaligned(p + 1, 8) == UINT64_C(0x8070605040302010));
    CHECK(rt_load(p + 2, 2) == 0x3020);
    CHECK(!rt_realloc(p, UINT64_MAX, 1));
    CHECK(rt_load(p + 1, 1) == 0x10);
    word q = rt_realloc(p, 8192, 8192);
    CHECK(q && q != p && !(q % 8192));
    CHECK(rt_load(q + 4096, 1) == 255 && rt_load(q + 4097, 1) == 0);
    rt_copy(q + 2, q + 1, 8);
    CHECK(rt_load(q + 2, 2) == 0x2010 && rt_load(q + 9, 1) == 0x80);
    rt_copy_nonoverlapping(q + 16, q + 2, 8);
    CHECK(rt_compare(q + 16, q + 2, 8) == 0);
    rt_fill(q + 16, 0, 8);
    CHECK(rt_compare(q + 16, q + 2, 8) == UINT64_MAX && rt_compare(q + 2, q + 16, 8) == 1);
    word r = rt_realloc(q, 8, 8);
    CHECK(r && rt_load(r + 2, 1) == 0x10);
    CHECK(!rt_realloc(r, 0, 8));
    unsigned char resident;
    CHECK(mincore((void *)(uintptr_t)r, 4096, &resident) == -1 && errno == ENOMEM);
    p = rt_map_pages(4096);
    CHECK(p && p % 4096 == 0);
    rt_store(p, 8, 42);
    CHECK(!rt_remap_pages(p, 4096, UINT64_MAX));
    q = rt_remap_pages(p, 4096, 8192);
    CHECK(q && rt_load(q, 8) == 42 && rt_load(q + 4096, 8) == 0);
    rt_unmap_pages(q, 8192);
    puts("PASS mmap, alignment, resize, failure retention, bulk operations and munmap");
}

static void atomic_tests(void) {
    word p = rt_alloc(16, 8);
    CHECK(p);
    for (word n = 1; n <= 8; n *= 2) {
        word mask = UINT64_MAX >> (64 - n * 8);
        rt_fill(p, 0xa5, 16);
        rt_atomic_store(p, n, UINT64_MAX);
        CHECK(rt_atomic_load(p, n) == mask);
        CHECK(rt_atomic_fetch_add(p, n, 1) == mask && !rt_atomic_load(p, n));
        CHECK(rt_atomic_fetch_sub(p, n, 1) == 0);
        CHECK(rt_atomic_exchange(p, n, 3) == mask);
        CHECK(rt_atomic_cas(p, n, 2, 9) == 3 && rt_atomic_load(p, n) == 3);
        CHECK(rt_atomic_cas(p, n, 3, 7) == 3 && rt_atomic_load(p, n) == 7);
        CHECK(rt_atomic_fetch_and(p, n, 5) == 7);
        CHECK(rt_atomic_fetch_or(p, n, 8) == 5);
        CHECK(rt_atomic_fetch_xor(p, n, 1) == 13);
        CHECK(rt_atomic_load(p, n) == 12 && rt_load(p + n, 1) == 0xa5);
    }
    rt_fence();
    rt_free(p);
    puts("PASS sequentially consistent atomic operations at 1, 2, 4 and 8 bytes");
}

static void thread_tests(void) {
    word p = rt_alloc(16, 8);
    CHECK(p);
    rt_tls_set(0, 900);
    rt_tls_set(63, 901);
    word handles[WORKERS];
    for (unsigned i = 0; i < WORKERS; ++i) {
        handles[i] = rt_spawn(INCREMENT, p);
        CHECK(handles[i]);
    }
    word main_tid = (word)syscall(SYS_gettid);
    for (unsigned i = 0; i < WORKERS; ++i) CHECK(rt_join(handles[i]) != main_tid);
    CHECK(rt_atomic_load(p, 8) == ITERATIONS * WORKERS);
    CHECK(rt_tls_get(0) == 900 && rt_tls_get(63) == 901);
    word echo = rt_spawn(ECHO, UINT64_MAX);
    CHECK(echo && rt_join(echo) == UINT64_MAX);

    rt_store(p, 8, 0);
    rt_timed_wait(p, 0, 1000000);
    rt_wait(p, 1); /* mismatch returns immediately */
    word h = rt_spawn(WAITER, p);
    CHECK(h);
    while (!rt_atomic_load(p + 4, 4)) rt_wait(p + 4, 0);
    rt_store(p + 8, 8, 42);
    rt_atomic_store(p, 4, 1);
    rt_wake(p, 1);
    CHECK(rt_join(h) == 42);

    rt_atomic_store(p, 4, 0);
    CHECK(rt_spawn_detached(SIGNAL_DONE, p, 1 << 20));
    while (!rt_atomic_load(p, 4)) rt_timed_wait(p, 0, 10000000);
    rt_free(p);
    puts("PASS four pthread workers, 40000 increments, TLS isolation, join, detached spawn and futex waits");
}

static void syscall_tests(void) {
    word p = rt_alloc(128, 8);
    CHECK(p);
    CHECK(rt_syscall(SYS_getpid, 0, 0, 0, 0, 0, 0, 0) == (word)getpid());
    CHECK(rt_syscall(SYS_close, 1, UINT64_MAX, 0, 0, 0, 0, 0) == (word)-EBADF);
    CHECK(rt_syscall(SYS_pipe2, 2, p, 0, 0, 0, 0, 0) == 0);
    word r = rt_load(p, 4), w = rt_load(p + 4, 4);
    rt_store(p + 8, 4, 0x64636261);
    CHECK(rt_syscall(SYS_write, 2, w, p + 8, 4, 0, 0, 0) == 0);
    CHECK(rt_syscall(SYS_write, 3, w, p + 8, 4, 0, 0, 0) == 4);
    CHECK(rt_syscall(SYS_read, 3, r, p + 16, 4, 0, 0, 0) == 4);
    CHECK(rt_load(p + 16, 4) == 0x64636261);
    CHECK(rt_syscall(SYS_close, 1, r, 0, 0, 0, 0, 0) == 0);
    CHECK(rt_syscall(SYS_close, 1, w, 0, 0, 0, 0, 0) == 0);
    CHECK(rt_syscall(SYS_rt_sigprocmask, 4, 0, 0, p + 24, 8, 0, 0) == 0);
    CHECK(rt_syscall(SYS_ppoll, 5, 0, 0, p + 32, 0, 8, 0) == 0);
    word mapping = rt_syscall(SYS_mmap, 6, 0, 4096, PROT_READ | PROT_WRITE,
                              MAP_PRIVATE | MAP_ANONYMOUS, UINT64_MAX, 0);
    CHECK(mapping && mapping < (word)-4095 && !(mapping % 4096));
    CHECK(rt_syscall(SYS_munmap, 2, mapping, 4096, 0, 0, 0, 0) == 0);
    CHECK(rt_syscall(SYS_getpid, 7, 0, 0, 0, 0, 0, 0) == (word)-EINVAL);
    rt_free(p);
    puts("PASS syscall arities 0 through 6, pipe roundtrip with mapped buffers and negative errno");
}

int main(void) {
    struct rlimit no_core = {0, 0};
    CHECK(setrlimit(RLIMIT_CORE, &no_core) == 0);
    alarm(20);
    invalid_tests();
    memory_tests();
    atomic_tests();
    syscall_tests();
    thread_tests();
    alarm(0);
    return 0;
}
