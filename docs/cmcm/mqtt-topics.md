# CMCM MQTT Topics

CMCM uses:

```text
morseflow/<site>/cmcm/<board_id>
```

Current development root:

```text
morseflow/prodigy/cmcm/mb-001
```

## Board Topics

| Purpose | Topic |
| --- | --- |
| Availability | `morseflow/prodigy/cmcm/mb-001/status` |
| Retained hardware state | `morseflow/prodigy/cmcm/mb-001/state` |
| Prop/input events | `morseflow/prodigy/cmcm/mb-001/event` |
| Switched 5V command | `morseflow/prodigy/cmcm/mb-001/cmd/power` |
| Relay command | `morseflow/prodigy/cmcm/mb-001/cmd/relay` |
| Audio command | `morseflow/prodigy/cmcm/<board-id>/cmd/audio` |
| Knock sequence command | `morseflow/prodigy/cmcm/mb-001/cmd/sequence` |
| Status request | `morseflow/prodigy/cmcm/mb-001/cmd/status` |
| Port command | `morseflow/prodigy/cmcm/mb-001/cmd/port/<n>` |
| Demon knocker command | `morseflow/prodigy/cmcm/mb-002/cmd/demon_knocker/<1-5>` |
| Demon LED command | `morseflow/prodigy/cmcm/mb-002/cmd/demon_led/<1-5>` |

Switched 5V prop power is normally on from boot. Use `cmd/power` mainly to
reset or recover attached PIBs.

The retained `status` payload is also refreshed every `STATUS_INTERVAL_MS` and
includes board uptime in milliseconds:

```json
{"status": "online", "board_id": "mb-001", "firmware": "morseboard-skeleton", "ip": "192.168.10.51", "uptime_ms": 123456}
```

## RFID Input Events

For RFID PIB input ports, the Morseboard publishes state changes to:

```text
morseflow/prodigy/cmcm/mb-001/event
```

Example demon-seal reader event. The changed reader is reported at the top
level, and `readers` carries the current status of all demon-seal RFID readers:

```json
{"board_id": "mb-001", "event": "rfid", "data": {"port": 3, "rfid": "correct", "previous": "no_card", "prop": "demon_seal_1", "reader": 1, "readers": [{"port": 3, "rfid": "correct", "prop": "demon_seal_1", "reader": 1}, {"port": 4, "rfid": "wrong", "prop": "demon_seal_2", "reader": 2}], "all_correct": false}}
```

RFID states are:

- `no_card`
- `correct`
- `wrong`
- `invalid` when both status lines are high

For MB1 ports 3-7, Signal A is currently mapped as wrong-card input and Signal B
as correct-card input.

The retained board `state` payload also includes:

```json
{"demon_seals": {"readers": [{"port": 3, "rfid": "correct", "prop": "demon_seal_1", "reader": 1}], "all_correct": false}}
```

## Switch Input Events

MB10 port 8 is the Cross on Symbols reed-switch sensor 2. Debounced state
changes publish to:

```text
morseflow/prodigy/cmcm/mb-010/event
```

Example closed-switch event:

```json
{"board_id": "mb-010", "event": "switch", "data": {"port": 8, "active": true, "prop": "cross_on_symbols_2", "sensor": 2, "previous": false, "switches": [{"port": 8, "active": true, "prop": "cross_on_symbols_2", "sensor": 2}]}}
```

The retained board `state` payload includes the current value in its top-level
`switches` list. The input uses Signal B with a pull-up: closed to GND is
`active: true`, and open is `active: false`.

## ToF Sensor Events

MB10 reads two VL53L0X sensors directly over I2C: TOF1 on port 1 and TOF2 on
port 2. A `tof` event is published when a sensor crosses its configured near
threshold or changes health status. The default threshold is 300 mm with 20 mm
hysteresis. Distance changes only trigger a report when they exceed 50 mm from
the last reported reading. Current readings are also available in the retained
board state's `tof_sensors` list.

```json
{"board_id": "mb-010", "event": "tof", "data": {"port": 1, "sensor": "TOF1", "status": "ready", "distance_mm": 245, "near": true, "near_threshold_mm": 300}}
```

MB3 port 7 has two independently debounced inputs using internal pull-ups:
Signal A is `pull_cord`, and Signal B is `vampire_delay_switch`. Both become
active when connected to GND. Their changes publish on:

