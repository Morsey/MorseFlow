#!/usr/bin/env python3
"""CMCM altar display.

Five rotary encoders each turn one "wheel" of symbols (text or pictures) on screen.
The display does NOT decide when the puzzle is solved: it reports what the wheels show
over MQTT once they have been still for `settle_seconds`, and room control (Node-RED)
decides. Room control can change the symbols, set wheel positions, reset, switch the video
playing behind the symbols, and play effects ("solved" red pulse, "fail" shake) by sending
commands. See README.md.

MQTT topics and payloads follow the MorseFlow boards (docs/mqtt.md in that repository):
<root>/status, <root>/state, <root>/event and <root>/cmd/..., where <root> is
morseflow/<site>/<room>/<board_id>.

Runs on a Raspberry Pi 4B or 5 (Raspberry Pi OS, Lite or Desktop).
On a laptop with no GPIO it falls back to the keyboard so you can test it:
    wheel 1: Q / A   wheel 2: W / S   wheel 3: E / D   wheel 4: R / F   wheel 5: T / G
    Esc quits, Backspace resets.
"""
import json
import math
import os
import queue
import shutil
import socket
import sys
import time
from pathlib import Path

import pygame

from video import Background, list_videos

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"
CONFIG = json.loads(CONFIG_PATH.read_text())
IMAGES_DIR = HERE / CONFIG.get("images_dir", "images")
VIDEOS_DIR = HERE / CONFIG.get("videos_dir", "videos")
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")

# Shared with web.py (the settings page)
STATUS_PATH = Path("/dev/shm/altar-status.json")
CMD_ADDR = ("127.0.0.1", 8081)  # UDP: {"topic": "cmd/reset", "payload": {}}

FIRMWARE = "altar-display"
STATUS_INTERVAL = 30.0  # seconds between status/state heartbeats, like the MorseFlow boards
STARTED = time.monotonic()

COMMANDS = queue.Queue()  # filled by MQTT/UDP threads, emptied by the main loop


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def write_json_atomic(path, data, indent=None):
    tmp = path.with_name("." + path.name + ".tmp")
    with open(tmp, "w") as f:
        f.write(json.dumps(data, indent=indent) + ("\n" if indent else ""))
        f.flush()
        if indent:
            os.fsync(f.fileno())
    os.replace(tmp, path)


class ConfigWatcher:
    """Restarts the program when config.json changes and still parses."""

    def __init__(self):
        self.mtime = self._mtime()
        self.next_check = 0.0
        self.bad_mtime = None

    def _mtime(self):
        try:
            return CONFIG_PATH.stat().st_mtime_ns
        except OSError:
            return None

    def accept_current(self):
        """We wrote config.json ourselves: don't restart for it."""
        self.mtime = self._mtime()

    def changed(self, now):
        if now < self.next_check:
            return False
        self.next_check = now + 1.0
        m = self._mtime()
        if m is None or m == self.mtime or m == self.bad_mtime:
            return False
        try:
            json.loads(CONFIG_PATH.read_text())
        except (OSError, ValueError) as exc:
            log(f"config.json changed but is invalid ({exc}); keeping old settings")
            self.bad_mtime = m
            return False
        return True

# ---------------------------------------------------------------- inputs ---

class Dials:
    """Gives a list of +1/-1 steps per dial since the last poll."""

    def __init__(self, pins):
        self.pending = [0] * len(pins)
        self.encoders = []
        try:
            from gpiozero import RotaryEncoder
            for i, (a, b) in enumerate(pins):
                enc = RotaryEncoder(a, b, max_steps=0, bounce_time=None)
                enc.when_rotated_clockwise = lambda i=i: self._step(i, +1)
                enc.when_rotated_counter_clockwise = lambda i=i: self._step(i, -1)
                self.encoders.append(enc)
            self.gpio = True
        except Exception as exc:  # no GPIO (laptop) or library missing
            log(f"GPIO unavailable ({exc}); using keyboard")
            self.gpio = False

    def _step(self, i, d):
        self.pending[i] += d

    def poll(self):
        out, self.pending = self.pending, [0] * len(self.pending)
        return out

    def close(self):
        for enc in self.encoders:
            enc.close()


