# Remote surface: a kit controls another zynthian

A zynthian with a kit (encoders, switches, display; e.g. a Pi 4 with the V4 kit) can control another
zynthian (e.g. the Duet tablet) over that one's UI websocket. Both stay full instruments with their own
chains; remote mode only decides where the kit's controls go.

Typical setup: the Pi is the NetJACK2 master (audio and MIDI devices), the Duet its slave in
box-zynthian mode, both on a wired link (Pi 172.16.46.1, Duet 172.16.46.2).

## Setup

On the controlled zynthian (the Duet):

- `ZYNTHIAN_UI_WS_BIND=172.16.46.2`: its UI websocket (port 8370) on the wired link (by default it
  listens on localhost only). No password: the link is a dedicated cable or switch.

On the kit's zynthian (the Pi):

- `ZYNTHIAN_REMOTE_HOST=172.16.46.2` (`host` or `host:port`; the port is 8370 by default).
- A custom switch with the UI action `REMOTE_TOGGLE`, e.g. S1 (the V4 kit's first custom switch):
  its short push turns remote mode on and off.
- Python's `websocket-client` (the norns engine needs it too).
- norns' fonts in `/usr/share/norns/resources` (the norns package) for norns' screen text in its own
  faces; without them a default face.

## Remote mode

- `REMOTE_TOGGLE` connects to the other zynthian. A lost connection ends remote mode (with a note on
  the display); the kit controls its own zynthian again.
- The encoders go to the other zynthian as `ZYNPOT i,d`, the four standard switches as
  `ZYNSWITCH i,S|B|L`, a custom switch as the CUIA it is configured to (its push action on the push,
  else its short / bold / long one, the ALT ones in ALT mode). `REMOTE_TOGGLE` never goes, so remote
  mode can always be left. A norns chain there turns its E1-E3 and pushes K1-K3 as with its own kit.
- The display shows what the other zynthian shows of its active chain:
  - its norns screen (the display list, drawn sharp at any size), else its screen's list and selection;
  - the arc's rings, 2 x 2 beside the encoders: ring n by encoder n (0 top left, 1 bottom left,
    2 top right, 3 bottom right, as the V4 kit's encoders);
  - a bar with "REMOTE", the other zynthian's host name and its title.
- The other zynthian shows the active chain's ease-mpe grid over its whole window, on every screen,
  only the grid (the kit shows norns' screen and the arc), until the kit leaves remote mode or the
  connection drops.

## Websocket streams

The controlled zynthian's feeds (zynqt/remote_feeds.py), read only while someone is subscribed:

- `remote_surface`: subscribed while a kit controls it; its value is the host name. The ease-mpe
  overlay is fullscreen meanwhile.
- `norns_screen`: `{"chain_id", "gen", "dlist"}`, the active norns chain's display list (base64, "ND"
  format, zyngui/zynthian_norns_dlist.py), when its generation moves; `{"chain_id": null}` without a
  norns chain.
- `arc_state`: `{"chain_id", "rings", "levels"}`, each ring's 64 LED levels as 64 hex digits;
  `{"chain_id": null}` without an arc.

The kit (zynqt/remote.py) also subscribes to `screen_state`, and sends CUIAs as any websocket client.

## Not yet

- Transport sync between the two zynthians (tempo, start / stop, position).
- Encoders turning the arc's rings (the rings are shown only).
- More modes on the other custom switches.
