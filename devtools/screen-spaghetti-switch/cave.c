// SPDX-License-Identifier: GPL-3.0-or-later
// Q2 tweaked 02.04 - the second switch "Spaghetti" on the Control page of the screen program (module
// screen-spaghetti-switch). Our own code; the numbers are addresses inside QIDI's 02.04 qidiclient.
// Built by build_cave.py into free space of the segment the module screen-program adds.
//
// Contract with Klipper: object "q2_spaghetti", status {"available": 0|1, "on": 0|1}; command
// TWEAKED_SPAGHETTI VALUE=0|1. available=0: the switch is off, grey and sends nothing.
// Second guard (noodle_muted): while the switch is off in a print (available=1, on=0) QIDI's screen neither shows the
// spaghetti window nor sends "PAUSE W=1", whatever the AI service reports. Unknown state: as QIDI does it.
typedef unsigned long u64;
typedef unsigned int u32;
typedef unsigned char u8;
typedef struct { char b[32]; } S32;
#include "icon.h"                  // made by build_cave.py: the tangled thread: on, off, unusable; 22x22 like the bulb
#define F(ret, addr, ...) ((ret (*)(__VA_ARGS__))(u64)(addr))

// LVGL, as linked into QIDI's program
#define ev_target(e)        F(void*, 0x701114, void*)(e)
#define has_state(o, s)     F(char, 0x705f80, void*, u32)(o, s)
#define add_state(o, s)     F(void, 0x705f10, void*, u32)(o, s)
#define clear_state(o, s)   F(void, 0x705f30, void*, u32)(o, s)
#define add_flag(o, f)      F(void, 0x705d44, void*, u32)(o, f)
#define clear_flag(o, f)    F(void, 0x705e40, void*, u32)(o, f)
#define add_event(o, cb, c, u) F(void, 0x7011e0, void*, void*, u32, void*)(o, cb, c, u)
#define ev_send(o, c, p)    F(void, 0x7010b0, void*, u32, void*)(o, c, p)
#define async_call(cb, u)   F(int, 0x722330, void*, void*)(cb, u)     // lv_async_call: run on the screen's own thread
#define btn_create(p)       F(void*, 0x72b290, void*)(p)
#define obj_create(p)       F(void*, 0x705d10, void*)(p)
#define label_create(p)     F(void*, 0x72feb0, void*)(p)
#define switch_create(p)    F(void*, 0x732840, void*)(p)
#define label_text(o, t)    F(void, 0x731160, void*, const char*)(o, t)
#define set_size(o, w, h)   F(void, 0x707610, void*, u32, u32)(o, w, h)
#define align(o, a, x, y)   F(void, 0x707b00, void*, u32, int, int)(o, a, x, y)
#define add_style(o, s, sel) F(void, 0x5b4230, void*, void*, u32)(o, s, sel)
#define st_radius(o, v, s)  F(void, 0x70f330, void*, int, u32)(o, v, s)
#define flex_flow(o, v)     F(void, 0x719004, void*, u32)(o, v)
#define flex_align(o, a, b, c) F(void, 0x719050, void*, u32, u32, u32)(o, a, b, c)
#define pad_a(o, v, s)      F(void, 0x70eb44, void*, int, u32)(o, v, s)
#define pad_b(o, v, s)      F(void, 0x70eb70, void*, int, u32)(o, v, s)
#define pad_c(o, v, s)      F(void, 0x70eaf4, void*, int, u32)(o, v, s)
#define pad_d(o, v, s)      F(void, 0x70eb20, void*, int, u32)(o, v, s)
#define st_font(o, f, s)    F(void, 0x70f280, void*, void*, u32)(o, f, s)
#define text_opa(o, v, s)      F(void, 0x70f254, void*, int, u32)(o, v, s)     // text opacity
#define img_create(p)       F(void*, 0x72eb70, void*)(p)
#define img_src(o, s)       F(void, 0x72eba4, void*, const void*)(o, s)
#define img_shift(o)        F(void, 0x70ea30, void*, int, u32)(o, -1, 0)       // the same call QIDI makes for the bulb
#define width(o)            F(int, 0x707de0, void*)(o)                        // lv_obj_get_width
#define label_theme(o)      F(void, 0x5b4370, void*)(o)
#define plain_theme(o)      F(void, 0x5b40f0, void*)(o)
#define st_bg(o, c, s)      F(void, 0x70ebe4, void*, u32, u32)(o, c, s)

