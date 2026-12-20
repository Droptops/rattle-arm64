/* SPDX-License-Identifier: Apache-2.0 */
/* Invoked only by adapters.py in a newly created empty directory. */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/close_range.h>
#include <linux/fs.h>
#include <linux/kcmp.h>
#include <linux/keyctl.h>
#include <linux/landlock.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <signal.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/inotify.h>
#include <sys/ioctl.h>
#include <sys/prctl.h>
#include <sys/quota.h>
#include <sys/sem.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <sys/uio.h>
#include <sys/xattr.h>
#include <time.h>
#include <unistd.h>
#include <utime.h>

typedef uint64_t word;
#include "bindings.h"

#define PTR(p) ((word)(uintptr_t)(p))
#define CHECK(test) do {                                                       \
    if (!(test)) {                                                             \
        fprintf(stderr, "%s:%d: failed: %s\n", __FILE__, __LINE__, #test);   \
        exit(EXIT_FAILURE);                                                    \
    }                                                                          \
} while (0)
#define ERROR(expr, err) CHECK((expr) == (word)-(err))
_Static_assert(sizeof(struct stat) == 128 && offsetof(struct stat, st_size) == 48, "arm64 stat");
_Static_assert(sizeof(struct semid_ds) == 88, "arm64 semaphore status");
_Static_assert(sizeof(struct epoll_event) == 16 && offsetof(struct epoll_event, data) == 8, "epoll");
_Static_assert(sizeof(struct iovec) == 16 && sizeof(struct msghdr) == 56, "vector IO");
_Static_assert(sizeof(struct pollfd) == 8 && sizeof(struct timeval) == 16, "poll and select");
_Static_assert(O_DIRECTORY == 0x4000 && O_NOFOLLOW == 0x8000 && O_DIRECT == 0x10000, "arm64 flags");

static word descriptor(word fd) {
    CHECK(fd <= INT32_MAX);
    return fd;
}

static void report(void) {
    unsigned adapters = 0, direct = 0;
    for (unsigned i = 0; i < sizeof hits; ++i) {
        if (indirect[i] && !hits[i]) {
            fprintf(stderr, "Unexercised adapter: %s\n", names[i]);
            exit(EXIT_FAILURE);
        }
        if (indirect[i]) ++adapters;
        else if (hits[i]) ++direct;
    }
    CHECK(adapters == 31 && direct >= 20);
    printf("PASS exercised %u compatibility adapters and %u direct bindings\n", adapters, direct);
}

static void attrs(word dir) {
    const char key[] = "user.rattle.test";
    const unsigned char value[] = {0, 42, 128, 255, 13};
    unsigned char answer[32] = {0};
    ERROR(sys_getxattrat(dir, PTR("data"), 0, PTR(key), PTR(answer), sizeof answer, 0), ENODATA);
    CHECK(sys_setxattrat(dir, PTR("data"), 0, PTR(key), PTR(value), sizeof value, XATTR_CREATE) == 0);
    ERROR(sys_setxattrat(dir, PTR("data"), 0, PTR(key), PTR(value), sizeof value, XATTR_CREATE), EEXIST);
    ERROR(sys_getxattrat(dir, PTR("data"), 0, PTR(key), PTR(answer), sizeof value - 1, 0), ERANGE);
    CHECK(sys_getxattrat(dir, PTR("data"), 0, PTR(key), PTR(answer), sizeof answer, 0) == sizeof value);
    CHECK(!memcmp(answer, value, sizeof value));
    CHECK(sys_getxattr(PTR("local/data"), PTR(key), PTR(answer), sizeof answer) == sizeof value);
    CHECK(sys_removexattrat(dir, PTR("data"), 0, PTR(key)) == 0);
    puts("PASS packed getxattrat and setxattrat, binary data, options and negative errno");
}

