# CMCM Board Status Log

Use this log for field status notes after upload or bench testing. Record the
software commit and whether local uncommitted changes were included.

Entries are retained as dated observations and may describe wiring that was
later changed. Use `boards.md`, `props.md`, and the current board config files
for the active assignments.

## 2026-12-08

### mb-007

- Status: uploaded and tested on the board; lock 8 works as expected.
- Uploaded: `board_config.py`, `hardware.py`, `config.py` (from uncommitted
  working tree on top of `12f8244`).
- Change: second latch lock added on port 6 Signal A as lock 8
  (`cmd/latch_lock/8`), same 100 ms pulse/max as lock 1 on port 5.
- Active config prepared: `firmware/morseboard/board_configs/mb_007.py` copied
  to `firmware/morseboard/board_config.py` (replacing the MB-004 profile).
- NeoPixels: 32 on port 7 Signal B, bench test script (thirds cycle) worked.
  Firmware control (`cmd/port/7`: thirds cycle, individual pixels, rainbow,
  red 2 Hz pulse) prepared, not yet uploaded.

## 2026-10-29

### mb-006

- Status: bookshelf and AS5600 doorknob testing complete; active config
  prepared for network installation.
- Network: Ethernet and MQTT enabled using DHCP and broker `cmcm.local`.
- MQTT topic root: `morseflow/prodigy/cmcm/mb-006`.
- REPL test event/status logging disabled for normal operation.
- Bookshelf physical numbering confirmed: GPIO0-GPIO4 map to Books 5/10,
  4/9, 3/8, 2/7, and 1/6.
- Active config: `firmware/morseboard/board_configs/mb_006.py` copied to
  `firmware/morseboard/board_config.py`.

## 2026-10-24

### mb-006

- Status: AS5600 doorknob safe-dial support prepared for installation on the
  special screw-terminal board; awaiting sensor and full-framework bench test.
- Wiring: I2C1 SDA GPIO10, SCL GPIO11, AS5600 address `0x36`.
- Behavior: angle sampled locally every 50 ms; no continuous angle MQTT events.
- Puzzle: configurable direction, target angle, and minimum travel for each
  step; arriving at a target from the wrong direction resets progress, while
  wrong-way movement elsewhere is tolerated; success is published through
  MQTT without operating a local output.
- Configuration: runtime or persistent updates through
  `cmd/doorknob/config`; persistent settings stored in
  `doorknob_config.json`.
- Special-board handling: normal GPIO15 switched-5V control and DFPlayer UART
  are disabled in MB-006 config.
- Test mode: MQTT and Ethernet startup disabled; bookshelf and doorknob events
  are printed as structured messages on the USB REPL.
- Doorknob test display: angle, current target, required direction, combination
  step, accumulated travel, and solved state printed every 250 ms; targets have
  15 degrees of direction-aware overrun allowance.

## 2026-10-19

### mb-006

- Status: bookshelf firmware prepared for installation; full framework build
  awaiting on-board verification.
- Hardware: W5500-EVB-Pico/Pico2 Morseboard.
- Role: ten-book, twenty-reed-switch bookshelf matrix on GPIO0-GPIO8.
- Matrix test: all book in/out sensors confirmed working with the standalone
  scanner.
- Scan behavior: non-blocking 10 ms discharge and 10 ms settle phases per
  column, with three-scan debounce.
- MQTT topic root: `morseflow/prodigy/cmcm/mb-006`.
- Active config prepared: `firmware/morseboard/board_configs/mb_006.py` copied
  to `firmware/morseboard/board_config.py`.
- GPIO ownership: ports 1-4 reserved; DFPlayer disabled because GPIO0/GPIO1
  are used by the matrix.

## 2026-09-29

### mb-007

- Status: prepared for networked candle control.
- Reported by: bench/operator context.
- Hardware: W5500-EVB-Pico/Pico2 Morseboard.
- Role: candle IR inputs and candle outputs on ports 1-3.
- MQTT topic root: `morseflow/prodigy/cmcm/mb-007`.
- IR behavior: sensor changes publish candle events and do not switch outputs
  locally.
- Output behavior: candles start off; MQTT `on` remains on until `off`, with an
  optional `duration_ms` for a timed command.
- Active config prepared: `firmware/morseboard/board_configs/mb_007.py` copied
  to `firmware/morseboard/board_config.py`.

### mb-001

- Status: prepared for networked candle control.
- Reported by: bench/operator context.
- Hardware: W5500-EVB-Pico/Pico2 Morseboard.
- Role: candle IR inputs and outputs on ports 1-2; demon seal RFID readers on
  ports 3-7.
- MQTT topic root: `morseflow/prodigy/cmcm/mb-001`.
- MQTT broker: production hostname `cmcm.local`.
- Candle behavior: IR changes publish events without switching outputs locally;
  outputs start off and remain under MQTT control.
- RFID behavior: unchanged.
- Active config prepared: `firmware/morseboard/board_configs/mb_001.py` copied
  to `firmware/morseboard/board_config.py`.

