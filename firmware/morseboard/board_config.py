BOARD_ID = "mb-007"
MQTT_ENABLED = True
DFPLAYER_ENABLED = True
CANDLE_STARTUP_PULSE_MS = 0
CANDLE_AUTO_TRIGGER_ENABLED = False
CANDLE_TRIGGER_ON_ACTIVE = False

CANDLE_PORTS = {
    1: {
        "prop": "candle_1",
        "candle": 1,
    },
    2: {
        "prop": "candle_2",
        "candle": 2,
    },
    3: {
        "prop": "candle_3",
        "candle": 3,
    },
}

RFID_INPUT_PORTS = {}

# BCDoor distance sensor on port 4 (Signal A = I2C0 SDA, Signal B = I2C0 SCL).
TOF_PORTS = {
    4: {
        "prop": "bc_door",
        "sensor": "BCDoor",
        "i2c_id": 0,
        "near_threshold_mm": 300,
        "report_delta_mm": 50,
    },
}

# Latch-lock controllers: lock 1 on port 5 Signal A, lock 8 on port 6 Signal A.
LATCH_LOCK_PORTS = {
    5: {
        "prop": "latch_lock",
        "signal_a_lock": 1,
    },
    6: {
        "prop": "latch_lock",
        "signal_a_lock": 8,
    },
}

# 32 NeoPixels on port 7 Signal B. Pixels 0-15 run down the left side
# (0 = top), 16-31 run up the right side (16 = bottom). Positions 1-3 are the
# top / middle / bottom thirds (5/6/5 rows per side) with the end row of each
# third left unlit. Warm white is (255, 140, 40) at 40% brightness.
# cmd/port/7 {"cycle":"start"} steps through the thirds every 2 s (0.5 Hz).
# Individual pixels are numbered 1-32 in strip order (pixels_on/pixels_off/
# pixels). LEDs remain off at boot.
NEOPIXEL_CHASE_PORTS = {
    7: {
        "prop": "vampire_leds",
        "signal": "b",
        "pixel_count": 32,
        "segments": (
            (1, 2, 3, 28, 29, 30),           # 1: top
            (6, 7, 8, 9, 22, 23, 24, 25),    # 2: middle
            (12, 13, 14, 17, 18, 19),        # 3: bottom
        ),
        "color": (102, 56, 16),
        "step_ms": 2000,
        # {"rainbow":"start"}: rotating rainbow on all pixels, breathing
        # every 2 s, capped at 40% brightness.
        "rainbow_brightness": 0.4,
        "rainbow_pulse_ms": 2000,
        # {"pulse":"start"}: all pixels fade in/out together, red at 2 Hz.
        "pulse_color": (255, 0, 0),
        "pulse_hz": 2,
    },
}
