# Development history

What has been built so far, and what was in progress when work moved from
OpenAI Codex to Claude Code (December 2026). Rebuilt from git history and 33
Codex sessions run in this repo between 30 July and 27 November 2026.

Add new entries at the top of **Recent work** as sessions finish.

## Open threads (unfinished when Codex stopped)

1. **E-paper display PIB is not working** (`firmware/pib/epaper_display`).
   - Panel: DKE `DEPG0750RWF65CF60HP`, 7.5" 800×480 black/white/red, ribbon
     `FPC-8612`, sold as a bare panel with no datasheet. Controller assumed to be
     UC8179-family but **not confirmed**.
   - Driver board: first a Seengreat Rev 1.2 (never worked), now a **Waveshare
     E-Paper Driver HAT Rev 2.3**, `RESE` switch set to B.
   - Pico wiring: VCC→3V3, PWR→GPIO7 (driven high by firmware), DC→GPIO8,
     CS→GPIO9, CLK→GPIO10, DIN→GPIO11, RST→GPIO12, **BUSY→GPIO14** (moved from
     GPIO13). Software SPI at 500 kHz currently.
   - Image format: 96,000-byte `.bin` (48,000 black plane + 48,000 red plane).
   - All 6 files carry version 1.0.0 and `test_display.py` prints an upload
     manifest, so you can see whether every file on the Pico is current.
   - What testing showed: BUSY goes low for ~97 ms after the power-on command
     (`0x04`), so BUSY, SPI and power work for at least that command. After the
     refresh command (`0x12`), BUSY never goes low and nothing appears on the
     panel, only a faint flicker. Several init sequences were tried, including
     one from a seller demo for the related `86BF` revision. None worked.
   - Codex's conclusion: stop changing the driver blindly. Needs either a
     verified init sequence for this exact panel revision, or a different
     panel that Waveshare supports (their 7.5" (B) V2).
2. **MB7 DFPlayer folder playback.** MB7 can only play by SD-card index
   (`{"play_track":N}`), which depends on the order files were copied onto the
   card. You asked about playing files in folders. Codex proposed adding the
   DFPlayer folder/file command (`0x0F`, e.g. `/02/004.mp3`) but it was **not
   implemented**.
3. **MB10** — you said "moving to MB10", then switched to MB7 before anything
   was done. Nothing pending was recorded.
4. The active `firmware/morseboard/board_config.py` is the **MB-007** profile
   (since 2026-12-08). Swap it before uploading to any other board.

## Recent work (newest first)

- **2026-12-27** — Altar Pi Display: full-screen looping video behind the
  symbols (`video.py`, decoded by ffmpeg), with cross-fades. Switched with the
  new `cmd/background` or the settings page; `state` gained a `video` field and
  `cmd/reset` returns to the start-up video. `add_video.sh` converts clips.
  Drawn at 1280x720 and enlarged by the GPU, because pushing full 1920x1080
  frames managed only about 27 fps on the Pi 5; frames are timed to exact deadlines.
  Measured 30.0 fps with no gaps over 50 ms at 1920x1080 and 1366x768 output.

- **2026-12-27** — Altar Pi Display PIB added (`firmware/pib/altar_pi_display/`):
  CPython/pygame on a Raspberry Pi 5 (AlterPi, 192.168.0.142), five rotary
  encoders on GPIO, settings web page on port 8080, systemd services, boots to
  console. MQTT moved to the MorseFlow layout (`morseflow/prodigy/cmcm/altar`):
  settled `wheels` event after 1 s still, commands for symbols, wheel
  positions, reset and solved/fail effects. Tested on the Pi with a test broker
  (all commands, bad payloads, LWT, heartbeat) and confirmed connected to the
  room broker; dials 2–5 not yet wired and a power-cut reboot not yet tested.
  Supersedes the Pico + OLED prototype in `firmware/pib/alter_display/`.

- **2026-12-08** — MB7 vampire LEDs: `NeoPixelChasePort` now also takes
  individual pixel commands (`pixels_on`/`pixels_off` with one colour, or a
  `pixels` map of number→colour, drawn over the thirds), a `rainbow` effect
  (rotating rainbow, breathing every 2 s, 40% cap) and a `pulse` effect (all
  pixels fade together, red at 2 Hz by default, `color`/`hz` overridable).
  Effects redraw every 40 ms from `update()` without marking state changed, so
  they don't publish MQTT state each frame. Host simulation passed (MB4 clock
  behaviour unchanged); not yet run on the board.

- **2026-12-08** — MB7 port 7 NeoPixels added to firmware. The existing
  `NeoPixelChasePort` (MB4 clock) has new optional `segments` (explicit pixel
  lists per position) and `step_ms` settings, and `cycle` works as an alias for
  `test_flash`. MB7 config: vampire LEDs (`vampire_leds`), 32 px on Signal B with three positions = top/
  middle/bottom thirds, warm white (102, 56, 16), 2 s steps. Checked in a host
  simulation with `machine`/`neopixel` stubbed; not yet run on the board.