KEYS = [(pygame.K_q, pygame.K_a), (pygame.K_w, pygame.K_s), (pygame.K_e, pygame.K_d),
        (pygame.K_r, pygame.K_f), (pygame.K_t, pygame.K_g)]

# ------------------------------------------------------------------ MQTT ---

def topic_root(cfg):
    return "morseflow/{}/{}/{}".format(cfg.get("site") or "prodigy", cfg.get("room") or "cmcm",
                                       cfg.get("board_id") or "altar")


class Room:
    """MQTT link to room control, using the MorseFlow topic and payload layout."""

    def __init__(self, cfg):
        self.client = None
        self.cfg = cfg
        self.board_id = cfg.get("board_id") or "altar"
        self.root = topic_root(cfg)
        self.connected = False
        self.last_error = None
        self.ip = None
        if not cfg.get("enabled"):
            return
        try:
            import paho.mqtt.client as mqtt
            cid = cfg.get("client_id") or self.board_id
            if hasattr(mqtt, "CallbackAPIVersion"):  # paho-mqtt 2.x
                self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid)
            else:  # paho-mqtt 1.x (older Raspberry Pi OS)
                self.client = mqtt.Client(client_id=cid)
            if cfg.get("username"):
                self.client.username_pw_set(cfg["username"], cfg.get("password") or None)
            self.client.will_set(self.root + "/status", self._offline(), qos=1, retain=True)
            self.client.on_connect = self._connected
            self.client.on_disconnect = self._disconnected
            self.client.on_message = self._message
            self.client.reconnect_delay_set(1, 10)
            self.client.connect_async(cfg["host"], int(cfg.get("port", 1883)), keepalive=30)
            self.client.loop_start()
        except Exception as exc:
            log(f"MQTT disabled ({exc})")
            self.client = None

    @property
    def state_text(self):
        if not self.client:
            return "off"
        if self.connected:
            return "connected"
        return f"refused: {self.last_error}" if self.last_error else "disconnected"

    def _offline(self):
        return json.dumps({"status": "offline", "board_id": self.board_id})

    def _connected(self, client, userdata, flags, rc, *_):
        if getattr(rc, "is_failure", rc != 0):  # bad login, refused, etc.
            if self.last_error != str(rc):
                log(f"MQTT connection refused by {self.cfg['host']}: {rc}")
                self.last_error = str(rc)
            return
        self.last_error = None
        try:
            self.ip = client.socket().getsockname()[0]
        except Exception:
            self.ip = None
        self.connected = True
        log(f"MQTT connected to {self.cfg['host']} as {self.root}")
        # The main loop sends status and state, then subscribes to commands.
        COMMANDS.put(("internal", "connected", b""))

    def _disconnected(self, *_):
        if self.connected:
            log("MQTT disconnected")
        self.connected = False

    def _message(self, _c, _u, msg):
        COMMANDS.put(("mqtt", msg.topic[len(self.root) + 1:], msg.payload))

    def _publish(self, suffix, payload, retain):
        # Nothing is queued while offline, so room control never gets old events late.
        # Status and state are sent again on every reconnect.
        if self.client and self.connected:
            self.client.publish(f"{self.root}/{suffix}", json.dumps(payload), qos=1, retain=retain)

    def subscribe(self):
        if self.client:
            self.client.subscribe(self.root + "/cmd/#", qos=1)

    def status(self):
        payload = {"status": "online", "board_id": self.board_id, "firmware": FIRMWARE}
        if self.ip:
            payload["ip"] = self.ip
        payload["uptime_ms"] = int((time.monotonic() - STARTED) * 1000)
        self._publish("status", payload, retain=True)

    def state(self, state):
        self._publish("state", {"board_id": self.board_id, "state": state}, retain=True)

    def event(self, kind, data):
        self._publish("event", {"board_id": self.board_id, "event": kind, "data": data}, retain=False)

    def close(self):
        if self.client:
            try:
                if self.connected:
                    self.client.publish(self.root + "/status", self._offline(),
                                        qos=1, retain=True).wait_for_publish(1.0)
            except Exception:
                pass
            self.client.disconnect()
            self.client.loop_stop()

