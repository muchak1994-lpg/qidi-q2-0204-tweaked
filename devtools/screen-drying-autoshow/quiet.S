/* SPDX-License-Identifier: GPL-3.0-or-later
   Q2 tweaked 02.04 - "quiet wake": tell Klipper "the screen is awake" (screen_state 1) without the backlight and without
   showing anything.  Placed at 0x8101c20 in .q2_queue_text (free), runs in QIDI's qidiclient 01.01.02.04.
   Addresses are those of QIDI's 02.04 program (checked by the build: the bytes they replace must match).        */

    .text
    .align 4
/* int quiet_gate(void)  - replaces "ldrb w0,[x19,#0x20c]" in ag1's wake callback (0x8101a84).
   returns nonzero when a REAL wake may run: asleep flag set, or the quiet state (flag 0, sleep layer visible). */
    .global quiet_gate
quiet_gate:
    adrp x1, APP_FLAGS
    add  x1, x1, :lo12:APP_FLAGS
    ldrb w0, [x1, #0x20c]
    cbnz w0, 1f                     /* asleep: yes                                                          */
    ldr  x1, [x1, #0x70]
    cbz  x1, 2f                     /* no layer yet (start-up): no                                          */
    ldr  w0, [x1, #0x30]            /* lv_obj flags                                                         */
    and  w0, w0, #1                 /* LV_OBJ_FLAG_HIDDEN                                                   */
    eor  w0, w0, #1                 /* layer shown while flag==0 = quiet                                    */
    ret
2:  mov  w0, #0
1:  ret

/* void quiet_cb(void*)  - lv_async_call target (GUI thread).
   asleep -> quiet: publish screen_state 1, restart the inactivity clock, clear the asleep flag. Backlight and layer untouched.
   already quiet -> only restart the clock.  really awake -> nothing. */
    .global quiet_cb
quiet_cb:
    stp  x29, x30, [sp, #-0x20]!
    mov  x29, sp
    str  x19, [sp, #0x10]
    adrp x19, APP_FLAGS
    add  x19, x19, :lo12:APP_FLAGS
    ldrb w0, [x19, #0x20c]
    cbnz w0, 3f
    ldr  x0, [x19, #0x70]
    cbz  x0, 9f
    ldr  w0, [x0, #0x30]
    tbnz w0, #0, 9f                 /* layer hidden = really awake: nothing                                 */
    mov  x0, #0
    bl   trig_act                   /* quiet already: keep-alive only                                       */
    b    9f
3:  adrp x0, UI_PAGE
    ldr  x0, [x0, #0x4a0]
    mov  w1, #1
    bl   set_state
    mov  x0, #0
    bl   trig_act
    strb wzr, [x19, #0x20c]
9:  ldr  x19, [sp, #0x10]
    ldp  x29, x30, [sp], #0x20
    ret

/* console hook - replaces "bl 0x8101b20" at 0x6afb8c.  x22 = the console line (std::string). */
    .global quiet_hook
quiet_hook:
    stp  x29, x30, [sp, #-0x20]!
    mov  x29, sp
    bl   autoshow_hk
    mov  x0, x22
    adrp x1, quiet_lit
    add  x1, x1, :lo12:quiet_lit
    mov  x2, #0
    bl   str_find
    cmn  x0, #1
    b.eq 1f
    adrp x0, quiet_cb
    add  x0, x0, :lo12:quiet_cb
    mov  x1, #0
    bl   async_call
1:  adrp x1, NEXT_LIT
    ldp  x29, x30, [sp], #0x20
    ret

quiet_lit:
    .asciz "q2_quiet_wake"