```text
morseflow/prodigy/cmcm/mb-003/event
```

The event type is `switch`; `data.changes` identifies the input or inputs that
changed, while `data.switches` contains the current status of both. The retained
board state also contains both values in `state.switches`.

## Bookshelf Events

MB6 publishes a `bookshelf` event whenever a debounced book position changes:

```text
morseflow/prodigy/cmcm/mb-006/event
```

```json
{"board_id":"mb-006","event":"bookshelf","data":{"prop":"bookshelf","book":10,"state":"in","previous":"between","in_closed":true,"out_closed":false,"books":[]}}
```

Book states are `in`, `out`, `between` when neither reed switch is closed, and
`both` when both switches are closed. The event's `books` array contains the
current status of all ten books. The retained board state contains the same
information under `state.bookshelf`.

## Latch Lock Commands

MB3 port 5 controls two active-high latch locks: Signal A is lock 2 and Signal
B is lock 13. Port 6 Signal A controls lock 12. Open a lock by publishing one
of these commands:

```text
morseflow/prodigy/cmcm/mb-003/cmd/latch_lock/2
morseflow/prodigy/cmcm/mb-003/cmd/latch_lock/13
morseflow/prodigy/cmcm/mb-003/cmd/latch_lock/12
```

Payload:

```json
{"open": true}
```

An optional `duration_ms` can request a different pulse duration. Firmware
clamps all requests to `LATCH_LOCK_MAX_PULSE_MS`, which is configured as 25 ms
on MB3:

```json
{"open": true, "duration_ms": 25}
```

Latch-lock pulses use a nonblocking one-shot timer to turn the selected output
off. MB3 reserves 1 ms of margin at its 25 ms cap by arming the timer for at
most 24 ms after the output goes high. A duration of zero does not energize the
output.

The USB REPL logs the timer duration when a command is accepted, then logs the
measured HIGH time in microseconds when the timer turns the output LOW. The
measurement includes timer interrupt latency.

When the pulse ends, the board also publishes a `latch_lock` event on the
board's `/event` topic. Its data includes `lock`, `port`, `signal`,
`actual_pulse_us`, and `actual_pulse_ms`, measured from output HIGH to LOW.

The retained board state reports configured locks under `state.latch_locks`.

MB7 has two active-high latch locks, both on Signal A: lock 1 on port 5 and
lock 8 on port 6. They use the default 100 ms pulse and 100 ms maximum:

```text
morseflow/prodigy/cmcm/mb-007/cmd/latch_lock/1
morseflow/prodigy/cmcm/mb-007/cmd/latch_lock/8
```

Payload: `{"open": true}`.

## Doorknob Safe Events And Configuration

MB6 polls the AS5600 angle sensor locally and publishes a `doorknob` event each
time the dial crosses a 10-degree key point (0, 10, 20, and so on). These events
have `reason: "angle"`; `key_angle_degrees` is the exact key point crossed and
`angle_degrees` is the sampled sensor angle. Repeated samples around the same
key point are suppressed until a different key point is crossed.

It also publishes `doorknob` events for accepted combination steps,
wrong-direction target arrivals, success, manual/automatic resets, configuration
changes, and sensor errors or recovery. The latest angle remains available in
the retained `state.doorknob` object and through `cmd/status`.

Turning the dial in the wrong direction between targets is tolerated. Progress
fails only when the current target is reached from the wrong direction.

A completed combination publishes an event with `reason: "success"`. No relay
or other output is operated by the doorknob puzzle.

Update the locally evaluated combination at runtime with:

```text
morseflow/prodigy/cmcm/mb-006/cmd/doorknob/config
```

```json
{"sequence":[{"target":0,"direction":"cw","min_travel":90},{"target":180,"direction":"ccw","min_travel":90}],"tolerance_degrees":10,"target_overturn_degrees":15,"clockwise_sign":1,"save":true}
```

Directions are `cw`, `ccw`, or `either`. `min_travel` prevents a step from
being accepted merely because the dial was already resting on its target.
`target_overturn_degrees` allows the dial to pass beyond a target in the
required direction and still accept the step.
Set `clockwise_sign` to `-1` if the installed sensor's angle increases in the
opposite physical direction. With `save: true`, the board writes
`doorknob_config.json` and reloads it at boot; without it, the change lasts
until restart.

