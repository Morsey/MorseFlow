# CMCM altar display: Raspberry Pi setup

> **This PIB runs CPython on a Raspberry Pi (a Pi 5 in the room, a Pi 4B also works), not
> MicroPython on a Pico.** It is installed with `scp` and systemd services, not MicroPico, and
> none of the MicroPython firmware rules (no blocking, flat modules, low memory) apply to it.
> `firmware/pib/alter_display/` is the earlier Pico + OLED version of this prop and is unrelated.
> MQTT follows the MorseFlow layout; the full API is in section 6 and in
> `docs/cmcm/mqtt-topics.md`.

Five rotary encoders each turn one "wheel" of symbols on a screen. The symbols can be text or
pictures. **The display doesn't decide when the puzzle is solved.** When the wheels have been
still for a moment, it sends what they show over MQTT. Room control (Node-RED) decides whether that's
right and tells the display what to do, such as play the red "solved" effect or the "fail" shake.

Works the same on a **Pi 4B or Pi 5**. A Pi 4B (2GB is plenty) is the cheaper,
cooler-running choice for this job.

## What you need

- Raspberry Pi 4B or 5, official PSU (4B: 5V 3A USB-C, Pi 5: 5V 5A USB-C)
- 32GB A1/A2 microSD (SanDisk Extreme SDSQXAF-032G or Samsung EVO Plus), plus a pre-imaged spare
- Micro-HDMI to HDMI cable and the altar screen
- 5 rotary encoders (no push switch needed)
- 10 x 4.7k resistors (pull-ups) and 10 x 100nF capacitors (debounce), fitted at the Pi end
- 2 x Cat5e/Cat6 runs to the dial panel (RJ45 sockets at both ends make it serviceable)

## 1. Flash the card

1. Install **Raspberry Pi Imager** on your computer.
2. Choose your Pi model, then **Raspberry Pi OS Lite (64-bit)**. Lite has no desktop, so it boots faster and is harder for players to break.
3. In the settings (the cog / "Edit settings") set:
   - hostname `altar`
   - username `pi` and a password
   - your Wi-Fi, or leave it off if you'll use Ethernet
   - **Enable SSH**
4. Write the card, put it in the Pi, connect the screen and power on.

## 2. Install the software

From your computer: `ssh pi@altar.local`, then:

```bash
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y python3-pygame python3-gpiozero python3-lgpio python3-paho-mqtt ffmpeg curl
mkdir -p ~/alter-display
```

Copy this folder's files into `~/alter-display` (for example
`scp altar.py web.py video.py add_video.sh config.example.json altar.service altar-web.service README.md prodigy@AlterPi:alter-display/`),
then on the Pi `cp config.example.json config.json` and `mkdir -p images videos`. `config.json` is
git-ignored because it holds the broker login once it is entered on the settings page.
Optional: drop a spooky TTF font in the same folder named `font.ttf`.

Test it by hand:

```bash
cd ~/alter-display
SDL_VIDEODRIVER=kmsdrm python3 altar.py
```

Spin the dials and watch the symbols change. Press Ctrl+C to stop.

## 3. Start it automatically on boot

AlterPi boots to the console with no desktop. The altar app takes the HDMI screen
directly (`SDL_VIDEODRIVER=kmsdrm`) and replaces the tty1 login prompt, so players see
nothing but the altar. The desktop packages are still installed but don't start.

How it was set up (already done on AlterPi):

```bash
sudo raspi-config nonint do_boot_behaviour B1        # console, no autologin
sudo cp ~/alter-display/altar.service ~/alter-display/altar-web.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now altar altar-web
```

`/boot/firmware/cmdline.txt` also has `vt.global_cursor_default=0 consoleblank=0 logo.nologo`
added, which hides the blinking cursor, stops the screen blanking and hides the boot logo.
The original is saved as `cmdline.txt.bak-2026-12-27`.

Day to day, over SSH (`ssh prodigy@AlterPi`):

- `systemctl status altar` shows whether it's running, and `journalctl -u altar -f` shows its logs.
- `sudo systemctl restart altar` restarts it after you edit `config.json` or `altar.py`.
- It restarts itself 2 seconds after any crash.
- `sudo systemctl stop altar` frees the screen, and `sudo systemctl start lightdm` brings up
  the desktop for this boot only.
