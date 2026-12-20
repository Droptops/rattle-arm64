// SPDX-License-Identifier: Apache-2.0
// Shared anonymous word, zero user stack and no TLS accesses. W7 holds
// the remaining writer count. Children operate on [X6] and exit directly.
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
    ldr w7, count
create:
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
    sub w7, w7, #1
    cbnz w7, create
poll:
    ldar w0, [x6]
    cbnz w0, won
    mov x0, x6
    mov x1, #128
    svc #0
    b poll
map_failed:
    mov w0, #1
    b finish
clone_failed:
    mov w0, #2
    b finish
won:
    mov w0, #42
finish:
    mov x8, #94
    svc #0
child:
    mov w1, #1
    ldaddal w1, w0, [x6]
    mov x0, x6
    mov x1, #129
    mov x2, #1
    svc #0
    mov x0, #0
    mov x8, #93
    svc #0
count:
    .word WRITERS
.section .note.GNU-stack,"",%progbits