static void vectors(word fd) {
    char payload[] = "abcdefgh", output[9] = {0};
    struct iovec v[2] = {{payload, 3}, {payload + 3, 5}};
    struct iovec dst[2] = {{output, 5}, {output + 5, 3}};
    CHECK(sys_pwritev(fd, PTR(v), 2, 0) == 8);
    CHECK(sys_preadv(fd, PTR(dst), 2, 0) == 8 && !strcmp(output, payload));
    CHECK(sys_preadv(fd, PTR(dst), 2, UINT64_C(1) << 32) == 0);
    CHECK(sys_pwritev2(fd, PTR(v), 2, 8, 0, 0) == 8);
    memset(output, 0, sizeof output);
    CHECK(sys_preadv2(fd, PTR(dst), 2, 8, 0, 0) == 8 && !strcmp(output, payload));
    CHECK(sys_lseek(fd, 0, SEEK_END) == 16);
    CHECK(sys_writev(fd, PTR(v), 2) == 8);
    CHECK(sys_lseek(fd, 16, SEEK_SET) == 16);
    memset(output, 0, sizeof output);
    CHECK(sys_readv(fd, PTR(dst), 2) == 8 && !strcmp(output, payload));
    CHECK(sys_pwrite64(fd, PTR(payload), 8, 0) == 8);
    CHECK(sys_pread64(fd, PTR(output), 8, 0) == 8 && !strcmp(output, payload));
    ERROR(sys_read(UINT32_MAX, PTR(output), 1), EBADF);
    puts("PASS vectored and positioned IO, including an offset above 32 bits");
}

static void directory(word dir) {
    unsigned char buf[4096], modern[4096];
    ERROR(sys_getdents(dir, PTR(buf), 8), EINVAL);
    CHECK(sys_lseek(dir, 0, SEEK_SET) == 0);
    word n = sys_getdents(dir, PTR(buf), sizeof buf);
    CHECK(n > 0 && n <= sizeof buf && sys_getdents(dir, PTR(buf), sizeof buf) == 0);
    CHECK(sys_lseek(dir, 0, SEEK_SET) == 0);
    CHECK(sys_getdents64(dir, PTR(modern), sizeof modern) == n);
    unsigned seen = 0;
    for (word i = 0; i < n;) {
        uint16_t size;
        CHECK(n - i >= 20 && !memcmp(buf + i, modern + i, 18));
        memcpy(&size, buf + i + 16, sizeof size);
        CHECK(size >= 20 && size % 8 == 0 && size <= n - i);
        const char *name = (const char *)buf + i + 18;
        CHECK(memchr(name, 0, size - 19));
        CHECK(!memcmp(name, modern + i + 19, strlen(name) + 1));
        CHECK(buf[i + size - 1] == modern[i + 18]);
        if (!strcmp(name, "data")) seen |= 1;
        if (!strcmp(name, "symlink")) seen |= 2;
        if (!strcmp(name, "another-name-longer-than-a-word")) seen |= 4;
        i += size;
    }
    CHECK(seen == 7);
    puts("PASS legacy getdents layout compared against native getdents64");
}