- `sudo raspi-config nonint do_boot_behaviour B4` makes it boot to the desktop again.
  Then edit `altar.service` to run under the desktop instead of kmsdrm.

## Settings page (phone or laptop)

Open **http://AlterPi.local:8080** on a device on the room network. If `.local` names
don't work on that device, use the Pi's IP address, which is currently http://192.168.0.142:8080.

- **Live**: what each wheel shows, whether the wheels are moving, the last state sent to
  room control, and whether MQTT is connected (updated every second).
  Buttons: **Reset wheels**, **Play solved effect**, **Play fail effect**, **Clear effect**, and one per **background video** to switch
  straight away.
- **Wheels**: the default symbol list, an optional list per wheel (blank means the default list),
  each wheel's start symbol, dial clicks per symbol, and the settle time.
- **Look**: background, symbol and effect colours, the video shown at start-up, video brightness, and frame rate.
- **Room control (MQTT)**: on/off, broker host and port, login, client ID, and the site, room and board ID that make up the topic root.
- **Advanced** shows the GPIO pins, resolution, font and images folder as read-only. Change those in
  `config.json` over SSH.

How it works:

- `web.py` is a small standard-library Python server run by `altar-web.service`
  (enabled at boot, restarts itself). Its logs: `journalctl -u altar-web -f`.
- Saving checks everything first and lists any problems instead of saving. Good
  settings are written to `config.json` in one step (temp file, then rename). The previous version
  is kept as `config.json.bak`, so `cp config.json.bak config.json` undoes the last save.
- `altar.py` checks `config.json` once a second. When it changes and still parses, the
  program restarts itself with the new settings, which takes about 2 seconds. No sudo is needed, and
  the same applies when you edit the file by hand. If the file is broken, the altar keeps running
  with its old settings and logs the error to `journalctl -u altar`.
- The buttons send the same commands as MQTT to `altar.py` over UDP on 127.0.0.1:8081
  (local only). `altar.py` writes its live status to `/dev/shm/altar-status.json`.

**There is no login.** Anyone on the same network can change the settings. Keep the Pi on
the room/staff network only, never on guest Wi-Fi, and don't forward port 8080 on the router.

## 4. Wiring

Pins are BCM numbers (the "GPIO" names, not physical pin numbers). Change them in `config.json`.

| Dial | A (CLK) | B (DT) | Cable |
|------|---------|--------|-------|
| 1    | GPIO17  | GPIO27 | 1     |
| 2    | GPIO22  | GPIO23 | 1     |
| 3    | GPIO24  | GPIO25 | 1     |
| 4    | GPIO5   | GPIO6  | 2     |
| 5    | GPIO13  | GPIO19 | 2     |

- Each cable also carries **3.3V** and **GND**. Tie cable 2's two spare cores to GND.
- At the Pi end, each signal line gets a **4.7k resistor to 3.3V** and a **100nF capacitor to GND**.
- **Never feed the encoders 5V.** The Pi's GPIO pins are 3.3V only.
- These pins avoid I2C, SPI and UART, so those stay free for later.

## 5. Configure the puzzle (`config.json`)

Most of this can be changed from the settings page.

- `symbols`: the default list of symbols every wheel turns through, in order.
- `wheel_symbols`: five entries, one per wheel. `null` means "use `symbols`", or give a list to give
  that wheel its own symbols.
- **Pictures:** any symbol ending in `.png`, `.jpg`, `.jpeg`, `.bmp`, `.gif` or `.webp` is drawn from
  **`/home/prodigy/alter-display/images/`** (e.g. `"skull.png"`). Pictures are loaded once and scaled
  to fill their slot (about 88% of a fifth of the screen wide, 60% of the screen high). PNGs with
  transparent backgrounds look best. If the file is missing, the wheel shows its name as text and the
  log says why. Copy pictures over with `scp skull.png prodigy@AlterPi:alter-display/images/`.
