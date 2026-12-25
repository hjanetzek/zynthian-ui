# zynmpe: the shared MPE library

`zynlibs/zynmpe` is plain C for MPE (MIDI Polyphonic Expression) input and output. It has no JACK or zynthian
dependencies, a fixed-size state, and no allocation or locks in the per-event paths. It is GPL-3.0-or-later and
works from C and C++ (`extern "C"` headers). Its users:

| User | What it takes | How |
|---|---|---|
| zynmod's MPE expander ([zynmod.md](zynmod.md) "Per-note modulation") | all five parts | compiled into libzynmod (`zynlibs/zynmod/CMakeLists.txt`: `ZYNMPE_SOURCES`) |
| zyncoder's ZynMidiRouter: an MPE device's zones, learned from its MCM (`zmip_set_mpe_zones`, `zmip_set_mpe_auto`) | `mpe_zones` | a byte-identical copy (`mpe_zones.h`, `mpe_zones.c` at zyncoder's top, next to `zynring.h`) |
| Anton (anton-ctrl's libanton, standalone mode) | all five (`mpe_ump` since N3) | a vendored copy (with zynring.h) |

**The master copy is here.** A vendored copy is never edited where it lives: change `zynlibs/zynmpe`, then copy the
files over. `tests/native/zynmpe/test_zynmpe.py` compares zyncoder's copy with the master (it skips when the zyncoder
checkout has no copy). `mpe_zones.c` and `.h` build on their own; the other parts include `mpe_zones.h`
(`mpe_decode`) and `mpe_alloc.h` (`mpe_encode`); `mpe_ump` includes `mpe_decode.h` and `zynring.h` (in `zynlibs/`:
vendor it with it).

Build: `zynlibs/zynmpe/build.sh` (CMake: a static, position-independent `libzynmpe.a`, for a standalone check).
zynmod compiles the sources itself, and the packages need nothing extra. Tests: `tests/native/zynmpe` (unit tests
plain and under ASan + UBSan, the headers from C++, the parts chained as a standalone host would use them).

Channels are 0..15 (MIDI's 1..16). Note ids follow zynring's layout ([architecture.md](architecture.md), zynthian-stuff
research/2026-12-22-note-ids-design.md §2.3): `origin << 28 | counter`, bit 31 0, counter ≠ 0, 0 for none.

## mpe_zones: an input's zones

```c
mpe_zones z;
mpe_zones_init(&z, plain_range, member_range);  // no zones (plain), not learning; bend ranges in semitones
mpe_zones_set(&z, lower_members, upper_members); // 0..15 each, 0: no zone
mpe_zones_set_mode(&z, MPE_MODE_PLAIN | _LOWER | _UPPER | _BOTH);  // 15 / 15 / 7 + 7 (both: as they are if both)
z.learn = 1;                                     // an MCM on channel 1 or 16 sets its zone
int r = mpe_zones_cc(&z, chan, cc, value);       // MPE_CC_KIND(r): _OTHER, _RPN (RPN/NRPN traffic), _MCM (an MCM's
                                                 // data entry); MPE_CC_CHANGES(r): _ZONES, _RANGE (what changed)
mpe_zones_mcm(&z, chan, members);                // an MCM applied directly: 1 if the zones changed
mpe_zones_mark(&z, chan, master);                // what a source that knows the zones says (the router's ring flags)
mpe_zones_role(&z, chan);                        // MPE_ROLE_PLAIN, _MEMBER, _MASTER
mpe_zones_in_zone(&z, chan);  mpe_zones_zone_of(&z, chan);  mpe_zones_get(&z);  // lower | upper << 8
z.bend_range[chan];                              // semitones now
```

- **Zones:** the lower zone has master channel 1 and members from 2 up. The upper zone has master 16 and members
  from 15 down. An upper zone of 15 has channels 15..1 as members.
- **An MCM** (RPN 6: CC 101 0, CC 100 6, CC 6 members) is applied while `learn` is set, and only on channel 1 or 16.
  It makes the two zones overlap? The other zone shrinks (MPE allows at most 14 members in both), and a zone shrunk
  to nothing ends. An NRPN selection (CC 99 / 98) deselects the RPN.
- **Bend ranges:** a member channel gets `member_range`, plain and master channels `plain_range`, whenever the zones
  change (an MCM sets them again, also one that keeps the zones). RPN 0 (CC 6 semitones, CC 38 cents) until the next
  change:
  - on a **member channel** it sets **every member channel of that zone**. MPE 1.0 (MMA RP-053, §2.4 "Pitch Bend
    and Pitch Bend Sensitivity"): "Channels within the same Zone are not permitted to have different Pitch Bend
    Sensitivity values. A receiver must apply the last Pitch Bend Sensitivity message received on any Member
    Channel to all Member Channels in the Zone";
  - on a **master** channel it sets the master's range (the zone's own bend, the same section), on a plain channel
    that channel's.

  `mpe_zones_set_ranges` stores new defaults, and the next change applies them.
- **What changed** (`mpe_zones_cc`'s bits, cheap: set only by an RPN 6 or RPN 0 data entry): `MPE_CC_ZONES` when an
  applied MCM changed the zones (`zones`, `lower_members`, `upper_members`), `MPE_CC_RANGE` when a channel's bend
  range changed (RPN 0; an MCM resetting one RPN 0 had set). A repeated MCM or RPN 0 of the same value sets
  neither. `mpe_zones_mcm` returns 1 when the zones changed.
- **Marks:** a master's message makes its zone known (15 members, or what the other zone leaves). A member's message
  makes a plain channel a member.
- **Threads:** `mpe_zones_update` builds the roles apart and copies them, so a reader in another thread sees old or
  new roles, never all plain in between. There is no further synchronisation, the same as the router's fields
  before.

## mpe_decode: MIDI in, notes and expression out

```c
uint32_t counter = 0;                            // the caller's stand-in counter (may be shared)
mpe_decoder d;
mpe_decode_init(&d, MPE_DEC_NOTES | MPE_DEC_STANDINS, &counter, origin, plain_range, member_range);
d.zones.learn = 1;                               // the zones: d.zones (mpe_zones)
mpe_event ev[MPE_DEC_MAX_EVENTS];
int pass, n = mpe_decode(&d, msg, size, id, ev, &pass);   // id: the message's note id, 0 none
mpe_decode_note_start(&d, chan, ch_vals, master_vals);    // a new note's starting expression (1: zoned)
mpe_pass_master(msg, size, master, out3);        // the message re-channelled onto the master channel (0..15:
                                                 // mpe_encode_master(&e): 0 lower, 15 upper)
mpe_standin_id(&counter, origin);                // the next stand-in id (skips 0 on wrap)
mpe_decode_reset(&d);                            // forget notes and expression, keep the zones
```

| Event (`mpe_event.kind`) | Fields | From |
|---|---|---|
| `MPE_EV_NOTE_ON` | chan, note, velocity, id | note on (`id`: the caller's, else a stand-in with `MPE_DEC_STANDINS`, else 0) |
| `MPE_EV_NOTE_OFF` | chan, note, velocity (release; 64 for a note on with velocity 0), id | note off (`MPE_DEC_NOTES`: the id's note, else the key's oldest) |
| `MPE_EV_POLY_PRESSURE` | chan, note, value 0..1, id | poly pressure |
| `MPE_EV_EXPR` | chan, dim, value | a plain or member channel's bend (semitones over its range), pressure, CC74 |
| `MPE_EV_MASTER` | chan, zone, dim, value | a zone master's |
| `MPE_EV_NOTE_EXPR` | chan, note, id, dim, value, master, zone, on (a note on's starting value) | `MPE_DEC_NOTES`: per note |
| `MPE_EV_SUSTAIN` | chan, on | CC 64 |
| `MPE_EV_ALL_OFF` | chan, master (1: a zone master's, the whole zone), zone | CC 120, 123 |
| `MPE_EV_ZONES` | chan, changed (`MPE_CC_ZONES`, `MPE_CC_RANGE` bits) | an MCM that changed the zones, an RPN 0 that changed a range |

- **Kept values:** each channel's and each zone master's values are kept. A new note starts with its channel's, and
  a zoned note also with its master's (the replay). CC 121 puts a channel's (a master's: its zone's master values)
  back to rest (pitch 0, pressure 0, timbre 64/127) and sets `reset` on those events. It never touches another
  channel's values (a master's leaves the members' own; MPE 1.0 Table 1 has Reset All Controllers at the zone level
  only, and a zone's notes take the master's part from the master values).
- **All notes / sound off** (CC 123, 120) on a member or plain channel ends **that channel's** notes
  (`MPE_DEC_NOTES`), on a zone's master channel **the zone's** (its members' and the master's own; the event's
  `master` 1 and `zone`). Why: a channel mode message is its channel's in MIDI 1.0; MPE 1.0 Table 1 puts CC 120 at
  the zone level (on the master: §1.3, the master "conveys messages that apply to the entire Zone") and says a
  receiver "cannot be expected to respond" on a member channel, so responding there with that channel's notes is
  allowed. It keeps no note hanging, and it is what an encoder's choke means (CC 120 on the voice's member channel,
  `mpe_encode_voice`). The pass rule is unchanged (`MPE_PASS_MASTER`).
- **Zones changed:** `MPE_EV_ZONES` comes when the message changed the zones (an applied MCM) or a bend range (RPN
  0), with `changed`'s bits as `mpe_zones_cc` gives them; the zones are then in `d.zones`. No need to compare
  `mpe_zones_get` before and after. It costs nothing on other messages.
- **Pass rules** (`pass`):
  - `MPE_PASS_NONE`: notes, a member's or plain channel's expression, an MCM, RPN traffic from a non-master.
  - `MPE_PASS_MASTER`: a master's expression, sustain, all off, CC 121, other CCs, program change, RPN traffic from a
    master (send `mpe_pass_master`'s bytes).
  - `MPE_PASS_RAW`: system messages and short ones (send them unchanged).
- **`MPE_DEC_NOTES`:**
  - The decoder keeps up to `MPE_DEC_MAX_NOTES` (32) sounding notes. The oldest is dropped when the table is full.
  - The sustain pedal keeps released notes until it lifts.
  - Channel expression also goes to the channel's notes. A master's goes to the zoned notes of its zone.
  - A note on is followed by its 3 (zoned: 6) starting values.
- **Without `MPE_DEC_NOTES`** (zynmod) there are only channel-level events. The caller maps them onto its voices,
  and a note off without an id goes on with 0 (the allocator ends the key's oldest note).

## mpe_alloc: voices

zynmod's voice allocator, moved from `zynmod_voices.c` / `.h`. Its API (`zm_alloc_*`, `zm_allocator`,
`zm_voice_event`, `ZM_*`) and its behaviour are unchanged: [zynmod.md](zynmod.md) "The allocator", and the header
comment.

- **Kinds:** mono (last-note priority, legato) and poly (up to 16 voices).
- **Notes by id:** stand-ins come from origin 3. A note off without a matching id ends its key's oldest note.
- **Options:** legato, retrigger.
- **The sustain pedal** keeps released keys' voices busy until it lifts.
- **Voice states:** idle, held, sustained, releasing (`ZM_VS_RELEASED`, until `zm_alloc_end`), ended.
- **Steal order:** a free voice first (idle or ended, the oldest), then the oldest releasing one, then the oldest
  note.
- zyngine/zynmod_modulators.py's Python allocators mirror it, and zynmod's parity tests check both.

## mpe_encode: voices out as member channels

```c
mpe_encoder e;
mpe_encode_init(&e, voices);                     // voice v on member channel v + 1 (0-based): the lower zone
mpe_encode_set_voices(&e, voices);
if (mpe_encode_set_zone(&e, MPE_ENC_UPPER)) ++req;  // the upper zone (end the notes first): a setup is due
mpe_encode_chan(&e, v);  mpe_encode_master(&e);  mpe_encode_voice_of(&e, chan);   // the channels
if (mpe_encode_set_bend(&e, send, member_range, master_range)) ++req;   // a changed bend setup asks for a setup
if (mpe_encode_due(&e, req)) n = mpe_encode_setup(&e, req, msgs);       // MCM (+ RPN 0); req served
n = mpe_encode_voice(&e, &voice_event, choke, msgs);                    // ON / OFF / KEYUP's messages
n = mpe_encode_expr(MPE_ENC_PITCH | _PRESSURE | _CC, cc, value, bend_range, mpe_encode_chan(&e, v), m3, &q);
n = mpe_encode_end(&e, msgs);                    // every sounding note off, every bend centred
```

- **The zone:** `MPE_ENC_LOWER` (the default: master channel 1, voice v on member channel v + 2) or `MPE_ENC_UPPER`
  (master 16, voice v on member channel 15 - v), by `mpe_encode_set_zone` (1 if it changed: ask for a setup; end
  the notes first with `mpe_encode_end`). `mpe_encode_chan`, `mpe_encode_master` and `mpe_encode_voice_of` map
  voices and channels; a 16th voice wraps onto the master channel in both. The bend scaling is the same in both
  (the members' range).
- **The setup** (`MPE_ENC_MAX_SETUP_MSGS`):
  - The MCM: CC 101 0, CC 100 6, CC 6 voices, then the null RPN, on the zone's master channel (1 or 16).
  - With the bend setup sent: RPN 0 on the master channel (the master range) and on each member channel (the member
    range, 0..96: semitones and cents), each followed by the null RPN.
  - The request counter is the caller's, and any thread may bump it (zynmod: an atomic). `mpe_encode_due` compares
    it with the one served last.
- **Notes:**
  - A note on with velocity 0 is sent as velocity 1.
  - A steal's note off uses velocity 64, any other note off the release velocity. KEYUP (sustain) sends the member
    channel's note off.
  - A legato return ends the old note first.
- **The choke option:** a voice taken while it still sounds (a steal) or is releasing (the voice event's
  `releasing`, from the allocator's states) gets CC 120 on its member channel before its note on. clapjack turns
  that into a NOTE_CHOKE. A legato take gets none.
- **Expression:**
  - Pitch: semitones over the member channels' bend range as 14 bits (8192 the centre, clamped; range ≤ 0: the
    centre).
  - Pressure: 0..1 as channel pressure. A CC: 0..1.
  - `q` is the quantised value. The caller keeps the last value sent per voice and dimension to skip repeats
    (zynmod's `last_sent`).

## mpe_ump: a note's expression as a note ring's UMP record

N3 (zynthian-stuff research/2026-12-22-note-ids-design.md "N3"): the note rings carry a note's expression as its
own records next to its note on and off, addressed by the note id: flag `ZYNRING_MIDI_UMP`, one 64-bit MIDI 2.0
Channel Voice message in `data` (zynring.h "Per-note expression" has the layouts, the scaling and the rules).

```c
uint8_t data[8];
int clamped;
if (mpe_note_expr_to_ump(&ev, data, &clamped))   // ev: an MPE_EV_NOTE_EXPR (a member's or plain channel's part)
    push(record with flags ZYNRING_MIDI_UMP, size 8, id ev.id, data);
mpe_event e;
if (mpe_ump_to_note_expr(rec->data, rec->id, rec->src_chan, &e))   // a record back as MPE_EV_NOTE_EXPR
    ...;
```

- Pitch: the member channel's bend in semitones (the offset from the note's key) as per-note pitch bend, linear over
  ±48 (`ZYNRING_UMP_BEND_SEMITONES`), clamped (`clamped` says so: Anton counts them).
- Pressure: poly pressure, 0..1. Timbre: registered per-note controller 74, 0..1.
- A zone master's part (`master` 1) isn't converted: master expression stays a channel message with
  `ZYNRING_MIDI_MASTER`.
- Decoding: the three kinds; anything else (a reserved controller, another message) returns 0.

## What stays in zynmod

- The per-voice modulation and the per-note lanes.
- The parents (ZM Arp, "Notes from MIDI tools").
- The note ends (`zynmod_expander_note_end`, the release time and cap).
- The ring input and pair modes.
- The per-source "Repeated key".
- The expression's update steps and the deduplication of what is sent.
- The output order (`x_order`).
- The expander's parameters and counters.

zynmod's ABI (17) is unchanged: no exported function or structure changed. The expander encodes the lower zone
(its channels through `mpe_encode_chan`, `mpe_encode_voice_of` and `mpe_encode_master`, so an upper-zone option
would be its parameter only).

## Later

- **Router-side MPE decoding** (zynthian-stuff research/2026-12-22-note-ids-design.md "Later: MPE decoding in the
  router"): an `mpe_decoder` per input device with `MPE_DEC_NOTES` gives every chain per-note expression by id.
- **Anton:** vendors all four parts. Its notes take origin 4 through `MPE_DEC_STANDINS` (or its own ids). Since
  2026-12-23 (anton-zynthian's findings) it needs no glue for a member's RPN 0, a channel's all notes off, the
  upper zone's encoding or the zones' changes.
- **Sustain** is the decoder's one pedal (any channel's CC 64), and a member's CC 120 / 123 is still passed onto the
  master channel (`MPE_PASS_MASTER`). MPE 1.0 §2.3.1 would ignore zone messages on member channels; not changed.
