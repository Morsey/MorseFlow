#!/usr/bin/env python3
"""CMCM altar settings page.

A tiny web server (standard library only) for changing config.json from a phone
and for game-master buttons. Open http://AlterPi.local:8080 on the room network.

- Saving writes config.json atomically and keeps the previous one as config.json.bak.
  altar.py notices the change within a second and restarts itself with it.
- The buttons send the same commands as MQTT ({"topic": "cmd/...", "payload": {...}})
  to altar.py over UDP 127.0.0.1:8081.
- Live status comes from /dev/shm/altar-status.json, which altar.py writes.

No login: keep it on the room LAN only.
"""
import json
import os
import re
import shutil
import socket
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from video import list_videos

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"
BACKUP_PATH = HERE / "config.json.bak"
STATUS_PATH = Path("/dev/shm/altar-status.json")
CMD_ADDR = ("127.0.0.1", 8081)
PORT = int(os.environ.get("ALTAR_WEB_PORT", "8080"))
OLD_KEYS = ["topic_solved", "topic_state", "topic_status", "topic_command"]  # before MorseFlow
ROOT_PARTS = [("site", "Site"), ("room", "Room"), ("board_id", "Board ID")]
SLUG = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def load_config():
    return json.loads(CONFIG_PATH.read_text())


def video_names(cfg):
    return list(list_videos(HERE / cfg.get("videos_dir", "videos")))


def split_symbols(text):
    text = str(text or "").strip()
    parts = text.split(",") if "," in text else text.split()
    return [p.strip() for p in parts if p.strip()]


def check_symbols(symbols, name, errors):
    if len(symbols) < 2:
        errors.append(f"{name}: give at least 2 symbols")
    elif len(set(symbols)) != len(symbols):
        dupes = sorted({s for s in symbols if symbols.count(s) > 1})
        errors.append(f"{name}: symbols must be unique (repeated: {' '.join(dupes)})")
    elif any(len(s) > 64 for s in symbols):
        errors.append(f"{name}: each symbol can be at most 64 characters")


def to_num(value, name, lo, hi, errors, kind=int):
    try:
        v = kind(str(value).strip())
    except ValueError:
        errors.append(f"{name} must be a {'whole ' if kind is int else ''}number")
        return None
    if not lo <= v <= hi:
        errors.append(f"{name} must be between {lo} and {hi}")
        return None
    return v


def hex_to_rgb(value, name, errors):
    if not isinstance(value, str) or not HEX.match(value):
        errors.append(f"{name} must be a colour like #c8a05a")
        return None
    return [int(value[i:i + 2], 16) for i in (1, 3, 5)]


def validate(form, current):
    """Turn the submitted form into a new config dict, or return a list of errors."""
    errors = []
    cfg = json.loads(json.dumps(current))  # deep copy; keeps pins, resolution, font
    n = len(current["pins"])

    symbols = split_symbols(form.get("symbols"))
    check_symbols(symbols, "Default symbols", errors)

    raw_wheels = form.get("wheel_symbols") or [""] * n
    if not isinstance(raw_wheels, list) or len(raw_wheels) != n:
        errors.append(f"Give {n} wheel symbol boxes")
        raw_wheels = [""] * n
    wheel_symbols = []
    for i, txt in enumerate(raw_wheels):
        lst = split_symbols(txt)
        if lst:
            check_symbols(lst, f"Wheel {i + 1}", errors)
        wheel_symbols.append(lst or None)

    start = form.get("start") or []
    start_idx = []
    if not isinstance(start, list) or len(start) != n:
        errors.append(f"Give a start symbol for each of the {n} wheels")
    else:
        for i, s in enumerate(start):
            lst = wheel_symbols[i] or symbols
            if s in lst:
                start_idx.append(lst.index(s))
            else:
                errors.append(f"Wheel {i + 1} start symbol '{s}' is not in its list")

    steps = to_num(form.get("steps_per_symbol"), "Clicks per symbol", 1, 20, errors)
    settle = to_num(form.get("settle_seconds"), "Settle time", 0.1, 10, errors, float)
    fps = to_num(form.get("fps"), "Frame rate", 5, 60, errors)
    video = str(form.get("video") or "none")
    if video != "none" and video not in video_names(current):
        errors.append(f"There is no video called '{video}' in the videos folder")
    brightness = to_num(form.get("video_brightness", 70), "Video brightness", 10, 100, errors)
    colours = {k: hex_to_rgb(form.get(k), label, errors) for k, label in
               (("background", "Background"), ("colour", "Symbol colour"),
                ("solved_colour", "Effect colour"))}

    m = form.get("mqtt") or {}
    mqtt = dict(current.get("mqtt", {}))
    for k in OLD_KEYS:
        mqtt.pop(k, None)
    mqtt["enabled"] = bool(m.get("enabled"))
    mqtt["host"] = str(m.get("host", "")).strip()
    mqtt["client_id"] = str(m.get("client_id", "")).strip() 
    mqtt["username"] = str(m.get("username", "")).strip()
    pw = str(m.get("password", ""))
    if not mqtt["username"]:
        mqtt["password"] = ""
    elif pw:  # blank means "keep the saved password"
        mqtt["password"] = pw
    port = to_num(m.get("port", 1883), "MQTT port", 1, 65535, errors)
    for k, label in ROOT_PARTS:
        mqtt[k] = str(m.get(k, "")).strip()
        if not SLUG.match(mqtt[k]):
            errors.append(f"MQTT {label} must be set, using only letters, numbers, - and _")
    mqtt["client_id"] = mqtt["client_id"] or mqtt["board_id"]
    if mqtt["enabled"] and not mqtt["host"]:
        errors.append("MQTT is enabled, so it needs a broker host")

    if errors:
        return None, errors
    cfg.pop("solution", None)
    cfg.update(symbols=symbols, wheel_symbols=wheel_symbols, start=start_idx,
               steps_per_symbol=steps, settle_seconds=settle)
    cfg["display"]["fps"] = fps
    cfg["display"]["video"] = None if video == "none" else video
    cfg["display"]["video_brightness"] = brightness
    cfg["display"].update(colours)
    mqtt["port"] = port
    cfg["mqtt"] = mqtt
    return cfg, []