- `start`: which position each wheel shows after a reset (0 = first symbol in that wheel's list).
- `steps_per_symbol`: raise to 2 to 4 if one click jumps too far or the dials feel twitchy.
- `settle_seconds`: how long all wheels must be still before the state is sent (default 1.0).
- `display.width` / `height`: the size everything is drawn at (1280x720), **not** the screen's resolution.
  The Pi's graphics chip enlarges it to fill whatever screen is connected, so nothing needs changing
  when you swap screens. Drawing at 1920x1080 is too slow for smooth video on a Pi 5 (about 27 fps).
- `display`: also has the colours (`solved_colour` is used by both effects), font, frame rate.
- `display.video`: the background video at start-up and after a reset (`null` for the plain colour).
- `display.video_brightness`: 10 to 100 (percent, default 70). Lower makes the symbols stand out more.
- `mqtt`: set `enabled` to `true` and `host` to the room's broker to link it to Node-RED.

### Background videos

A video can loop full screen behind the symbols. Videos live in
`/home/prodigy/alter-display/videos/`, and a video's name is its file name without the extension
(`videos/fire.mp4` is `fire`). Files added while the altar is running can be used straight away.
Reload the settings page to see their buttons.

Add one from a file or a direct link. This converts it to 1920x1080 at 30 fps without sound,
fades its end into its start so it loops smoothly, and saves it under the name you give:

```bash
cd ~/alter-display
./add_video.sh ~/some-clip.mov fire
```

- Any `.mp4`, `.m4v`, `.mov`, `.mkv` or `.webm` that ffmpeg can read also works if copied straight in,
  but large or high-frame-rate files make the Pi work harder. Videos are scaled to cover the screen,
  cropping the edges if the shape differs, and shown at up to 30 fps.
- `video.py` runs `ffmpeg` to decode the video. Switching cross-fades over 0.6 s. If a video can't be played it is tried 3
  times, then the altar shows the plain background and logs why (`journalctl -u altar`).
- PNG frames made for `dial-animation-spec.md` can be used after turning them into a video:
  `ffmpeg -framerate 30 -i background/idle/%04d.png -c:v libx264 -crf 18 -pix_fmt yuv420p videos/idle.mp4`
- Video files are git-ignored. This repository doesn't have the right to redistribute stock clips.

Example clips, all under the [Pixabay Content License](https://pixabay.com/service/license-summary/):

| Name | Clip |
|---|---|
| `fire` | [Animated flame background](https://pixabay.com/videos/fire-flame-spark-ember-inferno-189030/) |
| `ice` | [Blue ice crystal shards](https://pixabay.com/videos/abstract-ice-crystal-shard-blue-90623/) |
| `lava` | [Molten lava](https://pixabay.com/videos/lava-magma-molten-rock-volcano-28326/) |
| `hellscape` | [Hell, lava and volcanic landscape](https://pixabay.com/videos/hell-lava-volcanic-landscape-281315/). Looks like video game footage: confirm the rights before using it with paying customers |

## 6. Room control (MQTT API)

This follows the MorseFlow boards' layout (`docs/mqtt.md` in the MorseFlow repository), so Node-RED can
treat the altar like any other board. Every topic sits under one root:

```text
morseflow/<site>/<room>/<board_id>      e.g. morseflow/prodigy/cmcm/altar
```

`site`, `room` and `board_id` are set on the settings page. All payloads are JSON.

### What the altar sends

| Topic | Retained | When |
|---|---|---|
| `.../status` | yes | On connect, every 30 seconds, and on `cmd/status`. The broker sends the offline version if the altar drops off |
| `.../state` | yes | When the wheels settle, after a command changes something, every 30 seconds, on connect and on `cmd/status` |
| `.../event` | no | When something happens: `moving`, `wheels` or `effect` |

```json
{"status": "online", "board_id": "altar", "firmware": "altar-display", "ip": "192.168.0.142", "uptime_ms": 123456}
{"status": "offline", "board_id": "altar"}
```

State (`wheels` has all five entries; positions count from 0):

```json
{"board_id": "altar", "state": {"wheels": [{"wheel": 1, "symbol": "C", "position": 2}], "symbols": ["C","U","R","S","E"], "positions": [2,20,17,18,4], "moving": false, "effect": "none", "video": "fire"}}
```

`video` is the background video that was asked for, or `none`.

Events:

- `wheels`: all wheels have been still for `settle_seconds`. **Use this one to check the answer.**
  `previous` is what they showed at the last rest and `changed` lists the wheels that differ
  (empty if the players turned back to where they started).
  ```json
  {"board_id": "altar", "event": "wheels", "data": {"symbols": ["C","U","R","S","E"], "positions": [2,20,17,18,4], "previous": ["C","U","R","S","A"], "changed": [5], "wheels": [{"wheel": 1, "symbol": "C", "position": 2}]}}
  ```
- `moving`: the first click after a rest. `{"board_id": "altar", "event": "moving", "data": {"wheel": 3}}`
- `effect`: an effect started or stopped. `{"board_id": "altar", "event": "effect", "data": {"effect": "solved", "status": "started"}}`

Changes made by a command update `state` but don't send a `wheels` event (except `step`, which acts like
a real turn). If you read `state` instead, ignore it while `moving` is `true`.

### What the altar accepts

| Topic | Payload | What it does |
|---|---|---|
| `.../cmd/status` | `{}` | Send status and state now |
| `.../cmd/reset` | `{}` | All wheels to their start positions, effect cleared, background back to the start-up video |
| `.../cmd/symbols` | `{"symbols":["MOON","SUN","skull.png"]}` | New list for **all** wheels (replaces per-wheel lists) |
| `.../cmd/symbols` | `{"wheel":2,"symbols":["I","II","III"]}` | New list for wheel 2 only |
| `.../cmd/wheel/<1-5>` | `{"index":0}` or `{"symbol":"SUN"}` | Turn that wheel to a position or symbol |
| `.../cmd/wheel/<1-5>` | `{"step":3}` | Pretend the wheel was turned 3 clicks (negative to go back). For testing |
| `.../cmd/effect` | `{"effect":"solved"}` | Red slow pulse, stays on until cleared or reset |
| `.../cmd/effect` | `{"effect":"fail"}` | Red flash and shake for 0.8 s |
| `.../cmd/effect` | `{"effect":"none"}` or `{"all_off":true}` | Clear the effect |
| `.../cmd/background` | `{"video":"fire"}` | Switch the background to that video |
| `.../cmd/background` | `{"video":"none"}` | Plain background colour |
| `.../cmd/background` | `{"next":true}` | Next video in name order |

Notes:

- Add `"save":true` to `cmd/symbols` to keep the lists after a restart (written to `config.json`).
  Without it, the wheels go back to the saved lists.
- Add `"save":true` to `cmd/background` to make that the start-up video.
- After `cmd/symbols`, a wheel keeps its position number unless that is past the end of the new list,
  in which case it moves to the last symbol.
- The wheels still turn while an effect is showing.
- Bad commands are logged to `journalctl -u altar` and ignored. They never stop the display.
- Don't send commands with the retain flag: they would run again every time the altar reconnects.

### Node-RED example

1. **mqtt in** node on `morseflow/prodigy/cmcm/altar/event`, output "a parsed JSON object".
2. **function** node:
   ```js
   if (msg.payload.event !== "wheels") return null;
   const solution = ["C", "U", "R", "S", "E"];
   const ok = msg.payload.data.symbols.join("|") === solution.join("|");
   return ok ? {payload: {effect: "solved"}} : null;
   ```
   (Return `{payload: {effect: "fail"}}` instead of `null` if a wrong answer should shake.)
3. **mqtt out** node on `morseflow/prodigy/cmcm/altar/cmd/effect`.

To change the puzzle for the next game, send
`{"symbols":["skull.png","eye.png","moon.png","candle.png"],"save":true}` to `.../cmd/symbols`, then `{}` to `.../cmd/reset`.

From a terminal (the `mosquitto-clients` package is installed on AlterPi):

```bash
mosquitto_sub -h BROKER -u USER -P PASSWORD -t 'morseflow/prodigy/cmcm/altar/#' -v
mosquitto_pub -h BROKER -u USER -P PASSWORD -t morseflow/prodigy/cmcm/altar/cmd/effect -m '{"effect":"solved"}'
```

## Testing without the Pi

On any computer with Python: `pip install pygame`, set `"fullscreen": false`,
then `python3 altar.py`. Keys Q/A, W/S, E/D, R/F, T/G turn wheels 1 to 5,
Backspace resets and Esc quits.

## Making it escape-room proof

- Keep a spare card imaged with the finished setup.
- Once it all works, consider turning on the **overlay file system**
  (`sudo raspi-config` > Performance > Overlay File System). The card becomes read-only,
  so pulling the power can't corrupt it. Turn it off again before making changes.
  While it's on, **settings saved from the web page or with `"save":true` are lost at the next
  reboot**, so finish setting up first.
