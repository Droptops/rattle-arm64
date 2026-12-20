// SPDX-License-Identifier: Apache-2.0
// Linux/AArch64. Closed Heap.defs, one logical byte, one host page.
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
    tbnz x0, #63, refused
    mov w1, #7
    strb w1, [x0]
    ldrb w0, [x0]
    mov x8, #93
    svc #0
refused:
    mov w0, #1
    mov x8, #93
    svc #0
.section .note.GNU-stack,"",%progbits