#define CHECKED  0x01
#define DISABLED 0x80
#define EV_CLICKED 7
#define EV_VALUE_CHANGED 28
#define EV_DELETE 33
#define EV_SIZE_CHANGED 41

// both pills, as on ag1's mock-up
#define COMMON_W 131                       // at least; wider when one of the two words needs it
#define PADS     13                        // QIDI's 5 + 8
#define GAP_LIGHT 10                       // QIDI's space between "Lighting" and its switch
#define GAP_OURS  6
#define PILL_H   27

// lv_img_dsc_t: header (format 5 = true colour + alpha, width, height), size, pixels
typedef struct { u32 header, size; const u8 *data; } IMG;
static const IMG icon_blue = {5 | (ICON_W << 10) | (ICON_H << 21), sizeof icon_blue_px, icon_blue_px};
static const IMG icon_off  = {5 | (ICON_W << 10) | (ICON_H << 21), sizeof icon_off_px, icon_off_px};
static const IMG icon_faint = {5 | (ICON_W << 10) | (ICON_H << 21), sizeof icon_faint_px, icon_faint_px};
static const IMG icon_grey = {5 | (ICON_W << 10) | (ICON_H << 21), sizeof icon_grey_px, icon_grey_px};

// zero at start (memory without file bytes): no switch on screen, nothing known, not available
static volatile int g_available, g_on;
static void *g_switch, *g_label, *g_icon, *g_gap, *g_pill;
static void *g_light, *g_lightsw;          // QIDI's "Lighting" pill and its switch
#define HELD 96
static char g_held[HELD];                  // the spaghetti report that came while the switch was off ...
static volatile u64 g_held_len;            // ... and its length; 0: none held

// the same steps as QIDI's own sender of LED_oFF (0x65cfc0)
static __attribute__((noinline)) void send(const char *cmd) {
    struct { char *p; u64 len; char buf[16]; } s; s.p = s.buf;
    u64 n = 0; while (cmd[n]) n++;
    F(void, 0x658da0, void*, const char*, const char*)(&s, cmd, cmd + n);
    S32 json = F(S32, 0x5bcd84, void*)(&s);
    S32 addr = F(S32, 0x489dc0, void)();
    F(void, 0x5c7180, u64, void*, void*)(*(u64*)(0x7a2e000UL + 1200), &json, &addr);
    char *q; u64 *w;
    w = (u64*)&addr; q = (char*)w[0]; if (q != (char*)&addr + 16) F(void, 0x446f30, void*, u64)(q, w[2] + 1);
    w = (u64*)&json; q = (char*)w[0]; if (q != (char*)&json + 16) F(void, 0x446f30, void*, u64)(q, w[2] + 1);
    if (s.p != s.buf) F(void, 0x446f30, void*, u64)(s.p, *(u64*)s.buf + 1);
}

// the icon goes with the switch, as the bulb does: blue = on, grey = off, faint = cannot be used
static void show_icon(void) {
    img_src(g_icon, !g_available ? (g_on ? &icon_faint : &icon_grey) : has_state(g_switch, CHECKED) ? &icon_blue : &icon_off);
}

