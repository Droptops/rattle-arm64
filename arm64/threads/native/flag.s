// SPDX-License-Identifier: Apache-2.0
// One private anonymous page, shared via CLONE_VM. Neither thread uses SP.
// AArch64 Linux, 4 KiB pages, FEAT_LSE. No libc, TLS, signal handlers or I/O.
.arch armv8.1-a+lse
.text
.global _start
_start:
    mov x0, #0
    mov x1, #4096
    mov x2, #3
    mov x3, #34
    mov x4, #-1
    mov x5, #0
    mov x8, #222
    svc #0
    tbnz x0, #63, map_failed
    mov x6, x0

    // Raw clone(0x50f00, 0, 0, 0, 0). Keep x2..x5 zero for FUTEX_WAIT.
    mov w0, #0x0f00
    movk w0, #5, lsl #16
    mov x1, #0
    mov x2, #0
    mov x3, #0
    mov x4, #0
    mov x8, #220
    svc #0
    tbnz x0, #63, clone_failed
    mov x8, #98
    cbz x0, child
poll:
    ldar w0, [x6]
    cbnz w0, finish
    mov x0, x6
    mov x1, #128
    svc #0
    b poll
map_failed:
    mov w0, #1
    b finish
clone_failed:
    mov w0, #2
finish:
    mov x8, #94
    svc #0

child:
    mov w1, #42
    ldaddal w1, w0, [x6]
    mov x0, x6
    mov x1, #129
    mov x2, #1
    svc #0
    mov x0, #0
    mov x8, #93
    svc #0
.section .note.GNU-stack,"",%progbits
