#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build native ABI probes in a private directory, using the real assembly stubs."""
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
import linux_abi as abi

HERE = Path(__file__).resolve().parent

# Bind logical names to independent Linux constants. The corresponding
# assertions check the driver's metadata, not contract enforcement in MIR.
FIXED = {
    "close_range_cloexec": {2: "CLOSE_RANGE_CLOEXEC"},
    "landlock_create_ruleset": {2: "0"},
    "epoll_ctl_add": {1: "EPOLL_CTL_ADD"},
    "epoll_ctl_del": {1: "EPOLL_CTL_DEL"},
    "epoll_ctl_mod": {1: "EPOLL_CTL_MOD"},
    "rt_sigprocmask_block": {0: "SIG_BLOCK"},
    "signalfd4": {0: "UINT32_MAX"},
    "accept4_no_address": {1: "0", 2: "0"},
    "recvfrom_no_address": {4: "0"},
    "kcmp_file": {2: "KCMP_FILE"},
    "syslog_read_all": {0: "SYSLOG_ACTION_READ_ALL"},
    "syslog_size_buffer": {0: "SYSLOG_ACTION_SIZE_BUFFER"},
    "quotactl_get_user": {0: "((uint64_t)Q_GETQUOTA << 8)"},
    "quotactl_fd_get_user": {1: "((uint64_t)Q_GETQUOTA << 8)"},
    "landlock_add_rule_path_beneath": {1: "LANDLOCK_RULE_PATH_BENEATH"},
    "landlock_add_rule_net_port": {1: "LANDLOCK_RULE_NET_PORT"},
    "semctl_rmid": {2: "IPC_RMID"}, "semctl_stat": {2: "IPC_STAT"},
    "semctl_getval": {2: "GETVAL"}, "semctl_setval": {2: "SETVAL"},
    "msgctl_rmid": {1: "IPC_RMID"}, "msgctl_stat": {1: "IPC_STAT"},
    "keyctl_get_keyring_id": {0: "KEYCTL_GET_KEYRING_ID"},
    "keyctl_read": {0: "KEYCTL_READ"},
    "ppoll": {3: "0"}, "pselect6": {5: "0"},
    "epoll_pwait": {4: "0"}, "epoll_pwait2": {4: "0"},
    "prlimit64": {0: "0", 2: "0"}, "getxattrat": {6: "0"},
}


def constants(name):
    stem, _, suffix = name.partition("_")
    if stem in ("ioctl", "fcntl", "prctl"):
        pos, prefix = {"ioctl": (1, ""), "fcntl": (1, "F_"), "prctl": (0, "PR_")}[stem]
        return {pos: prefix + suffix.upper()}
    if stem in ("setsockopt", "getsockopt"):
        if suffix.startswith("ip_"):
            return {1: "SOL_IP", 2: suffix.upper()}
        if suffix.startswith("ipv6_"):
            return {1: "SOL_IPV6", 2: suffix.upper()}
        if suffix in ("nodelay", "keepidle", "keepintvl", "keepcnt", "tcp_info",
                      "quickack", "user_timeout", "rto_max_ms", "rto_min_us"):
            return {1: "SOL_TCP", 2: "TCP_" + suffix.removeprefix("tcp_").upper()}
        return {1: "SOL_SOCKET", 2: "SO_" + suffix.upper()}
    return FIXED.get(name, {})


def signatures(calls):
    """Check argument registers against this running kernel's native prototypes."""
    text = (abi.KERNEL / "include/linux/syscalls.h").read_text()
    defs = {name: [] if args.strip() == "void" else args.split(",")
            for name, args in re.findall(r"asmlinkage long sys_(\w+)\(([^;]*?)\);", text, re.S)}
    # Rattle exposes a final memory-size or address witness on these calls.
    witnesses = {"name_to_handle_at", "lsm_get_self_attr", "statmount", "listmount",
                 "msgsnd", "msgrcv"}
    # Linux accepts more argument slots for the general call. These variants
    # supply zero in trailing positions, including pos_h for preadv/pwritev.
    padding = dict(epoll_ctl_del=1, recvfrom_no_address=1, getcpu=1, syslog_size_buffer=2,
                   semctl_rmid=1, semctl_getval=1, msgctl_rmid=1, keyctl_get_keyring_id=2,
                   keyctl_read=1, fcntl_getfd=1, fcntl_getfl=1, fcntl_getpipe_sz=1,
                   fcntl_get_seals=1, ppoll=1, epoll_pwait=1, epoll_pwait2=1,
                   prctl_get_dumpable=4, prctl_set_dumpable=3, prctl_get_name=3, prctl_set_name=3,
                   preadv=1, pwritev=1)
    total = 0
    for row in calls.values():
        if row.name in abi.PACKED:
            if row.arity != 7 or len(defs[row.kernel]) != 6 or row.narrow != 0x65:
                raise ValueError(f"Bad packed xattrat signature: {row}")
        if not row.direct:
            continue
        params = defs[row.kernel]
        expected = len(params) + int(row.name in witnesses) - padding.get(row.name, 0)
        if row.arity != expected:
            raise ValueError(f"Unexpected Linux argument count for {row.name}: {params}")
        for index, param in enumerate(params):
            if "*" in param and row.narrow & (1 << index):
                raise ValueError(f"Truncated pointer at {row.name} argument {index}")
        total += 1
    print(f"PASS kernel prototype checks for {total} direct bindings and two packed xattrat calls",
          flush=True)