// screen thread: make the switch show what Klipper last said
static void apply(void) {
    void *sw = g_switch;
    if (!sw) return;
    if (g_on) add_state(sw, CHECKED); else clear_state(sw, CHECKED);
    if (g_available) {
        clear_state(sw, DISABLED);
        text_opa(g_label, -27, 0);                  // text opacity, as on "Lighting"
    } else {
        add_state(sw, DISABLED);
        text_opa(g_label, 130, 0);                  // greyed, still readable
    }
    show_icon();
}
static void apply_later(void *unused) { (void)unused; apply(); }

static void cb_switch(void *e) {
    void *sw = ev_target(e);
    if (!g_available) { if (g_on) add_state(sw, CHECKED); else clear_state(sw, CHECKED); return; }
    if (sw == g_switch) show_icon();
    send(has_state(sw, CHECKED) ? "TWEAKED_SPAGHETTI VALUE=1" : "TWEAKED_SPAGHETTI VALUE=0");
}
static void cb_pill(void *e) {             // a tap on the word works like a tap on the switch, as with "Lighting"
    void *pill = ev_target(e);
    void *sw = *(void**)((char*)pill + 0x20);
    if (!g_available) return;
    if (has_state(sw, CHECKED)) clear_state(sw, CHECKED); else add_state(sw, CHECKED);
    ev_send(sw, EV_VALUE_CHANGED, 0);
}
static void cb_gone(void *e) {             // the page was thrown away: forget the pointers
    if (ev_target(e) == g_switch) { g_switch = 0; g_label = 0; g_icon = 0; g_gap = 0; g_pill = 0; g_light = 0; }
}

// Both pills get the same width and their switches end in one column: the free room goes into the space before the
// switch. Runs on every size change of a pill or of its word (first layout, another language).
static void fit(void) {
    if (!g_pill || !g_light) return;
    u8 *spec = *(u8**)((char*)g_light + 0x10);              // lv_obj_t.spec_attr: children, their number
    if (!spec || *(u32*)(spec + 8) != 4) return;            // bulb, word, space, switch - anything else: leave alone
    void **kid = *(void***)spec;
    if (kid[3] != g_lightsw) return;
    int a = width(kid[0]), b = width(kid[1]), c = width(g_icon), d = width(g_label);
    if (a <= 1 || b <= 1 || c <= 1 || d <= 1) return;       // not laid out yet
    int light = PADS + a + b + GAP_LIGHT + width(kid[3]), ours = PADS + c + d + GAP_OURS + width(g_switch);
    int w = COMMON_W;
    if (light > w) w = light;
    if (ours > w) w = ours;
    set_size(kid[2], GAP_LIGHT + w - light, 1);
    set_size(g_gap, GAP_OURS + w - ours, 1);
    set_size(g_light, w, PILL_H);
    set_size(g_pill, w, PILL_H);
}
static void cb_fit(void *e) { (void)e; fit(); }

