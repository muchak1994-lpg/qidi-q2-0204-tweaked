/* SPDX-License-Identifier: GPL-3.0-or-later
   Q2 tweaked 02.04 - replaces one call in QIDI's status router: "value of the current object" (0x619420).
   x19 holds the object's name (std::string*) there; the value goes back to QIDI unchanged. */
    .text
    .global value_stub
value_stub:
    stp  x29, x30, [sp, #-16]!
    mov  x29, sp
    movz x9, #0x9420
    movk x9, #0x0061, lsl #16
    blr  x9
    mov  x1, x19
    bl   on_object
    ldp  x29, x30, [sp], #16
    ret