Reset progress without changing the combination:

```text
morseflow/prodigy/cmcm/mb-006/cmd/doorknob/reset
```

```json
{}
```

## Candle Events

MB1 ports 1 and 2 are passive candle PIBs. Signal A drives the candle LED.
Signal B reads the active-low IR lit-detected signal.

When a candle sensor changes state, MB1 publishes without switching the candle
output locally:

```text
morseflow/prodigy/cmcm/mb-001/event
```

Example candle event:

```json
{"board_id": "mb-001", "event": "candle", "data": {"port": 1, "candle_on": false, "sensor_active": true, "prop": "candle_1", "candle": 1, "armed_for_trigger": false, "candles": [{"port": 1, "candle_on": false, "sensor_active": true, "prop": "candle_1", "candle": 1}, {"port": 2, "candle_on": false, "sensor_active": false, "prop": "candle_2", "candle": 2}]}}
```

The retained board `state` payload includes a top-level `candles` list with the
current state of all configured candle ports.

MB7 ports 1-3 use the same behavior and publish to:

```text
morseflow/prodigy/cmcm/mb-007/event
```

MB1 and MB7 do not switch candle outputs automatically when an IR sensor
changes. Control each candle using its physical port topic. For MB1 candle 1:

```text
morseflow/prodigy/cmcm/mb-001/cmd/port/1
```

Switch it on until an explicit off command:

```json
{"on": true}
```

Switch it off:

```json
{"off": true}
```

An optional duration keeps timed operation available:

```json
{"on": true, "duration_ms": 5000}
```

## MB4 Clock Commands

MB4 port 8 controls the clock face. LEDs 1-12 are the inner positions 1-12;
LEDs 13-24 are the matching outer positions. The LEDs remain off at boot. Send
commands to:

```text
morseflow/prodigy/cmcm/mb-004/cmd/port/8
```

Start or stop the 0.25 Hz blue chase test (`cycle` is accepted as an alias for
`test_flash`):

```json
{"test_flash":"start"}
```

```json
{"test_flash":"stop"}
```

Show a static repeating red, green, blue test image, or clear any test image:

```json
{"test_image":"rgb"}
```

```json
{"test_off":true}
```

Light one or more numbers for a duration in milliseconds:

```json
{"flash_numbers":[3,6,9,12],"duration_ms":1500,"color":[255,255,255]}
```

Turn numbers on until explicitly turned off:

```json
{"numbers_on":[1,5,10],"color":[0,0,255]}
```

```json
{"numbers_off":[1,5]}
```

Turn off the entire clock display:

```json
{"all_off":true}
```

## MB7 Vampire LEDs Commands

MB7 port 7 Signal B drives the vampire LEDs, 32 NeoPixels: 0-15 run down the left side and
16-31 run up the right side. They are grouped into three numbered positions,
both sides together: 1 = top third, 2 = middle third, 3 = bottom third (the
end row of each third stays unlit). The default colour is warm white
`[102, 56, 16]`. The LEDs are off at boot. Send commands to:

```text
morseflow/prodigy/cmcm/mb-007/cmd/port/7
```

These are the same commands as the MB4 clock, with thirds as the numbers.

Cycle warm white through top, middle, bottom, one third lit at a time, moving
every 2 s (0.5 Hz). `test_flash` is accepted as an alias for `cycle`:

```json
{"cycle":"start"}
```

```json
{"cycle":"stop"}
```

Turn thirds on until turned off (`color` is optional):

```json
{"numbers_on":[1,3]}
```

```json
{"numbers_off":[1]}
```

Light thirds for a time in milliseconds:

```json
{"flash_numbers":[2],"duration_ms":1500,"color":[255,0,0]}
```

Set individual pixels. Pixels are numbered 1-32 in strip order: 1 (top) to 16
(bottom) down the left side, then 17 (bottom) to 32 (top) up the right side.
Set several to one colour (`color` defaults to warm white), or turn them off:

```json
{"pixels_on":[1,5,32],"color":[0,0,255]}
```

```json
{"pixels_off":[1,5]}
```

Give each pixel its own colour in one command; `[0,0,0]` turns a pixel off:

```json
{"pixels":{"1":[255,0,0],"2":[0,255,0],"17":[0,0,255]}}
```

