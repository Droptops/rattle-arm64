// SPDX-License-Identifier: Apache-2.0
// Linux/AArch64 pthread exercise. The gates vary scheduling only. The
// application protocol uses one anonymous page and a private futex.
#define _GNU_SOURCE
#include <errno.h>
#include <inttypes.h>
#include <linux/futex.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

enum { PAGE = 4096, MAX_TEST_WORKERS = 256 };
typedef _Atomic uint32_t Word;
_Static_assert(sizeof(Word) == 4 && _Alignof(Word) == 4, "Linux futex word");

typedef enum { FREE, CONTEND, STAGGER, SLEEP, MISMATCH } Schedule;
static const char *const schedules[] = {"free", "contend", "stagger", "sleep", "mismatch"};

struct group {
    Word *word;
    Schedule schedule;
    pthread_mutex_t lock;
    pthread_cond_t changed;
    unsigned ready;
    unsigned finished;
    bool open;
};

struct slot {
    struct group *group;
    pthread_t thread;
    uint32_t old;
    int woke;
};

static void require(bool ok, const char *why) {
    if (!ok) {
        fprintf(stderr, "FAILED %s\n", why);
        _Exit(80);
    }
}

static void check(int e, const char *what) {
    if (e != 0) {
        fprintf(stderr, "%s failed: %s\n", what, strerror(e));
        _Exit(81);
    }
}

static void await_count(struct group *g, const unsigned *count, unsigned target) {
    check(pthread_mutex_lock(&g->lock), "count lock");
    while (*count < target)
        check(pthread_cond_wait(&g->changed, &g->lock), "count wait");
    check(pthread_mutex_unlock(&g->lock), "count unlock");
}

static void release_workers(struct group *g) {
    check(pthread_mutex_lock(&g->lock), "release lock");
    g->open = true;
    check(pthread_cond_broadcast(&g->changed), "release");
    check(pthread_mutex_unlock(&g->lock), "release unlock");
}

static void *worker(void *data) {
    struct slot *s = data;
    struct group *g = s->group;
    if (g->schedule != FREE) {
        check(pthread_mutex_lock(&g->lock), "ready lock");
        ++g->ready;
        check(pthread_cond_broadcast(&g->changed), "announce ready");
        while (!g->open)
            check(pthread_cond_wait(&g->changed, &g->lock), "gate");
        check(pthread_mutex_unlock(&g->lock), "gate unlock");
        if (g->schedule == SLEEP) {
            struct timespec delay = {.tv_nsec = 5000000};
            while (nanosleep(&delay, &delay) < 0)
                require(errno == EINTR, "timed worker");
        }
    }

    s->old = atomic_fetch_add_explicit(g->word, 1u, memory_order_acq_rel);
    s->woke = (int)syscall(SYS_futex, g->word, FUTEX_WAKE_PRIVATE, 1, NULL, NULL, 0);
    require(s->woke == 0 || s->woke == 1, "private wake");

    if (g->schedule == STAGGER || g->schedule == MISMATCH) {
        check(pthread_mutex_lock(&g->lock), "finish lock");
        ++g->finished;
        check(pthread_cond_broadcast(&g->changed), "announce finish");
        check(pthread_mutex_unlock(&g->lock), "finish unlock");
    }
    return s;
}

static unsigned number(const char *s) {
    char *end = NULL;
    errno = 0;
    unsigned long n = strtoul(s, &end, 10);
    require(!errno && end != s && *end == '\0' && n <= MAX_TEST_WORKERS, "count out of range");
    return (unsigned)n;
}

