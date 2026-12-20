/* SPDX-License-Identifier: Apache-2.0 */
#ifndef RATTLE_ARM64_RUNTIME_H
#define RATTLE_ARM64_RUNTIME_H

#include <stdint.h>

/* Linux/AArch64, native uint64_t words, little endian. Link with -pthread.
 * The generated program supplies the worker dispatcher.
 * Bad checked accesses or stale handles terminate with SIGTRAP. */
uint64_t rt_dispatch(uint64_t key, uint64_t arg);

/* Allocations are initially zero. A size of zero or allocation failure
 * returns null. Nonzero failed realloc leaves the original region live.
 * Alignments are powers of two, in bytes. Free/realloc require a base. */
uint64_t rt_alloc(uint64_t size, uint64_t align);
void rt_free(uint64_t ptr);
uint64_t rt_realloc(uint64_t ptr, uint64_t size, uint64_t align);
uint64_t rt_map_pages(uint64_t size);
void rt_unmap_pages(uint64_t ptr, uint64_t size);
uint64_t rt_remap_pages(uint64_t ptr, uint64_t size, uint64_t new_size);

/* Scalar widths are 1, 2, 4 or 8 bytes. Loads zero extend, stores truncate.
 * Aligned operations require the address to be a multiple of the width. */
uint64_t rt_load(uint64_t ptr, uint64_t bytes);
void rt_store(uint64_t ptr, uint64_t bytes, uint64_t value);
uint64_t rt_load_unaligned(uint64_t ptr, uint64_t bytes);
void rt_store_unaligned(uint64_t ptr, uint64_t bytes, uint64_t value);
void rt_copy(uint64_t dst, uint64_t src, uint64_t size);
void rt_copy_nonoverlapping(uint64_t dst, uint64_t src, uint64_t size);
void rt_fill(uint64_t dst, uint64_t byte, uint64_t size);
uint64_t rt_compare(uint64_t a, uint64_t b, uint64_t size);

/* All atomic operations are sequentially consistent. Updates, including
 * failed compare-exchange, return the old contents, zero extended. */
uint64_t rt_atomic_load(uint64_t ptr, uint64_t bytes);
void rt_atomic_store(uint64_t ptr, uint64_t bytes, uint64_t value);
uint64_t rt_atomic_exchange(uint64_t ptr, uint64_t bytes, uint64_t value);
uint64_t rt_atomic_cas(uint64_t ptr, uint64_t bytes, uint64_t expected, uint64_t desired);
uint64_t rt_atomic_fetch_add(uint64_t ptr, uint64_t bytes, uint64_t value);
uint64_t rt_atomic_fetch_sub(uint64_t ptr, uint64_t bytes, uint64_t value);
uint64_t rt_atomic_fetch_and(uint64_t ptr, uint64_t bytes, uint64_t value);
uint64_t rt_atomic_fetch_or(uint64_t ptr, uint64_t bytes, uint64_t value);
uint64_t rt_atomic_fetch_xor(uint64_t ptr, uint64_t bytes, uint64_t value);
void rt_fence(void);

/* Join once for each successful nonzero handle. Detached spawn returns a
 * Boolean and has no join handle. Futex waits may wake spuriously. */
uint64_t rt_spawn(uint64_t key, uint64_t arg);
uint64_t rt_join(uint64_t handle);
uint64_t rt_spawn_detached(uint64_t key, uint64_t arg, uint64_t stack_size);
void rt_wait(uint64_t ptr, uint64_t expected);
void rt_timed_wait(uint64_t ptr, uint64_t expected, uint64_t ns);
void rt_wake(uint64_t ptr, uint64_t count);

/* 64 independent, zero-initialized slots per thread. */
uint64_t rt_tls_get(uint64_t index);
void rt_tls_set(uint64_t index, uint64_t value);

/* Unsafe Linux interface. Use AArch64 syscall numbers and 0..6 arguments.
 * Error results are negative errno values encoded as uint64_t. The caller
 * must keep buffers live and in bounds, synchronize access and preserve the
 * runtime's address space, mapping permissions, and pthread invariants. */
uint64_t rt_syscall(uint64_t number, uint64_t argc, uint64_t a0, uint64_t a1,
                    uint64_t a2, uint64_t a3, uint64_t a4, uint64_t a5);

#endif