Individual pixels are drawn on top of any thirds that are on, and stay set
until turned off, `all_off`, or an effect starts. `numbers_off` clears only the
thirds, not individually set pixels.

Rainbow: every pixel shows a rotating rainbow that fades in and out every 2 s
(40% brightness cap):

```json
{"rainbow":"start"}
```

Pulse: every pixel fades in and out together, red at 2 Hz by default. `color`
and `hz` are optional:

```json
{"pulse":"start"}
```

```json
{"pulse":"start","color":[0,0,255],"hz":1}
```

Stop either effect with `{"rainbow":"stop"}`, `{"pulse":"stop"}` or
`{"all_off":true}` (all turn the LEDs off). Starting an effect, the cycle, or
the test image clears thirds and individual pixels; sending a thirds or pixel
command stops a running effect. The retained state reports `mode` (`off`,
`numbers`, `test_flash` for the cycle, `rainbow`, `pulse`), `numbers_on`,
`pixels_on`, `pulse_color` and `pulse_hz`. Effect animation frames do not
publish state.

Show the red/green/blue test image (one colour per third), or turn
everything off:

```json
{"test_image":"rgb"}
```

```json
{"all_off":true}
```

## Demon Knocker Commands

MB2 port 8 controls the cross drop. Signal A is the solenoid output and Signal
B is the active-low, pull-up reed-switch input. To release the cross, publish:

```text
morseflow/prodigy/cmcm/mb-002/cmd/port/8
```

```json
{"drop": true}
```

An optional `duration_ms` overrides the 500 ms default, up to the 1000 ms
safety limit. Reed changes use the standard `switch` event and appear in the
retained `state.switches` list with prop `cross_drop`.

MB2 ports 1-3 and 6-7 are direct-wired demon knockers. Signal A drives each
solenoid, and Signal B drives each NeoPixel data line. Knockers 4 and 5 correct
red/green swapped LEDs in the mb-002 config, so MQTT commands should still use
normal RGB values.

Use the first-class demon knocker topic when game logic wants to address
knockers by number rather than physical Morseboard port:

```text
morseflow/prodigy/cmcm/mb-002/cmd/demon_knocker/1
```

Knock once with the default `DEMON_KNOCKER_PULSE_MS`:

```json
{"knock": true}
```

Knock three times, with 180 ms between knocks and a 120 ms knock duration:

```json
{"knocks": 3, "knock_ms": 120, "pause_ms": 180}
```

Knock three times while flashing the matching demon LED red for the same timing
as each knock:

```json
{"knocks": 3, "knock_ms": 120, "pause_ms": 180, "pixel": [255, 0, 0], "pixel_pulse": true}
```

Use the first-class demon LED topic for LED-only control. This never moves the
solenoid:

```text
morseflow/prodigy/cmcm/mb-002/cmd/demon_led/1
```

Set the demon LED to green:

```json
{"pixel": [0, 255, 0]}
```

Turn that demon LED off:

```json
{"off": true}
```

The older physical port command still works for direct bench testing:

```text
morseflow/prodigy/cmcm/mb-002/cmd/port/6
```

```json
{"pixel": [255, 0, 0]}
```

## Demon Knocker Sequences

Send a board-level sequence command to:

```text
morseflow/prodigy/cmcm/mb-002/cmd/sequence
```

The sequence runs without blocking MQTT. Steps run in order. Use
`{"action":"led","led":1}` for LED-only steps and
`{"action":"knocker","knocker":1}` for knock steps. The legacy `knocker` and
`port` fields are still accepted for knocker steps. Within each knocker step,
`pulses` can define uneven knock timings. Each pulse can set `knock_ms`,
`pause_ms`, `pixel`, and `pixel_pulse`. `pause_ms` is the delay after that pulse
before the next pulse in the same step. `after_ms` is the delay before the next
sequence step. When `pixel_pulse` is true, the demon LED is set to `pixel`
during the knock and turned off during the pause.

```json
{
  "steps": [
    {"action": "led", "led": 1, "pixel": [0, 255, 0], "after_ms": 500},
    {"action": "knocker", "knocker": 1, "knocks": 1, "knock_ms": 120, "after_ms": 300},
    {"action": "knocker", "knocker": 2, "knocks": 2, "knock_ms": 120, "pause_ms": 180, "pixel": [255, 0, 0], "pixel_pulse": true, "after_ms": 300},
    {"action": "led", "led": 1, "pixel": [0, 0, 0], "after_ms": 0}
  ]
}
```