# --------------------------------------------------------------- display ---

class Glyphs:
    """Renders and caches each symbol (text or picture) at a size that fits its slot."""

    def __init__(self, font, box, colour, lit_colour):
        self.font, self.box = font, box
        self.colour, self.lit_colour = colour, lit_colour
        self.cache = {}

    @staticmethod
    def is_image(sym):
        return sym.lower().endswith(IMAGE_EXT)

    def _fit(self, surf, grow=False):
        """Scale to fit the slot. Pictures also grow to fill it; text only shrinks."""
        bw, bh = self.box
        w, h = surf.get_size()
        k = min(bw / w, bh / h)
        if k < 1.0 or (grow and k != 1.0):
            surf = pygame.transform.smoothscale(surf, (max(1, int(w * k)), max(1, int(h * k))))
        return surf

    def _render(self, sym):
        if self.is_image(sym):
            path = IMAGES_DIR / sym
            try:
                img = self._fit(pygame.image.load(str(path)).convert_alpha(), grow=True)
                lit = img.copy()
                lit.fill(self.lit_colour + (255,), special_flags=pygame.BLEND_RGBA_MULT)
                return img, lit
            except Exception as exc:
                log(f"picture {path} not usable ({exc}); showing its name instead")
                sym = Path(sym).stem
        idle = self._fit(self.font.render(sym, True, self.colour))
        lit = self._fit(self.font.render(sym, True, self.lit_colour))
        return idle, lit

    def get(self, sym, lit=False):
        if sym not in self.cache:
            self.cache[sym] = self._render(sym)
        return self.cache[sym][1 if lit else 0]

    def preload(self, wheels):
        for lst in wheels:
            for s in lst:
                self.get(s)

# ------------------------------------------------------------------ main ---

