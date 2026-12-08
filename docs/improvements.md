# Improvements backlog

Recommended fixes and improvements to pick up later. Move an item to **Done**
(with date and commit) when it's fixed. Re-check the code before starting an
item, because line details may have changed since it was written.

Source: full repo review on 2026-12-06 at commit `12f8244`.

## High: reliability and physical safety

1. **QoS-1 publish drops the connection when a command arrives at the same
   time.** `mqtt_client.publish()` waits for PUBACK via `wait_msg()`; if an
   incoming PUBLISH arrives first it raises `expected puback` and the board
   disconnects and reconnects. Most likely when Node-RED sends commands while the
   board is publishing events.
2. **No socket timeouts in `mqtt_client.py`.** A stalled `connect`/`read`/
   `publish` can block forever, freezing the main loop so pulses and knocker
   solenoids are not switched off on time.
3. **No hardware watchdog (`machine.WDT`)** in any firmware. A hang needs a
   power cycle to recover.
4. **No MQTT PINGREQ.** `client.ping()` is never called. The 30s keepalive only
   survives because status is published every 30s (`STATUS_INTERVAL_MS`);
   raising that above ~45s would get boards dropped by the broker. Half-open TCP
   connections are not detected on the board side.
5. **One malformed command takes the board offline.** Exceptions in
   `mqtt_service._on_message` (bad JSON, `int()` on a bad topic suffix,
   IndexError) escape `check_msg()` and are handled as "connection lost".
6. **`cmd/port/0` drives port 8.** `hardware.command_port` uses
   `self.ports[int(n) - 1]` without a range check, so 0 wraps to the last port
   and 9 raises.
7. **No maximum on-time for most outputs.** `PropPort.pulse_a/b`,
   `DemonKnockerPort.knock` / `solenoid_ms`, sequence `knock_ms`, and
   `"solenoid": true` can hold a coil on indefinitely. Latch locks already cap
   via `LATCH_LOCK_MAX_PULSE_MS`; the others should too.

## Medium

8. `app.py` calls `gc.collect()` on every loop pass; costly and adds timing
   jitter. Run it on an interval or when free memory is low.
9. `MorseboardHardware.safe_defaults()` forces the relay off, ignoring
   `RELAY_ENABLED_AT_BOOT` (which `__init__` honours).
10. On link loss, `EthernetService` recreates the WIZNET NIC every 5s; possible
    resource churn. Consider reusing the interface.
11. MQTT has no authentication by default, so anything on the LAN can operate
    locks and power. Add broker credentials and ACLs.
12. `firmware/morseboard/board_config.py` (currently MB-007) is tracked in git, which risks
    flashing the wrong `BOARD_ID`. Duplicate client IDs cause broker kick loops.
    Consider ignoring it, or a deploy script that copies the right profile.
13. `hardware.command_sequence` has a dead/confusing branch: `knocker_number` is
    computed, then the step is logged as invalid and skipped.
14. `messages.online_status` reports firmware `"morseboard-skeleton"`; add a real
    version string so the room runner can see what's deployed.
15. `pib/temple_display/main.py` keeps Wi-Fi SSID/password placeholders in source
    (real credentials could get committed) and runs `ntptime` inside the main
    loop, which can block.
16. `docs/cmcm/boards.md` is out of date for MB-004: it says the clock NeoPixels
    are on port 1 Signal B, but `mb_004.py` uses port 8 and also has a latch lock
    on port 6 and door deadbolts on port 7.
16a. `NeoPixelChasePort` cycle (`test_flash`) marks state changed on every
    step, so each step publishes retained MQTT state: every 333 ms on the MB4
    clock, every 2 s on MB7. Report the step without publishing, like the
    rainbow/pulse effects do (would change MB4's `current_pixel` reporting).

## Low: maintainability

17. `mqtt_client`, `ethernet`, `mqtt_service`, `debug`, `messages` are copied
    into several `firmware/pib/*` folders and have diverged. Pick one source of
    truth and sync copies (e.g. a small copy script).
18. `hardware.py` is 2,366 lines with ~10 port classes and long `if/elif`
    dispatch. Split port types into modules (still flat files) and dispatch via
    a common interface.
19. No tests, CI, or lint. Host-side tests for payload parsing and sequence
    normalisation (with `machine` stubbed) would catch regressions cheaply.
20. `.uf2` firmware binaries are committed under `firmware/downloads/`.
21. `References/` keeps old prototype code next to live code.

## Feature requests (from earlier sessions)

22. MB7 DFPlayer: add folder/file playback (DFPlayer command `0x0F`, e.g.
    `{"folder":2,"file":4}` → `/02/004.mp3`) so tracks don't depend on SD-card
    copy order. See `docs/dev-history.md` open thread 2.

## Done

_Nothing yet._
