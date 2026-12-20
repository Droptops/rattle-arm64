/* SPDX-License-Identifier: Apache-2.0 */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "runtime.h"

#include <errno.h>
#include <limits.h>
#include <linux/futex.h>
#include <pthread.h>
#include <signal.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#if !defined(__linux__) || !defined(__aarch64__) || __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error "This runtime requires little-endian AArch64 Linux"
#endif
_Static_assert(sizeof(void *) == 8 && sizeof(long) == 8, "AArch64 LP64 required");

typedef uint64_t word;

static _Noreturn void fault(void) {
    raise(SIGTRAP);
    _Exit(128 + SIGTRAP);
}

/* A checked operation keeps the registry locked until after the final
 * memory access. No concurrent checked free can invalidate the lookup.
 * A blocking futex waiter instead pins its allocation while the lock is
 * dropped. The mutex is never held across a join or an arbitrary syscall. */
static pthread_mutex_t mutex = PTHREAD_MUTEX_INITIALIZER;

static void lock(void) {
    if (pthread_mutex_lock(&mutex)) fault();
}

static void unlock(void) {
    if (pthread_mutex_unlock(&mutex)) fault();
}

struct region {
    word base, size, mapped, waiters;
    struct region *next;
};

static struct region *live;

static void *address(word ptr) {
    return (void *)(uintptr_t)ptr;
}

/* Numeric addresses alone cannot carry provenance. Do not issue an old
 * address again, even after munmap. Leave a gap after every region.
 * MAP_FIXED_NOREPLACE never clobbers an existing mapping. Older kernels
 * can ignore this flag, so also check the returned address. */
static word cursor = UINT64_C(1) << 32;
static const word ceiling = UINT64_C(1) << 48;
enum { PAGE = 4096 };

