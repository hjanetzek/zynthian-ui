/* zynring.h's per-note expression and PARAM helpers (N3): the encodings round trip, the clamping at +-48 semitones
   and 0..1, the centre, the UMP bit layout (MIDI 2.0 M2-104-UM §7.4: mt 0x4, status, note, index, 32-bit data),
   unknown messages decoded as none. Prints "ok expr" */
#include "zynring.h"

#include <math.h>
#include <stdio.h>

static int fails = 0;
#define CHECK(c)                                                                                                      \
    do {                                                                                                              \
        if (!(c)) {                                                                                                   \
            printf("FAIL %s:%d %s\n", __FILE__, __LINE__, #c);                                                       \
            ++fails;                                                                                                  \
        }                                                                                                             \
    } while (0)

static void words(const uint8_t* d, uint32_t* w) {
    memcpy(w, d, 8);
}

int main(void) {
    uint8_t d[8];
    uint32_t w[2];
    uint8_t note;
    double v;
    /* the centre: 0 semitones is 0x80000000, the note in word 0 */
    CHECK(zynring_ump_expr_encode(ZYNRING_EXPR_PITCH, 60, 0.0, d) == 0);
    words(d, w);
    CHECK(w[0] == 0x40603C00u && w[1] == 0x80000000u);
    CHECK(zynring_ump_expr_decode(d, &note, &v) == ZYNRING_EXPR_PITCH && note == 60 && v == 0.0);
    /* linear over +-48: +12 is a quarter up, -48 the bottom, past it clamped (reported) */
    zynring_ump_expr_encode(ZYNRING_EXPR_PITCH, 61, 12.0, d);
    words(d, w);
    CHECK(w[1] == 0xA0000000u);
    CHECK(zynring_ump_expr_encode(ZYNRING_EXPR_PITCH, 61, -48.0, d) == 0);
    words(d, w);
    CHECK(w[1] == 0);
    CHECK(zynring_ump_expr_encode(ZYNRING_EXPR_PITCH, 61, -60.0, d) == 1);
    words(d, w);
    CHECK(w[1] == 0);
    CHECK(zynring_ump_expr_encode(ZYNRING_EXPR_PITCH, 61, 100.0, d) == 1);
    words(d, w);
    CHECK(w[1] == 0xFFFFFFFFu);
    zynring_ump_expr_decode(d, NULL, &v);
    CHECK(fabs(v - 48.0) < 1e-6);
    CHECK(zynring_ump_expr_encode(ZYNRING_EXPR_PITCH, 61, NAN, d) == 0);
    words(d, w);
    CHECK(w[1] == 0x80000000u);
    /* round trips: pitch within 48 / 2^31 semitones, pressure and timbre within 2^-32 */
    for (int i = -4800; i <= 4800; i += 7) {
        double s = i / 100.0;
        zynring_ump_expr_encode(ZYNRING_EXPR_PITCH, 64, s, d);
        CHECK(zynring_ump_expr_decode(d, &note, &v) == ZYNRING_EXPR_PITCH && note == 64);
        CHECK(fabs(v - s) <= 48.0 / 2147483648.0);
    }
    for (int i = 0; i <= 1000; ++i) {
        double p = i / 1000.0;
        CHECK(zynring_ump_expr_encode(ZYNRING_EXPR_PRESSURE, 70, p, d) == 0);
        words(d, w);
        CHECK(w[0] == 0x40A04600u);
        CHECK(zynring_ump_expr_decode(d, &note, &v) == ZYNRING_EXPR_PRESSURE && note == 70);
        CHECK(fabs(v - p) <= 1.0 / 4294967296.0);
        CHECK(zynring_ump_expr_encode(ZYNRING_EXPR_TIMBRE, 71, p, d) == 0);
        words(d, w);
        CHECK(w[0] == (0x40004700u | ZYNRING_UMP_RPNC_TIMBRE));
        CHECK(zynring_ump_expr_decode(d, &note, &v) == ZYNRING_EXPR_TIMBRE && note == 71);
        CHECK(fabs(v - p) <= 1.0 / 4294967296.0);
    }
    /* 0..1 clamped (reported), 1.0 the top */
    CHECK(zynring_ump_expr_encode(ZYNRING_EXPR_PRESSURE, 1, 1.5, d) == 1);
    words(d, w);
    CHECK(w[1] == 0xFFFFFFFFu);
    CHECK(zynring_ump_expr_encode(ZYNRING_EXPR_TIMBRE, 1, -0.5, d) == 1);
    words(d, w);
    CHECK(w[1] == 0);
    CHECK(zynring_ump_expr_encode(ZYNRING_EXPR_TIMBRE, 1, 64.0 / 127.0, d) == 0);
    zynring_ump_expr_decode(d, NULL, &v);
    CHECK(fabs(v - 64.0 / 127.0) < 1e-9);
    CHECK(zynring_ump_expr_encode(7, 1, 0.5, d) == -1);
    /* not one of the three: a reserved per-note controller, another status, a MIDI 1.0 message type */
    w[0] = 0x40003C00u | ZYNRING_UMP_RPNC_VOLUME;
    w[1] = 123;
    memcpy(d, w, 8);
    CHECK(zynring_ump_expr_decode(d, &note, &v) == ZYNRING_EXPR_NONE);
    w[0] = 0x40903C00u;     /* a MIDI 2.0 note on */
    memcpy(d, w, 8);
    CHECK(zynring_ump_expr_decode(d, &note, &v) == ZYNRING_EXPR_NONE);
    w[0] = 0x20A03C40u;     /* a MIDI 1.0 channel voice message */
    memcpy(d, w, 8);
    CHECK(zynring_ump_expr_decode(d, &note, &v) == ZYNRING_EXPR_NONE);
    /* the group and channel are ignored */
    zynring_ump_expr_encode(ZYNRING_EXPR_PRESSURE, 50, 0.25, d);
    words(d, w);
    w[0] |= 0x050F0000u;
    memcpy(d, w, 8);
    CHECK(zynring_ump_expr_decode(d, &note, &v) == ZYNRING_EXPR_PRESSURE && note == 50 && fabs(v - 0.25) < 1e-9);
    /* PARAM: u32 id + f32 amount, native order */
    uint32_t pid;
    float amt;
    zynring_param_encode(0xDEADBEEFu, -0.125f, d);
    words(d, w);
    CHECK(w[0] == 0xDEADBEEFu);
    float f;
    memcpy(&f, d + 4, 4);
    CHECK(f == -0.125f);
    zynring_param_decode(d, &pid, &amt);
    CHECK(pid == 0xDEADBEEFu && amt == -0.125f);
    if (fails)
        return 1;
    printf("ok expr\n");
    return 0;
}