// replaces "add_event(light switch, ...)" while QIDI builds the Control page
void hook_page(void *lightsw, void *cb, u32 code, void *ud) {
    add_event(lightsw, cb, code, ud);               // the replaced call
    void *lightpill = *(void**)((char*)lightsw + 8);        // lv_obj_t.parent
    void *page = *(void**)((char*)lightpill + 8);
    void *b = btn_create(page);
    add_style(b, (void*)0x5a10cd0UL, 0);
    st_radius(b, 0x17, 0); flex_flow(b, 0); flex_align(b, 2, 2, 2);
    pad_a(b, 0, 0); pad_b(b, 0, 0); pad_c(b, 0, 0); pad_d(b, 0, 0); pad_b(b, 8, 0); pad_a(b, 5, 0);   // as "Lighting"
    // above "Lighting" (QIDI puts that one at bottom left, 69, -10): its word is long in some languages, beside it there is no room
    align(b, 4, 69, -42);
    set_size(b, 0x27d1, PILL_H);                    // width: as wide as its content, until fit() knows both
    void *icon = img_create(b);
    img_src(icon, &icon_grey);
    img_shift(icon);
    void *l = label_create(b);
    label_theme(l);
    label_text(l, "Spaghetti");
    st_font(l, (void*)0xd63a38UL, 0);
    text_opa(l, -27, 0);
    void *gap = obj_create(b); plain_theme(gap); set_size(gap, GAP_OURS, 1);
    void *sw = switch_create(b);
    set_size(sw, 0x16, 0xc);
    st_bg(sw, 0xff0084ff, 0x20001);
    clear_flag(sw, 2);
    *(void**)((char*)b + 0x20) = sw;
    add_event(b, (void*)cb_pill, EV_CLICKED, 0);
    add_event(sw, (void*)cb_switch, EV_VALUE_CHANGED, 0);
    add_event(sw, (void*)cb_gone, EV_DELETE, 0);
    g_switch = sw;
    g_label = l;
    g_icon = icon; g_gap = gap; g_pill = b; g_light = lightpill; g_lightsw = lightsw;
    add_event(b, (void*)cb_fit, EV_SIZE_CHANGED, 0);
    add_event(l, (void*)cb_fit, EV_SIZE_CHANGED, 0);
    add_event(lightpill, (void*)cb_fit, EV_SIZE_CHANGED, 0);
    u8 *spec = *(u8**)((char*)lightpill + 0x10);
    if (spec && *(u32*)(spec + 8) == 4) add_event((*(void***)spec)[1], (void*)cb_fit, EV_SIZE_CHANGED, 0);
    apply();
}

// ---- what Klipper says -------------------------------------------------------
// nlohmann::json: byte 0 the type (1 object, 4 boolean, 5 integer, 6 unsigned, 7 float), byte 8 the value; an object is
// a std::map: root node at +0x10, node: left +0x10, right +0x18, key (std::string) +0x20, value (json) +0x40.
static int is(const char *s, u64 len, const char *want) {
    u64 i = 0;
    for (; want[i]; i++) if (i >= len || s[i] != want[i]) return 0;
    return i == len;
}
static int truth(const u8 *v, int old) {
    if (v[0] == 4) return v[8] != 0;
    if (v[0] == 5 || v[0] == 6) return *(const u64*)(v + 8) != 0;
    if (v[0] == 7) return *(const double*)(v + 8) != 0.0;
    return old;
}
// -- the phone answers the AI alarm window (foreign object, spaghetti) ----------------------------------------------
// Klipper's field q2_spaghetti.tap is seq * 4 + 1 (Continue) or + 2 (Stop), a new number with every request. The first
// value the screen sees is only remembered (a screen or Klipper that starts must never act on an old request); a later,
// different one is acted on ONCE: on the screen thread the button of QIDI's error window is pressed with the same
// event a finger makes, so everything the finger does follows (hide, RESUME / its Stop action, acknowledge, remove the
// message). Only while that window is shown and its right-hand action is one of the two spaghetti / foreign "Continue"
// functions; any other window, or none, and nothing happens. The screen is not woken: no touch, no backlight.
#define POPUP        0x5a2a6b8UL     // QIDI's error window (built at 0x54ae60): [0] root, [9] left, [0xb] right button,
                                     // +0x70 / +0x78 the actions of the left / right button
