# NeoPixel bench test: warm-white thirds cycle, plus a rainbow chase.
#
# Standalone: needs no other MorseFlow files. Default wiring is MB7 port 7
# Signal B (GPIO27), 32 pixels. Port 7 Signal A would be GPIO13.
#
# Strip layout: pixels 0-15 run DOWN the left side (0 = top), then 16-31 run
# UP the right side (16 = bottom, 31 = top). Each side is split into thirds of
# 5 / 6 / 5 rows (top / middle / bottom), and each third covers both sides.
# THIRD_TRIM rows at the top and bottom of each third are left unlit.
#
# Quickest: open this file in VS Code and press MicroPico "Run" (no upload
# needed). Or copy to the board root as neopixel_rainbow_test.py, then in the
# REPL:
#     import neopixel_rainbow_test as t
#     t.main()              # warm white top -> middle -> bottom at 0.5 Hz
#     t.third(0)            # light one third: 0 top, 1 middle, 2 bottom
#     t.chase()             # rainbow chase with a fading tail
# Ctrl-C stops main() or chase() and turns the pixels off.
#     t.solid(255, 0, 0)    # all pixels one colour (checks colour order)
#     t.off()
#
# If t.solid(255, 0, 0) shows green, the pixels are GRB: set COLOR_ORDER.
#
# Morseboard port data pins (Signal A / Signal B):
#   1: 2/3  2: 4/5  3: 6/7  4: 8/9  5: 10/11  6: 12/26  7: 13/27  8: 14/28
#
# The switched prop 5V (GPIO15, HIGH = on) is turned on so the pixels have
# power even if the main firmware isn't running.

from machine import Pin
from neopixel import NeoPixel
from time import sleep_ms

VERSION = "1.3.0"

DATA_PIN = 27          # port 7 Signal B
NUM_PIXELS = 32
COLOR_ORDER = "RGB"    # or "GRB"
MAX_BRIGHTNESS = 0.4   # 0.0-1.0; caps current draw
STEP_MS = 40           # time per pixel moved (32 px = ~1.3 s per lap)
TAIL = 8               # pixels in the fading tail behind the head
HUE_STEP = 8           # degrees the head colour moves per pixel

WARM_WHITE = (255, 255, 255)  # before MAX_BRIGHTNESS is applied
THIRD_STEP_MS = 2000   # 0.5 Hz: move to the next third every 2 s
SIDE = NUM_PIXELS // 2 # pixels per side
THIRD_ROWS = ((0, 5), (5, 11), (11, 16))  # row ranges, row 0 = top
THIRD_TRIM = 1         # rows left off at the top and bottom of each third

PROP_POWER_PIN = 15

_power = Pin(PROP_POWER_PIN, Pin.OUT, value=1)
_np = NeoPixel(Pin(DATA_PIN, Pin.OUT), NUM_PIXELS)


def _order(r, g, b):
    if COLOR_ORDER == "GRB":
        return (g, r, b)
    return (r, g, b)


def _hue(h):
    """Hue 0-359 to full-saturation (r, g, b) 0-255."""
    h = h % 360
    x = (h % 60) * 255 // 60
    if h < 60:
        return (255, x, 0)
    if h < 120:
        return (255 - x, 255, 0)
    if h < 180:
        return (0, 255, x)
    if h < 240:
        return (0, 255 - x, 255)
    if h < 300:
        return (x, 0, 255)
    return (255, 0, 255 - x)


def _show(colours):
    for i, (r, g, b) in enumerate(colours):
        _np[i] = _order(r, g, b)
    _np.write()


def solid(r, g, b):
    _show([(r, g, b)] * NUM_PIXELS)


def off():
    solid(0, 0, 0)


def _row(i):
    """Row of pixel i, 0 = top. Left side runs down, right side runs up."""
    return i if i < SIDE else NUM_PIXELS - 1 - i


def _third_pixels(n):
    lo, hi = THIRD_ROWS[n]
    lo += THIRD_TRIM
    hi -= THIRD_TRIM
    return [i for i in range(NUM_PIXELS) if lo <= _row(i) < hi]


def third(n):
    """Light third n (0 top, 1 middle, 2 bottom) warm white, rest off."""
    r, g, b = WARM_WHITE
    colour = (int(r * MAX_BRIGHTNESS), int(g * MAX_BRIGHTNESS),
              int(b * MAX_BRIGHTNESS))
    colours = [(0, 0, 0)] * NUM_PIXELS
    for i in _third_pixels(n):
        colours[i] = colour
    _show(colours)


def main():
    print("NeoPixel thirds v{}: GPIO{}, {} pixels, {}, step {} ms".format(
        VERSION, DATA_PIN, NUM_PIXELS, COLOR_ORDER, THIRD_STEP_MS))
    for n, name in enumerate(("top", "middle", "bottom")):
        print("  {}: pixels {}".format(name, _third_pixels(n)))
    print("Ctrl-C to stop")
    n = 0
    try:
        while True:
            third(n)
            n = (n + 1) % 3
            sleep_ms(THIRD_STEP_MS)
    except KeyboardInterrupt:
        pass
    finally:
        off()
        print("stopped, pixels off")


def chase():
    print("NeoPixel rainbow chase v{}: GPIO{}, {} pixels, {}".format(
        VERSION, DATA_PIN, NUM_PIXELS, COLOR_ORDER))
    print("Ctrl-C to stop")
    head = 0
    hue = 0
    try:
        while True:
            colours = [(0, 0, 0)] * NUM_PIXELS
            # Head at full brightness, each tail pixel dimmer and one colour
            # step behind, so the rainbow trails out behind the head.
            for k in range(TAIL + 1):
                level = (TAIL + 1 - k) / (TAIL + 1)
                scale = MAX_BRIGHTNESS * level * level
                r, g, b = _hue(hue - k * HUE_STEP)
                colours[(head - k) % NUM_PIXELS] = (
                    int(r * scale), int(g * scale), int(b * scale))
            _show(colours)
            head = (head + 1) % NUM_PIXELS
            hue = (hue + HUE_STEP) % 360
            sleep_ms(STEP_MS)
    except KeyboardInterrupt:
        pass
    finally:
        off()
        print("stopped, pixels off")


if __name__ == "__main__":
    main()
