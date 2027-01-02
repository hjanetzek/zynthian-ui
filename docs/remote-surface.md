# Remote surface: a kit controls another zynthian

A zynthian with a kit (encoders, switches, display; e.g. a Pi 4 with the V4 kit) can control another
zynthian (e.g. the Duet tablet) over that one's UI websocket. Both stay full instruments with their own
chains; remote mode only decides where the kit's controls go.

Typical setup: the Pi is the NetJACK2 master (audio and MIDI devices), the Duet its slave in
box-zynthian mode, both on a wired link (Pi 172.16.46.1, Duet 172.16.46.2).

## Setup

On the controlled zynthian (the Duet):

- `ZYNTHIAN_UI_WS_BIND=0.0.0.0`: its UI websocket (port 8370) beyond localhost (one address only:
  the box link's alone would lock out local clients, zynctl and webconf's bridge). No password: the
  box link is a dedicated cable or switch, without a firewall.

On the kit's zynthian (the Pi):

- `ZYNTHIAN_REMOTE_HOST=172.16.46.2` (`host` or `host:port`; the port is 8370 by default).
- Custom switches (the V4 kit's S1-S4: zynswitches 4-7), their short push's UI action:
  - S1 `REMOTE_TOGGLE`: remote mode on and off;
  - S2 `CHAIN_MODE`: the active chain's special mode on and off (this zynthian's, or in remote mode
    the other one's);
  - S3 `MODE_SHIFT`: the mode's modifier, held (with select it cycles the pages).
- Python's `websocket-client` (the norns engine needs it too).
- The faces display lists name in `/usr/share/norns/resources` (norns' fonts, the norns package);
  without them a default face.

## Remote mode (S1)

- `REMOTE_TOGGLE` connects to the other zynthian. A lost connection ends remote mode (with a note on
  the display); the kit controls its own zynthian again.
- The encoders go to the other zynthian as `ZYNPOT i,d`, the four standard switches as
  `ZYNSWITCH i,S|B|L`, a custom switch as the CUIA it is configured to (its push action on the push,
  else its short / bold / long one, the ALT ones in ALT mode). `REMOTE_TOGGLE`, `CHAIN_MODE` and
  `MODE_SHIFT` stay on the kit, so remote mode can always be left.
- The display mirrors the other zynthian's screen: its list and selection, a bar with "REMOTE", its
  host name and its title.

## A chain's special mode (S2)

For an active chain whose engine has a remote mode (`zynthian_engine.has_remote_mode`; the norns
engine has one): without remote mode this zynthian's active chain (its screen and arc read here; the
arc needs ease-mpe installed: the engine's grid host), in remote mode the other zynthian's:

- In remote mode the other zynthian shows the chain's ease-mpe grid over its whole window, grid only,
  until the mode ends (S2 again, remote mode off, the connection dropped, or the active chain there
  without one). A local chain's mode ends when the active chain has none.
- The encoders (V4 kit: layer top left, back bottom left, learn/shot top right, select bottom right):
  back, learn and select are the engine's encoders and keys 1-3 (`CHAIN_ENC n,d`, `CHAIN_KEY n,z`, the
  keys pushed and let go, not timed; norns: E1-E3, K1-K3); layer does nothing (yet).
- Pages, S3 held + select cycles them:
  - "screen": the engine's screen maximized (a display list, at a whole-number scale: its pixels on the
    display's grid; norns' pixel fonts without antialiasing, screen.aa(0) honoured);
  - "arc": the four rings 2 x 2, large, ring n by encoder n (0 top left, 1 bottom left, 2 top right,
    3 bottom right); the four encoders turn them (`ARC_RING i,ticks`, 16 ticks a
    detent, 1024 a turn).

Engine hooks (zynthian_engine, defaults: none): `has_remote_mode`, `remote_screen_generation()`,
`remote_screen()` ((generation, display list bytes)), `remote_enc(n, d)`, `remote_key(n, z)`; the
arc comes from the engine's grid host (`surface_host`, ease-mpe's GridHost).

## Websocket streams

The controlled zynthian's feeds (zynqt/remote_feeds.py), read only while someone is subscribed:

- `remote_surface`: subscribed while a kit is in a chain's special mode; its value is the host name.
  The ease-mpe overlay is fullscreen meanwhile.
- `chain_screen`: `{"chain_id", "gen", "dlist"}`, the active chain's screen (base64, "ND" display list
  format, zyngui/zynthian_norns_dlist.py), when its generation moves; `{"chain_id": null}` without a
  chain with a special mode.
- `arc_state`: `{"chain_id", "rings", "levels"}`, each ring's 64 LED levels as 64 hex digits;
  `{"chain_id": null}` without an arc.

The kit (zynqt/remote.py) also subscribes to `screen_state`, and sends CUIAs as any websocket client.

## Not yet

- Transport sync between the two zynthians (tempo, start / stop, position).
- The crow and X/Y pages.
- A use for layer in the special mode.