def build(work):
    calls = abi.calls()
    signatures(calls)
    code = [".text"]
    header = [f"static unsigned char hits[{len(calls)}];"]
    for path, keys in (("linux/syslog.h", ("SYSLOG_ACTION_READ_ALL", "SYSLOG_ACTION_SIZE_BUFFER")),
                       ("uapi/linux/tcp.h", ("TCP_RTO_MIN_US", "TCP_RTO_MAX_MS"))):
        text = (abi.KERNEL / "include" / path).read_text()
        for key in keys:
            val = re.search(rf"^#define\s+{key}\s+(\d+)", text, re.M)[1]
            header += [f"#ifndef {key}", f"#define {key} {val}", "#endif"]
    options = [f"-DRATTLE_{name.upper()}={calls['sys_' + name].number}" for name in abi.PACKED]
    count = 0
    for i, (name, row) in enumerate(calls.items()):
        # Export labels only in this test object. Stubs are the same as in the driver.
        code += [".global " + name] + row.stub()
        args = ", ".join(f"word a{j}" for j in range(row.arity)) or "void"
        params = ", ".join(f"a{j}" for j in range(row.arity))
        header += [f'extern word binding{i}({args}) __asm__("{name}");',
                   f'static inline word {name}({args}) {{ hits[{i}] = 1; return binding{i}({params}); }}']
        if row.number is not None:
            header += [f"#ifdef SYS_{row.kernel}",
                       f'_Static_assert(SYS_{row.kernel} == {row.number}, "{name} syscall number");',
                       "#endif"]
        expected = constants(row.name)
        if set(dict(row.constants)) != set(expected):
            raise ValueError(f"Review scalar constraints on {name}: {row.constants}, {expected}")
        for index, value in row.constants:
            header.append(f'_Static_assert(({expected[index]}) == {value}ULL, "{name} operand {index}");')
            count += 1
    code += ['.section .note.GNU-stack,"",%progbits']
    header.append("static const char *const names[] = {" + ", ".join(f'"{k}"' for k in calls) + "};")
    header.append("static const unsigned char indirect[] = {" +
                  ", ".join(str(int(not c.direct)) for c in calls.values()) + "};")
    (work / "bindings.h").write_text("\n".join(header) + "\n")
    (work / "bindings.S").write_text("\n".join(code) + "\n")
    exe = work / "probe"
    subprocess.run(["gcc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror",
                    "-fPIE", "-pie", "-Wl,-z,noexecstack,-z,relro,-z,now", "-I", work,
                    *options, HERE / "adapters_test.c", HERE / "compat.c", work / "bindings.S",
                    "-o", exe], cwd=work, check=True, timeout=60)
    with exe.open("rb") as f:
        h = f.read(20)
    if h[:6] != b"\x7fELF\x02\x01" or h[18:] != b"\xb7\x00":
        raise ValueError("Expected a native AArch64 ELF")
    print(f"PASS compiled and linked {len(calls)} stubs, checked {count} fixed operands", flush=True)
    return exe


if __name__ == "__main__":
    if (platform.system(), platform.machine(), os.sysconf("SC_PAGE_SIZE")) != ("Linux", "aarch64", 4096):
        raise SystemExit("Requires AArch64 Linux with 4 KiB pages")
    os.umask(0o077)
    os.nice(10)
    with tempfile.TemporaryDirectory(prefix="rattle-arm-adapters-") as folder:
        root = Path(folder).resolve()
        binary = build(root)
        private = root / "files"
        private.mkdir()
        subprocess.run([binary], cwd=private, check=True, timeout=20)