- **2026-12-08** — MB7: NeoPixels on port 7 (5, now 32, 16 down the left
  then 16 up the right; script v1.2.0 cycles warm-white top/middle/bottom
  thirds at 0.5 Hz (end rows of each third left off), rainbow chase kept as `chase()`), first said Signal A (GPIO13);
  test script switched to Signal B (GPIO27, v1.0.1) to try that. Added
  `firmware/morseboard/test_scripts/neopixel_rainbow_test.py` (standalone
  rainbow pulse; `solid()`/`off()`). Not yet run on the board; colour order
  unknown. Not in the MB7 firmware config yet.

- **2026-12-08** — MB7: adding props. Latch lock 8 added on port 6 Signal A
  (`cmd/latch_lock/8`), alongside lock 1 on port 5. `board_config.py` now
  holds the MB-007 profile. Uploaded and confirmed working on the board.
  Ports 7–8 still free.

- **2026-12-06** — Added `firmware/morseboard/test_scripts/pcf8575_test.py`,
  a bench test for PCF8575 I2C port expanders. Plan: drive 10 LEDs from a
  Morseboard, each through an LED driver board. One PCF8575 has 16 general I/O
  pins (P00–P07, P10–P17; "P1x" means port 1, not input), so one expander is
  enough. Two boards are set up at **0x20** and **0x21** (A0 bridged to VCC)
  in case more I/O is needed. The test now pulses all outputs at 1 Hz (v1.1.0).
  **Decision:** the loads are 5V flickering flame LEDs switched by 4-channel
  opto-isolated MOSFET modules (3.7–27V, HIGH switches a channel on). The
  PCF8575 can't drive the optocouplers because its HIGH is too weak, so a
  **PCA9685** was bought to replace it, arriving for testing on 2026-12-07.
  Use the PCA9685 as on/off only: PWM dimming breaks the LEDs' built-in
  flicker. Leave the PCA9685's V+ unconnected.

- **2026-11-27** `12f8244` — MB4: latch lock 4 on port 6 Signal A, deadbolts
  and clock confirmed working. E-paper changes committed in their unfinished
  state.
- **2026-11-20** `2a95e89` — MB4 clock face: 24 NeoPixels on port 8 Signal B,
  inner ring LEDs 1–12 and outer ring LEDs 13–24 each map to positions 1–12.
  Off at boot. MQTT controls on `cmd/port/8`: `test_flash` start/stop (blue
  chase), `test_image: "rgb"`, `test_off`, flash numbers for a set time, turn
  numbers on/off. MB4 door deadbolts on port 7: `door_AB` (A) / `door_BC` (B),
  HIGH = locked, both LOW at boot. MB2 cross drop: default 500 ms, max 1000 ms.
- **2026-11-20** — e-paper bring-up on the Waveshare HAT (see open thread 1).
- **2026-11-15** `812b874` — Temple Display PIB: Pico W driving a MedeaWiz
  Sprite 4K over TTL serial, using physical buttons or a small HTTP interface.
- **2026-11-11** — e-paper switched from a Waveshare 7.3" seven-colour panel
  to the DKE black/white/red panel. The driver was rewritten for UC8179 with
  two image planes and an offline `DISPLAY_TEST_MODE`.
- **2026-11-03** `fcd52d0` — MB7: DFPlayer over MQTT (`cmd/audio`:
  `play_track`, `volume`, `stop`), latch lock 1 on port 5 Signal A.
- **2026-11-02** `cf5c2b0` — MB6 publishes angle key points over MQTT.
- **2026-10-29** `779784b`, `f6a0d59`, `b1a47fd` — MB6 bookshelf and door-knob
  firmware; MB3 Beasts RFID readers.
- **2026-10-18** — MB6 bookshelf: 10 books with in/out reed switches in a
  diode matrix on GPIO0–8. Took a long debug session; the fix was in how the
  matrix pins are driven and read.
- **2026-10-02** — DoorKnobPuzzle PIB (`firmware/pib/door_knob_puzzle`): W5500
  Pico 2 with its own pinout, same MQTT conventions as the Morseboards.
- **2026-10-01** — Alter Display OLED test (`tools/alter_display_oled_test`,
  `firmware/pib/alter_display`): 10 portrait images cycled every 2 s.
- **2026-09-26 – 09-29** — MB10: DFPlayer, Hang the Dolls RFID readers, profile
  activated. MB1 and MB7 candles moved to MQTT control. MB2 ports 4–5 marked
  broken.
- **2026-08-12 – 08-28** — RFID PIB plus MB1 demon seals; MB2 demon knocker
  sequences; first e-paper PIB; board status log.
- **2026-07-30** — Project scaffold: Morseboard runtime, MQTT gated on network
  readiness, REPL recovery window at boot, CMCM docs.