static void files(void) {
    /* Creation must succeed before touching anything under this path. */
    CHECK(sys_mkdir(PTR("local"), 0700) == 0);
    ERROR(sys_mkdir(PTR("local"), 0700), EEXIST);
    word dir = descriptor(sys_open(PTR("local"), O_DIRECTORY | O_RDONLY | O_CLOEXEC, 0));
    const char file[] = "local/data", link[] = "local/symlink";
    ERROR(sys_open(PTR(file), O_RDONLY, 0), ENOENT);
    word fd = descriptor(sys_openat(dir, PTR("data"), O_CREAT | O_RDWR | O_EXCL, 0600));
    struct stat stat1, stat2;
    vectors(fd);
    attrs(dir);
    CHECK(sys_access(PTR(file), F_OK) == 0);
    CHECK(sys_chmod(PTR(file), 0640) == 0);
    CHECK(sys_chown(PTR(file), UINT32_MAX, UINT32_MAX) == 0);
    CHECK(sys_stat(PTR(file), PTR(&stat1)) == 0 && S_ISREG(stat1.st_mode));
    CHECK((stat1.st_mode & 0777) == 0640 && stat1.st_size == 24);
    CHECK(sys_fstat(fd, PTR(&stat2)) == 0 && stat2.st_ino == stat1.st_ino);
    CHECK(sys_link(PTR(file), PTR("local/another-name-longer-than-a-word")) == 0);
    CHECK(sys_symlink(PTR("data"), PTR(link)) == 0);
    CHECK(sys_lchown(PTR(link), UINT32_MAX, UINT32_MAX) == 0);
    CHECK(sys_lstat(PTR(link), PTR(&stat2)) == 0 && S_ISLNK(stat2.st_mode));
    CHECK(sys_stat(PTR(link), PTR(&stat2)) == 0 && stat2.st_ino == stat1.st_ino);
    ERROR(sys_open(PTR(link), O_RDONLY | O_NOFOLLOW, 0), ELOOP);
    char target[8] = {0};
    CHECK(sys_readlink(PTR(link), PTR(target), sizeof target) == 4 && !strcmp(target, "data"));
    ERROR(sys_readlink(PTR(file), PTR(target), sizeof target), EINVAL);
    struct utimbuf stamp = {1700000000, 1700000001};
    struct timeval pair[2] = {{1700000002, 123000}, {1700000003, 987000}};
    CHECK(sys_utime(PTR(file), PTR(&stamp)) == 0);
    CHECK(sys_stat(PTR(file), PTR(&stat2)) == 0 && stat2.st_mtime == stamp.modtime);
    CHECK(sys_utimes(PTR(file), PTR(pair)) == 0);
    CHECK(sys_stat(PTR(file), PTR(&stat2)) == 0 && stat2.st_mtim.tv_nsec == 987000000);
    pair[1].tv_sec++;
    CHECK(sys_futimesat(dir, PTR("data"), PTR(pair)) == 0);
    CHECK(sys_newfstatat(dir, PTR("data"), PTR(&stat2), 0) == 0);
    CHECK(stat2.st_mtime == pair[1].tv_sec);
    CHECK(sys_mknod(PTR("local/fifo"), S_IFIFO | 0600, 0) == 0);
    CHECK(sys_stat(PTR("local/fifo"), PTR(&stat2)) == 0 && S_ISFIFO(stat2.st_mode));
    directory(dir);
    word dup = descriptor(sys_dup(fd));
    CHECK(sys_dup2(fd, dup) == dup && sys_dup2(fd, fd) == fd);
    ERROR(sys_dup2(UINT32_MAX, dup), EBADF);
    CHECK(sys_close_range_cloexec(dup, dup, CLOSE_RANGE_CLOEXEC) == 0);
    CHECK(sys_fcntl_getfd(dup, F_GETFD) == FD_CLOEXEC);
    CHECK(sys_close(dup) == 0 && sys_close(fd) == 0 && sys_close(dir) == 0);
    CHECK(sys_rename(PTR(file), PTR("local/done")) == 0);
    ERROR(sys_access(PTR(file), F_OK), ENOENT);
    ERROR(sys_rmdir(PTR("local")), ENOTEMPTY);
    CHECK(sys_unlink(PTR("local/done")) == 0);
    CHECK(sys_unlink(PTR("local/another-name-longer-than-a-word")) == 0);
    CHECK(sys_unlink(PTR(link)) == 0 && sys_unlink(PTR("local/fifo")) == 0);
    CHECK(sys_rmdir(PTR("local")) == 0);
    puts("PASS native file flags, stat, links, permissions, timestamps, descriptors and FIFO");
}

static void events(void) {
    int ends[2];
    CHECK(sys_pipe(PTR(ends)) == 0);
    const int r = ends[0], w = ends[1];
    CHECK(r >= 0 && r < FD_SETSIZE);
    struct pollfd pollset = {r, POLLIN, 0};
    CHECK(sys_poll(PTR(&pollset), 1, 0) == 0);
    ERROR(sys_epoll_create(0), EINVAL);
    word ep = descriptor(sys_epoll_create(1));
    struct epoll_event input = {.events = EPOLLIN, .data.u64 = UINT64_C(0x1020304050607080)};
    struct epoll_event output = {0};
    CHECK(sys_epoll_ctl_add(ep, EPOLL_CTL_ADD, r, PTR(&input)) == 0);
    CHECK(sys_epoll_wait(ep, PTR(&output), 1, 0) == 0);
    CHECK(sys_write(w, PTR("x"), 1) == 1);
    CHECK(sys_poll(PTR(&pollset), 1, 0) == 1 && (pollset.revents & POLLIN));
    struct timeval zero = {0};
    struct timespec now = {0};
    fd_set set;
    FD_ZERO(&set);
    FD_SET(r, &set);
    CHECK(sys_select(r + 1, PTR(&set), 0, 0, PTR(&zero)) == 1 && FD_ISSET(r, &set));
    CHECK(sys_pselect6(r + 1, PTR(&set), 0, 0, PTR(&now), 0) == 1);
    CHECK(sys_ppoll(PTR(&pollset), 1, PTR(&now), 0) == 1);
    CHECK(sys_epoll_wait(ep, PTR(&output), 1, 0) == 1);
    CHECK(output.data.u64 == input.data.u64 && (output.events & EPOLLIN));
    input.data.u64++;
    CHECK(sys_epoll_ctl_mod(ep, EPOLL_CTL_MOD, r, PTR(&input)) == 0);
    CHECK(sys_epoll_pwait(ep, PTR(&output), 1, 0, 0) == 1 && output.data.u64 == input.data.u64);
    CHECK(sys_epoll_pwait2(ep, PTR(&output), 1, PTR(&now), 0) == 1);
    CHECK(sys_epoll_ctl_del(ep, EPOLL_CTL_DEL, r) == 0);
    CHECK(sys_close(ep) == 0 && sys_close(r) == 0 && sys_close(w) == 0);
    word value = 0, event = descriptor(sys_eventfd(42));
    CHECK(sys_read(event, PTR(&value), sizeof value) == sizeof value && value == 42);
    CHECK(sys_close(event) == 0);
    word watch = descriptor(sys_inotify_init());
    word id = descriptor(sys_inotify_add_watch(watch, PTR("."), IN_CREATE));
    CHECK(sys_inotify_rm_watch(watch, id) == 0 && sys_close(watch) == 0);
    puts("PASS pipe, poll, select, epoll, eventfd, inotify and native event padding");
}