Uneven knock timings are also supported:

```json
{
  "steps": [
    {
      "action": "knocker",
      "knocker": 1,
      "after_ms": 300,
      "pulses": [
        {"knock_ms": 100, "pause_ms": 90, "pixel": [255, 0, 0], "pixel_pulse": true},
        {"knock_ms": 160, "pause_ms": 240, "pixel": [255, 0, 0], "pixel_pulse": true},
        {"knock_ms": 80, "pause_ms": 0, "pixel": [255, 0, 0], "pixel_pulse": true}
      ]
    }
  ]
}
```

Stop the current sequence:

```json
{"stop": true}
```

## Altar Pi Display

The altar (`firmware/pib/altar_pi_display/`) is a Raspberry Pi, not a
Morseboard, but uses the same layout with board ID `altar`:

```text
morseflow/prodigy/cmcm/altar
```

Five rotary encoders each turn a wheel of symbols (text or pictures). The altar
never decides when it is solved: Node-RED checks the `wheels` event and sends
an effect back.

Status (retained, on connect and every 30 s; LWT is the offline payload):

```json
{"status": "online", "board_id": "altar", "firmware": "altar-display", "ip": "192.168.0.142", "uptime_ms": 123456}
```

State (retained, on change, every 30 s and on `cmd/status`):

```json
{"board_id": "altar", "state": {"wheels": [{"wheel": 1, "symbol": "C", "position": 2}], "symbols": ["C","U","R","S","E"], "positions": [2,20,17,18,4], "moving": false, "effect": "none", "video": "fire"}}
```

Events on `.../event`:

- `wheels` once all wheels have been still for `settle_seconds` (default 1 s).
  Use this to check the answer:
  `{"board_id":"altar","event":"wheels","data":{"symbols":["C","U","R","S","E"],"positions":[2,20,17,18,4],"previous":["C","U","R","S","A"],"changed":[5],"wheels":[...]}}`
- `moving` on the first click after a rest: `{"board_id":"altar","event":"moving","data":{"wheel":3}}`
- `effect` when an effect starts or stops: `{"board_id":"altar","event":"effect","data":{"effect":"solved","status":"started"}}`

Commands:

| Topic | Payload | Action |
| --- | --- | --- |
| `.../altar/cmd/status` | `{}` | Republish status and state |
| `.../altar/cmd/reset` | `{}` | Wheels to start positions, effect cleared, background back to the start-up video |
| `.../altar/cmd/symbols` | `{"symbols":["MOON","SUN","skull.png"]}` | New list for all wheels; add `"wheel":2` for one wheel, `"save":true` to persist |
| `.../altar/cmd/wheel/<1-5>` | `{"index":0}` or `{"symbol":"SUN"}` | Set a wheel; `{"step":3}` fakes a turn for testing |
| `.../altar/cmd/effect` | `{"effect":"solved"}` | `solved` (red pulse until cleared), `fail` (0.8 s shake) or `none`; `{"all_off":true}` also clears |
| `.../altar/cmd/background` | `{"video":"fire"}` | Loop that video behind the symbols; `{"video":"none"}` for the plain colour, `{"next":true}` for the next one, add `"save":true` to make it the start-up video |

```bash
mosquitto_pub -h BROKER -u USER -P PASSWORD -t morseflow/prodigy/cmcm/altar/cmd/effect -m '{"effect":"solved"}'
```

## Example Commands

Pulse port 1 Signal A:

```json
{"a": {"pulse_ms": 500}}
```

Set port 1 Signal B high:

```json
{"b": true}
```

Play DFPlayer track 1:

```json
{"play_track": 1}
```

MB-007 has a DFPlayer on UART0 (GPIO0 TX, GPIO1 RX). Set its volume, play a
track, or stop playback with `cmd/audio`. For example:

```json
{"volume": 20}
```

```json
{"stop": true}
```

Each valid command publishes an `audio` event on the board's `/event` topic
with `status: "command_sent"` and the command values. This confirms that the
firmware sent the UART command; the current driver does not confirm the
DFPlayer's playback state.
