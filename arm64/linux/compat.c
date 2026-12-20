/* SPDX-License-Identifier: Apache-2.0 */
/* Word ABI adapters for calls without an arm64 entry, plus two xattr
 * calls with seven logical operands. All structures are native arm64.
 * These helpers trust pointer arguments as a native C caller would. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/eventfd.h>
#include <sys/inotify.h>
#include <sys/select.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>
#include <utime.h>

typedef uint64_t word;
static word result(long value) {
    return value == -1 ? (word)-(long)errno : (word)value;
}
#define P(x) ((void *)(uintptr_t)(x))
#define ADAPT(name, args, expr) word compat_##name args { return result(expr); }
ADAPT(open, (word p, word f, word m), openat(AT_FDCWD, P(p), (int)f, (mode_t)m))
ADAPT(dup2, (word a, word b), dup2((int)a, (int)b))
ADAPT(stat, (word p, word s), fstatat(AT_FDCWD, P(p), P(s), 0))
ADAPT(lstat, (word p, word s), fstatat(AT_FDCWD, P(p), P(s), AT_SYMLINK_NOFOLLOW))
ADAPT(access, (word p, word m), faccessat(AT_FDCWD, P(p), (int)m, 0))
ADAPT(readlink, (word p, word b, word n), readlinkat(AT_FDCWD, P(p), P(b), n))
ADAPT(rename, (word a, word b), renameat(AT_FDCWD, P(a), AT_FDCWD, P(b)))
ADAPT(unlink, (word p), unlinkat(AT_FDCWD, P(p), 0))
ADAPT(mkdir, (word p, word m), mkdirat(AT_FDCWD, P(p), m))
ADAPT(rmdir, (word p), unlinkat(AT_FDCWD, P(p), AT_REMOVEDIR))
ADAPT(link, (word a, word b), linkat(AT_FDCWD, P(a), AT_FDCWD, P(b), 0))
ADAPT(symlink, (word a, word b), symlinkat(P(a), AT_FDCWD, P(b)))
ADAPT(mknod, (word p, word m, word d), mknodat(AT_FDCWD, P(p), m, d))
ADAPT(chmod, (word p, word m), fchmodat(AT_FDCWD, P(p), m, 0))
ADAPT(chown, (word p, word u, word g), fchownat(AT_FDCWD, P(p), u, g, 0))
ADAPT(lchown, (word p, word u, word g), fchownat(AT_FDCWD, P(p), u, g, AT_SYMLINK_NOFOLLOW))
ADAPT(utime, (word p, word t), utime(P(p), P(t)))
ADAPT(utimes, (word p, word t), utimes(P(p), P(t)))
ADAPT(futimesat, (word d, word p, word t), futimesat(d, P(p), P(t)))
ADAPT(pipe, (word p), pipe2(P(p), 0))
ADAPT(eventfd, (word v), eventfd(v, 0))
ADAPT(epoll_create, (word n), epoll_create((int)n))
ADAPT(inotify_init, (void), inotify_init1(0))
ADAPT(epoll_wait, (word d, word p, word n, word t), epoll_wait(d, P(p), (int)n, (int)t))
ADAPT(time, (word p), time(P(p)))
ADAPT(getpgrp, (void), getpgid(0))
ADAPT(poll, (word f, word n, word t), poll(P(f), n, (int)t))
ADAPT(select, (word n, word r, word w, word e, word t), select(n, P(r), P(w), P(e), P(t)))

/* getdents64 stores type before the name. The 64-bit legacy getdents
 * layout stores it in the last byte. Both have the same aligned length. */
word compat_getdents(word fd, word buf, word count) {
    long n = syscall(SYS_getdents64, fd, buf, count);
    if (n < 0) return result(n);
    unsigned char *p = P(buf);
    for (long i = 0; i < n;) {
        uint16_t size;
        if (n - i < 20) return (word)-EIO;
        memcpy(&size, p + i + 16, 2);
        if (size < 20 || size > n - i) return (word)-EIO;
        unsigned char type = p[i + 18];
        memmove(p + i + 18, p + i + 19, size - 19);
        p[i + size - 1] = type;
        i += size;
    }
    return n;
}

/* The running kernel is newer than libc. The driver obtains these two
 * numbers from its generated UAPI header, as for the assembly stubs. */
struct attribute { uint64_t value; uint32_t size, flags; };
_Static_assert(sizeof(struct attribute) == 16, "attribute layout");
#define ATTRIBUTE(name, number) \
    word compat_##name(word fd, word path, word flags, word key, \
                       word value, word size, word options) { \
        struct attribute a = { value, size, options }; \
        return result(syscall(number, fd, path, flags, key, &a, sizeof a)); \
    }
ATTRIBUTE(getxattrat, RATTLE_GETXATTRAT)
ATTRIBUTE(setxattrat, RATTLE_SETXATTRAT)