int main(int argc, char **argv) {
    require(argc == 4, "expected COUNT MODE none|map|CREATE_INDEX");
    require(sysconf(_SC_PAGESIZE) == PAGE, "4 KiB pages");
    unsigned n = number(argv[1]);
    require(n > 0, "positive writer count required");
    Schedule mode = FREE;
    while (mode <= MISMATCH && strcmp(argv[2], schedules[mode])) ++mode;
    require(mode <= MISMATCH, "unknown mode");
    bool fail_map = !strcmp(argv[3], "map");
    unsigned fail_at = n;
    if (!fail_map && strcmp(argv[3], "none")) {
        fail_at = number(argv[3]);
        require(fail_at < n, "invalid refusal index");
    }

    Word *word;
    if (fail_map) {
        errno = ENOMEM;
        word = MAP_FAILED;
    } else {
        word = mmap(NULL, PAGE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    }
    if (word == MAP_FAILED) {
        printf("status=1 request=%u map_errno=%d made=0 joined=0 unmap=0\n", n, errno);
        return 1;
    }
    const uintptr_t address = (uintptr_t)word;
    require(address && address % PAGE == 0 && atomic_is_lock_free(word), "aligned lock-free word");
    uint32_t initial;
    memcpy(&initial, word, sizeof(initial));
    require(initial == 0, "anonymous page initially zero");
    atomic_init(word, initial);
    struct group g = {.word = word, .schedule = mode, .open = mode == STAGGER};
    check(pthread_mutex_init(&g.lock, NULL), "mutex init");
    check(pthread_cond_init(&g.changed, NULL), "cond init");
    struct slot slots[MAX_TEST_WORKERS];
    unsigned made = 0;
    int refused = 0;
    for (; made < n; ++made) {
        struct slot *s = &slots[made];
        s->group = &g;
        s->old = UINT32_MAX;
        s->woke = -1;
        // Inject a normal pthread_create failure before the chosen call.
        refused = made == fail_at ? EAGAIN : pthread_create(&s->thread, NULL, worker, s);
        if (refused) break;
        if (mode == STAGGER) await_count(&g, &g.finished, made + 1);
    }
    if (mode != FREE && mode != STAGGER) {
        await_count(&g, &g.ready, made);
        if (refused || mode != MISMATCH) release_workers(&g);
    }

    unsigned waits = 0, again = 0, intr = 0, blocked = 0;
    uint32_t observed = 0;
    if (!refused) {
        while ((observed = atomic_load_explicit(word, memory_order_acquire)) == 0) {
            if (mode == MISMATCH && !waits) {
                // Force a write after the load but before the kernel comparison.
                release_workers(&g);
                await_count(&g, &g.finished, 1);
            }
            ++waits;
            long result = syscall(SYS_futex, word, FUTEX_WAIT_PRIVATE, 0, NULL, NULL, 0);
            if (result == 0) ++blocked;
            else if (errno == EAGAIN) ++again;
            else if (errno == EINTR) ++intr;
            else require(false, "private wait");
        }
        require(observed <= n, "nonzero reading outside count");
        require(mode != MISMATCH || again > 0, "missing comparison race");
    }

    // Always finish and join the granted prefix before releasing the page.
    // A partial failure has priority over any earlier successful publication.
    unsigned joined = 0, wakes = 0;
    bool seen[MAX_TEST_WORKERS] = {false};
    for (; joined < made; ++joined) {
        void *ret = NULL;
        struct slot *s = &slots[joined];
        check(pthread_join(s->thread, &ret), "join");
        require(ret == s, "join identity");
        require(s->old < made && !seen[s->old], "duplicate or out-of-range fetch result");
        seen[s->old] = true;
        wakes += (unsigned)s->woke;
    }
    for (unsigned k = 0; k < joined; ++k) require(seen[k], "missing fetch result");
    uint32_t final = atomic_load_explicit(word, memory_order_acquire);
    require(made == joined && final == made && final <= n, "lost increment or join");
    require(wakes <= 1 && waits == again + intr + blocked, "futex accounting");
    check(pthread_cond_destroy(&g.changed), "cond destroy");
    check(pthread_mutex_destroy(&g.lock), "mutex destroy");
    require(munmap(word, PAGE) == 0, "unmap after all joins");
    int status = refused ? 2 : 42;
    printf("status=%d request=%u address=%#" PRIxPTR " create_errno=%d made=%u joined=%u "
           "old_distinct=%u final=%" PRIu32 " seen=%" PRIu32 " waits=%u blocked=%u "
           "eagain=%u eintr=%u woken=%u unmap=1\n",
           status, n, address, refused, made, joined, joined, final, observed, waits,
           blocked, again, intr, wakes);
    return status;
}
