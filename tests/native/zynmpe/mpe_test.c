/* zynmpe's unit tests (tests/native/zynmpe/test_zynmpe.py builds and runs them, plain and under ASan + UBSan):
 * mpe_zones (set, modes, MCM learning and overlaps, RPN 0, marks), mpe_decode (ids and stand-ins, expression, master
 * values and their replay, the pass rules, MPE_DEC_NOTES' notes and sustain), mpe_alloc (steal order, ids, ends),
 * mpe_encode (the setup, notes and choke, bend scaling, the upper zone), mpe_ump (NOTE_EXPR <-> the note rings' UMP
 * expression records). Prints "ok N" and exits 0, else each failed check. */

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "mpe_alloc.h"
#include "mpe_decode.h"
#include "mpe_encode.h"
#include "mpe_ump.h"
#include "mpe_zones.h"

static int checks, failed;

#define CHECK(cond)                                                                    \
    do {                                                                               \
        ++checks;                                                                      \
        if (!(cond)) {                                                                 \
            ++failed;                                                                  \
            fprintf(stderr, "FAIL %s:%d %s: %s\n", __FILE__, __LINE__, __func__, #cond); \
        }                                                                              \
    } while (0)
#define NEAR(a, b) (fabs((a) - (b)) < 1e-9)

/* (the kind; the change bits: test_zones_changes) */
static void cc(mpe_zones* z, uint8_t ch, uint8_t num, uint8_t val, int expect) {
    CHECK(MPE_CC_KIND(mpe_zones_cc(z, ch, num, val)) == expect);
}

static void mcm(mpe_zones* z, uint8_t ch, uint8_t members) {
    cc(z, ch, 101, 0, MPE_CC_RPN);
    cc(z, ch, 100, 6, MPE_CC_RPN);
    cc(z, ch, 6, members, MPE_CC_MCM);
}

/* ---- mpe_zones ---- */

static void test_zones_set_and_modes(void) {
    mpe_zones z;
    mpe_zones_init(&z, 2.0, 48.0);
    CHECK(z.zones == 0 && mpe_zones_get(&z) == 0);
    for (int c = 0; c < 16; ++c)
        CHECK(mpe_zones_role(&z, (uint8_t)c) == MPE_ROLE_PLAIN && NEAR(z.bend_range[c], 2.0));
    mpe_zones_set(&z, 15, 0);
    CHECK(z.zones == MPE_ZONE_LOWER && mpe_zones_get(&z) == 15);
    CHECK(mpe_zones_role(&z, 0) == MPE_ROLE_MASTER && NEAR(z.bend_range[0], 2.0));
    for (int c = 1; c < 16; ++c)
        CHECK(mpe_zones_role(&z, (uint8_t)c) == MPE_ROLE_MEMBER && NEAR(z.bend_range[c], 48.0));
    /* the upper zone of 15: members 15..1 (channels 14..0), its master 16 */
    mpe_zones_set_mode(&z, MPE_MODE_UPPER);
    CHECK(z.zones == MPE_ZONE_UPPER && mpe_zones_get(&z) == 15 << 8);
    CHECK(mpe_zones_role(&z, 15) == MPE_ROLE_MASTER);
    for (int c = 0; c < 15; ++c)
        CHECK(mpe_zones_role(&z, (uint8_t)c) == MPE_ROLE_MEMBER && mpe_zones_zone_of(&z, (uint8_t)c) == (c ? 1 : 0));
    mpe_zones_set_mode(&z, MPE_MODE_BOTH);
    CHECK(z.zones == MPE_ZONE_BOTH && z.lower_members == 7 && z.upper_members == 7);
    CHECK(mpe_zones_role(&z, 0) == MPE_ROLE_MASTER && mpe_zones_role(&z, 15) == MPE_ROLE_MASTER);
    CHECK(mpe_zones_role(&z, 7) == MPE_ROLE_MEMBER && mpe_zones_zone_of(&z, 7) == 0);
    CHECK(mpe_zones_role(&z, 8) == MPE_ROLE_MEMBER && mpe_zones_zone_of(&z, 8) == 1);
    CHECK(mpe_zones_zone_of(&z, 15) == 1 && mpe_zones_zone_of(&z, 0) == 0);
    /* both again: the zones as they are */
    z.lower_members = 3;
    z.upper_members = 11;
    mpe_zones_set_mode(&z, MPE_MODE_BOTH);
    CHECK(z.lower_members == 3 && z.upper_members == 11);
    CHECK(mpe_zones_role(&z, 4) == MPE_ROLE_MEMBER && mpe_zones_zone_of(&z, 4) == 1);
    mpe_zones_set_mode(&z, MPE_MODE_PLAIN);
    CHECK(z.zones == 0 && !mpe_zones_in_zone(&z, 0) && !mpe_zones_in_zone(&z, 15));
    /* the ranges apply at the next change */
    mpe_zones_set_ranges(&z, 12.0, 24.0);
    CHECK(NEAR(z.bend_range[3], 2.0));
    mpe_zones_set(&z, 4, 0);
    CHECK(NEAR(z.bend_range[3], 24.0) && NEAR(z.bend_range[0], 12.0) && NEAR(z.bend_range[5], 12.0));
}

static void test_zones_mcm_learning_and_overlaps(void) {
    /* zyncoder's test_an_auto_mpe_device_learns_its_zones_from_its_mcm, on the zones alone */
    mpe_zones z;
    mpe_zones_init(&z, 2.0, 48.0);
    mpe_zones_set(&z, 15, 0);
    z.learn = 1;
    mcm(&z, 15, 15);
    CHECK(mpe_zones_get(&z) == (0 | 15 << 8));      /* an upper zone of 15: the lower one gives way */
    mcm(&z, 0, 7);
    CHECK(mpe_zones_get(&z) == (7 | 7 << 8));       /* both zones: 7 + 7 */
    mcm(&z, 15, 0);
    CHECK(mpe_zones_get(&z) == 7 && z.zones == MPE_ZONE_LOWER);   /* the upper zone ended */
    mcm(&z, 15, 10);
    CHECK(mpe_zones_get(&z) == (4 | 10 << 8));      /* 4 + 10 */
    CHECK(mpe_zones_mcm(&z, 0, 3) == 1 && mpe_zones_get(&z) == (3 | 10 << 8));  /* no overlap: the upper stays */
    CHECK(mpe_zones_mcm(&z, 0, 3) == 0);
    CHECK(mpe_zones_mcm(&z, 0, 99) == 1 && mpe_zones_get(&z) == 15 << 0);      /* more than 15: 15; upper gone */
    z.learn = 0;
    mcm(&z, 15, 15);
    CHECK(mpe_zones_get(&z) == 15);                 /* not learning: the zones as set */
    /* an MCM on another channel isn't one (but it is its data entry) */
    z.learn = 1;
    mcm(&z, 5, 2);
    CHECK(mpe_zones_get(&z) == 15);
    /* an NRPN deselects: its data entry isn't an MCM */
    cc(&z, 0, 101, 0, MPE_CC_RPN);
    cc(&z, 0, 100, 6, MPE_CC_RPN);
    cc(&z, 0, 99, 0, MPE_CC_RPN);
    cc(&z, 0, 6, 3, MPE_CC_RPN);
    CHECK(mpe_zones_get(&z) == 15);
    cc(&z, 0, 7, 100, MPE_CC_OTHER);
}

static void rpn0(mpe_zones* z, uint8_t ch, uint8_t semis) {
    cc(z, ch, 101, 0, MPE_CC_RPN);
    cc(z, ch, 100, 0, MPE_CC_RPN);
    cc(z, ch, 6, semis, MPE_CC_RPN);
}

static void test_zones_rpn0_bend_range(void) {
    mpe_zones z;
    mpe_zones_init(&z, 2.0, 48.0);
    mpe_zones_set(&z, 15, 0);
    /* a member's RPN 0: every member channel of its zone (MPE 1.0 §2.4), not the master */
    rpn0(&z, 3, 24);
    for (int c = 1; c < 16; ++c)
        CHECK(NEAR(z.bend_range[c], 24.0));
    CHECK(NEAR(z.bend_range[0], 2.0));
    cc(&z, 3, 38, 50, MPE_CC_RPN);
    CHECK(NEAR(z.bend_range[3], 24.5) && NEAR(z.bend_range[15], 24.5) && NEAR(z.bend_range[1], 24.5));
    cc(&z, 9, 101, 0, MPE_CC_RPN);
    cc(&z, 9, 100, 0, MPE_CC_RPN);
    cc(&z, 9, 38, 25, MPE_CC_RPN);
    CHECK(NEAR(z.bend_range[3], 24.25) && NEAR(z.bend_range[9], 24.25) && NEAR(z.bend_range[0], 2.0));
    /* the master's: its own */
    rpn0(&z, 0, 7);
    CHECK(NEAR(z.bend_range[0], 7.0) && NEAR(z.bend_range[1], 24.25));
    /* the zones change: the ranges as set */
    z.learn = 1;
    mcm(&z, 0, 14);
    CHECK(NEAR(z.bend_range[3], 48.0) && NEAR(z.bend_range[0], 2.0) && NEAR(z.bend_range[15], 2.0));
    /* both zones: a member's RPN 0 is its zone's only; the upper master's its own */
    mpe_zones_set(&z, 5, 9);
    rpn0(&z, 2, 12);
    for (int c = 1; c <= 5; ++c)
        CHECK(NEAR(z.bend_range[c], 12.0));
    for (int c = 6; c < 15; ++c)
        CHECK(NEAR(z.bend_range[c], 48.0));
    rpn0(&z, 14, 36);
    CHECK(NEAR(z.bend_range[6], 36.0) && NEAR(z.bend_range[14], 36.0) && NEAR(z.bend_range[5], 12.0));
    CHECK(NEAR(z.bend_range[15], 2.0) && NEAR(z.bend_range[0], 2.0));
    rpn0(&z, 15, 3);
    CHECK(NEAR(z.bend_range[15], 3.0) && NEAR(z.bend_range[14], 36.0) && NEAR(z.bend_range[0], 2.0));
    /* a plain channel's: its own */
    mpe_zones_set(&z, 4, 0);
    rpn0(&z, 9, 5);
    CHECK(NEAR(z.bend_range[9], 5.0) && NEAR(z.bend_range[10], 2.0) && NEAR(z.bend_range[3], 48.0));
}

/* mpe_zones_cc's change bits: ZONES on an MCM that changes the zones, RANGE on a data entry that changes a range */
static void test_zones_changes(void) {
    mpe_zones z;
    mpe_zones_init(&z, 2.0, 48.0);
    z.learn = 1;
    CHECK(mpe_zones_cc(&z, 0, 101, 0) == MPE_CC_RPN && mpe_zones_cc(&z, 0, 100, 6) == MPE_CC_RPN);
    CHECK(mpe_zones_cc(&z, 0, 6, 15) == (MPE_CC_MCM | MPE_CC_ZONES | MPE_CC_RANGE));
    CHECK(mpe_zones_cc(&z, 0, 6, 15) == MPE_CC_MCM);                /* the same zones and ranges */
    CHECK(mpe_zones_cc(&z, 15, 101, 0) == MPE_CC_RPN && mpe_zones_cc(&z, 15, 100, 6) == MPE_CC_RPN);
    CHECK(mpe_zones_cc(&z, 15, 6, 4) == (MPE_CC_MCM | MPE_CC_ZONES | MPE_CC_RANGE));   /* 11 + 4: 12..15 masters */
    /* an MCM that keeps the zones but resets a range RPN 0 set */
    rpn0(&z, 2, 24);
    CHECK(mpe_zones_cc(&z, 0, 101, 0) == MPE_CC_RPN && mpe_zones_cc(&z, 0, 100, 6) == MPE_CC_RPN);
    CHECK(mpe_zones_cc(&z, 0, 6, 10) == (MPE_CC_MCM | MPE_CC_RANGE));
    /* not learning, or on another channel: no change */
    z.learn = 0;
    CHECK(mpe_zones_cc(&z, 0, 6, 3) == MPE_CC_MCM && z.lower_members == 10);
    z.learn = 1;
    CHECK(mpe_zones_cc(&z, 4, 101, 0) == MPE_CC_RPN && mpe_zones_cc(&z, 4, 100, 6) == MPE_CC_RPN);
    CHECK(mpe_zones_cc(&z, 4, 6, 3) == MPE_CC_MCM);
    /* RPN 0: a change, then the same again none; its cents */
    CHECK(mpe_zones_cc(&z, 3, 101, 0) == MPE_CC_RPN && mpe_zones_cc(&z, 3, 100, 0) == MPE_CC_RPN);
    CHECK(mpe_zones_cc(&z, 3, 6, 24) == (MPE_CC_RPN | MPE_CC_RANGE));
    CHECK(mpe_zones_cc(&z, 3, 6, 24) == MPE_CC_RPN);
    CHECK(mpe_zones_cc(&z, 5, 101, 0) == MPE_CC_RPN && mpe_zones_cc(&z, 5, 100, 0) == MPE_CC_RPN);
    CHECK(mpe_zones_cc(&z, 5, 6, 24) == MPE_CC_RPN);                /* (the zone's members have it already) */
    CHECK(mpe_zones_cc(&z, 3, 38, 50) == (MPE_CC_RPN | MPE_CC_RANGE));
    /* other RPN traffic and other CCs: none */
    CHECK(mpe_zones_cc(&z, 3, 101, 0) == MPE_CC_RPN && mpe_zones_cc(&z, 3, 100, 1) == MPE_CC_RPN);
    CHECK(mpe_zones_cc(&z, 3, 6, 64) == MPE_CC_RPN);
    CHECK(mpe_zones_cc(&z, 3, 7, 100) == MPE_CC_OTHER);
}

static void test_zones_marks(void) {
    mpe_zones z;
    mpe_zones_init(&z, 2.0, 48.0);
    mpe_zones_mark(&z, 15, 1);
    CHECK(z.zones == MPE_ZONE_UPPER && z.upper_members == 15 && mpe_zones_role(&z, 15) == MPE_ROLE_MASTER);
    /* the lower zone's master while the upper has 15: no members left for it (not 14 - 15) */
    mpe_zones_mark(&z, 0, 1);
    CHECK(z.zones == MPE_ZONE_BOTH && z.lower_members == 0 && mpe_zones_role(&z, 0) == MPE_ROLE_MASTER);
    CHECK(mpe_zones_role(&z, 1) == MPE_ROLE_MEMBER && mpe_zones_zone_of(&z, 1) == 1);
    mpe_zones_init(&z, 2.0, 48.0);
    mpe_zones_set(&z, 0, 5);
    mpe_zones_mark(&z, 0, 1);
    CHECK(z.zones == MPE_ZONE_BOTH && z.lower_members == 9);
    /* a member's message on a plain channel: a member */
    mpe_zones_init(&z, 2.0, 48.0);
    mpe_zones_mark(&z, 4, 0);
    CHECK(mpe_zones_role(&z, 4) == MPE_ROLE_MEMBER && NEAR(z.bend_range[4], 48.0) && z.zones == 0);
    mpe_zones_mark(&z, 4, 0);
    CHECK(mpe_zones_role(&z, 4) == MPE_ROLE_MEMBER);
}

/* ---- mpe_decode ---- */

static int decode(mpe_decoder* d, uint8_t a, uint8_t b, uint8_t c, uint32_t id, mpe_event* out, int* pass) {
    uint8_t m[3] = {a, b, c};
    uint32_t size = (a & 0xF0) == 0xC0 || (a & 0xF0) == 0xD0 ? 2 : 3;
    return mpe_decode(d, m, size, id, out, pass);
}

static void test_decode_notes_ids_standins(void) {
    mpe_decoder d;
    mpe_event e[MPE_DEC_MAX_EVENTS];
    int pass, n;
    mpe_decode_init(&d, 0, NULL, 0, 2.0, 48.0);
    n = decode(&d, 0x90, 60, 100, 0x20000005u, e, &pass);
    CHECK(n == 1 && e[0].kind == MPE_EV_NOTE_ON && e[0].chan == 0 && e[0].note == 60 && e[0].velocity == 100);
    CHECK(e[0].id == 0x20000005u && pass == MPE_PASS_NONE);
    n = decode(&d, 0x90, 61, 100, 0, e, &pass);
    CHECK(n == 1 && e[0].id == 0);                  /* no stand-ins: none */
    n = decode(&d, 0x93, 60, 0, 0, e, &pass);
    CHECK(n == 1 && e[0].kind == MPE_EV_NOTE_OFF && e[0].chan == 3 && e[0].velocity == MPE_RELEASE_VEL && !e[0].id);
    n = decode(&d, 0x83, 60, 30, 7, e, &pass);
    CHECK(n == 1 && e[0].kind == MPE_EV_NOTE_OFF && e[0].velocity == 30 && e[0].id == 7);
    /* stand-ins from the caller's counter (origin 4), the counter skipping 0 */
    uint32_t counter = 0;
    mpe_decode_init(&d, MPE_DEC_STANDINS, &counter, 4, 2.0, 48.0);
    decode(&d, 0x90, 60, 100, 0, e, NULL);
    CHECK(e[0].id == (4u << 28 | 1) && counter == 1);
    decode(&d, 0x90, 60, 100, 9, e, NULL);
    CHECK(e[0].id == 9 && counter == 1);
    counter = MPE_ID_COUNTER_MASK;
    decode(&d, 0x90, 60, 100, 0, e, NULL);
    CHECK(e[0].id == (4u << 28 | 1) && MPE_ID_ORIGIN(e[0].id) == 4);
    /* poly pressure */
    n = decode(&d, 0xA2, 64, 127, 11, e, &pass);
    CHECK(n == 1 && e[0].kind == MPE_EV_POLY_PRESSURE && e[0].note == 64 && e[0].id == 11 && NEAR(e[0].value, 1.0));
    CHECK(pass == MPE_PASS_NONE);
}

static void test_decode_expression_and_pass(void) {
    mpe_decoder d;
    mpe_event e[MPE_DEC_MAX_EVENTS];
    int pass, n;
    mpe_decode_init(&d, 0, NULL, 0, 2.0, 48.0);
    /* plain: every channel's own, the plain bend range */
    n = decode(&d, 0xE4, 0, 0x60, 0, e, &pass);
    CHECK(n == 1 && e[0].kind == MPE_EV_EXPR && e[0].chan == 4 && e[0].dim == MPE_DIM_PITCH && NEAR(e[0].value, 1.0));
    CHECK(pass == MPE_PASS_NONE && NEAR(d.ch_val[4][MPE_DIM_PITCH], 1.0));
    n = decode(&d, 0xE0, 0, 0x40, 0, e, &pass);
    CHECK(n == 1 && e[0].kind == MPE_EV_EXPR && pass == MPE_PASS_NONE);   /* plain: channel 1 isn't a master */
    /* the lower zone */
    mpe_zones_set(&d.zones, 15, 0);
    n = decode(&d, 0xE1, 0, 0x60, 0, e, &pass);     /* +4096 of 8192 over 48 */
    CHECK(n == 1 && e[0].kind == MPE_EV_EXPR && e[0].chan == 1 && NEAR(e[0].value, 24.0) && pass == MPE_PASS_NONE);
    n = decode(&d, 0xD1, 127, 0, 0, e, &pass);
    CHECK(n == 1 && e[0].dim == MPE_DIM_PRESSURE && NEAR(e[0].value, 1.0) && pass == MPE_PASS_NONE && !e[0].reset);
    n = decode(&d, 0xB1, 74, 0, 0, e, &pass);
    CHECK(n == 1 && e[0].dim == MPE_DIM_TIMBRE && NEAR(e[0].value, 0.0) && pass == MPE_PASS_NONE);
    /* the master: its zone's, passed on the output's master channel */
    n = decode(&d, 0xE0, 0, 0x20, 0, e, &pass);     /* -4096 over 2 */
    CHECK(n == 1 && e[0].kind == MPE_EV_MASTER && e[0].zone == 0 && NEAR(e[0].value, -1.0) && pass == MPE_PASS_MASTER);
    CHECK(NEAR(d.master_val[0][MPE_DIM_PITCH], -1.0));
    n = decode(&d, 0xD0, 64, 0, 0, e, &pass);
    CHECK(n == 1 && e[0].kind == MPE_EV_MASTER && e[0].dim == MPE_DIM_PRESSURE && pass == MPE_PASS_MASTER);
    /* a new note's start: its channel's values and its zone master's */
    double cv[3], mv[3] = {9, 9, 9};
    CHECK(mpe_decode_note_start(&d, 1, cv, mv) == 1);
    CHECK(NEAR(cv[0], 24.0) && NEAR(cv[1], 1.0) && NEAR(cv[2], 0.0));
    CHECK(NEAR(mv[0], -1.0) && NEAR(mv[1], 64 / 127.0) && NEAR(mv[2], MPE_TIMBRE_REST));
    /* reset all controllers: a member's, a master's */
    n = decode(&d, 0xB1, 121, 0, 0, e, &pass);
    CHECK(n == 3 && e[0].kind == MPE_EV_EXPR && e[2].dim == MPE_DIM_TIMBRE && NEAR(e[2].value, MPE_TIMBRE_REST));
    CHECK(e[0].reset && e[1].reset && e[2].reset);
    CHECK(pass == MPE_PASS_MASTER && NEAR(d.ch_val[1][MPE_DIM_PITCH], 0.0));
    n = decode(&d, 0xB0, 121, 0, 0, e, &pass);
    CHECK(n == 3 && e[0].kind == MPE_EV_MASTER && NEAR(d.master_val[0][MPE_DIM_PITCH], 0.0));
    /* sustain, all notes off, other CCs, program change: passed */
    n = decode(&d, 0xB2, 64, 127, 0, e, &pass);
    CHECK(n == 1 && e[0].kind == MPE_EV_SUSTAIN && e[0].on == 1 && pass == MPE_PASS_MASTER);
    n = decode(&d, 0xB2, 123, 0, 0, e, &pass);
    CHECK(n == 1 && e[0].kind == MPE_EV_ALL_OFF && pass == MPE_PASS_MASTER);
    n = decode(&d, 0xB5, 7, 100, 0, e, &pass);
    CHECK(n == 0 && pass == MPE_PASS_MASTER);
    n = decode(&d, 0xC5, 3, 0, 0, e, &pass);
    CHECK(n == 0 && pass == MPE_PASS_MASTER);
    /* RPN traffic: from the master only; an MCM never (and learnt only while learning) */
    decode(&d, 0xB3, 101, 0, 0, e, &pass);
    CHECK(pass == MPE_PASS_NONE);
    decode(&d, 0xB0, 101, 0, 0, e, &pass);
    CHECK(pass == MPE_PASS_MASTER);
    decode(&d, 0xB0, 100, 6, 0, e, &pass);
    n = decode(&d, 0xB0, 6, 4, 0, e, &pass);
    CHECK(n == 0 && pass == MPE_PASS_NONE && mpe_zones_get(&d.zones) == 15);
    d.zones.learn = 1;
    n = decode(&d, 0xB0, 6, 4, 0, e, &pass);
    CHECK(n == 1 && e[0].kind == MPE_EV_ZONES && pass == MPE_PASS_NONE && mpe_zones_get(&d.zones) == 4);
    /* RPN 0 on a member: its zone's members' bend range (MPE 1.0 §2.4) */
    decode(&d, 0xB2, 101, 0, 0, e, NULL);
    decode(&d, 0xB2, 100, 0, 0, e, NULL);
    decode(&d, 0xB2, 6, 12, 0, e, NULL);
    decode(&d, 0xE2, 0, 0x60, 0, e, NULL);
    CHECK(NEAR(e[0].value, 6.0));
    decode(&d, 0xE4, 0, 0x60, 0, e, NULL);
    CHECK(NEAR(e[0].value, 6.0));
    decode(&d, 0xE0, 0, 0x60, 0, e, NULL);          /* (the master keeps its 2) */
    CHECK(NEAR(e[0].value, 1.0));
    /* system messages and short ones: as they are */
    uint8_t clk = 0xF8, sx[4] = {0xF0, 1, 2, 0xF7}, rs[2] = {60, 100};
    CHECK(mpe_decode(&d, &clk, 1, 0, e, &pass) == 0 && pass == MPE_PASS_RAW);
    CHECK(mpe_decode(&d, sx, 4, 0, e, &pass) == 0 && pass == MPE_PASS_RAW);
    CHECK(mpe_decode(&d, rs, 2, 0, e, &pass) == 0 && pass == MPE_PASS_RAW);
    CHECK(mpe_decode(&d, rs, 0, 0, e, &pass) == 0 && pass == MPE_PASS_NONE);
    /* the master channel's message */
    uint8_t out[3], at[2] = {0xD5, 0x90}, pb[3] = {0xE5, 1, 2}, pc[2] = {0xC7, 5};
    CHECK(mpe_pass_master(at, 2, 0, out) == 2 && out[0] == 0xD0 && out[1] == 0x10 && out[2] == 0);
    CHECK(mpe_pass_master(pb, 3, 0, out) == 3 && out[0] == 0xE0 && out[1] == 1 && out[2] == 2);
    CHECK(mpe_pass_master(pc, 2, 0, out) == 2 && out[0] == 0xC0 && out[1] == 5 && out[2] == 0);
    CHECK(mpe_pass_master(pb, 3, 15, out) == 3 && out[0] == 0xEF && out[1] == 1 && out[2] == 2);   /* upper */
}

static int count_kind(const mpe_event* e, int n, int kind) {
    int k = 0;
    for (int i = 0; i < n; ++i)
        k += e[i].kind == kind;
    return k;
}

static void test_decode_notes_mode(void) {
    mpe_decoder d;
    mpe_event e[MPE_DEC_MAX_EVENTS];
    int n;
    uint32_t counter = 0;
    mpe_decode_init(&d, MPE_DEC_NOTES | MPE_DEC_STANDINS, &counter, 4, 2.0, 48.0);
    mpe_zones_set(&d.zones, 15, 0);
    uint32_t s1 = 4u << 28 | 1, s2 = 4u << 28 | 2;
    /* the master's values first: replayed onto the new note */
    decode(&d, 0xE0, 0, 0x60, 0, e, NULL);
    decode(&d, 0xE1, 0, 0x50, 0, e, NULL);
    n = decode(&d, 0x91, 60, 90, 0, e, NULL);
    CHECK(n == 7 && e[0].kind == MPE_EV_NOTE_ON && e[0].id == s1);
    CHECK(e[1].kind == MPE_EV_NOTE_EXPR && e[1].id == s1 && e[1].on && !e[1].master && e[1].dim == MPE_DIM_PITCH);
    CHECK(NEAR(e[1].value, 12.0) && NEAR(e[3].value, MPE_TIMBRE_REST));
    CHECK(e[4].master && e[4].zone == 0 && NEAR(e[4].value, 1.0) && e[4].on);
    /* the note's channel: its note follows */
    n = decode(&d, 0xD1, 127, 0, 0, e, NULL);
    CHECK(n == 2 && e[0].kind == MPE_EV_EXPR && e[1].kind == MPE_EV_NOTE_EXPR && e[1].id == s1 && e[1].note == 60);
    n = decode(&d, 0xD2, 127, 0, 0, e, NULL);
    CHECK(n == 1);                                  /* (no note on channel 3) */
    /* the master: its zone's notes */
    decode(&d, 0x92, 62, 90, 0, e, NULL);
    n = decode(&d, 0xB0, 74, 0, 0, e, NULL);
    CHECK(n == 3 && e[0].kind == MPE_EV_MASTER && e[1].id == s1 && e[2].id == s2 && e[1].master && e[2].master);
    /* poly pressure: its note's id */
    n = decode(&d, 0xA2, 62, 64, 0, e, NULL);
    CHECK(n == 2 && e[0].id == s2 && e[1].kind == MPE_EV_NOTE_EXPR && e[1].dim == MPE_DIM_PRESSURE);
    /* a note off without an id: the key's oldest */
    n = decode(&d, 0x81, 60, 0, 0, e, NULL);
    CHECK(n == 1 && e[0].id == s1 && d.n_notes == 1);
    n = decode(&d, 0xD1, 10, 0, 0, e, NULL);
    CHECK(n == 1);
    /* the same key twice on a plain channel: two notes, ended oldest first */
    mpe_decode_init(&d, MPE_DEC_NOTES, NULL, 0, 2.0, 48.0);
    decode(&d, 0x95, 60, 90, 21, e, NULL);
    decode(&d, 0x95, 60, 90, 22, e, NULL);
    n = decode(&d, 0xE5, 0, 0x50, 0, e, NULL);
    CHECK(n == 3 && e[1].id == 21 && e[2].id == 22);
    decode(&d, 0x85, 60, 0, 0, e, NULL);
    CHECK(e[0].id == 21);
    decode(&d, 0x85, 60, 0, 0, e, NULL);
    CHECK(e[0].id == 22 && d.n_notes == 0);
    decode(&d, 0x85, 60, 0, 0, e, NULL);
    CHECK(e[0].id == 0);                            /* (a stray note off: no id) */
    /* an id's note off ends its note, not the key's oldest */
    decode(&d, 0x95, 60, 90, 31, e, NULL);
    decode(&d, 0x95, 60, 90, 32, e, NULL);
    decode(&d, 0x85, 60, 0, 32, e, NULL);
    CHECK(e[0].id == 32 && d.n_notes == 1 && d.n_id[0] == 31);
    /* sustain: a released note goes on (its expression too) until the pedal lifts */
    decode(&d, 0xB5, 64, 127, 0, e, NULL);
    decode(&d, 0x85, 60, 0, 0, e, NULL);
    CHECK(e[0].id == 31 && d.n_notes == 1);
    n = decode(&d, 0xE5, 0, 0x40, 0, e, NULL);
    CHECK(n == 2 && e[1].id == 31);
    decode(&d, 0x85, 60, 0, 0, e, NULL);
    CHECK(e[0].id == 0);                            /* (released already) */
    decode(&d, 0xB5, 64, 0, 0, e, NULL);
    CHECK(d.n_notes == 0);
    /* all notes off on a plain channel: its notes only */
    decode(&d, 0x95, 60, 90, 41, e, NULL);
    decode(&d, 0x96, 61, 90, 42, e, NULL);
    n = decode(&d, 0xB5, 123, 0, 0, e, NULL);
    CHECK(n == 1 && e[0].kind == MPE_EV_ALL_OFF && !e[0].master && d.n_notes == 1 && d.n_id[0] == 42);
    decode(&d, 0xB6, 120, 0, 0, e, NULL);
    CHECK(d.n_notes == 0);
    /* full: the oldest goes; a master's reset of all its zone's notes fits the events */
    mpe_decode_init(&d, MPE_DEC_NOTES, NULL, 0, 2.0, 48.0);
    mpe_zones_set(&d.zones, 15, 0);
    for (int i = 0; i < 40; ++i)
        decode(&d, (uint8_t)(0x90 | (1 + i % 15)), (uint8_t)(40 + i), 90, (uint32_t)(100 + i), e, NULL);
    CHECK(d.n_notes == MPE_DEC_MAX_NOTES && d.n_id[0] == 108);
    n = decode(&d, 0xB0, 121, 0, 0, e, NULL);
    CHECK(n == MPE_DIMS * (MPE_DEC_MAX_NOTES + 1) && n <= MPE_DEC_MAX_EVENTS);
    CHECK(count_kind(e, n, MPE_EV_NOTE_EXPR) == MPE_DIMS * MPE_DEC_MAX_NOTES);
    /* reset: no notes, expression at rest, the zones kept */
    mpe_decode_reset(&d);
    CHECK(d.n_notes == 0 && NEAR(d.ch_val[3][MPE_DIM_TIMBRE], MPE_TIMBRE_REST) && mpe_zones_get(&d.zones) == 15);
}

/* All notes / sound off with MPE_DEC_NOTES: a member's (or plain) channel's its notes, a master's its zone's */
static void test_decode_all_off(void) {
    mpe_decoder d;
    mpe_event e[MPE_DEC_MAX_EVENTS];
    int n, pass;
    mpe_decode_init(&d, MPE_DEC_NOTES, NULL, 0, 2.0, 48.0);
    mpe_zones_set(&d.zones, 5, 9);                  /* lower: 1, 2..6; upper: 7..15, 16 */
    decode(&d, 0x91, 60, 90, 1, e, NULL);           /* lower members 2, 3 */
    decode(&d, 0x92, 61, 90, 2, e, NULL);
    decode(&d, 0x92, 62, 90, 3, e, NULL);
    decode(&d, 0x99, 63, 90, 4, e, NULL);           /* upper members 10, 15 */
    decode(&d, 0x9E, 64, 90, 5, e, NULL);
    decode(&d, 0x90, 65, 90, 6, e, NULL);           /* the lower master's own note */
    CHECK(d.n_notes == 6);
    /* CC 123 on member 3: its two notes */
    n = decode(&d, 0xB2, 123, 0, 0, e, &pass);
    CHECK(n == 1 && e[0].kind == MPE_EV_ALL_OFF && e[0].chan == 2 && !e[0].master && pass == MPE_PASS_MASTER);
    CHECK(d.n_notes == 4 && d.n_id[0] == 1 && d.n_id[1] == 4 && d.n_id[2] == 5 && d.n_id[3] == 6);
    /* CC 120 on member 15 (an encoder's choke): its note */
    decode(&d, 0xBE, 120, 0, 0, e, NULL);
    CHECK(d.n_notes == 3 && d.n_id[2] == 6);
    /* CC 123 on the upper master: the upper zone's (member 10) */
    decode(&d, 0x9E, 66, 90, 7, e, NULL);
    n = decode(&d, 0xBF, 123, 0, 0, e, &pass);
    CHECK(n == 1 && e[0].master && e[0].zone == 1 && pass == MPE_PASS_MASTER);
    CHECK(d.n_notes == 2 && d.n_id[0] == 1 && d.n_id[1] == 6);
    /* CC 120 on the lower master: the lower zone's, its own note too */
    n = decode(&d, 0xB0, 120, 0, 0, e, NULL);
    CHECK(n == 1 && e[0].master && e[0].zone == 0 && d.n_notes == 0);
    /* reset all controllers on a member: its channel only (the others' values and notes stay) */
    decode(&d, 0x91, 60, 90, 8, e, NULL);
    decode(&d, 0xE1, 0, 0x60, 0, e, NULL);
    decode(&d, 0xE2, 0, 0x60, 0, e, NULL);
    n = decode(&d, 0xB1, 121, 0, 0, e, NULL);
    CHECK(n == 6 && count_kind(e, n, MPE_EV_EXPR) == 3 && count_kind(e, n, MPE_EV_NOTE_EXPR) == 3);
    CHECK(NEAR(d.ch_val[1][MPE_DIM_PITCH], 0.0) && NEAR(d.ch_val[2][MPE_DIM_PITCH], 24.0) && d.n_notes == 1);
}

/* MPE_EV_ZONES: an MCM that changes the zones, an RPN 0 that changes a range; none otherwise */
static void test_decode_zones_event(void) {
    mpe_decoder d;
    mpe_event e[MPE_DEC_MAX_EVENTS];
    int n, pass;
    mpe_decode_init(&d, MPE_DEC_NOTES, NULL, 0, 2.0, 48.0);
    d.zones.learn = 1;
    CHECK(decode(&d, 0xB0, 101, 0, 0, e, &pass) == 0 && decode(&d, 0xB0, 100, 6, 0, e, &pass) == 0);
    n = decode(&d, 0xB0, 6, 15, 0, e, &pass);
    CHECK(n == 1 && e[0].kind == MPE_EV_ZONES && e[0].chan == 0 && pass == MPE_PASS_NONE);
    CHECK(e[0].changed == (MPE_CC_ZONES | MPE_CC_RANGE) && mpe_zones_get(&d.zones) == 15);
    CHECK(decode(&d, 0xB0, 6, 15, 0, e, &pass) == 0);   /* the same MCM again: nothing changed */
    /* the upper zone's MCM */
    decode(&d, 0xBF, 101, 0, 0, e, NULL);
    decode(&d, 0xBF, 100, 6, 0, e, NULL);
    n = decode(&d, 0xBF, 6, 3, 0, e, NULL);
    CHECK(n == 1 && e[0].kind == MPE_EV_ZONES && e[0].chan == 15 && (e[0].changed & MPE_CC_ZONES));
    CHECK(mpe_zones_get(&d.zones) == (11 | 3 << 8));
    /* RPN 0 on a member: a range changed (once for the zone: the next member's same value changes nothing) */
    decode(&d, 0xB1, 101, 0, 0, e, NULL);
    decode(&d, 0xB1, 100, 0, 0, e, NULL);
    n = decode(&d, 0xB1, 6, 24, 0, e, &pass);
    CHECK(n == 1 && e[0].kind == MPE_EV_ZONES && e[0].changed == MPE_CC_RANGE && pass == MPE_PASS_NONE);
    decode(&d, 0xB2, 101, 0, 0, e, NULL);
    decode(&d, 0xB2, 100, 0, 0, e, NULL);
    CHECK(decode(&d, 0xB2, 6, 24, 0, e, NULL) == 0);
    /* RPN 0 on the master */
    decode(&d, 0xB0, 100, 0, 0, e, NULL);
    n = decode(&d, 0xB0, 6, 12, 0, e, &pass);
    CHECK(n == 1 && e[0].kind == MPE_EV_ZONES && e[0].changed == MPE_CC_RANGE && pass == MPE_PASS_MASTER);
    /* none otherwise: other RPNs, other CCs, notes, expression */
    decode(&d, 0xB1, 100, 1, 0, e, NULL);
    CHECK(decode(&d, 0xB1, 6, 64, 0, e, NULL) == 0);
    CHECK(decode(&d, 0xB1, 7, 100, 0, e, NULL) == 0);
    CHECK(count_kind(e, decode(&d, 0x91, 60, 90, 1, e, NULL), MPE_EV_ZONES) == 0);
    CHECK(count_kind(e, decode(&d, 0xE1, 0, 0x60, 0, e, NULL), MPE_EV_ZONES) == 0);
}

/* ---- mpe_alloc ---- */

static void test_alloc_poly(void) {
    zm_allocator a;
    zm_voice_event ev[ZM_ALLOC_MAX_EVENTS];
    int n;
    zm_alloc_init_poly(&a, 2, 0);
    CHECK(zm_alloc_voice_count(&a) == 2);
    n = zm_alloc_note_on_id(&a, 0, 60, 100, 0, ev);
    CHECK(n == 1 && ev[0].kind == ZM_VEV_ON && ev[0].voice == 0 && ev[0].id == (ZM_ID_STANDIN | 1));
    n = zm_alloc_note_on_id(&a, 0, 62, 100, 77, ev);
    CHECK(n == 1 && ev[0].voice == 1 && ev[0].id == 77);
    /* none free: the oldest note's voice is stolen */
    n = zm_alloc_note_on_id(&a, 0, 64, 100, 78, ev);
    CHECK(n == 2 && ev[0].kind == ZM_VEV_OFF && ev[0].steal && ev[0].voice == 0 && ev[1].kind == ZM_VEV_ON);
    CHECK(ev[1].voice == 0 && ev[1].steal && ev[1].id == 78);
    /* a note off without its id: the key's oldest */
    n = zm_alloc_note_off_id(&a, 0, 62, 40, 0, ev);
    CHECK(n == 1 && ev[0].kind == ZM_VEV_OFF && ev[0].voice == 1 && ev[0].rvel == 40 && ev[0].id == 77);
    CHECK(zm_alloc_voice_state(&a, 1) == ZM_VS_RELEASED);
    /* a releasing voice is taken after the free ones (its ON says so); an ended one is free */
    n = zm_alloc_note_on_id(&a, 0, 65, 100, 79, ev);
    CHECK(n == 1 && ev[0].voice == 1 && ev[0].releasing);
    zm_alloc_note_off_id(&a, 0, 65, 64, 79, ev);
    CHECK(zm_alloc_end(&a, 1) == 1 && zm_alloc_voice_state(&a, 1) == ZM_VS_ENDED && zm_alloc_end(&a, 1) == 0);
    n = zm_alloc_note_on_id(&a, 0, 66, 100, 80, ev);
    CHECK(n == 1 && ev[0].voice == 1 && !ev[0].releasing);
    CHECK(zm_alloc_voice_of_id(&a, 80) == 1 && zm_alloc_voice_of_key(&a, 0, 64) == 0);
    /* the sustain pedal: a key up, then the gate closes when it lifts */
    zm_alloc_sustain(&a, 1, ev);
    n = zm_alloc_note_off_id(&a, 0, 66, 50, 80, ev);
    CHECK(n == 1 && ev[0].kind == ZM_VEV_KEYUP && zm_alloc_voice_state(&a, 1) == ZM_VS_SUSTAINED);
    n = zm_alloc_sustain(&a, 0, ev);
    CHECK(n == 1 && ev[0].kind == ZM_VEV_OFF && ev[0].rvel == 50);
    n = zm_alloc_all_off(&a, ev);
    CHECK(n == 1 && ev[0].voice == 0);
    /* retrigger: one key one note */
    zm_alloc_init_poly(&a, 4, ZM_ALLOC_RETRIGGER);
    zm_alloc_note_on_id(&a, 3, 60, 100, 1, ev);
    n = zm_alloc_note_on_id(&a, 3, 60, 100, 2, ev);
    CHECK(n == 2 && ev[0].kind == ZM_VEV_OFF && ev[0].id == 1 && ev[1].voice == 0 && ev[1].id == 2);
    /* FIFO: the same key twice, two voices, ended oldest first */
    zm_alloc_init_poly(&a, 4, 0);
    zm_alloc_note_on_id(&a, 3, 60, 100, 0, ev);
    zm_alloc_note_on_id(&a, 3, 60, 100, 0, ev);
    n = zm_alloc_note_off_id(&a, 3, 60, 64, 0, ev);
    CHECK(n == 1 && ev[0].voice == 0);
}

static void test_alloc_mono_legato(void) {
    zm_allocator a;
    zm_voice_event ev[ZM_ALLOC_MAX_EVENTS];
    zm_alloc_init(&a, ZM_ALLOC_MONO, 0);
    CHECK(zm_alloc_note_on_id(&a, 0, 60, 100, 5, ev) == 1 && !ev[0].legato);
    CHECK(zm_alloc_note_on_id(&a, 0, 64, 100, 6, ev) == 1 && ev[0].legato && ev[0].id == 6);
    CHECK(zm_alloc_note_off_id(&a, 0, 64, 64, 6, ev) == 1 && ev[0].kind == ZM_VEV_ON && ev[0].note == 60);
    CHECK(zm_alloc_note_off_id(&a, 0, 60, 64, 5, ev) == 1 && ev[0].kind == ZM_VEV_OFF && ev[0].id == 5);
}

/* ---- mpe_encode ---- */

static int msg_is(const mpe_msg* m, uint8_t a, uint8_t b, uint8_t c, int size) {
    return m->size == size && m->data[0] == a && m->data[1] == b && (size < 3 || m->data[2] == c);
}

static void test_encode_setup(void) {
    mpe_encoder e;
    mpe_msg m[MPE_ENC_MAX_SETUP_MSGS];
    mpe_encode_init(&e, 4);
    CHECK(!mpe_encode_due(&e, 0) && mpe_encode_due(&e, 1));
    int n = mpe_encode_setup(&e, 1, m);
    CHECK(n == 5 && !mpe_encode_due(&e, 1));
    CHECK(msg_is(&m[0], 0xB0, 101, 0, 3) && msg_is(&m[1], 0xB0, 100, 6, 3) && msg_is(&m[2], 0xB0, 6, 4, 3));
    CHECK(msg_is(&m[3], 0xB0, 101, 127, 3) && msg_is(&m[4], 0xB0, 100, 127, 3));
    /* the bend setup: a change asks for a setup only while it is sent */
    CHECK(mpe_encode_set_bend(&e, 1, 48.0, 2.0) == 1);
    CHECK(mpe_encode_set_bend(&e, 1, 48.0, 2.0) == 0);
    CHECK(mpe_encode_set_bend(&e, 1, 24.5, 2.0) == 1);
    mpe_encode_set_voices(&e, 2);
    n = mpe_encode_setup(&e, 2, m);
    CHECK(n == 5 + 3 * 6);
    CHECK(msg_is(&m[5], 0xB0, 101, 0, 3) && msg_is(&m[6], 0xB0, 100, 0, 3) && msg_is(&m[7], 0xB0, 6, 2, 3));
    CHECK(msg_is(&m[8], 0xB0, 38, 0, 3) && msg_is(&m[10], 0xB0, 100, 127, 3));
    CHECK(msg_is(&m[13], 0xB1, 6, 24, 3) && msg_is(&m[14], 0xB1, 38, 50, 3) && msg_is(&m[19], 0xB2, 6, 24, 3));
    CHECK(mpe_encode_set_bend(&e, 0, 24.5, 2.0) == 1);
    CHECK(mpe_encode_set_bend(&e, 0, 12.0, 3.0) == 0);
    /* 15 voices with the bend setup: the largest */
    mpe_encode_set_voices(&e, 15);
    mpe_encode_set_bend(&e, 1, 99.999, 0.996);
    n = mpe_encode_setup(&e, 3, m);
    CHECK(n == 5 + 16 * 6 && n <= MPE_ENC_MAX_SETUP_MSGS);
    CHECK(msg_is(&m[7], 0xB0, 6, 1, 3) && msg_is(&m[8], 0xB0, 38, 0, 3));      /* 0.996: 1 semitone, 0 cents */
    CHECK(msg_is(&m[13], 0xB1, 6, 96, 3) && msg_is(&m[14], 0xB1, 38, 0, 3));   /* at most 96 */
}

static zm_voice_event vev(int kind, int voice, int note, int vel) {
    zm_voice_event e;
    memset(&e, 0, sizeof e);
    e.kind = (uint8_t)kind;
    e.voice = (uint8_t)voice;
    e.note = (uint8_t)note;
    e.velocity = (uint8_t)vel;
    e.rvel = ZM_RELEASE_VEL;
    return e;
}

static void test_encode_notes_choke_end(void) {
    mpe_encoder e;
    mpe_msg m[2 * MPE_ENC_MAX_VOICES];
    mpe_encode_init(&e, 3);
    zm_voice_event on = vev(ZM_VEV_ON, 0, 60, 0), off = vev(ZM_VEV_OFF, 0, 60, 0);
    CHECK(mpe_encode_voice(&e, &on, 0, m) == 1 && msg_is(&m[0], 0x91, 60, 1, 3) && e.note[0] == 60);
    off.rvel = 30;
    CHECK(mpe_encode_voice(&e, &off, 0, m) == 1 && msg_is(&m[0], 0x81, 60, 30, 3) && e.note[0] == -1);
    CHECK(mpe_encode_voice(&e, &off, 0, m) == 0);
    /* a steal: its off with MPE_RELEASE_VEL, its on choked (CC 120 first) with the option */
    on = vev(ZM_VEV_ON, 1, 62, 90);
    mpe_encode_voice(&e, &on, 1, m);
    off = vev(ZM_VEV_OFF, 1, 62, 0);
    off.steal = 1;
    off.rvel = 10;
    CHECK(mpe_encode_voice(&e, &off, 1, m) == 1 && msg_is(&m[0], 0x82, 62, ZM_RELEASE_VEL, 3));
    on = vev(ZM_VEV_ON, 1, 64, 90);
    on.steal = 1;
    CHECK(mpe_encode_voice(&e, &on, 1, m) == 2 && msg_is(&m[0], 0xB2, 120, 0, 3) && msg_is(&m[1], 0x92, 64, 90, 3));
    on.releasing = 1;
    on.steal = 0;
    on.note = 65;
    CHECK(mpe_encode_voice(&e, &on, 0, m) == 2 && msg_is(&m[0], 0x82, 64, ZM_RELEASE_VEL, 3));  /* legato return */
    CHECK(msg_is(&m[1], 0x92, 65, 90, 3));          /* (no choke without the option) */
    on.legato = 1;
    on.note = 66;
    CHECK(mpe_encode_voice(&e, &on, 1, m) == 2 && msg_is(&m[1], 0x92, 66, 90, 3));   /* legato: no choke */
    zm_voice_event ku = vev(ZM_VEV_KEYUP, 1, 66, 0);
    ku.rvel = 20;
    CHECK(mpe_encode_voice(&e, &ku, 1, m) == 1 && msg_is(&m[0], 0x82, 66, 20, 3));
    zm_voice_event pr = vev(ZM_VEV_PRESSURE, 1, 0, 0);
    CHECK(mpe_encode_voice(&e, &pr, 1, m) == 0);
    /* the end */
    on = vev(ZM_VEV_ON, 2, 70, 90);
    mpe_encode_voice(&e, &on, 0, m);
    int n = mpe_encode_end(&e, m);
    CHECK(n == 4 && msg_is(&m[0], 0xE1, 0, 0x40, 3) && msg_is(&m[1], 0xE2, 0, 0x40, 3));
    CHECK(msg_is(&m[2], 0x83, 70, ZM_RELEASE_VEL, 3) && msg_is(&m[3], 0xE3, 0, 0x40, 3) && e.note[2] == -1);
}

/* The upper zone: the MCM on channel 16, the members from 15 down, RPN 0 there, notes and the end there */
static void test_encode_upper_zone(void) {
    mpe_encoder e;
    mpe_msg m[MPE_ENC_MAX_SETUP_MSGS];
    mpe_encode_init(&e, 3);
    CHECK(mpe_encode_set_zone(&e, MPE_ENC_UPPER) == 1);
    int n = mpe_encode_setup(&e, 1, m);
    CHECK(n == 5 && msg_is(&m[0], 0xBF, 101, 0, 3) && msg_is(&m[1], 0xBF, 100, 6, 3) && msg_is(&m[2], 0xBF, 6, 3, 3));
    CHECK(msg_is(&m[3], 0xBF, 101, 127, 3) && msg_is(&m[4], 0xBF, 100, 127, 3));
    mpe_encode_set_bend(&e, 1, 24.0, 2.0);
    n = mpe_encode_setup(&e, 2, m);
    CHECK(n == 5 + 4 * 6);
    CHECK(msg_is(&m[5], 0xBF, 101, 0, 3) && msg_is(&m[7], 0xBF, 6, 2, 3));      /* the master's 2 on 16 */
    CHECK(msg_is(&m[11], 0xBE, 101, 0, 3) && msg_is(&m[13], 0xBE, 6, 24, 3));   /* members 15, 14, 13: 24 */
    CHECK(msg_is(&m[19], 0xBD, 6, 24, 3) && msg_is(&m[25], 0xBC, 6, 24, 3) && msg_is(&m[28], 0xBC, 100, 127, 3));
    /* 15 voices: members 15..1, the setup's largest */
    mpe_encode_set_voices(&e, 15);
    n = mpe_encode_setup(&e, 3, m);
    CHECK(n == 5 + 16 * 6 && msg_is(&m[2], 0xBF, 6, 15, 3) && msg_is(&m[5 + 15 * 6 + 2], 0xB0, 6, 24, 3));
    mpe_encode_set_voices(&e, 3);
    /* notes on the members 15 down, the choke there */
    mpe_msg v[MPE_ENC_MAX_VOICE_MSGS];
    zm_voice_event on = vev(ZM_VEV_ON, 0, 60, 100);
    CHECK(mpe_encode_voice(&e, &on, 1, v) == 1 && msg_is(&v[0], 0x9E, 60, 100, 3));
    on = vev(ZM_VEV_ON, 2, 62, 100);
    CHECK(mpe_encode_voice(&e, &on, 1, v) == 1 && msg_is(&v[0], 0x9C, 62, 100, 3));
    on = vev(ZM_VEV_ON, 2, 64, 100);
    on.steal = 1;
    CHECK(mpe_encode_voice(&e, &on, 1, v) == 3 && msg_is(&v[0], 0x8C, 62, ZM_RELEASE_VEL, 3));
    CHECK(msg_is(&v[1], 0xBC, 120, 0, 3) && msg_is(&v[2], 0x9C, 64, 100, 3));
    /* a voice's bend: +12 over 24 on its member channel */
    uint8_t b[3];
    int q;
    CHECK(mpe_encode_expr(MPE_ENC_PITCH, 0, 12.0, 24.0, mpe_encode_chan(&e, 2), b, &q) == 3 && q == 12288);
    CHECK(b[0] == 0xEC && b[1] == 0 && b[2] == 0x60);
    /* the end: each voice's note off and bend centred on its member channel */
    n = mpe_encode_end(&e, m);
    CHECK(n == 5 && msg_is(&m[0], 0x8E, 60, ZM_RELEASE_VEL, 3) && msg_is(&m[1], 0xEE, 0, 0x40, 3));
    CHECK(msg_is(&m[2], 0xED, 0, 0x40, 3) && msg_is(&m[3], 0x8C, 64, ZM_RELEASE_VEL, 3) && msg_is(&m[4], 0xEC, 0, 0x40, 3));
    /* back to the lower zone */
    CHECK(mpe_encode_set_zone(&e, MPE_ENC_LOWER) == 1 && mpe_encode_setup(&e, 4, m) > 5 && msg_is(&m[0], 0xB0, 101, 0, 3));
}

static void test_encode_expression(void) {
    uint8_t m[3];
    int q;
    CHECK(mpe_encode_bend14(0.0, 48.0) == 8192 && mpe_encode_bend14(12.0, 48.0) == 10240);
    CHECK(mpe_encode_bend14(48.0, 48.0) == 16383 && mpe_encode_bend14(-48.0, 48.0) == 0);
    CHECK(mpe_encode_bend14(-60.0, 48.0) == 0 && mpe_encode_bend14(5.0, 0.0) == 8192);
    CHECK(mpe_encode_expr(MPE_ENC_PITCH, 0, -24.0, 48.0, 3, m, &q) == 3 && q == 4096);
    CHECK(m[0] == 0xE3 && m[1] == 0 && m[2] == 0x20);
    CHECK(mpe_encode_expr(MPE_ENC_PRESSURE, 0, 0.5, 48.0, 2, m, &q) == 2 && q == 64 && m[0] == 0xD2 && m[1] == 64);
    CHECK(mpe_encode_expr(MPE_ENC_CC, 74, 1.5, 48.0, 1, m, &q) == 3 && q == 127 && m[0] == 0xB1 && m[1] == 74);
    CHECK(mpe_encode_expr(MPE_ENC_CC, 74, -1.0, 48.0, 1, m, &q) == 3 && q == 0 && m[2] == 0);
    mpe_encoder e;
    mpe_encode_init(&e, 15);
    CHECK(mpe_encode_chan(&e, 0) == 1 && mpe_encode_chan(&e, 14) == 15 && mpe_encode_chan(&e, 15) == 0);
    CHECK(mpe_encode_master(&e) == 0 && mpe_encode_voice_of(&e, 1) == 0 && mpe_encode_voice_of(&e, 15) == 14);
    CHECK(mpe_encode_voice_of(&e, 0) == -1);
    CHECK(mpe_encode_set_zone(&e, MPE_ENC_UPPER) == 1 && mpe_encode_set_zone(&e, MPE_ENC_UPPER) == 0);
    CHECK(mpe_encode_chan(&e, 0) == 14 && mpe_encode_chan(&e, 14) == 0 && mpe_encode_chan(&e, 15) == 15);
    CHECK(mpe_encode_master(&e) == 15 && mpe_encode_voice_of(&e, 14) == 0 && mpe_encode_voice_of(&e, 0) == 14);
    CHECK(mpe_encode_voice_of(&e, 15) == -1);
}

/* ---- mpe_ump ---- */

/* The decoder's per-note expression as UMP records and back: a member's bend (semitones: its range) round trips as
   the per-note pitch bend, the centre 0x80000000 at 0, clamped at +-48 (an MPE member range of 96); pressure and
   CC74 as 0..1; a master's part isn't converted; an unknown UMP decodes as nothing */
static void test_ump_note_expr(void) {
    mpe_decoder d;
    mpe_event ev[MPE_DEC_MAX_EVENTS];
    int pass;
    mpe_decode_init(&d, MPE_DEC_NOTES, NULL, 0, 2.0, 48.0);
    mpe_zones_set_mode(&d.zones, MPE_ZONE_LOWER);
    uint8_t on[3] = {0x91, 60, 100};
    CHECK(mpe_decode(&d, on, 3, 0x20000007u, ev, &pass) >= 1);
    /* a bend of +12 semitones on member channel 2 (48: 8192 + 2048) */
    uint8_t bend[3] = {0xE1, 0x00, 0x50};
    int n = mpe_decode(&d, bend, 3, 0, ev, &pass);
    const mpe_event* ne = NULL;
    for (int i = 0; i < n; ++i)
        if (ev[i].kind == MPE_EV_NOTE_EXPR)
            ne = &ev[i];
    CHECK(ne && ne->dim == MPE_DIM_PITCH && NEAR(ne->value, 12.0) && ne->id == 0x20000007u);
    uint8_t data[8];
    uint32_t w[2];
    int clamped = -1;
    CHECK(ne && mpe_note_expr_to_ump(ne, data, &clamped) == 1 && clamped == 0);
    memcpy(w, data, 8);
    CHECK(w[0] == 0x40603C00u && w[1] == 0xA0000000u);
    mpe_event back;
    CHECK(mpe_ump_to_note_expr(data, 0x20000007u, 1, &back) == 1);
    CHECK(back.kind == MPE_EV_NOTE_EXPR && back.dim == MPE_DIM_PITCH && back.note == 60 && back.chan == 1 &&
          back.id == 0x20000007u && !back.master && NEAR(back.value, 12.0));
    /* the centre, and the clamping (a member range of 96: a full bend is 96 semitones) */
    mpe_event e = {0};
    e.kind = MPE_EV_NOTE_EXPR;
    e.note = 61;
    e.dim = MPE_DIM_PITCH;
    e.value = 0.0;
    CHECK(mpe_note_expr_to_ump(&e, data, &clamped) == 1 && clamped == 0);
    memcpy(w, data, 8);
    CHECK(w[1] == 0x80000000u);
    e.value = 96.0;
    CHECK(mpe_note_expr_to_ump(&e, data, &clamped) == 1 && clamped == 1);
    CHECK(mpe_ump_to_note_expr(data, 5, 0, &back) == 1 && fabs(back.value - 48.0) < 1e-6);
    e.value = -48.0;
    CHECK(mpe_note_expr_to_ump(&e, data, &clamped) == 1 && clamped == 0);
    CHECK(mpe_ump_to_note_expr(data, 5, 0, &back) == 1 && NEAR(back.value, -48.0));
    e.value = -50.0;
    CHECK(mpe_note_expr_to_ump(&e, data, &clamped) == 1 && clamped == 1);
    CHECK(mpe_ump_to_note_expr(data, 5, 0, &back) == 1 && NEAR(back.value, -48.0));
    /* pressure and timbre (a member's channel pressure, its CC74) */
    uint8_t press[2] = {0xD1, 127};
    n = mpe_decode(&d, press, 2, 0, ev, &pass);
    for (int i = 0; i < n; ++i)
        if (ev[i].kind == MPE_EV_NOTE_EXPR) {
            CHECK(mpe_note_expr_to_ump(&ev[i], data, &clamped) == 1 && clamped == 0);
            CHECK(mpe_ump_to_note_expr(data, ev[i].id, 1, &back) == 1 && back.dim == MPE_DIM_PRESSURE &&
                  fabs(back.value - 1.0) < 1e-9);
        }
    uint8_t tim[3] = {0xB1, 74, 32};
    n = mpe_decode(&d, tim, 3, 0, ev, &pass);
    int seen = 0;
    for (int i = 0; i < n; ++i)
        if (ev[i].kind == MPE_EV_NOTE_EXPR) {
            CHECK(mpe_note_expr_to_ump(&ev[i], data, NULL) == 1);
            memcpy(w, data, 8);
            CHECK(w[0] == 0x40003C4Au);
            CHECK(mpe_ump_to_note_expr(data, ev[i].id, 1, &back) == 1 && back.dim == MPE_DIM_TIMBRE &&
                  fabs(back.value - 32.0 / 127.0) < 1e-9);
            ++seen;
        }
    CHECK(seen == 1);
    /* a zone master's bend: its notes' master part, not a note's own expression (stays a channel message) */
    uint8_t mbend[3] = {0xE0, 0x00, 0x50};
    n = mpe_decode(&d, mbend, 3, 0, ev, &pass);
    seen = 0;
    for (int i = 0; i < n; ++i)
        if (ev[i].kind == MPE_EV_NOTE_EXPR) {
            CHECK(ev[i].master == 1 && mpe_note_expr_to_ump(&ev[i], data, NULL) == 0);
            ++seen;
        }
    CHECK(seen == 1);
    /* other events aren't expression; a reserved per-note controller (#7 volume) decodes as none */
    mpe_event other = {0};
    other.kind = MPE_EV_EXPR;
    CHECK(mpe_note_expr_to_ump(&other, data, NULL) == 0);
    w[0] = 0x40003C07u;
    w[1] = 1;
    memcpy(data, w, 8);
    memset(&back, 0x55, sizeof back);
    CHECK(mpe_ump_to_note_expr(data, 5, 0, &back) == 0 && back.kind == 0x55);
}

int main(void) {
    test_zones_set_and_modes();
    test_zones_mcm_learning_and_overlaps();
    test_zones_rpn0_bend_range();
    test_zones_changes();
    test_zones_marks();
    test_decode_notes_ids_standins();
    test_decode_expression_and_pass();
    test_decode_notes_mode();
    test_decode_all_off();
    test_decode_zones_event();
    test_alloc_poly();
    test_alloc_mono_legato();
    test_encode_setup();
    test_encode_notes_choke_end();
    test_encode_upper_zone();
    test_encode_expression();
    test_ump_note_expr();
    if (failed) {
        fprintf(stderr, "%d of %d checks failed\n", failed, checks);
        return 1;
    }
    printf("ok %d\n", checks);
    return 0;
}