static word allocate(word size, word align) {
    if (!size || size >= ceiling || !align || align >= ceiling || (align & (align - 1)))
        return 0;
    if (sysconf(_SC_PAGESIZE) != PAGE) return 0;
    if (align < PAGE) align = PAGE;
    const word mapped = (size + PAGE - 1) & ~(word)(PAGE - 1);
    struct region *block = malloc(sizeof *block);
    if (!block) return 0;
    for (unsigned attempt = 0; attempt < 256; ++attempt) {
        const word base = (cursor + align - 1) & ~(align - 1);
        if (base + mapped + PAGE > ceiling) break;
        void *ptr = mmap(address(base), mapped, PROT_READ | PROT_WRITE,
                         MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
        if (ptr == MAP_FAILED) {
            if (errno != EEXIST) break;
            cursor = base + (UINT64_C(64) << 20);
            continue;
        }
        if (ptr != address(base)) {
            if (munmap(ptr, mapped)) fault();
            break;
        }
        cursor = base + mapped + PAGE;
        *block = (struct region){base, size, mapped, 0, live};
        live = block;
        return base;
    }
    free(block);
    return 0;
}

static struct region *checked(word ptr, word n) {
    for (struct region *b = live; b; b = b->next)
        if (ptr >= b->base && n <= b->size && ptr - b->base <= b->size - n)
            return b;
    fault();
}

static struct region *whole(word ptr) {
    struct region *b = checked(ptr, 1);
    if (b->base != ptr || b->waiters != 0) fault();
    return b;
}

static void release(struct region *block) {
    struct region **slot = &live;
    while (*slot && *slot != block) slot = &(*slot)->next;
    if (!*slot || munmap(address(block->base), block->mapped)) fault();
    *slot = block->next;
    free(block);
}

word rt_alloc(word size, word align) {
    lock();
    word ptr = allocate(size, align);
    unlock();
    return ptr;
}

void rt_free(word ptr) {
    if (!ptr) return;
    lock();
    release(whole(ptr));
    unlock();
}

static word resize(struct region *old, word size, word align) {
    word ptr = allocate(size, align);
    if (ptr) {
        memcpy(address(ptr), address(old->base), old->size < size ? old->size : size);
        release(old);
    }
    return ptr;
}

word rt_realloc(word ptr, word size, word align) {
    if (!ptr) return rt_alloc(size, align);
    if (!size) {
        rt_free(ptr);
        return 0;
    }
    lock();
    word replacement = resize(whole(ptr), size, align);
    unlock();
    return replacement;
}

word rt_map_pages(word size) {
    return rt_alloc(size, PAGE);
}

void rt_unmap_pages(word ptr, word size) {
    lock();
    struct region *old = whole(ptr);
    if (size != old->size) fault();
    release(old);
    unlock();
}

word rt_remap_pages(word ptr, word size, word new_size) {
    lock();
    struct region *old = whole(ptr);
    if (size != old->size) fault();
    word replacement = resize(old, new_size, PAGE);
    unlock();
    return replacement;
}

static struct region *scalar(word ptr, word n, bool aligned) {
    if ((n != 1 && n != 2 && n != 4 && n != 8) || (aligned && ptr % n)) fault();
    return checked(ptr, n);
}

static word read_scalar(word ptr, word n, bool aligned) {
    word value = 0;
    lock();
    scalar(ptr, n, aligned);
    memcpy(&value, address(ptr), n);
    unlock();
    return value;
}

static void write_scalar(word ptr, word n, word value, bool aligned) {
    lock();
    scalar(ptr, n, aligned);
    memcpy(address(ptr), &value, n);
    unlock();
}

word rt_load(word ptr, word n) { return read_scalar(ptr, n, true); }
word rt_load_unaligned(word ptr, word n) { return read_scalar(ptr, n, false); }
void rt_store(word ptr, word n, word v) { write_scalar(ptr, n, v, true); }
void rt_store_unaligned(word ptr, word n, word v) { write_scalar(ptr, n, v, false); }

void rt_copy(word dst, word src, word n) {
    if (!n) return;
    lock();
    checked(dst, n);
    checked(src, n);
    memmove(address(dst), address(src), n);
    unlock();
}

void rt_copy_nonoverlapping(word dst, word src, word n) {
    if ((dst >= src ? dst - src : src - dst) < n) fault();
    rt_copy(dst, src, n);
}

void rt_fill(word dst, word byte, word n) {
    if (!n) return;
    lock();
    checked(dst, n);
    memset(address(dst), (unsigned char)byte, n);
    unlock();
}

word rt_compare(word a, word b, word n) {
    if (!n) return 0;
    lock();
    checked(a, n);
    checked(b, n);
    int result = memcmp(address(a), address(b), n);
    unlock();
    return (word)((result > 0) - (result < 0));
}

/* Use real hardware atomics as well as the lifetime lock, including when
 * another user of the word is the Linux futex implementation. */
enum operation { LOAD, STORE, SWAP, CAS, ADD, SUB, AND, OR, XOR };

#define TYPED_ATOMIC(width, type)                                                  \
    case width: {                                                                  \
        type *p = address(ptr);                                                    \
        type a = (type)arg;                                                        \
        switch (op) {                                                              \
        case LOAD: result = __atomic_load_n(p, __ATOMIC_SEQ_CST); break;           \
        case STORE: __atomic_store_n(p, a, __ATOMIC_SEQ_CST); break;               \
        case SWAP: result = __atomic_exchange_n(p, a, __ATOMIC_SEQ_CST); break;    \
        case CAS:                                                                  \
            __atomic_compare_exchange_n(p, &a, (type)desired, false,               \
                                        __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST);       \
            result = a;                                                            \
            break;                                                                 \
        case ADD: result = __atomic_fetch_add(p, a, __ATOMIC_SEQ_CST); break;      \
        case SUB: result = __atomic_fetch_sub(p, a, __ATOMIC_SEQ_CST); break;      \
        case AND: result = __atomic_fetch_and(p, a, __ATOMIC_SEQ_CST); break;      \
        case OR: result = __atomic_fetch_or(p, a, __ATOMIC_SEQ_CST); break;        \
        case XOR: result = __atomic_fetch_xor(p, a, __ATOMIC_SEQ_CST); break;      \
        }                                                                          \
        break;                                                                     \
    }

static word atomic_op(enum operation op, word ptr, word n, word arg, word desired) {
    word result = 0;
    lock();
    scalar(ptr, n, true);
    switch (n) {
        TYPED_ATOMIC(1, uint8_t)
        TYPED_ATOMIC(2, uint16_t)
        TYPED_ATOMIC(4, uint32_t)
        TYPED_ATOMIC(8, uint64_t)
        default: fault();
    }
    unlock();
    return result;
}
#undef TYPED_ATOMIC

word rt_atomic_load(word p, word n) { return atomic_op(LOAD, p, n, 0, 0); }
void rt_atomic_store(word p, word n, word v) { atomic_op(STORE, p, n, v, 0); }
word rt_atomic_exchange(word p, word n, word v) { return atomic_op(SWAP, p, n, v, 0); }
word rt_atomic_cas(word p, word n, word old, word v) { return atomic_op(CAS, p, n, old, v); }
word rt_atomic_fetch_add(word p, word n, word v) { return atomic_op(ADD, p, n, v, 0); }
word rt_atomic_fetch_sub(word p, word n, word v) { return atomic_op(SUB, p, n, v, 0); }
word rt_atomic_fetch_and(word p, word n, word v) { return atomic_op(AND, p, n, v, 0); }
word rt_atomic_fetch_or(word p, word n, word v) { return atomic_op(OR, p, n, v, 0); }
word rt_atomic_fetch_xor(word p, word n, word v) { return atomic_op(XOR, p, n, v, 0); }
void rt_fence(void) { __atomic_thread_fence(__ATOMIC_SEQ_CST); }

static void wait_word(word ptr, word expected, const struct timespec *timeout) {
    lock();
    struct region *b = scalar(ptr, 4, true);
    ++b->waiters;
    unlock();
    long status = syscall(SYS_futex, address(ptr), FUTEX_WAIT_PRIVATE,
                          (uint32_t)expected, timeout, NULL, 0);
    int error = errno;
    lock();
    --b->waiters;
    unlock();
    if (status < 0 && error != EAGAIN && error != EINTR && error != ETIMEDOUT) fault();
}

void rt_wait(word ptr, word expected) {
    wait_word(ptr, expected, NULL);
}

void rt_timed_wait(word ptr, word expected, word ns) {
    struct timespec duration = {(time_t)(ns / 1000000000), (long)(ns % 1000000000)};
    wait_word(ptr, expected, &duration);
}

void rt_wake(word ptr, word count) {
    if ((ptr & 3) != 0) fault();
    /* A store can let a polling consumer free the flag before this wake.
     * Waking is by address alone. Retired addresses are never reissued. */
    if (count && syscall(SYS_futex, address(ptr), FUTEX_WAKE_PRIVATE,
                         count > INT_MAX ? INT_MAX : (int)count, NULL, NULL, 0) < 0
        && errno != EFAULT) fault();
}

static _Thread_local word tls[64];

word rt_tls_get(word index) {
    if (index >= 64) fault();
    return tls[index];
}

void rt_tls_set(word index, word value) {
    if (index >= 64) fault();
    tls[index] = value;
}

/* Handles are consumed under the lock. Concurrent duplicate joins cannot
 * reach pthread_join, and an expired handle never names a new worker. */
struct job {
    word key, arg, id, result;
    pthread_t thread;
    struct job *next;
};

static struct job *workers;
static word next_id = 1;

static void *worker(void *opaque) {
    struct job *job = opaque;
    job->result = rt_dispatch(job->key, job->arg);
    return NULL;
}

word rt_spawn(word key, word arg) {
    struct job *job = calloc(1, sizeof *job);
    if (!job) return 0;
    job->key = key;
    job->arg = arg;
    lock();
    if (!next_id || pthread_create(&job->thread, NULL, worker, job)) {
        unlock();
        free(job);
        return 0;
    }
    word id = next_id++;
    job->id = id;
    job->next = workers;
    workers = job;
    unlock();
    return id;
}

word rt_join(word handle) {
    lock();
    struct job **slot = &workers;
    while (*slot && (*slot)->id != handle) slot = &(*slot)->next;
    struct job *job = *slot;
    if (!job || pthread_equal(job->thread, pthread_self())) fault();
    *slot = job->next;
    unlock();
    if (pthread_join(job->thread, NULL)) fault();
    word result = job->result;
    free(job);
    return result;
}

static void *detached_worker(void *opaque) {
    struct job *job = opaque;
    word key = job->key, arg = job->arg;
    free(job);
    rt_dispatch(key, arg);
    return NULL;
}

word rt_spawn_detached(word key, word arg, word stack_size) {
    pthread_attr_t attr;
    if (pthread_attr_init(&attr)) return 0;
    struct job *job = malloc(sizeof *job);
    pthread_t tid;
    bool started = false;
    if (job && !pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED)
        && (!stack_size || !pthread_attr_setstacksize(&attr, stack_size))) {
        job->key = key;
        job->arg = arg;
        started = !pthread_create(&tid, &attr, detached_worker, job);
    }
    pthread_attr_destroy(&attr);
    if (!started) free(job);
    return started;
}

word rt_syscall(word number, word argc, word a0, word a1, word a2, word a3, word a4, word a5) {
    if (argc > 6) return (word)-EINVAL;
    word args[6] = {a0, a1, a2, a3, a4, a5};
    for (word i = argc; i < 6; ++i) args[i] = 0;
    long result = syscall((long)number, args[0], args[1], args[2], args[3], args[4], args[5]);
    return result == -1 ? (word)-(long)errno : (word)result;
}