#define HIDDEN       1
#define CONT_FOREIGN 0x6163f4UL      // "Continue" of the foreign-object window: RESUME, acknowledge, remove
#define CONT_NOODLE  0x616300UL      // the same for the spaghetti window
static volatile u64 g_tap_val;
static volatile int g_tap_known, g_tap_act;
static void tap_later(void *unused) {
    (void)unused;
    int act = g_tap_act;
    g_tap_act = 0;
    u64 *w = (u64*)POPUP;
    void *root = (void*)w[0];
    if (!root || (act != 1 && act != 2)) return;
    if (*(u32*)((char*)root + 0x30) & HIDDEN) return;                // no window on the screen
    if (w[0xf] != CONT_FOREIGN && w[0xf] != CONT_NOODLE) return;     // a window, but not an AI alarm
    void *button = (void*)(act == 1 ? w[0xb] : w[9]);
    if (button) ev_send(button, EV_CLICKED, 0);
}
static void tap_value(const u8 *v) {
    if (v[0] != 5 && v[0] != 6) return;
    u64 x = *(const u64*)(v + 8);
    int act = (int)(x & 3);
    if (g_tap_known && x != g_tap_val && (act == 1 || act == 2) && !g_tap_act) {
        g_tap_act = act;
        async_call((void*)tap_later, 0);                              // like QIDI's own light value
    }
    g_tap_val = x;
    g_tap_known = 1;
}
static void walk(const u8 *node, int depth) {
    if (!node || depth > 12) return;
    const char *k = *(char *const*)(node + 0x20);
    u64 len = *(const u64*)(node + 0x28);
    if (is(k, len, "available")) g_available = truth(node + 0x40, g_available);
    else if (is(k, len, "on")) g_on = truth(node + 0x40, g_on);
    else if (is(k, len, "tap")) tap_value(node + 0x40);
    walk(*(u8 *const*)(node + 0x10), depth + 1);
    walk(*(u8 *const*)(node + 0x18), depth + 1);
}
// -- the second guard: a spaghetti report while the switch is off --------------
static int held(const char *s, u64 len) {
    if (!g_held_len || len != g_held_len) return 0;
    for (u64 i = 0; i < len && i < HELD; i++) if (s[i] != g_held[i]) return 0;
    return 1;
}
// replaces the call "has the user muted spaghetti?" in the condition of QIDI's spaghetti window (0x609e70), which is
// asked when a report with status=1 arrives; true = no window and no "PAUSE W=1". An ignored report stays ignored when
// the switch is on again, until Klipper sends another text: the screen may be given the stored one once more.
int noodle_muted(void *screen_state, u32 bit) {
    int muted = F(int, 0x68c890, void*, u32)(screen_state, bit) & 0xff;     // the replaced call
    if (muted) return muted;
    const char *s = *(char *const*)((char*)screen_state + 1576);            // the stored report
    u64 len = *(const u64*)((char*)screen_state + 1584);
    if (!s || len < 6 || !is(s, 6, "noodle")) return 0;
    if (g_available && !g_on) {
        g_held_len = 0;
        for (u64 i = 0; i < len && i < HELD; i++) g_held[i] = s[i];
        g_held_len = len;
        return 1;
    }
    return held(s, len);
}
// another text in the report field: what was held is over, an equal one later is a new report
static void report(const u8 *node, int depth) {
    if (!node || depth > 12) return;
    const u8 *v = node + 0x40;
    if (is(*(char *const*)(node + 0x20), *(const u64*)(node + 0x28), "qdc_ai_error_code")) {
        if (v[0] != 3) return;                             // 3: a string, byte 8: std::string*
        const u64 *text = *(const u64 *const*)(v + 8);
        if (!held((const char*)text[0], text[1])) g_held_len = 0;
        return;
    }
    report(*(u8 *const*)(node + 0x10), depth + 1);
    report(*(u8 *const*)(node + 0x18), depth + 1);
}

// every object of a status report passes here (the network thread). Klipper sends only what changed.
const u8 *on_object(const u8 *value, const u64 *name) {
    if (is((const char*)name[0], name[1], "save_variables") && value[0] == 1)
        report(*(u8 *const*)(*(u8 *const*)(value + 8) + 0x10), 0);
    if (is((const char*)name[0], name[1], "q2_spaghetti") && value[0] == 1) {
        const u8 *map = *(u8 *const*)(value + 8);
        walk(*(u8 *const*)(map + 0x10), 0);
        async_call((void*)apply_later, 0);          // like QIDI's own light value: the screen thread draws
    }
    return value;
}
