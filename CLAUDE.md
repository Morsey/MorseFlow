# MorseFlow — notes for Claude

Escape-room prop control firmware (MicroPython). First room: **The Curse of
Mount Clifton Manor** (`cmcm`). Game logic lives in a **separate project**
(Node-RED room runner) that is not in this repo — this repo only holds firmware,
docs, and example flows. Talk to it only through the MQTT contract in
`docs/mqtt.md` and `docs/cmcm/mqtt-topics.md`; don't change topics or payloads
without saying so, because the other codebase depends on them.

## Start of every session

1. Read **Current focus** below.
2. Read `docs/dev-history.md` (what's been built and open threads; covers the
   earlier Codex sessions) and `docs/improvements.md` (review backlog).
3. For board-specific work, check `docs/cmcm/boards.md` and
   `docs/cmcm/board-status-log.md`.

## How the user works (standing instructions, carried over from Codex)

- Whenever code changes, keep the documentation up to date in the same change.
- **Always list exactly which files need re-uploading to the board** after a
  change, including indirect dependencies (e.g. `debug.py`).
- Work is usually per board: "working on MB4" means `mb_004.py`. Keep
  `board_config.py` and the matching `board_configs/mb_0NN.py` identical.
- When asked for MQTT commands, give the full topic and JSON payload
  (`mosquitto_pub` example if useful).
- Assume prop 5V power is always on; power control is only for reset/recovery.
- Each PIB folder must be self-contained (all files it needs live in it).
- Make code/config edits only when instructed. Otherwise read, explain and
  recommend. Keeping these continuity docs (CLAUDE.md, `docs/dev-history.md`,
  `docs/improvements.md`) up to date is pre-approved.
- "Store this, don't act yet" / "just get up to speed" means read only, no edits.
- Commit/push only when asked; leave unrelated working-tree changes out of a
  commit unless told "commit all".

## End of every session (or after a meaningful change)

- Update **Current focus** (what was done, what's next, anything half-finished).
- Tick off or add items in `docs/improvements.md`.
- If a board's wiring/config changed, update `docs/cmcm/boards.md` and
  `docs/cmcm/mqtt-topics.md` to match the `board_configs/` file.
- Log bench/upload results in `docs/cmcm/board-status-log.md`.

## Layout

- `firmware/morseboard/` — shared runtime for the 10 Morseboards (MB-001..MB-010),
  WIZnet W5500-EVB-Pico/Pico2, wired Ethernet only.
  - `app.py` main cooperative loop; `hardware.py` all port types + dispatch;
    `mqtt_service.py` topics/commands; `mqtt_client.py` bundled MQTT client;
    `config.py` defaults; `board_configs/mb_0NN.py` per-board profiles.
  - `board_config.py` = the profile currently being deployed (a copy of one
    `board_configs/` file). Check its `BOARD_ID` before uploading.
  - `test_scripts/` — bench tests, copied to the board manually, not runtime.
- `firmware/pib/` — "Prop Interface Boards": standalone or "clever" props
  (RFID reader, door-knob puzzle, e-paper, alter OLED display, temple display
  on Pico W, ToF sensor, and `altar_pi_display`, which is CPython on a Raspberry
  Pi, not MicroPython). Each folder is self-contained and deployed on its own;
  several carry their own copies of mqtt/ethernet/debug modules (these have
  drifted from morseboard's).
- `tools/` and `firmware/pib/*/test_*.py` — test/bring-up code, not production.
- `References/` — old prototypes kept for reference; don't edit or import.
- `docs/` — architecture, hardware, MQTT, and `docs/cmcm/` room-specific notes.
- `node-red/flows/` — starter examples only; production flows live elsewhere.

## Firmware rules

- MicroPython on RP2040/RP2350. No CPython-only libraries; keep memory use low.
- Main loop must never block: no `sleep` in runtime code, timed actions use
  `ticks_ms`/`ticks_add`/`ticks_diff` deadlines advanced in `update()`.
- Boot and reconnect must leave outputs in safe defaults (outputs LOW, relay off,
  deadbolts released). Anything that drives a solenoid/coil needs a max on-time.
- Files are uploaded flat to the board root via VS Code MicroPico, so keep
  modules as single top-level files (no packages).
- MQTT topic root: `morseflow/<site>/<room>/<board_id>/`, with `status`,
  `state` (retained), `event`, and `cmd/...`.
- There is no automated test suite; verification is on real hardware. Say
  clearly what was and wasn't tested on a board.

## Current focus

_Last updated 2026-12-27._

- **Altar Pi Display** added in `firmware/pib/altar_pi_display/` (Raspberry Pi
  5, CPython, MQTT root `morseflow/prodigy/cmcm/altar`). Running on AlterPi.
  Still to do: wire and test dials 2–5, power-cut reboot test, Node-RED flow
  for the `wheels` event.
  Background videos added (`video.py`, `cmd/background`); clips live only on
  the Pi in `videos/`, not in git.
- **MB7: adding more props** (user's current work). Lock 8 added on port 6
  Signal A; uploaded and confirmed working. Port 7 Signal B: 32 NeoPixels, bench
  test passed; now in firmware as `vampire_leds` on `cmd/port/7`
  (thirds, individual pixels, rainbow, red 2 Hz pulse), not yet uploaded. Port 8 free. Active `board_config.py` is now
  MB-007. Folder playback (backlog 22) deferred while props are added.
- Moved from Codex to Claude Code. History and open threads recorded in
  `docs/dev-history.md`. Open: e-paper panel won't refresh; MB7 folder playback
  not built; MB10 untouched.
- Flame-LED driver: PCA9685 being tested on 2026-12-07, replacing the PCF8575
  (see `docs/dev-history.md`). A PCA9685 test script (scan, 1 Hz pulse,
  `on(n)`/`off(n)`, full on/off only) was offered but not yet requested.
- Repo reviewed; findings recorded in `docs/improvements.md`. None fixed yet.
- Suggested next step: the high-priority MQTT client reliability items (1–5),
  then the solenoid max on-time caps (7).