static void local_messages(void) {
    int pair[2];
    CHECK(sys_socketpair(AF_UNIX, SOCK_DGRAM, 0, PTR(pair)) == 0);
    int type = -1;
    socklen_t size = sizeof type;
    CHECK(sys_getsockopt_type(pair[0], SOL_SOCKET, SO_TYPE, PTR(&type), PTR(&size)) == 0);
    CHECK(type == SOCK_DGRAM && size == sizeof type);
    char send[] = "xy", receive[2] = {0};
    struct iovec iov = {send, 2};
    struct msghdr message = {.msg_iov = &iov, .msg_iovlen = 1};
    CHECK(sys_sendmsg(pair[0], PTR(&message), MSG_DONTWAIT) == 2);
    iov.iov_base = receive;
    CHECK(sys_recvmsg(pair[1], PTR(&message), MSG_DONTWAIT) == 2);
    CHECK(!memcmp(receive, send, 2));
    ERROR(sys_recvmsg(pair[1], PTR(&message), MSG_DONTWAIT), EAGAIN);
    CHECK(sys_sendto(pair[0], PTR(send), 2, MSG_DONTWAIT, 0, 0) == 2);
    memset(receive, 0, sizeof receive);
    CHECK(sys_recvfrom_no_address(pair[1], PTR(receive), 2, MSG_DONTWAIT, 0) == 2);
    CHECK(!memcmp(receive, send, 2));
    CHECK(sys_close(pair[0]) == 0 && sys_close(pair[1]) == 0);
    puts("PASS process-local UNIX socketpair, native msghdr, getsockopt and EAGAIN");
}

int main(void) {
    CHECK(prctl(PR_SET_DUMPABLE, 0L, 0L, 0L, 0L) == 0);
    alarm(10);
    printf("arm64 sizeof stat=%zu epoll_event=%zu iovec=%zu msghdr=%zu\n",
           sizeof(struct stat), sizeof(struct epoll_event), sizeof(struct iovec), sizeof(struct msghdr));
    printf("arm64 sizeof semid_ds=%zu O_DIRECTORY=%#x O_NOFOLLOW=%#x O_DIRECT=%#x\n",
           sizeof(struct semid_ds), O_DIRECTORY, O_NOFOLLOW, O_DIRECT);
    CHECK(sys_getpid() == (word)getpid() && sys_gettid() == (word)gettid());
    CHECK(sys_getuid() == (word)getuid() && sys_getgid() == (word)getgid());
    CHECK(sys_getpgrp() == (word)getpgrp());
    time_t stamp = 0;
    word t = sys_time(PTR(&stamp));
    CHECK(t > 0 && t < INT64_MAX && t == (word)stamp);
    struct timespec now;
    CHECK(sys_clock_gettime(CLOCK_MONOTONIC, PTR(&now)) == 0 && now.tv_sec > 0);
    files();
    events();
    local_messages();
    report();
    return 0;
}