### mb-010

- Status: Cross on Symbols sensor 2 configured on port 4; awaiting bench test.
- Reported by: bench/operator context.
- Physical input: port 4 Signal B, internal pull-up, active-low reed switch to
  GND; Signal A unused.
- MQTT event: `switch` on `morseflow/prodigy/cmcm/mb-010/event`.
- Input behavior: 50 ms debounce; closed is active and open is inactive.
- Active config prepared: `firmware/morseboard/board_configs/mb_010.py` copied
  to `firmware/morseboard/board_config.py`.

## 2026-09-26

### mb-010

- Status: DFPlayer Mini and Hang the Dolls RFID readers tested successfully.
- Reported by: bench/operator context.
- Hardware: W5500-EVB-Pico/Pico2 Morseboard with DFPlayer Mini.
- Role: MP3/audio player and Hang the Dolls RFID readers.
- Active config prepared: `firmware/morseboard/board_configs/mb_010.py` copied
  to `firmware/morseboard/board_config.py`.
- MQTT topic root: `morseflow/prodigy/cmcm/mb-010`.
- Audio test: track 1 play and immediate stop commands confirmed over MQTT.
- RFID configuration: Doll readers 1-3 assigned to ports 1-3. Signal A is the
  wrong-tag input and Signal B is the correct-tag input.
- RFID test: all three doll readers confirmed working on the bench.
- Notes: MQTT remains enabled through the shared default config. The DFPlayer
  uses dedicated UART0 GPIO0/GPIO1; candle and demon knocker port maps remain
  empty.

### mb-002

- Status: five demon knockers in use and working.
- Reported by: bench/operator context.
- Physical port mapping: knockers 1-5 use ports 1, 2, 3, 6, and 7 respectively.
- Broken ports: physical ports 4 and 5 must not be used.
- Correction: this supersedes the 2026-08-28 note that incorrectly identified
  ports 6 and 7 as broken.
- MQTT topic root: `morseflow/prodigy/cmcm/mb-002`.

## 2026-08-28

### mb-007

- Status: prepared for upload / current active board config.
- Reported by: bench/operator context.
- Hardware: W5500-EVB-Pico/Pico2 Morseboard.
- Role: candles on ports 1-3.
- Active config prepared: `firmware/morseboard/board_configs/mb_007.py` copied
  to `firmware/morseboard/board_config.py`.
- MQTT topic root: `morseflow/prodigy/cmcm/mb-007`.
- Test mode: MQTT disabled for no-network bench testing.
- Notes: candle hardware matches MB-001 candle ports; Signal A drives the candle
  LED output and Signal B reads the IR lit-detected input. Each configured LED
  lights for 5 seconds at power-up. One IR trigger turns the matching LED on
  for 5 seconds. In this no-network test mode, active IR level triggers are
  accepted without requiring a clean idle-to-active edge. MQTT disabled also
  stops the firmware from starting Ethernet or searching for the network.

### mb-002

- Status: ports 6 and 7 are broken.
- Reported by: bench/operator context.
- Hardware: W5500-EVB-Pico/Pico2 Morseboard.
- Impact: logical demon knockers/LEDs 4 and 5 were mapped to physical ports 6
  and 7, so those outputs should be treated as unavailable on this board until
  moved or repaired.
- MQTT topic root: `morseflow/prodigy/cmcm/mb-002`.

## 2026-08-22 14:36 BST

### mb-001

- Status: prepared for upload / current active board.
- Reported by: bench/operator context.
- Hardware: W5500-EVB-Pico/Pico2 Morseboard.
- Role: candles on ports 1-2; demon seal RFID readers on ports 3-7.
- Active config prepared: `firmware/morseboard/board_configs/mb_001.py` copied
  to `firmware/morseboard/board_config.py`.
- MQTT topic root: `morseflow/prodigy/cmcm/mb-001`.
- Firmware version: git commit `602a462`.
- Runtime start: `boot.py` auto-runs `app.main()`.
- Notes: RFID state changes are published immediately on
  `morseflow/prodigy/cmcm/mb-001/event`; events are live-only and not retained.

## 2026-08-22 14:28 BST

### mb-002

- Status: working.
- Reported by: bench/operator test.
- Hardware: W5500-EVB-Pico/Pico2 Morseboard.
- Role: demon knockers on ports 1-5.
- Active config uploaded: `firmware/morseboard/board_configs/mb_002.py` copied
  to `firmware/morseboard/board_config.py`.
- MQTT topic root: `morseflow/prodigy/cmcm/mb-002`.
- Firmware version: git commit `70e09d1` plus local uncommitted working-tree
  changes.
- Runtime start: `boot.py` auto-runs `app.main()`.
- Observed behavior: LED/knocker MQTT commands working.
- Related Node-RED flow: `node-red/flows/rfid-reader1-to-knocker1.json`.
- Notes: `PROP_5V_ENABLED_AT_BOOT = True`; switched prop 5V comes on at boot.
