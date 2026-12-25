// zynmpe from C++ (tests/native/zynmpe/test_zynmpe.py): the headers in a C++17 translation unit, the C objects
// linked, and the parts in a row as a standalone MPE host would use them (Anton's standalone mode): an MPE
// controller's input decoded (its zone learned from its MCM), its notes on voices (mpe_alloc), the voices encoded
// for an MPE synth (the setup, the notes on member channels, per-voice bend), a lower-zone host and an upper-zone one
// (the controller's and the synth's upper zone, a 24-semitone member range). Prints the synth's messages.

#include <cstdio>
#include <vector>

#include "mpe_alloc.h"
#include "mpe_decode.h"
#include "mpe_encode.h"
#include "mpe_ump.h"
#include "mpe_zones.h"

static std::vector<mpe_msg> sent;

static void send(const mpe_msg* m, int n) {
    for (int i = 0; i < n; ++i)
        sent.push_back(m[i]);
}

// A host: the controller's messages in (the zone learned from its MCM), the synth's out on the encoder's zone
// (upper: the MCM on 16, the members from 15 down) with its member bend range (the bend setup sent if not 48)
static void host(const char* name, const uint8_t (*in)[3], int n_in, int upper, double range) {
    uint32_t counter = 0;
    mpe_decoder dec;
    mpe_decode_init(&dec, MPE_DEC_NOTES | MPE_DEC_STANDINS, &counter, 4, 2.0, 48.0);
    dec.zones.learn = 1;
    zm_allocator alloc;
    zm_alloc_init_poly(&alloc, 2, 0);
    mpe_encoder enc;
    mpe_encode_init(&enc, 2);
    mpe_encode_set_zone(&enc, upper ? MPE_ENC_UPPER : MPE_ENC_LOWER);
    mpe_encode_set_bend(&enc, range != 48.0, range, 2.0);
    sent.clear();
    mpe_msg setup[MPE_ENC_MAX_SETUP_MSGS];
    send(setup, mpe_encode_setup(&enc, 1, setup));
    int zone_events = 0;
    for (int m = 0; m < n_in; ++m) {
        mpe_event ev[MPE_DEC_MAX_EVENTS];
        int pass;
        int n = mpe_decode(&dec, in[m], 3, 0, ev, &pass);
        for (int i = 0; i < n; ++i) {
            zm_voice_event vev[ZM_ALLOC_MAX_EVENTS];
            mpe_msg out[MPE_ENC_MAX_VOICE_MSGS];
            int k = 0;
            if (ev[i].kind == MPE_EV_ZONES)
                ++zone_events;
            if (ev[i].kind == MPE_EV_NOTE_ON)
                k = zm_alloc_note_on_id(&alloc, ev[i].chan, ev[i].note, ev[i].velocity, ev[i].id, vev);
            else if (ev[i].kind == MPE_EV_NOTE_OFF)
                k = zm_alloc_note_off_id(&alloc, ev[i].chan, ev[i].note, ev[i].velocity, ev[i].id, vev);
            for (int j = 0; j < k; ++j)
                send(out, mpe_encode_voice(&enc, &vev[j], 0, out));
            if (ev[i].kind == MPE_EV_NOTE_EXPR && ev[i].dim == MPE_DIM_PITCH && !ev[i].master) {
                int v = zm_alloc_voice_of_id(&alloc, ev[i].id);
                if (v >= 0) {
                    mpe_msg b;
                    int q;
                    b.size = (uint8_t)mpe_encode_expr(MPE_ENC_PITCH, 0, ev[i].value, range, mpe_encode_chan(&enc, v),
                                                      b.data, &q);
                    send(&b, 1);
                }
            }
        }
    }
    std::printf("%s zones %d events %d\n", name, mpe_zones_get(&dec.zones), zone_events);
    for (const auto& m : sent) {
        for (int i = 0; i < m.size; ++i)
            std::printf("%s%02x", i ? " " : "", m.data[i]);
        std::printf("\n");
    }
}

int main() {
    // a lower-zone controller (its MCM: 15 members), a note on member channel 2, a bend there, its note off; a
    // lower-zone synth
    const uint8_t lower[][3] = {{0xB0, 101, 0}, {0xB0, 100, 6}, {0xB0, 6, 15}, {0x91, 60, 100}, {0xE1, 0, 0x60},
                                {0x81, 60, 0}};
    host("lower", lower, 6, 0, 48.0);
    // an upper-zone controller (its MCM on 16: 15 members), a note on member channel 15, a bend there (+24 of 48),
    // its note off; an upper-zone synth with members of 24 semitones (the bend +24 of 24: the top)
    const uint8_t upper[][3] = {{0xBF, 101, 0}, {0xBF, 100, 6}, {0xBF, 6, 15}, {0x9E, 60, 100}, {0xEE, 0, 0x60},
                                {0x8E, 60, 0}};
    host("upper", upper, 6, 1, 24.0);
    return 0;
}