def main():
    os.environ.setdefault("SDL_VIDEO_CENTERED", "1")
    os.environ.setdefault("PYGAME_FORCE_SCALE", "photo")  # smooth edges when enlarged
    pygame.init()
    pygame.mouse.set_visible(False)
    disp = CONFIG["display"]
    w, h = disp["width"], disp["height"]
    # Full screen, everything is drawn at width x height and the GPU enlarges it to fill the
    # screen. Drawing 1920x1080 directly is too slow for 30 fps video on a Pi 5.
    flags = pygame.FULLSCREEN | pygame.SCALED if disp.get("fullscreen", True) else 0
    screen = pygame.display.set_mode((w, h), flags)
    pygame.display.set_caption("CMCM altar")
    frame_time = 1 / max(1, disp.get("fps", 30))

    n = len(CONFIG["pins"])
    slot_w = w // n
    font_path = HERE / disp.get("font", "")
    font = pygame.font.Font(str(font_path) if font_path.is_file() else None, int(h * 0.45))
    glyphs = Glyphs(font, (int(slot_w * 0.88), int(h * 0.6)),
                    tuple(disp["colour"]), tuple(disp["solved_colour"]))
    background = Background(VIDEOS_DIR, screen, tuple(disp["background"]),
                            min(30, int(disp.get("fps", 30))),
                            min(100, max(10, int(disp.get("video_brightness", 70)))))
    start_video = disp.get("video") or None

    def set_video(name):
        """Switch the background; a missing file must not stop the altar starting or resetting."""
        try:
            background.set(name, time.monotonic())
        except ValueError as exc:
            log(f"startup video not used ({exc})")
            background.set(None, time.monotonic())

    set_video(start_video)

    default_syms = list(CONFIG["symbols"])
    per_wheel = (CONFIG.get("wheel_symbols") or []) + [None] * n
    wheels = [list(per_wheel[i]) if per_wheel[i] else list(default_syms) for i in range(n)]
    start = (list(CONFIG.get("start") or []) + [0] * n)[:n]
    start = [min(max(int(s), 0), len(wheels[i]) - 1) for i, s in enumerate(start)]
    glyphs.preload(wheels)

    mq = CONFIG.get("mqtt", {})
    settle = float(CONFIG.get("settle_seconds", 1.0))
    steps_per_symbol = int(CONFIG.get("steps_per_symbol", 1))

    dials = Dials(CONFIG["pins"])
    room = Room(mq)
    watcher = ConfigWatcher()

    cmd_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        cmd_sock.bind(CMD_ADDR)
        cmd_sock.setblocking(False)
    except OSError as exc:
        log(f"command socket unavailable ({exc})")
        cmd_sock = None

    S = {"pos": list(start), "changed_at": [0.0] * n, "dirty": True,
         "last_move": 0.0, "moving": False, "published": None,
         "settled": [wheels[i][p] for i, p in enumerate(start)],
         "effect": "none", "effect_at": 0.0}
    accum = [0] * n

    def symbols_now():
        return [wheels[i][p] for i, p in enumerate(S["pos"])]

    def wheel_list():
        return [{"wheel": i + 1, "symbol": s, "position": S["pos"][i]}
                for i, s in enumerate(symbols_now())]

    def snapshot():
        return {"wheels": wheel_list(), "symbols": symbols_now(), "positions": list(S["pos"]),
                "moving": S["moving"], "effect": S["effect"],
                "video": background.name or "none"}

    def publish_state(force=False):
        """Send the state, retained. Skipped if nothing changed since last time."""
        snap = snapshot()
        if force or snap != S["published"]:
            if snap != S["published"]:
                log(f"state {snap['symbols']} effect {snap['effect']} "
                    f"video {snap['video']}")
            room.state(snap)
            S["published"] = snap

    def settled():
        """The wheels have just come to rest: tell room control what they show."""
        now_syms, before = symbols_now(), S["settled"]
        room.event("wheels", {
            "symbols": now_syms, "positions": list(S["pos"]), "previous": before,
            "changed": [i + 1 for i in range(n) if now_syms[i] != before[i]],
            "wheels": wheel_list()})
        S["settled"] = now_syms
        publish_state()

    def set_effect(name, now):
        old = S["effect"]
        S["effect"], S["effect_at"], S["dirty"] = name, now, True
        if old != "none":
            room.event("effect", {"effect": old, "status": "stopped"})
        if name != "none":
            room.event("effect", {"effect": name, "status": "started"})

    def touched(i, now):
        S["changed_at"][i] = now
        S["dirty"] = True

    def update_config(change, what):
        try:
            cfg = json.loads(CONFIG_PATH.read_text())
            change(cfg)
            shutil.copy2(CONFIG_PATH, CONFIG_PATH.with_name("config.json.bak"))
            write_json_atomic(CONFIG_PATH, cfg, indent=2)
            watcher.accept_current()
            log(f"{what} saved to config.json")
        except Exception as exc:
            log(f"could not save config.json ({exc})")

    def save_symbols(cfg):
        cfg["symbols"] = default_syms
        cfg["wheel_symbols"] = [None if wheels[i] == default_syms else wheels[i]
                                for i in range(n)]
        cfg["start"] = [min(s, len(wheels[i]) - 1) for i, s in enumerate(start)]

    def whole(value, name, lo, hi):
        if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
            raise ValueError(f"{name} must be a whole number {lo} to {hi}")
        return value

    def cmd_reset(c, now):
        S["pos"] = [min(s, len(wheels[i]) - 1) for i, s in enumerate(start)]
        accum[:] = [0] * n
        pending_steps[:] = [0] * n
        S["moving"] = False
        set_effect("none", now)
        set_video(start_video)
        for i in range(n):
            touched(i, now)

    def cmd_symbols(c, now):
        nonlocal default_syms
        syms = c.get("symbols")
        if (not isinstance(syms, list) or not syms
                or not all(isinstance(s, str) and s.strip() and len(s) <= 64 for s in syms)):
            raise ValueError("symbols must be a non-empty list of strings")
        syms = [s.strip() for s in syms]
        if len(set(syms)) != len(syms):
            raise ValueError("symbols must be unique")
        if c.get("wheel") is None:
            targets = range(n)
            default_syms = list(syms)
        else:
            targets = [whole(c["wheel"], "wheel", 1, n) - 1]
        for i in targets:
            wheels[i] = list(syms)
            S["pos"][i] = min(S["pos"][i], len(syms) - 1)
            touched(i, now)
        glyphs.preload([syms])
        if c.get("save") is True:
            update_config(save_symbols, "symbols")

    def cmd_wheel(i, c, now):
        if "step" in c:  # pretend the wheel was turned (testing); goes through settle
            pending_steps[i] += whole(c["step"], "step", -1000, 1000) * steps_per_symbol
            return
        if "symbol" in c:
            if c["symbol"] not in wheels[i]:
                raise ValueError(f"wheel {i + 1} has no symbol {c['symbol']!r}")
            idx = wheels[i].index(c["symbol"])
        else:
            idx = whole(c.get("index"), "index", 0, len(wheels[i]) - 1)
        S["pos"][i] = idx
        accum[i] = 0
        touched(i, now)

    def cmd_effect(c, now):
        name = "none" if c.get("all_off") is True else c.get("effect")
        if name not in ("solved", "fail", "none"):
            raise ValueError("effect must be solved, fail or none")
        set_effect(name, now)

    def cmd_background(c, now):
        nonlocal start_video
        if c.get("next") is True:  # step through the folder in name order
            names = list(list_videos(VIDEOS_DIR))
            if not names:
                raise ValueError(f"no videos in {VIDEOS_DIR}")
            here = names.index(background.name) if background.name in names else -1
            name = names[(here + 1) % len(names)]
        else:
            name = c.get("video")
            if not isinstance(name, str) or not name:
                raise ValueError("video must be a video name or none")
        background.set(None if name == "none" else name, now)
        S["dirty"] = True
        if c.get("save") is True:
            start_video = background.name
            update_config(lambda cfg: cfg["display"].update(video=start_video), "startup video")

    def handle(source, suffix, raw):
        """Run one command. suffix is the topic after the root, e.g. "cmd/wheel/3"."""
        now = time.monotonic()
        if source == "internal":  # just connected
            room.status()
            publish_state(force=True)
            room.subscribe()
            return
        text = raw.decode(errors="replace") if isinstance(raw, bytes) else str(raw)
        text = text.strip()
        try:
            c = json.loads(text) if text else {}
            if not isinstance(c, dict):
                raise ValueError("payload must be a JSON object")
            log(f"command from {source}: {suffix} {text[:200]}")
            parts = suffix.split("/")
            if suffix == "cmd/status":
                room.status()
                publish_state(force=True)
                return
            if suffix == "cmd/reset":
                cmd_reset(c, now)
            elif suffix == "cmd/symbols":
                cmd_symbols(c, now)
            elif suffix == "cmd/effect":
                cmd_effect(c, now)
            elif suffix == "cmd/background":
                cmd_background(c, now)
            elif len(parts) == 3 and parts[:2] == ["cmd", "wheel"]:
                if parts[2] not in [str(k + 1) for k in range(n)]:
                    raise ValueError(f"wheel must be 1 to {n}")
                cmd_wheel(int(parts[2]) - 1, c, now)
            else:
                raise ValueError("unknown command topic")
            if not S["moving"]:  # else the settle event compares with the last rest
                S["settled"] = symbols_now()
            publish_state()
        except Exception as exc:  # a bad command must never stop the display
            log(f"ignored command from {source} ({exc}): {suffix} {text[:200]}")

    last_status = [None]

    def write_status():
        st = {**snapshot(), "published": S["published"],
              "mqtt": room.state_text, "root": room.root, "pid": os.getpid()}
        key = json.dumps(st, sort_keys=True)
        if key == last_status[0]:
            return
        last_status[0] = key
        try:
            write_json_atomic(STATUS_PATH, {**st, "time": time.time()})
        except OSError as exc:
            log(f"status write failed ({exc})")

    pending_steps = [0] * n
    publish_state()
    next_heartbeat = time.monotonic() + STATUS_INTERVAL
    restart = False
    running = True
    next_status = 0.0
    next_frame = time.monotonic()
    while running:
        now = time.monotonic()
        if watcher.changed(now):
            log("config.json changed; restarting")
            restart = True
            break

        while cmd_sock:
            try:
                m = json.loads(cmd_sock.recv(4096))
                COMMANDS.put(("web", str(m["topic"]), json.dumps(m.get("payload") or {})))
            except BlockingIOError:
                break
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                log(f"ignored local command ({exc})")
                break
        while True:
            try:
                handle(*COMMANDS.get_nowait())
            except queue.Empty:
                break

        steps = dials.poll()
        for i in range(n):
            steps[i] += pending_steps[i]
        pending_steps[:] = [0] * n
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                running = False
            elif ev.type == pygame.KEYDOWN:
                if ev.key == pygame.K_ESCAPE:
                    running = False
                elif ev.key == pygame.K_BACKSPACE:
                    handle("keyboard", "cmd/reset", "")
                for i, (up, down) in enumerate(KEYS[:n]):
                    if ev.key == up:
                        steps[i] += steps_per_symbol
                    elif ev.key == down:
                        steps[i] -= steps_per_symbol

        moved = 0  # number of the first wheel that moved
        for i, d in enumerate(steps):
            accum[i] += d
            while abs(accum[i]) >= steps_per_symbol:
                s = 1 if accum[i] > 0 else -1
                accum[i] -= s * steps_per_symbol
                S["pos"][i] = (S["pos"][i] + s) % len(wheels[i])
                touched(i, now)
                moved = moved or i + 1
        if moved:
            S["last_move"] = now
            if not S["moving"]:
                S["moving"] = True
                room.event("moving", {"wheel": moved})
        if S["moving"] and now - S["last_move"] >= settle:
            S["moving"] = False
            settled()

        if S["effect"] == "fail" and now - S["effect_at"] > 0.8:
            set_effect("none", now)
            publish_state()
        if now >= next_heartbeat:
            next_heartbeat = now + STATUS_INTERVAL
            room.status()
            publish_state(force=True)

        asked = background.name
        if background.update(now):
            S["dirty"] = True
        if background.name != asked:  # it gave up on a video that won't play
            S["dirty"] = True
            publish_state()

        # Draw. Only redraw while something is animating or the video has a new frame.
        anim_len = 0.25
        effect = S["effect"]
        animating = effect != "none" or any(now - t < anim_len for t in S["changed_at"])
        if S["dirty"] or animating:
            background.draw(now)
            fail_t = now - S["effect_at"]
            shake = int(math.sin(fail_t * 60) * w * 0.012 * (1 - fail_t / 0.8)) \
                if effect == "fail" else 0
            for i, p in enumerate(S["pos"]):
                g = glyphs.get(wheels[i][p], lit=effect in ("solved", "fail"))
                age = now - S["changed_at"][i]
                scale = 1.0
                if age < anim_len:  # little "pop" when a symbol changes
                    scale = 1.0 + 0.25 * math.sin(math.pi * age / anim_len)
                if effect == "solved":  # slow pulse
                    scale = 1.0 + 0.08 * math.sin((now - S["effect_at"]) * 4 + i * 0.6)
                if scale != 1.0:
                    g = pygame.transform.smoothscale(
                        g, (int(g.get_width() * scale), int(g.get_height() * scale)))
                rect = g.get_rect(center=(slot_w * i + slot_w // 2 + shake, h // 2))
                screen.blit(g, rect)
            pygame.display.flip()
            S["dirty"] = False

        if now >= next_status or moved:
            write_status()
            next_status = now + 0.25
        # Exact deadlines: Clock.tick() rounds to whole ms, which drifts against the video
        next_frame += frame_time
        wait = next_frame - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        elif wait < -frame_time:  # fell behind: carry on from here, don't rush to catch up
            next_frame = time.monotonic()

    background.close()
    room.close()
    pygame.quit()
    if restart:
        dials.close()  # release the GPIO pins before re-running
        if cmd_sock:
            cmd_sock.close()
        os.execv(sys.executable, [sys.executable] + sys.argv)


if __name__ == "__main__":
    main()