def public(cfg):
    """Config as shown on the page: the MQTT password is never sent back out."""
    out = json.loads(json.dumps(cfg))
    m = out.get("mqtt", {})
    out["videos"] = video_names(cfg)  # for the page's choices; not a saved setting
    m["password_set"] = bool(m.pop("password", ""))
    return out


def save_config(cfg):
    text = json.dumps(cfg, indent=2) + "\n"
    json.loads(text)  # paranoia: never write something that won't parse
    tmp = CONFIG_PATH.with_name(".config.json.tmp")
    with open(tmp, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    if CONFIG_PATH.exists():
        shutil.copy2(CONFIG_PATH, BACKUP_PATH)
    os.replace(tmp, CONFIG_PATH)


def read_status():
    try:
        st = json.loads(STATUS_PATH.read_text())
    except (OSError, ValueError):
        return {"running": False}
    try:
        os.kill(int(st.get("pid", 0)), 0)
        st["running"] = True
    except (OSError, ValueError):
        st["running"] = False
    return st


def send_command(cmd):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(json.dumps(cmd).encode(), CMD_ADDR)


ALLOWED = [{"topic": "cmd/reset", "payload": {}},
           {"topic": "cmd/effect", "payload": {"effect": "solved"}},
           {"topic": "cmd/effect", "payload": {"effect": "fail"}},
           {"topic": "cmd/effect", "payload": {"effect": "none"}}]


def allowed(cmd):
    """The page may only send its own buttons' commands, and switch to a video that exists."""
    if cmd in ALLOWED:
        return True
    if not isinstance(cmd, dict) or cmd.get("topic") != "cmd/background":
        return False
    names = ["none"] + video_names(load_config())
    return any(cmd == {"topic": "cmd/background", "payload": {"video": v}} for v in names)


class Handler(BaseHTTPRequestHandler):
    server_version = "AltarWeb/2"

    def log_message(self, fmt, *args):
        if not self.path.startswith("/api/status"):  # don't log the 1 s poll
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    def reply(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 64 * 1024:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def config_or_error(self):
        try:
            return load_config()
        except (OSError, ValueError) as exc:
            self.reply(500, {"errors": [f"config.json can't be read ({exc}); fix it over SSH"]})
            return None

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.reply(200, PAGE.encode(), "text/html; charset=utf-8")
        elif self.path == "/api/config":
            cfg = self.config_or_error()
            if cfg is not None:
                self.reply(200, public(cfg))
        elif self.path == "/api/status":
            self.reply(200, read_status())
        else:
            self.reply(404, {"error": "not found"})

    def do_POST(self):
        try:
            form = self.body()
        except ValueError as exc:
            self.reply(400, {"errors": [f"Bad request: {exc}"]})
            return
        if self.path == "/api/config":
            current = self.config_or_error()
            if current is None:
                return
            cfg, errors = validate(form, current)
            if errors:
                self.reply(400, {"errors": errors})
                return
            save_config(cfg)
            self.reply(200, {"ok": True, "config": public(cfg)})
        elif self.path == "/api/command":
            try:
                ok = allowed(form)
            except (OSError, ValueError):
                ok = False
            if not ok:
                self.reply(400, {"errors": ["Unknown command"]})
                return
            send_command(form)
            self.reply(200, {"ok": True})
        else:
            self.reply(404, {"error": "not found"})


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Altar settings</title>
<style>
  :root { --bg:#111; --card:#1c1a17; --fg:#eee; --muted:#999; --gold:#c8a05a; --red:#e0483e; --ok:#5cb85c; }
  * { box-sizing:border-box; }
  body { margin:0; font:16px/1.4 system-ui, sans-serif; background:var(--bg); color:var(--fg); }
  main { max-width:560px; margin:0 auto; padding:12px 14px 80px; }
  h1 { font-size:1.3rem; margin:6px 0 12px; color:var(--gold); }
  h2 { font-size:1rem; margin:0 0 10px; color:var(--gold); }
  section, details { background:var(--card); border-radius:10px; padding:14px; margin-bottom:12px; }
  summary { cursor:pointer; color:var(--gold); font-weight:600; }
  label { display:block; font-size:.85rem; color:var(--muted); margin:10px 0 4px; }
  input[type=text], input[type=number], select, textarea {
    width:100%; padding:10px; font-size:1rem; border-radius:8px; border:1px solid #444; background:#0c0c0c; color:var(--fg); }
  textarea { min-height:64px; font-family:ui-monospace, monospace; }
  input[type=color] { width:100%; height:44px; border:none; background:none; padding:0; }
  .row { display:grid; grid-template-columns:repeat(5, 1fr); gap:6px; }
  .row3 { display:grid; grid-template-columns:repeat(3, 1fr); gap:8px; }
  .row label { text-align:center; margin-top:4px; }
  .dials { display:grid; grid-template-columns:repeat(5, 1fr); gap:6px; text-align:center; }
  .dial { font-size:1.6rem; font-weight:700; background:#000; border-radius:8px; padding:8px 2px; color:var(--gold);
          overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .fx .dial { color:var(--red); }
  .line { margin-top:8px; font-size:.9rem; color:var(--muted); }
  .line b { color:var(--fg); }
  .on { color:var(--ok) !important; } .off { color:var(--red) !important; }
  button { font-size:1rem; padding:12px; border-radius:8px; border:none; font-weight:600; cursor:pointer; }
  .gm { display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-top:12px; }
  .gm button { background:#333; color:var(--fg); }
  .gm button.sel { background:var(--gold); color:#000; }
  .save { position:fixed; left:0; right:0; bottom:0; padding:10px 14px; background:#000c; }
  .save button { width:100%; max-width:560px; display:block; margin:0 auto; background:var(--gold); color:#000; }
  .msg { border-radius:8px; padding:10px; margin-bottom:12px; display:none; }
  .msg.err { display:block; background:#4a1512; }
  .msg.ok { display:block; background:#173d17; }
  .check { display:flex; align-items:center; gap:8px; margin-top:6px; color:var(--fg); }
  .check input { width:22px; height:22px; }
  .hint, .ro { color:var(--muted); font-size:.8rem; }
  .ro { font-family:ui-monospace, monospace; }
</style></head>
<body><main>
<h1>CMCM altar</h1>

<section id="live">
  <h2>Live</h2>
  <div class="dials" id="dials"></div>
  <div class="line" id="moving">Connecting…</div>
  <div class="line" id="sent"></div>
  <div class="line" id="mq"></div>
  <div class="gm">
    <button type="button" onclick="cmd('cmd/reset',{})">Reset wheels</button>
    <button type="button" onclick="cmd('cmd/effect',{effect:'solved'})">Play solved effect</button>
    <button type="button" onclick="cmd('cmd/effect',{effect:'fail'})">Play fail effect</button>
    <button type="button" onclick="cmd('cmd/effect',{effect:'none'})">Clear effect</button>
  </div>
  <label>Background video (switches now, until the next reset)</label>
  <div class="gm" id="videos" style="margin-top:4px"></div>
</section>

<div class="msg" id="msg"></div>

<form id="f" onsubmit="save(event)">
<section>
  <h2>Wheels</h2>
  <label for="symbols">Default symbols, in wheel order (commas or spaces)</label>
  <textarea id="symbols" oninput="refreshChoices()"></textarea>
  <div class="hint">A symbol ending in .png/.jpg (e.g. skull.png) is drawn from the images folder.</div>
  <details style="padding:10px 0 0;background:none">
    <summary>Different symbols on a wheel</summary>
    <div id="wheels"></div>
    <div class="hint">Leave blank to use the default list.</div>
  </details>
  <label>Start position</label>
  <div class="row" id="start"></div>
  <label for="steps">Dial clicks per symbol</label>
  <input type="number" id="steps" min="1" max="20">
  <label for="settle">Settle time (seconds still before the state is sent)</label>
  <input type="number" id="settle" min="0.1" max="10" step="0.1">
</section>

<section>
  <h2>Look</h2>
  <div class="row3">
    <div><label for="background">Background</label><input type="color" id="background"></div>
    <div><label for="colour">Symbols</label><input type="color" id="colour"></div>
    <div><label for="solved_colour">Effects</label><input type="color" id="solved_colour"></div>
  </div>
  <label for="video">Video at start-up and after a reset</label>
  <select id="video"></select>
  <label for="video_brightness">Video brightness (%), lower makes the symbols stand out more</label>
  <input type="number" id="video_brightness" min="10" max="100">
  <label for="fps">Frame rate (fps)</label>
  <input type="number" id="fps" min="5" max="60">
</section>

<details>
  <summary>Room control (MQTT)</summary>
  <label class="check"><input type="checkbox" id="m_enabled"> Enabled</label>
  <label for="m_host">Broker host</label><input type="text" id="m_host" autocapitalize="off">
  <label for="m_port">Port</label><input type="number" id="m_port" min="1" max="65535">
  <label for="m_username">Username (blank if the broker has no login)</label><input type="text" id="m_username" autocapitalize="off" autocomplete="off">
  <label for="m_password">Password</label><input type="password" id="m_password" autocomplete="new-password">
  <div class="hint" id="pwhint"></div>
  <label for="m_client_id">Client ID</label><input type="text" id="m_client_id" autocapitalize="off">
  <label for="m_site">Site</label><input type="text" id="m_site" autocapitalize="off" oninput="showRoot()">
  <label for="m_room">Room</label><input type="text" id="m_room" autocapitalize="off" oninput="showRoot()">
  <label for="m_board_id">Board ID</label><input type="text" id="m_board_id" autocapitalize="off" oninput="showRoot()">
  <label>Topic root</label><div class="ro" id="m_root"></div>
  <div class="hint">The altar uses status, state, event and cmd/... under this root, like the MorseFlow boards.</div>
</details>

<details>
  <summary>Advanced (read-only)</summary>
  <div class="ro" id="advanced"></div>
</details>

<div class="save"><button type="submit" id="savebtn">Save</button></div>
</form>
</main>
<script>
const N = 5, $ = id => document.getElementById(id);
const ROOT = ["site", "room", "board_id"];
const showRoot = () => { $("m_root").textContent = ["morseflow", ...ROOT.map(k => $("m_" + k).value.trim())].join("/"); };
const hex = c => "#" + c.map(v => v.toString(16).padStart(2, "0")).join("");
const splitSyms = t => (t.includes(",") ? t.split(",") : t.split(/\s+/)).map(s => s.trim()).filter(Boolean);
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const wheelList = i => { const own = splitSyms($("w" + i).value); return own.length ? own : splitSyms($("symbols").value); };

function showMsg(kind, html) {
  const m = $("msg"); m.className = "msg " + kind; m.innerHTML = html;
  if (kind) m.scrollIntoView({behavior: "smooth", block: "nearest"});
}

function buildUI() {
  let w = "", s = "";
  for (let i = 0; i < N; i++) {
    w += `<label for="w${i}">Wheel ${i+1}</label><textarea id="w${i}" oninput="refreshChoices()"></textarea>`;
    s += `<div><select id="s${i}" aria-label="Wheel ${i+1} start"></select><label>Wheel ${i+1}</label></div>`;
  }
  $("wheels").innerHTML = w; $("start").innerHTML = s;
}

function refreshChoices(values) {
  for (let i = 0; i < N; i++) {
    const sel = $("s" + i), syms = wheelList(i);
    const want = values ? values[i] : sel.value;
    sel.innerHTML = syms.map(x => `<option>${esc(x)}</option>`).join("");
    if (want !== undefined && want !== "" && !syms.includes(want)) sel.insertAdjacentHTML("afterbegin", `<option>${esc(want)}</option>`);
    sel.value = (want !== undefined && want !== "") ? want : syms[0];
  }
}

function fill(c) {
  $("symbols").value = c.symbols.join(" ");
  const ws = c.wheel_symbols || [];
  for (let i = 0; i < N; i++) $("w" + i).value = ws[i] ? ws[i].join(" ") : "";
  const start = c.start || Array(N).fill(0);
  refreshChoices(start.map((p, i) => (ws[i] || c.symbols)[p]));
  $("steps").value = c.steps_per_symbol ?? 1;
  $("settle").value = c.settle_seconds ?? 1;
  for (const k of ["background", "colour", "solved_colour"]) $(k).value = hex(c.display[k]);
  $("fps").value = c.display.fps ?? 30;
  const saved = c.display.video || "none", vids = ["none", ...(c.videos || [])];
  if (!vids.includes(saved)) vids.push(saved);
  $("video").innerHTML = vids.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
  $("video").value = saved;
  $("video_brightness").value = c.display.video_brightness ?? 70;
  $("videos").replaceChildren(...["none", ...(c.videos || [])].map(v => {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = v; b.dataset.video = v;
    b.addEventListener("click", () => cmd("cmd/background", {video: v}));
    return b;
  }));
  const m = c.mqtt || {};
  $("m_enabled").checked = !!m.enabled;
  for (const k of ["host", "port", "client_id", "username", ...ROOT]) $("m_" + k).value = m[k] ?? "";
  showRoot();
  $("m_password").value = "";
  $("pwhint").textContent = m.password_set ? "A password is saved. Leave blank to keep it." : "";
  $("advanced").innerHTML =
    `Resolution: ${c.display.width} x ${c.display.height}<br>Fullscreen: ${c.display.fullscreen}<br>` +
    `Font file: ${esc(c.display.font || "(default)")}<br>Images folder: ${esc(c.images_dir || "images")}<br>` +
    c.pins.map((p, i) => `Wheel ${i+1}: GPIO${p[0]} / GPIO${p[1]}`).join("<br>") +
    `<br><br>Edit config.json over SSH to change these.`;
}

async function save(e) {
  e.preventDefault();
  const body = {
    symbols: $("symbols").value,
    wheel_symbols: [...Array(N).keys()].map(i => $("w" + i).value),
    start: [...Array(N).keys()].map(i => $("s" + i).value),
    steps_per_symbol: $("steps").value, settle_seconds: $("settle").value, fps: $("fps").value,
    video: $("video").value, video_brightness: $("video_brightness").value,
    background: $("background").value, colour: $("colour").value, solved_colour: $("solved_colour").value,
    mqtt: Object.fromEntries([["enabled", $("m_enabled").checked],
      ...["host", "port", "client_id", "username", "password", ...ROOT].map(k => [k, $("m_" + k).value])]),
  };
  $("savebtn").disabled = true;
  try {
    const r = await fetch("/api/config", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
    const j = await r.json();
    if (r.ok) { fill(j.config); showMsg("ok", "Saved. The altar restarts with the new settings in a second or two."); }
    else showMsg("err", "<b>Not saved:</b><br>" + j.errors.map(esc).join("<br>"));
  } catch (err) { showMsg("err", "Couldn't reach the altar: " + esc(err)); }
  $("savebtn").disabled = false;
}

async function cmd(topic, payload) {
  try { await fetch("/api/command", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({topic, payload})}); setTimeout(poll, 150); }
  catch (err) { showMsg("err", "Couldn't reach the altar: " + esc(err)); }
}

async function poll() {
  try {
    const s = await (await fetch("/api/status")).json();
    if (!s.running) { $("dials").innerHTML = ""; $("moving").textContent = "Altar program is not running"; $("sent").textContent = $("mq").textContent = ""; return; }
    $("dials").innerHTML = s.symbols.map(x => `<div class="dial" title="${esc(x)}">${esc(x)}</div>`).join("");
    $("live").classList.toggle("fx", s.effect !== "none");
    $("moving").innerHTML = s.moving ? "<b>Wheels moving…</b>" : "Wheels still" + (s.effect !== "none" ? ` · effect: <b>${esc(s.effect)}</b>` : "");
    $("sent").innerHTML = "Last state sent: <b>" + (s.published ? s.published.symbols.map(esc).join(" ") : "none") + "</b>";
    for (const b of $("videos").children) b.classList.toggle("sel", b.dataset.video === s.video);
    const cls = s.mqtt === "connected" ? "on" : s.mqtt === "off" ? "" : "off";  // "refused: …" shows red
    $("mq").innerHTML = `MQTT: <b class="${cls}">${esc(s.mqtt === "off" ? "turned off" : s.mqtt)}</b>`;
  } catch { $("moving").textContent = "Lost connection to the altar…"; }
}

buildUI();
fetch("/api/config").then(r => r.json()).then(fill);
poll(); setInterval(poll, 1000);
</script>
</body></html>
"""


def main():
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Altar settings on http://{socket.gethostname()}.local:{PORT}", file=sys.stderr)
    srv.serve_forever()


if __name__ == "__main__":
    main()
