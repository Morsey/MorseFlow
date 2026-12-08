from array import array
from machine import I2C, Pin, Timer
from time import ticks_add, ticks_diff, ticks_ms, ticks_us

import config
from bookshelf import BookshelfMatrix
from debug import log
from doorknob import DoorKnobPuzzle
import pins
from dfplayer import DFPlayer


class PropPort:
    def __init__(
        self,
        port_number,
        signal_a_pin,
        signal_b_pin,
        initial_high=False,
        metadata=None,
    ):
        self.port_number = port_number
        self.metadata = metadata or {}
        self.a = Pin(signal_a_pin, Pin.OUT)
        self.b = Pin(signal_b_pin, Pin.OUT)
        self.a_deadline = None
        self.b_deadline = None
        self.test_step = None
        self.test_deadline = None
        self.test_duration_ms = 500
        self.initial_a = bool(self.metadata.get("initial_a", initial_high))
        self.initial_b = bool(self.metadata.get("initial_b", initial_high))
        self.safe_defaults()

    def set_a(self, enabled):
        self.a_deadline = None
        self._cancel_pin_test()
        self.a.value(1 if enabled else 0)
        log("port{}".format(self.port_number), "signal A set {}".format(int(bool(enabled))))

    def set_b(self, enabled):
        self.b_deadline = None
        self._cancel_pin_test()
        self.b.value(1 if enabled else 0)
        log("port{}".format(self.port_number), "signal B set {}".format(int(bool(enabled))))

    def pulse_a(self, now_ms, duration_ms):
        self._cancel_pin_test()
        self.a.value(1)
        self.a_deadline = ticks_add(now_ms, max(0, int(duration_ms)))
        log("port{}".format(self.port_number), "signal A pulse {} ms".format(duration_ms))

    def pulse_b(self, now_ms, duration_ms):
        self._cancel_pin_test()
        self.b.value(1)
        self.b_deadline = ticks_add(now_ms, max(0, int(duration_ms)))
        log("port{}".format(self.port_number), "signal B pulse {} ms".format(duration_ms))

    def start_pin_test(self, now_ms, duration_ms=500):
        self.a_deadline = None
        self.b_deadline = None
        self.test_duration_ms = max(0, int(duration_ms))
        self.test_step = "a"
        self.test_deadline = ticks_add(now_ms, self.test_duration_ms)
        self.b.value(0)
        self.a.value(1)
        log(
            "port{}".format(self.port_number),
            "pin test signal A {} ms".format(self.test_duration_ms),
        )

    def update(self, now_ms):
        changed = False
        if self.test_step is not None and ticks_diff(now_ms, self.test_deadline) >= 0:
            return self._advance_test(now_ms)
        if self.a_deadline is not None and ticks_diff(now_ms, self.a_deadline) >= 0:
            self.a.value(0)
            self.a_deadline = None
            changed = True
        if self.b_deadline is not None and ticks_diff(now_ms, self.b_deadline) >= 0:
            self.b.value(0)
            self.b_deadline = None
            changed = True
        return changed

    def state(self):
        state = {
            "mode": "output",
            "a": bool(self.a.value()),
            "b": bool(self.b.value()),
            "a_pulse_active": self.a_deadline is not None,
            "b_pulse_active": self.b_deadline is not None,
            "pin_test_active": self.test_step is not None,
            "pin_test_step": self.test_step,
        }
        prop = self.metadata.get("prop")
        if prop is not None:
            state["prop"] = prop
        signal_a = self.metadata.get("signal_a")
        signal_b = self.metadata.get("signal_b")
        if signal_a is not None:
            state["signal_a"] = signal_a
            state[str(signal_a)] = bool(self.a.value())
        if signal_b is not None:
            state["signal_b"] = signal_b
            state[str(signal_b)] = bool(self.b.value())
        return state

    def safe_defaults(self):
        self.a_deadline = None
        self.b_deadline = None
        self._cancel_pin_test()
        self.a.value(1 if self.initial_a else 0)
        self.b.value(1 if self.initial_b else 0)

    def _advance_test(self, now_ms):
        if self.test_step == "a":
            self.a.value(0)
            self.b.value(1)
            self.test_step = "b"
            self.test_deadline = ticks_add(now_ms, self.test_duration_ms)
            log(
                "port{}".format(self.port_number),
                "pin test signal B {} ms".format(self.test_duration_ms),
            )
            return True
        self.b.value(0)
        self.test_step = None
        self.test_deadline = None
        log("port{}".format(self.port_number), "pin test complete")
        return True

    def _cancel_pin_test(self):
        self.test_step = None
        self.test_deadline = None


class LatchLockPort:
    def __init__(self, port_number, signal_a_pin, signal_b_pin, metadata=None):
        self.port_number = port_number
        self.metadata = metadata or {}
        self.a = Pin(signal_a_pin, Pin.OUT)
        self.b = Pin(signal_b_pin, Pin.OUT)
        self.a_deadline = None
        self.b_deadline = None
        self.a_started_us = None
        self.b_started_us = None
        self.a_ended_us = array("i", (0,))
        self.b_ended_us = array("i", (0,))
        self.a_timer_fired = False
        self.b_timer_fired = False
        self.completed_pulses = []
        self.a_timer = Timer(-1)
        self.b_timer = Timer(-1)
        self.default_pulse_ms = max(
            0,
            int(
                self.metadata.get(
                    "pulse_ms",
                    getattr(config, "LATCH_LOCK_PULSE_MS", 100),
                )
            ),
        )
        self.max_pulse_ms = max(
            0,
            int(
                self.metadata.get(
                    "max_pulse_ms",
                    getattr(config, "LATCH_LOCK_MAX_PULSE_MS", 100),
                )
            ),
        )
        self.locks = {
            "a": self.metadata.get("signal_a_lock"),
            "b": self.metadata.get("signal_b_lock"),
        }
        self.safe_defaults()
        log(
            "port{}".format(self.port_number),
            "latch locks initialized A={} B={} max={} ms".format(
                self.locks["a"],
                self.locks["b"],
                self.max_pulse_ms,
            ),
        )

    def update(self, now_ms):
        changed = False
        if self.a_timer_fired:
            self.a_timer_fired = False
            self._log_pulse_end("a", self.a_started_us, self.a_ended_us[0])
            self.a_deadline = None
            self.a_started_us = None
            changed = True
        if self.b_timer_fired:
            self.b_timer_fired = False
            self._log_pulse_end("b", self.b_started_us, self.b_ended_us[0])
            self.b_deadline = None
            self.b_started_us = None
            changed = True
        return changed

    def open_lock(self, lock_label, now_ms, duration_ms=None):
        signal = self._signal_for_lock(lock_label)
        if signal is None:
            return None
        if duration_ms is None:
            duration_ms = self.default_pulse_ms
        duration_ms = min(self.max_pulse_ms, max(0, int(duration_ms)))
        if duration_ms == 0:
            log(
                "port{}".format(self.port_number),
                "latch lock {} ignored zero-duration pulse".format(lock_label),
            )
            return 0
        pin = self.a if signal == "a" else self.b
        was_high = bool(pin.value())
        if was_high:
            log(
                "port{}".format(self.port_number),
                "latch lock {} already active; ignoring overlapping pulse".format(lock_label),
            )
            return False
        if signal == "a" and self.a_timer_fired:
            self._log_pulse_end("a", self.a_started_us, self.a_ended_us[0])
            self.a_timer_fired = False
            self.a_started_us = None
        elif signal == "b" and self.b_timer_fired:
            self._log_pulse_end("b", self.b_started_us, self.b_ended_us[0])
            self.b_timer_fired = False
            self.b_started_us = None

        timer = self.a_timer if signal == "a" else self.b_timer
        timer_callback = self._timer_callback_a if signal == "a" else self._timer_callback_b
        # Reserve 1 ms for arming the timer after GPIO goes high at the maximum;
        # shorter requested pulses retain their requested timer period.
        timer_period_ms = min(duration_ms, max(1, self.max_pulse_ms - 1))
        started_us = ticks_us()
        if signal == "a":
            self.a_started_us = started_us
            self.a_timer_fired = False
        else:
            self.b_started_us = started_us
            self.b_timer_fired = False
        pin.value(1)
        deadline = ticks_add(ticks_ms(), timer_period_ms)
        if signal == "a":
            self.a_deadline = deadline
        else:
            self.b_deadline = deadline
        try:
            timer.init(
                period=timer_period_ms,
                mode=Timer.ONE_SHOT,
                callback=timer_callback,
                hard=True,
            )
        except Exception as exc:
            pin.value(0)
            if signal == "a":
                self.a_deadline = None
                self.a_started_us = None
            else:
                self.b_deadline = None
                self.b_started_us = None
            log(
                "port{}".format(self.port_number),
                "latch lock {} timer setup failed; output released: {}".format(
                    lock_label,
                    repr(exc),
                ),
            )
            return False
        log(
            "port{}".format(self.port_number),
            "latch lock {} open pulse {} ms".format(lock_label, timer_period_ms),
        )
        return timer_period_ms

    def state(self):
        return {
            "mode": "latch_locks",
            "locks": self.lock_statuses(),
            "pulse_ms": self.default_pulse_ms,
            "max_pulse_ms": self.max_pulse_ms,
        }

    def lock_statuses(self):
        return [
            {
                "lock": lock_label,
                "port": self.port_number,
                "signal": signal,
                "open_pulse_active": (
                    self.a_deadline is not None
                    if signal == "a"
                    else self.b_deadline is not None
                ),
            }
            for signal, lock_label in (("a", self.locks["a"]), ("b", self.locks["b"]))
            if lock_label is not None
        ]

    def safe_defaults(self):
        self.a_timer.deinit()
        self.b_timer.deinit()
        self.a.value(0)
        self.b.value(0)
        self.a_deadline = None
        self.b_deadline = None
        self.a_started_us = None
        self.b_started_us = None
        self.a_timer_fired = False
        self.b_timer_fired = False

    def _timer_callback_a(self, _timer):
        self.a.value(0)
        self.a_ended_us[0] = ticks_us()
        self.a_timer_fired = True

    def _timer_callback_b(self, _timer):
        self.b.value(0)
        self.b_ended_us[0] = ticks_us()
        self.b_timer_fired = True

    def _log_pulse_end(self, signal, started_us, ended_us):
        if started_us is None:
            return None
        lock_label = self.locks[signal]
        elapsed_us = ticks_diff(ended_us, started_us)
        log(
            "port{}".format(self.port_number),
            "latch lock {} signal {} actual HIGH time {} us".format(
                lock_label if lock_label is not None else "unknown",
                signal.upper(),
                elapsed_us,
            ),
        )
        self.completed_pulses.append({
            "lock": lock_label,
            "port": self.port_number,
            "signal": signal,
            "actual_pulse_us": elapsed_us,
            "actual_pulse_ms": round(elapsed_us / 1000.0, 3),
        })
        return elapsed_us

    def consume_completed_pulses(self):
        completed = self.completed_pulses
        self.completed_pulses = []
        return completed

    def command(self, command, now_ms):
        lock_label = command.get("lock")
        if lock_label is None or not command.get("open"):
            return False
        return self.open_lock(lock_label, now_ms, command.get("duration_ms"))

    def _signal_for_lock(self, lock_label):
        label = str(lock_label)
        for signal in ("a", "b"):
            if self.locks[signal] is not None and str(self.locks[signal]) == label:
                return signal
        return None


class ReservedPort:
    def __init__(self, port_number, owner):
        self.port_number = port_number
        self.owner = owner

    def update(self, now_ms):
        return False

    def state(self):
        return {"mode": "reserved", "owner": self.owner}

    def safe_defaults(self):
        pass

    def command(self, command, now_ms):
        log(
            "port{}".format(self.port_number),
            "ignored command; reserved for {}".format(self.owner),
        )


class RFIDInputPort:
    def __init__(self, port_number, signal_a_pin, signal_b_pin, metadata=None):
        self.port_number = port_number
        self.metadata = metadata or {}
        # The RFID PIB actively drives these lines high/low.
        self.signal_a = Pin(signal_a_pin, Pin.IN)
        self.signal_b = Pin(signal_b_pin, Pin.IN)
        self.correct_signal = self.metadata.get("correct_signal", "a")
        self.wrong_signal = self.metadata.get("wrong_signal", "b")
        self.last_state = None
        self.current_state = self._read_state()
        self.last_state = self.current_state
        log(
            "port{}".format(self.port_number),
            "RFID input initialized state {}".format(self.current_state),
        )

    def update(self, now_ms):
        state = self._read_state()
        if state == self.current_state:
            return False
        self.last_state = self.current_state
        self.current_state = state
        log("port{}".format(self.port_number), "RFID state {}".format(state))
        return True

    def state(self):
        return {
            "mode": "rfid_input",
            "a": bool(self.signal_a.value()),
            "b": bool(self.signal_b.value()),
            "rfid": self.current_state,
            "prop": self.metadata.get("prop"),
            "reader": self.metadata.get("reader"),
            "correct_signal": self.correct_signal,
            "wrong_signal": self.wrong_signal,
        }

    def reader_status(self):
        data = {
            "port": self.port_number,
            "rfid": self.current_state,
        }
        prop = self.metadata.get("prop")
        reader = self.metadata.get("reader")
        if prop is not None:
            data["prop"] = prop
        if reader is not None:
            data["reader"] = reader
        return data

    def event(self):
        data = {
            "port": self.port_number,
            "rfid": self.current_state,
            "previous": self.last_state,
        }
        prop = self.metadata.get("prop")
        reader = self.metadata.get("reader")
        if prop is not None:
            data["prop"] = prop
        if reader is not None:
            data["reader"] = reader
        return data

    def safe_defaults(self):
        # Input ports are never driven by the Morseboard.
        pass

    def command(self, command, now_ms):
        log(
            "port{}".format(self.port_number),
            "ignored command for RFID input {}".format(command),
        )

    def _read_state(self):
        signal_a = bool(self.signal_a.value())
        signal_b = bool(self.signal_b.value())
        correct = signal_a if self.correct_signal == "a" else signal_b
        wrong = signal_a if self.wrong_signal == "a" else signal_b
        if correct and not wrong:
            return "correct"
        if wrong and not correct:
            return "wrong"
        if correct and wrong:
            return "invalid"
        return "no_card"


class ToFPort:
    def __init__(self, port_number, signal_a_pin, signal_b_pin, metadata=None):
        self.port_number = port_number
        self.metadata = metadata or {}
        self.signal_a_pin = signal_a_pin
        self.signal_b_pin = signal_b_pin
        self.i2c_id = int(self.metadata.get("i2c_id", 1))
        self.i2c_frequency = int(
            self.metadata.get(
                "i2c_frequency",
                getattr(config, "TOF_I2C_FREQUENCY", 100000),
            )
        )
        self.address = int(self.metadata.get("address", 0x29))
        self.read_interval_ms = int(
            self.metadata.get(
                "read_interval_ms",
                getattr(config, "TOF_READ_INTERVAL_MS", 250),
            )
        )
        self.retry_interval_ms = int(
            self.metadata.get(
                "retry_interval_ms",
                getattr(config, "TOF_RETRY_INTERVAL_MS", 5000),
            )
        )
        self.range_timeout_ms = int(
            self.metadata.get(
                "range_timeout_ms",
                getattr(config, "TOF_RANGE_TIMEOUT_MS", 500),
            )
        )
        self.near_threshold_mm = int(
            self.metadata.get(
                "near_threshold_mm",
                getattr(config, "TOF_NEAR_THRESHOLD_MM", 300),
            )
        )
        self.hysteresis_mm = int(
            self.metadata.get(
                "hysteresis_mm",
                getattr(config, "TOF_HYSTERESIS_MM", 20),
            )
        )
        self.report_delta_mm = int(
            self.metadata.get(
                "report_delta_mm",
                getattr(config, "TOF_REPORT_DELTA_MM", 50),
            )
        )
        self.i2c = None
        self.sensor = None
        self.distance_mm = None
        self.last_reported_distance_mm = None
        self.near = None
        self.previous_near = None
        self.status = "initializing"
        self.previous_status = None
        self.last_error = None
        power_settle_ms = int(self.metadata.get("power_settle_ms", 500))
        self.next_read_ms = ticks_add(ticks_ms(), power_settle_ms)
        log(
            "port{}".format(self.port_number),
            "ToF {} initialized on I2C{} SDA={} SCL={}".format(
                self.metadata.get("sensor", self.port_number),
                self.i2c_id,
                self.signal_a_pin,
                self.signal_b_pin,
            ),
        )

    def update(self, now_ms):
        if ticks_diff(now_ms, self.next_read_ms) < 0:
            return False

        if self.sensor is None:
            old_status = self.status
            if not self._connect(now_ms):
                return self.status != old_status

        old_status = self.status
        old_near = self.near
        distance_changed = False
        try:
            distance_mm = int(self.sensor.range)
            if distance_mm >= 65535:
                self.distance_mm = None
                self.near = None
                self.status = "out_of_range"
            else:
                self.distance_mm = distance_mm
                self.status = "ready"
                if self.near is None:
                    self.near = distance_mm <= self.near_threshold_mm
                elif self.near:
                    self.near = distance_mm <= (
                        self.near_threshold_mm + self.hysteresis_mm
                    )
                else:
                    self.near = distance_mm <= self.near_threshold_mm
                if (
                    self.last_reported_distance_mm is None
                    or abs(distance_mm - self.last_reported_distance_mm)
                    > self.report_delta_mm
                ):
                    distance_changed = True
            self.last_error = None
            self.next_read_ms = ticks_add(now_ms, self.read_interval_ms)
        except Exception as exc:
            self.distance_mm = None
            self.near = None
            self.status = "error"
            self.last_error = repr(exc)
            self.sensor = None
            self.i2c = None
            self.next_read_ms = ticks_add(now_ms, self.retry_interval_ms)
            log(
                "port{}".format(self.port_number),
                "ToF read failed: {}".format(self.last_error),
            )

        changed = (
            self.status != old_status
            or self.near != old_near
            or distance_changed
        )
        if changed:
            if self.distance_mm is not None:
                self.last_reported_distance_mm = self.distance_mm
            self.previous_status = old_status
            self.previous_near = old_near
            log(
                "port{}".format(self.port_number),
                "ToF status={} distance_mm={} near={}".format(
                    self.status,
                    self.distance_mm,
                    self.near,
                ),
            )
        return changed

    def state(self):
        return self.tof_status()

    def tof_status(self):
        data = {
            "mode": "tof",
            "port": self.port_number,
            "sensor": self.metadata.get("sensor"),
            "prop": self.metadata.get("prop"),
            "status": self.status,
            "distance_mm": self.distance_mm,
            "near": self.near,
            "near_threshold_mm": self.near_threshold_mm,
            "hysteresis_mm": self.hysteresis_mm,
            "report_delta_mm": self.report_delta_mm,
            "i2c_id": self.i2c_id,
            "address": self.address,
        }
        if self.last_error is not None:
            data["error"] = self.last_error
        return data

    def event(self):
        data = self.tof_status()
        data["previous_status"] = self.previous_status
        data["previous_near"] = self.previous_near
        return data

    def safe_defaults(self):
        # I2C pins are owned by the peripheral and must not be driven as outputs.
        pass

    def command(self, command, now_ms):
        log(
            "port{}".format(self.port_number),
            "ignored command for direct ToF sensor {}".format(command),
        )

    def _connect(self, now_ms):
        old_status = self.status
        try:
            from vl53l0x import VL53L0X

            self.i2c = I2C(
                self.i2c_id,
                sda=Pin(self.signal_a_pin),
                scl=Pin(self.signal_b_pin),
                freq=self.i2c_frequency,
            )
            if self.address not in self.i2c.scan():
                raise RuntimeError(
                    "VL53L0X not found at 0x{:02X}".format(self.address)
                )
            self.sensor = VL53L0X(
                self.i2c,
                address=self.address,
                io_timeout_ms=self.range_timeout_ms,
            )
            self.status = "ready"
            self.last_error = None
            self.next_read_ms = now_ms
            log(
                "port{}".format(self.port_number),
                "ToF connected at 0x{:02X}".format(self.address),
            )
            return True
        except Exception as exc:
            self.sensor = None
            self.i2c = None
            self.distance_mm = None
            self.near = None
            self.status = "error"
            self.last_error = repr(exc)
            self.next_read_ms = ticks_add(now_ms, self.retry_interval_ms)
            if old_status != self.status or self.previous_status is None:
                self.previous_status = old_status
                log(
                    "port{}".format(self.port_number),
                    "ToF connection failed: {}".format(self.last_error),
                )
            return False


class SwitchInputPort:
    def __init__(self, port_number, signal_a_pin, signal_b_pin, metadata=None):
        self.port_number = port_number
        self.metadata = metadata or {}
        self.signal = str(self.metadata.get("signal", "a")).lower()
        if self.signal not in ("a", "b"):
            self.signal = "a"
        pin_number = signal_a_pin if self.signal == "a" else signal_b_pin
        self.active_value = 1 if self.metadata.get("active_value", 0) else 0
        self.debounce_ms = max(
            0,
            int(
                self.metadata.get(
                    "debounce_ms",
                    getattr(config, "SWITCH_DEBOUNCE_MS", 50),
                )
            ),
        )
        pull_name = str(self.metadata.get("pull", "up")).lower()
        if pull_name == "up":
            self.input = Pin(pin_number, Pin.IN, Pin.PULL_UP)
        elif pull_name == "down":
            self.input = Pin(pin_number, Pin.IN, Pin.PULL_DOWN)
        else:
            self.input = Pin(pin_number, Pin.IN)
        self.raw_active = self._read_active()
        self.current_active = self.raw_active
        self.previous_active = self.current_active
        self.raw_changed_ms = ticks_ms()
        log(
            "port{}".format(self.port_number),
            "switch input initialized active={}".format(int(self.current_active)),
        )

    def update(self, now_ms):
        active = self._read_active()
        if active != self.raw_active:
            self.raw_active = active
            self.raw_changed_ms = now_ms
            return False
        if active == self.current_active:
            return False
        if ticks_diff(now_ms, self.raw_changed_ms) < self.debounce_ms:
            return False
        self.previous_active = self.current_active
        self.current_active = active
        log(
            "port{}".format(self.port_number),
            "switch input active={}".format(int(self.current_active)),
        )
        return True

    def state(self):
        data = self.switch_status()
        data.update({
            "mode": "switch_input",
            "raw": bool(self.input.value()),
            "signal": self.signal,
            "active_value": self.active_value,
        })
        return data

    def switch_status(self):
        data = {
            "port": self.port_number,
            "active": self.current_active,
        }
        prop = self.metadata.get("prop")
        sensor = self.metadata.get("sensor")
        if prop is not None:
            data["prop"] = prop
        if sensor is not None:
            data["sensor"] = sensor
        return data

    def switch_statuses(self):
        return [self.switch_status()]

    def event(self):
        data = self.switch_status()
        data["previous"] = self.previous_active
        return data

    def safe_defaults(self):
        # Input ports are never driven by the Morseboard.
        pass

    def command(self, command, now_ms):
        log(
            "port{}".format(self.port_number),
            "ignored command for switch input {}".format(command),
        )

    def _read_active(self):
        return self.input.value() == self.active_value


class CrossDropPort:
    def __init__(self, port_number, signal_a_pin, signal_b_pin, metadata=None):
        self.port_number = port_number
        self.metadata = metadata or {}
        self.solenoid = Pin(signal_a_pin, Pin.OUT, value=0)
        pull_name = str(self.metadata.get("pull", "up")).lower()
        if pull_name == "up":
            self.reed = Pin(signal_b_pin, Pin.IN, Pin.PULL_UP)
        elif pull_name == "down":
            self.reed = Pin(signal_b_pin, Pin.IN, Pin.PULL_DOWN)
        else:
            self.reed = Pin(signal_b_pin, Pin.IN)
        self.active_value = 1 if self.metadata.get("active_value", 0) else 0
        self.debounce_ms = max(0, int(self.metadata.get("debounce_ms", 50)))
        self.default_pulse_ms = max(
            0, int(self.metadata.get("pulse_ms", config.CROSS_DROP_PULSE_MS))
        )
        self.max_pulse_ms = max(
            0, int(self.metadata.get("max_pulse_ms", config.CROSS_DROP_MAX_PULSE_MS))
        )
        self.solenoid_deadline = None
        self.raw_active = self._read_active()
        self.current_active = self.raw_active
        self.previous_active = self.current_active
        self.raw_changed_ms = ticks_ms()
        log(
            "port{}".format(self.port_number),
            "cross drop initialized reed_active={}".format(int(self.current_active)),
        )

    def update(self, now_ms):
        changed = False
        self.reed_changed = False
        if (
            self.solenoid_deadline is not None
            and ticks_diff(now_ms, self.solenoid_deadline) >= 0
        ):
            self.solenoid.value(0)
            self.solenoid_deadline = None
            changed = True
        active = self._read_active()
        if active != self.raw_active:
            self.raw_active = active
            self.raw_changed_ms = now_ms
        elif active != self.current_active and ticks_diff(
            now_ms, self.raw_changed_ms
        ) >= self.debounce_ms:
            self.previous_active = self.current_active
            self.current_active = active
            self.reed_changed = True
            changed = True
            log(
                "port{}".format(self.port_number),
                "cross reed active={}".format(int(active)),
            )
        return changed

    def drop(self, now_ms, duration_ms=None):
        if duration_ms is None:
            duration_ms = self.default_pulse_ms
        duration_ms = min(self.max_pulse_ms, max(0, int(duration_ms)))
        self.solenoid.value(1)
        self.solenoid_deadline = ticks_add(now_ms, duration_ms)
        log(
            "port{}".format(self.port_number),
            "cross drop pulse {} ms".format(duration_ms),
        )

    def state(self):
        return {
            "mode": "cross_drop",
            "solenoid_pulse_active": self.solenoid_deadline is not None,
            "reed": self.switch_status(),
            "pulse_ms": self.default_pulse_ms,
            "max_pulse_ms": self.max_pulse_ms,
        }

    def switch_status(self):
        data = {
            "port": self.port_number,
            "signal": "b",
            "active": self.current_active,
        }
        if self.metadata.get("prop") is not None:
            data["prop"] = self.metadata["prop"]
        if self.metadata.get("sensor") is not None:
            data["sensor"] = self.metadata["sensor"]
        return data

    def switch_statuses(self):
        return [self.switch_status()]

    def event(self):
        data = self.switch_status()
        data["previous"] = self.previous_active
        return data

    def command(self, command, now_ms):
        if command.get("drop") or command.get("pulse"):
            self.drop(now_ms, command.get("duration_ms"))

    def safe_defaults(self):
        self.solenoid.value(0)
        self.solenoid_deadline = None

    def _read_active(self):
        return self.reed.value() == self.active_value


class DualSwitchInputPort:
    def __init__(self, port_number, signal_a_pin, signal_b_pin, metadata=None):
        self.port_number = port_number
        self.metadata = metadata or {}
        self.inputs = {}
        self.changed_inputs = []
        for signal, pin_number in (("a", signal_a_pin), ("b", signal_b_pin)):
            input_config = self.metadata.get(signal, {})
            pull_name = str(input_config.get("pull", "up")).lower()
            if pull_name == "up":
                pin = Pin(pin_number, Pin.IN, Pin.PULL_UP)
            elif pull_name == "down":
                pin = Pin(pin_number, Pin.IN, Pin.PULL_DOWN)
            else:
                pin = Pin(pin_number, Pin.IN)
            active_value = 1 if input_config.get("active_value", 0) else 0
            active = pin.value() == active_value
            self.inputs[signal] = {
                "pin": pin,
                "prop": input_config.get("prop"),
                "sensor": input_config.get("sensor"),
                "active_value": active_value,
                "debounce_ms": max(
                    0,
                    int(
                        input_config.get(
                            "debounce_ms",
                            getattr(config, "SWITCH_DEBOUNCE_MS", 50),
                        )
                    ),
                ),
                "raw_active": active,
                "active": active,
                "previous": active,
                "raw_changed_ms": ticks_ms(),
            }
        log("port{}".format(self.port_number), "dual switch inputs initialized")

    def update(self, now_ms):
        self.changed_inputs = []
        for signal in ("a", "b"):
            input_state = self.inputs[signal]
            active = input_state["pin"].value() == input_state["active_value"]
            if active != input_state["raw_active"]:
                input_state["raw_active"] = active
                input_state["raw_changed_ms"] = now_ms
                continue
            if active == input_state["active"]:
                continue
            if ticks_diff(now_ms, input_state["raw_changed_ms"]) < input_state["debounce_ms"]:
                continue
            input_state["previous"] = input_state["active"]
            input_state["active"] = active
            self.changed_inputs.append(signal)
            log(
                "port{}".format(self.port_number),
                "{} active={}".format(
                    input_state.get("prop") or "signal_{}".format(signal),
                    int(active),
                ),
            )
        return bool(self.changed_inputs)

    def state(self):
        return {
            "mode": "dual_switch_input",
            "inputs": self.switch_statuses(),
        }

    def switch_statuses(self):
        return [self._status(signal) for signal in ("a", "b")]

    def event(self):
        changes = []
        for signal in self.changed_inputs:
            change = self._status(signal)
            change["previous"] = self.inputs[signal]["previous"]
            changes.append(change)
        return {
            "port": self.port_number,
            "changes": changes,
        }

    def safe_defaults(self):
        pass

    def command(self, command, now_ms):
        log(
            "port{}".format(self.port_number),
            "ignored command for dual switch inputs {}".format(command),
        )

    def _status(self, signal):
        input_state = self.inputs[signal]
        data = {
            "port": self.port_number,
            "signal": signal,
            "active": input_state["active"],
        }
        if input_state["prop"] is not None:
            data["prop"] = input_state["prop"]
        if input_state["sensor"] is not None:
            data["sensor"] = input_state["sensor"]
        return data


class CandlePort:
    def __init__(self, port_number, signal_a_pin, signal_b_pin, metadata=None):
        self.port_number = port_number
        self.metadata = metadata or {}
        self.candle = Pin(signal_a_pin, Pin.OUT)
        self.lit = Pin(signal_b_pin, Pin.IN)
        self.candle_deadline = None
        self.candle_is_on = False
        self.sensor_was_active = self._sensor_active()
        self.armed_for_trigger = not self.sensor_was_active
        self.candle.value(0)
        log(
            "port{}".format(self.port_number),
            "candle initialized sensor_active={} armed={}".format(
                int(self.sensor_was_active),
                int(self.armed_for_trigger),
            ),
        )

    def update(self, now_ms):
        changed = False
        sensor_active = self._sensor_active()
        auto_trigger_enabled = getattr(config, "CANDLE_AUTO_TRIGGER_ENABLED", True)

        if (
            auto_trigger_enabled
            and getattr(config, "CANDLE_TRIGGER_ON_ACTIVE", False)
            and sensor_active
            and not self.candle_is_on
        ):
            self.armed_for_trigger = False
            self.turn_on(now_ms, config.CANDLE_ON_TIME_MS)
            changed = True
            log(
                "port{}".format(self.port_number),
                "candle sensor active",
            )
        elif sensor_active != self.sensor_was_active:
            changed = True
            if sensor_active:
                if self.armed_for_trigger:
                    self.armed_for_trigger = False
                    if auto_trigger_enabled:
                        self.turn_on(now_ms, config.CANDLE_ON_TIME_MS)
                    log(
                        "port{}".format(self.port_number),
                        "candle sensor active",
                    )
            else:
                self.armed_for_trigger = True
                log(
                    "port{}".format(self.port_number),
                    "candle sensor idle; triggers enabled",
                )
        self.sensor_was_active = sensor_active

        if (
            self.candle_deadline is not None
            and ticks_diff(now_ms, self.candle_deadline) >= 0
        ):
            self.turn_off()
            changed = True

        return changed

    def turn_on(self, now_ms, duration_ms=None):
        self.candle.value(1)
        if duration_ms is None:
            self.candle_deadline = None
        else:
            self.candle_deadline = ticks_add(now_ms, max(0, int(duration_ms)))
        self.candle_is_on = True

    def turn_off(self):
        self.candle.value(0)
        self.candle_deadline = None
        self.candle_is_on = False
        log("port{}".format(self.port_number), "candle off")

    def command(self, command, now_ms):
        if command.get("off"):
            self.turn_off()
            return
        if command.get("on"):
            self.turn_on(now_ms, command.get("duration_ms"))

    def state(self):
        return {
            "mode": "candle",
            "a": bool(self.candle.value()),
            "b": bool(self.lit.value()),
            "candle_on": self.candle_is_on,
            "sensor_active": self._sensor_active(),
            "armed_for_trigger": self.armed_for_trigger,
            "prop": self.metadata.get("prop"),
            "candle": self.metadata.get("candle"),
        }

    def candle_status(self):
        data = {
            "port": self.port_number,
            "candle_on": self.candle_is_on,
            "sensor_active": self._sensor_active(),
        }
        prop = self.metadata.get("prop")
        candle = self.metadata.get("candle")
        if prop is not None:
            data["prop"] = prop
        if candle is not None:
            data["candle"] = candle
        return data

    def event(self):
        data = self.candle_status()
        data["armed_for_trigger"] = self.armed_for_trigger
        return data

    def safe_defaults(self):
        startup_pulse_ms = getattr(config, "CANDLE_STARTUP_PULSE_MS", 0)
        if startup_pulse_ms:
            self.turn_on(ticks_ms(), startup_pulse_ms)
        else:
            self.turn_off()

    def _sensor_active(self):
        return self.lit.value() == config.CANDLE_SENSOR_TRIGGER_VALUE


def _is_start(value):
    return value is True or str(value).lower() in ("start", "on", "true", "1")


def _hue_rgb(hue):
    # Hue in degrees to a full-saturation (r, g, b), 0-255.
    hue = hue % 360
    x = (hue % 60) * 255 // 60
    if hue < 60:
        return (255, x, 0)
    if hue < 120:
        return (255 - x, 255, 0)
    if hue < 180:
        return (0, 255, x)
    if hue < 240:
        return (0, 255 - x, 255)
    if hue < 300:
        return (x, 0, 255)
    return (255, 0, 255 - x)


def _breath_level(elapsed_ms, period_ms, floor):
    # Smooth 0..1..0 brightness over period_ms, never below floor.
    phase = elapsed_ms % period_ms
    half = period_ms / 2
    level = phase / half if phase < half else (period_ms - phase) / half
    return floor + (1.0 - floor) * level * level


class NeoPixelChasePort:
    def __init__(self, port_number, signal_a_pin, signal_b_pin, metadata=None):
        from neopixel import NeoPixel

        self.port_number = port_number
        self.metadata = metadata or {}
        self.data_signal = str(self.metadata.get("signal", "b")).lower()
        if self.data_signal == "a":
            self.pixel_data = Pin(signal_a_pin, Pin.OUT)
            self.unused = Pin(signal_b_pin, Pin.OUT)
        else:
            self.data_signal = "b"
            self.unused = Pin(signal_a_pin, Pin.OUT)
            self.pixel_data = Pin(signal_b_pin, Pin.OUT)
        self.pixel_count = max(1, int(self.metadata.get("pixel_count", 1)))
        # Optional explicit pixel groups: segments[n] lists the 0-based pixel
        # indices lit for position n + 1. Pixels in no segment stay off.
        segments = self.metadata.get("segments")
        self.segments = (
            tuple(
                tuple(int(i) for i in segment if 0 <= int(i) < self.pixel_count)
                for segment in segments
            )
            if segments
            else None
        )
        if self.segments is not None:
            self.step_count = len(self.segments)
        else:
            self.step_count = max(
                1,
                min(self.pixel_count, int(self.metadata.get("step_count", self.pixel_count))),
            )
        self.reverse_second_bank = bool(self.metadata.get("reverse_second_bank", False))
        second_bank_order = self.metadata.get("second_bank_order")
        self.second_bank_order = (
            tuple(int(number) for number in second_bank_order)
            if second_bank_order is not None
            else None
        )
        self.color = tuple(self.metadata.get("color", (0, 0, 255)))
        cycle_hz = max(0.001, float(self.metadata.get("cycle_hz", 0.25)))
        step_ms = self.metadata.get("step_ms")
        if step_ms is not None:
            self.step_interval_ms = max(1, int(step_ms))
        else:
            self.step_interval_ms = max(
                1,
                int(round(1000.0 / (cycle_hz * self.step_count))),
            )
        # Animated effects (rainbow, pulse) redraw every frame_ms without
        # marking state changed, so they don't publish MQTT state each frame.
        self.frame_ms = max(10, int(self.metadata.get("frame_ms", 40)))
        self.rainbow_brightness = max(
            0.0, min(1.0, float(self.metadata.get("rainbow_brightness", 0.4)))
        )
        self.rainbow_pulse_ms = max(100, int(self.metadata.get("rainbow_pulse_ms", 2000)))
        self.pulse_color = tuple(self.metadata.get("pulse_color", (255, 0, 0)))
        self.pulse_hz = max(0.05, float(self.metadata.get("pulse_hz", 2)))
        self.active_pulse_color = self.pulse_color
        self.active_pulse_ms = int(1000 / self.pulse_hz)
        self.effect_started_ms = ticks_ms()
        self.next_frame_ms = self.effect_started_ms
        self.pixels = NeoPixel(self.pixel_data, self.pixel_count)
        self.current_index = 0
        self.mode = "off"
        # Individually set pixels (logical index), drawn over the positions.
        self.pixel_colors = [None] * self.pixel_count
        self.position_colors = [(0, 0, 0)] * self.step_count
        self.flash_deadlines = [None] * self.step_count
        self.next_step_ms = ticks_add(ticks_ms(), self.step_interval_ms)
        self.safe_defaults()
        log(
            "port{}".format(self.port_number),
            "NeoPixel chase initialized count={} steps={} step_ms={} segments={}".format(
                self.pixel_count,
                self.step_count,
                self.step_interval_ms,
                self.segments is not None,
            ),
        )

    def update(self, now_ms):
        if self.mode in ("rainbow", "pulse"):
            if ticks_diff(now_ms, self.next_frame_ms) >= 0:
                self.next_frame_ms = ticks_add(now_ms, self.frame_ms)
                self._write_effect(now_ms)
            return False
        changed = False
        if self.mode == "test_flash" and ticks_diff(now_ms, self.next_step_ms) >= 0:
            self.current_index = (self.current_index + 1) % self.step_count
            self.next_step_ms = ticks_add(now_ms, self.step_interval_ms)
            changed = True
        for index, deadline in enumerate(self.flash_deadlines):
            if deadline is not None and ticks_diff(now_ms, deadline) >= 0:
                self.flash_deadlines[index] = None
                self.position_colors[index] = (0, 0, 0)
                changed = True
        if changed:
            self._write()
        return changed

    def command(self, command, now_ms):
        if "test_flash" in command or "cycle" in command:
            value = command.get("test_flash", command.get("cycle"))
            if value is True or str(value).lower() in ("start", "on", "true"):
                self._start_test_flash(now_ms)
            else:
                self.all_off()
            return
        if "test_image" in command:
            value = str(command["test_image"]).lower()
            if value in ("rgb", "rgb_alternating", "on", "true"):
                self._show_rgb_test()
            else:
                self.all_off()
            return
        if command.get("test_off") or command.get("all_off"):
            self.all_off()
            return
        if "rainbow" in command:
            if _is_start(command["rainbow"]):
                self._start_effect("rainbow", now_ms)
            else:
                self.all_off()
            return
        if "pulse" in command:
            if _is_start(command["pulse"]):
                color = self._parse_color(command.get("color"))
                self.active_pulse_color = color if color is not None else self.pulse_color
                hz = max(0.05, min(20.0, float(command.get("hz", self.pulse_hz))))
                self.active_pulse_ms = int(1000 / hz)
                self._start_effect("pulse", now_ms)
            else:
                self.all_off()
            return

        color = self._color(command.get("color", self.color))
        flash_numbers = command.get("flash_numbers", command.get("flash_number"))
        if flash_numbers is not None:
            duration_ms = max(0, int(command.get("duration_ms", 1000)))
            self._leave_test_mode()
            for number in self._numbers(flash_numbers):
                index = number - 1
                self.position_colors[index] = color
                self.flash_deadlines[index] = ticks_add(now_ms, duration_ms)
            self.mode = "numbers"
            self._write()

        numbers_on = command.get("numbers_on", command.get("number_on"))
        if numbers_on is not None:
            self._leave_test_mode()
            for number in self._numbers(numbers_on):
                index = number - 1
                self.position_colors[index] = color
                self.flash_deadlines[index] = None
            self.mode = "numbers"
            self._write()

        numbers_off = command.get("numbers_off", command.get("number_off"))
        if numbers_off is not None:
            self._leave_test_mode()
            for number in self._numbers(numbers_off):
                index = number - 1
                self.position_colors[index] = (0, 0, 0)
                self.flash_deadlines[index] = None
            self.mode = "numbers"
            self._write()

        # Individual pixels, numbered 1..pixel_count in strip order.
        pixels_on = command.get("pixels_on", command.get("pixel_on"))
        if pixels_on is not None:
            self._leave_test_mode()
            for number in self._pixel_numbers(pixels_on):
                self.pixel_colors[number - 1] = color
            self.mode = "numbers"
            self._write()

        pixels_off = command.get("pixels_off", command.get("pixel_off"))
        if pixels_off is not None:
            self._leave_test_mode()
            for number in self._pixel_numbers(pixels_off):
                self.pixel_colors[number - 1] = None
            self.mode = "numbers"
            self._write()

        # {"pixels": {"1": [255, 0, 0], "5": [0, 0, 255]}}: a colour per pixel;
        # [0, 0, 0] turns that pixel off.
        pixel_map = command.get("pixels")
        if isinstance(pixel_map, dict):
            self._leave_test_mode()
            for key, value in pixel_map.items():
                numbers = self._pixel_numbers(key)
                pixel_color = self._parse_color(value)
                if not numbers or pixel_color is None:
                    continue
                self.pixel_colors[numbers[0] - 1] = (
                    None if pixel_color == (0, 0, 0) else pixel_color
                )
            self.mode = "numbers"
            self._write()

    def state(self):
        return {
            "mode": self.mode,
            "a": "neopixel" if self.data_signal == "a" else "unused",
            "b": "neopixel" if self.data_signal == "b" else "unused",
            "pixel_count": self.pixel_count,
            "step_count": self.step_count,
            "segments": self.segments is not None,
            "reverse_second_bank": self.reverse_second_bank,
            "second_bank_order": (
                list(self.second_bank_order) if self.second_bank_order is not None else None
            ),
            "current_pixel": self.current_index + 1,
            "numbers_on": [
                index + 1
                for index, color in enumerate(self.position_colors)
                if color != (0, 0, 0)
            ],
            "flashing_numbers": [
                index + 1
                for index, deadline in enumerate(self.flash_deadlines)
                if deadline is not None
            ],
            "pixels_on": [
                index + 1
                for index, color in enumerate(self.pixel_colors)
                if color is not None
            ],
            "color": list(self.color),
            "step_interval_ms": self.step_interval_ms,
            "pulse_color": list(self.active_pulse_color),
            "pulse_hz": round(1000 / self.active_pulse_ms, 2),
            "prop": self.metadata.get("prop"),
        }

    def safe_defaults(self):
        self.unused.value(0)
        self.mode = "off"
        self.current_index = 0
        self.position_colors = [(0, 0, 0)] * self.step_count
        self.flash_deadlines = [None] * self.step_count
        self.pixel_colors = [None] * self.pixel_count
        self.next_step_ms = ticks_add(ticks_ms(), self.step_interval_ms)
        self._write()

    def all_off(self):
        self.safe_defaults()

    def _start_test_flash(self, now_ms):
        self.mode = "test_flash"
        self.current_index = 0
        self.position_colors = [(0, 0, 0)] * self.step_count
        self.flash_deadlines = [None] * self.step_count
        self.pixel_colors = [None] * self.pixel_count
        self.next_step_ms = ticks_add(now_ms, self.step_interval_ms)
        self._write()

    def _show_rgb_test(self):
        colors = ((255, 0, 0), (0, 255, 0), (0, 0, 255))
        self.mode = "test_rgb"
        self.position_colors = [colors[index % 3] for index in range(self.step_count)]
        self.flash_deadlines = [None] * self.step_count
        self.pixel_colors = [None] * self.pixel_count
        self._write()

    def _leave_test_mode(self):
        if self.mode in ("test_flash", "test_rgb", "off", "rainbow", "pulse"):
            self.position_colors = [(0, 0, 0)] * self.step_count
            self.flash_deadlines = [None] * self.step_count
            self.pixel_colors = [None] * self.pixel_count

    def _start_effect(self, mode, now_ms):
        self.mode = mode
        self.position_colors = [(0, 0, 0)] * self.step_count
        self.flash_deadlines = [None] * self.step_count
        self.pixel_colors = [None] * self.pixel_count
        self.effect_started_ms = now_ms
        self.next_frame_ms = ticks_add(now_ms, self.frame_ms)
        self._write_effect(now_ms)

    def _write_effect(self, now_ms):
        elapsed = ticks_diff(now_ms, self.effect_started_ms)
        if self.mode == "rainbow":
            # Rainbow spread along the strip, rotating ~100 degrees/s, and
            # breathing over rainbow_pulse_ms.
            scale = self.rainbow_brightness * _breath_level(
                elapsed, self.rainbow_pulse_ms, 0.05
            )
            offset = elapsed // 10
            for index in range(self.pixel_count):
                r, g, b = _hue_rgb(offset + index * 360 // self.pixel_count)
                self.pixels[index] = (int(r * scale), int(g * scale), int(b * scale))
        else:
            level = _breath_level(elapsed, self.active_pulse_ms, 0.0)
            r, g, b = self.active_pulse_color
            color = (int(r * level), int(g * level), int(b * level))
            for index in range(self.pixel_count):
                self.pixels[index] = color
        self.pixels.write()

    def _pixel_numbers(self, value):
        values = value if isinstance(value, (list, tuple)) else (value,)
        numbers = []
        for item in values:
            try:
                number = int(item)
            except (TypeError, ValueError):
                continue
            if 1 <= number <= self.pixel_count and number not in numbers:
                numbers.append(number)
        return numbers

    def _parse_color(self, value):
        if not isinstance(value, (list, tuple)) or len(value) != 3:
            return None
        try:
            return tuple(max(0, min(255, int(component))) for component in value)
        except (TypeError, ValueError):
            return None

    def _numbers(self, value):
        values = value if isinstance(value, (list, tuple)) else (value,)
        numbers = []
        for item in values:
            number = int(item)
            if 1 <= number <= self.step_count and number not in numbers:
                numbers.append(number)
        return numbers

    def _color(self, value):
        if not isinstance(value, (list, tuple)) or len(value) != 3:
            return self.color
        return tuple(max(0, min(255, int(component))) for component in value)

    def _position_for_pixel(self, index):
        if self.second_bank_order is not None and index >= self.step_count:
            bank_index = index - self.step_count
            if bank_index < len(self.second_bank_order):
                return self.second_bank_order[bank_index] - 1
        if self.reverse_second_bank and index >= self.step_count:
            return self.pixel_count - 1 - index
        return index % self.step_count

    def _position_color(self, position):
        if self.mode == "test_flash":
            return self.color if position == self.current_index else (0, 0, 0)
        return self.position_colors[position]

    def _write(self):
        if self.segments is not None:
            for index in range(self.pixel_count):
                self.pixels[index] = (0, 0, 0)
            for position, segment in enumerate(self.segments):
                color = self._position_color(position)
                for index in segment:
                    self.pixels[index] = color
        else:
            for index in range(self.pixel_count):
                position = self._position_for_pixel(index)
                self.pixels[index] = self._position_color(position)
        for index, color in enumerate(self.pixel_colors):
            if color is not None:
                self.pixels[index] = color
        self.pixels.write()


class DemonKnockerPort:
    def __init__(self, port_number, signal_a_pin, signal_b_pin, metadata=None):
        from neopixel import NeoPixel

        self.port_number = port_number
        self.metadata = metadata or {}
        self.solenoid = Pin(signal_a_pin, Pin.OUT)
        self.pixel_data = Pin(signal_b_pin, Pin.OUT)
        self.pixel_count = int(self.metadata.get("pixel_count", 1))
        self.pixel_color_order = self.metadata.get("pixel_color_order", "RGB")
        self.solenoid_active_low = bool(self.metadata.get("solenoid_active_low"))
        self.pixels = NeoPixel(self.pixel_data, self.pixel_count)
        self.solenoid_deadline = None
        self.test_step = None
        self.test_deadline = None
        self.test_duration_ms = 500
        self.pixel_color = (0, 0, 0)
        self._set_solenoid(False)
        self._write_pixel(self.pixel_color)
        log("port{}".format(self.port_number), "demon knocker initialized")

    def update(self, now_ms):
        if (
            self.solenoid_deadline is not None
            and ticks_diff(now_ms, self.solenoid_deadline) >= 0
        ):
            self._set_solenoid(False)
            self.solenoid_deadline = None
            log("port{}".format(self.port_number), "demon knocker solenoid off")
            return True
        if self.test_step is not None and ticks_diff(now_ms, self.test_deadline) >= 0:
            return self._advance_test(now_ms)
        return False

    def command(self, command, now_ms):
        if command.get("off"):
            self._set_solenoid(False)
            self.solenoid_deadline = None
            self.test_step = None
            self.test_deadline = None
            self.pixel_data.value(0)
            self.set_pixel((0, 0, 0))
            return
        if command.get("test_pins"):
            self.start_pin_test(now_ms, command.get("duration_ms", 500))
            return
        if command.get("knock"):
            default_duration_ms = getattr(config, "DEMON_KNOCKER_PULSE_MS", 120)
            self.knock(now_ms, command.get("duration_ms", default_duration_ms))
        if "knock_ms" in command:
            self.knock(now_ms, command["knock_ms"])
        if "solenoid" in command:
            self.solenoid_deadline = None
            self._set_solenoid(bool(command["solenoid"]))
        if "solenoid_ms" in command:
            self.knock(now_ms, command["solenoid_ms"])
        if "pixel" in command:
            self.set_pixel(command["pixel"])

    def knock(self, now_ms, duration_ms):
        self._set_solenoid(True)
        self.solenoid_deadline = ticks_add(now_ms, max(0, int(duration_ms)))
        log(
            "port{}".format(self.port_number),
            "demon knocker pulse {} ms".format(duration_ms),
        )

    def start_pin_test(self, now_ms, duration_ms):
        duration_ms = max(0, int(duration_ms))
        self.solenoid_deadline = None
        self.test_duration_ms = duration_ms
        self.test_step = "solenoid"
        self.test_deadline = ticks_add(now_ms, duration_ms)
        self.pixel_data.value(0)
        self._set_solenoid(True)
        log(
            "port{}".format(self.port_number),
            "pin test solenoid {} ms".format(duration_ms),
        )

    def _advance_test(self, now_ms):
        if self.test_step == "solenoid":
            self._set_solenoid(False)
            self.pixel_data.value(1)
            self.test_step = "pixel_data"
            self.test_deadline = ticks_add(now_ms, self.test_duration_ms)
            log(
                "port{}".format(self.port_number),
                "pin test pixel data {} ms".format(self.test_duration_ms),
            )
            return True
        self.pixel_data.value(0)
        self.test_step = None
        self.test_deadline = None
        self._write_pixel(self.pixel_color)
        log("port{}".format(self.port_number), "pin test complete")
        return True

    def set_pixel(self, color):
        if color == "off":
            color = (0, 0, 0)
        elif isinstance(color, dict):
            color = (
                color.get("r", 0),
                color.get("g", 0),
                color.get("b", 0),
            )
        values = list(color[:3])
        while len(values) < 3:
            values.append(0)
        color = tuple(max(0, min(255, int(value))) for value in values)
        self.pixel_color = color
        self._write_pixel(color)
        log("port{}".format(self.port_number), "demon knocker pixel {}".format(color))

    def state(self):
        return {
            "mode": "demon_knocker",
            "a": self._solenoid_enabled(),
            "b": "neopixel",
            "solenoid_on": self._solenoid_enabled(),
            "solenoid_pulse_active": self.solenoid_deadline is not None,
            "pin_test_active": self.test_step is not None,
            "pin_test_step": self.test_step,
            "pixel": list(self.pixel_color),
            "pixel_color_order": self.pixel_color_order,
            "prop": self.metadata.get("prop"),
            "knocker": self.metadata.get("knocker"),
        }

    def safe_defaults(self):
        self._set_solenoid(False)
        self.solenoid_deadline = None
        self.test_step = None
        self.test_deadline = None
        self.pixel_data.value(0)
        self.set_pixel((0, 0, 0))

    def _write_pixel(self, color):
        color = self._physical_pixel_color(color)
        for index in range(self.pixel_count):
            self.pixels[index] = color
        self.pixels.write()

    def _physical_pixel_color(self, color):
        channels = {
            "R": color[0],
            "G": color[1],
            "B": color[2],
        }
        order = str(self.pixel_color_order).upper()
        if len(order) != 3:
            order = "RGB"
        return tuple(channels.get(channel, 0) for channel in order[:3])

    def _set_solenoid(self, enabled):
        if self.solenoid_active_low:
            self.solenoid.value(0 if enabled else 1)
        else:
            self.solenoid.value(1 if enabled else 0)

    def _solenoid_enabled(self):
        value = bool(self.solenoid.value())
        return not value if self.solenoid_active_low else value


class MorseboardHardware:
    def __init__(self):
        self.power_5v = (
            Pin(pins.PROP_POWER_ENABLE, Pin.OUT)
            if getattr(config, "PROP_POWER_CONTROL_ENABLED", True)
            else None
        )
        self.relay = Pin(pins.OPTIONAL_RELAY, Pin.OUT)
        bookshelf_config = getattr(config, "BOOKSHELF_MATRIX", None)
        self.bookshelf = BookshelfMatrix(bookshelf_config) if bookshelf_config else None
        doorknob_config = getattr(config, "DOORKNOB_PUZZLE", None)
        self.doorknob = DoorKnobPuzzle(doorknob_config) if doorknob_config else None
        bookshelf_pins = self.bookshelf.claimed_pins() if self.bookshelf else set()
        doorknob_pins = self.doorknob.claimed_pins() if self.doorknob else set()
        claimed_pins = bookshelf_pins | doorknob_pins
        self.dfplayer = DFPlayer() if getattr(config, "DFPLAYER_ENABLED", True) else None
        self.ports = []
        self.events = []
        self.dirty = True
        self.sequence_steps = []
        self.sequence_index = 0
        self.sequence_knocks_remaining = 0
        self.sequence_pulse_index = 0
        self.sequence_phase = None
        self.sequence_deadline = None
        self.sequence_current_port = None
        self.sequence_current_step = None
        if self.power_5v is not None:
            self.power_5v.value(1 if config.PROP_5V_ENABLED_AT_BOOT else 0)
        self.relay.value(1 if config.RELAY_ENABLED_AT_BOOT else 0)

        for index, pair in enumerate(pins.PORT_PINS):
            port_number = index + 1
            if claimed_pins.intersection(pair):
                owners = []
                if bookshelf_pins.intersection(pair):
                    owners.append("bookshelf")
                if doorknob_pins.intersection(pair):
                    owners.append("door_knob")
                self.ports.append(ReservedPort(port_number, "+".join(owners)))
                continue
            rfid_metadata = config.RFID_INPUT_PORTS.get(port_number)
            switch_metadata = config.SWITCH_INPUT_PORTS.get(port_number)
            dual_switch_metadata = config.DUAL_SWITCH_INPUT_PORTS.get(port_number)
            candle_metadata = config.CANDLE_PORTS.get(port_number)
            demon_knocker_metadata = config.DEMON_KNOCKER_PORTS.get(port_number)
            neopixel_chase_metadata = config.NEOPIXEL_CHASE_PORTS.get(port_number)
            output_metadata = config.OUTPUT_PORTS.get(port_number)
            latch_lock_metadata = config.LATCH_LOCK_PORTS.get(port_number)
            cross_drop_metadata = config.CROSS_DROP_PORTS.get(port_number)
            tof_metadata = config.TOF_PORTS.get(port_number)
            if tof_metadata is not None:
                self.ports.append(
                    ToFPort(
                        port_number,
                        pair[0],
                        pair[1],
                        metadata=tof_metadata,
                    )
                )
            elif candle_metadata is not None:
                self.ports.append(
                    CandlePort(
                        port_number,
                        pair[0],
                        pair[1],
                        metadata=candle_metadata,
                    )
                )
            elif demon_knocker_metadata is not None:
                self.ports.append(
                    DemonKnockerPort(
                        port_number,
                        pair[0],
                        pair[1],
                        metadata=demon_knocker_metadata,
                    )
                )
            elif neopixel_chase_metadata is not None:
                self.ports.append(
                    NeoPixelChasePort(
                        port_number,
                        pair[0],
                        pair[1],
                        metadata=neopixel_chase_metadata,
                    )
                )
            elif latch_lock_metadata is not None:
                self.ports.append(
                    LatchLockPort(
                        port_number,
                        pair[0],
                        pair[1],
                        metadata=latch_lock_metadata,
                    )
                )
            elif cross_drop_metadata is not None:
                self.ports.append(
                    CrossDropPort(
                        port_number,
                        pair[0],
                        pair[1],
                        metadata=cross_drop_metadata,
                    )
                )
            elif rfid_metadata is not None:
                self.ports.append(
                    RFIDInputPort(
                        port_number,
                        pair[0],
                        pair[1],
                        metadata=rfid_metadata,
                    )
                )
            elif switch_metadata is not None:
                self.ports.append(
                    SwitchInputPort(
                        port_number,
                        pair[0],
                        pair[1],
                        metadata=switch_metadata,
                    )
                )
            elif dual_switch_metadata is not None:
                self.ports.append(
                    DualSwitchInputPort(
                        port_number,
                        pair[0],
                        pair[1],
                        metadata=dual_switch_metadata,
                    )
                )
            else:
                self.ports.append(
                    PropPort(
                        port_number,
                        pair[0],
                        pair[1],
                        initial_high=config.PORT_SIGNALS_HIGH_AT_BOOT,
                        metadata=output_metadata,
                    )
                )

    def _is_rfid_input(self, port):
        return isinstance(port, RFIDInputPort)

    def _is_tof(self, port):
        return isinstance(port, ToFPort)

    def _is_reserved(self, port):
        return isinstance(port, ReservedPort)

    def _is_switch_input(self, port):
        return isinstance(port, (SwitchInputPort, DualSwitchInputPort, CrossDropPort))

    def _is_cross_drop(self, port):
        return isinstance(port, CrossDropPort)

    def _is_candle(self, port):
        return isinstance(port, CandlePort)

    def _is_demon_knocker(self, port):
        return isinstance(port, DemonKnockerPort)

    def _is_neopixel_chase(self, port):
        return isinstance(port, NeoPixelChasePort)

    def _is_latch_lock(self, port):
        return isinstance(port, LatchLockPort)

    def set_power(self, enabled):
        if self.power_5v is None:
            log("hardware", "ignored switched 5V command; control disabled")
            return
        self.power_5v.value(1 if enabled else 0)
        self.dirty = True
        log("hardware", "switched 5V set {}".format(int(bool(enabled))))

    def set_relay(self, enabled):
        self.relay.value(1 if enabled else 0)
        self.dirty = True
        log("hardware", "relay set {}".format(int(bool(enabled))))

    def command_port(self, port_number, command, now_ms):
        port = self.ports[int(port_number) - 1]
        if self._is_reserved(port):
            port.command(command, now_ms)
            return
        if command.get("test_pins") and hasattr(port, "start_pin_test"):
            port.start_pin_test(now_ms, command.get("duration_ms", 500))
            self.dirty = True
            return
        if self._is_rfid_input(port):
            port.command(command, now_ms)
            return
        if self._is_tof(port):
            port.command(command, now_ms)
            return
        if self._is_switch_input(port):
            if self._is_cross_drop(port):
                port.command(command, now_ms)
                self.dirty = True
                return
            port.command(command, now_ms)
            return
        if self._is_candle(port):
            port.command(command, now_ms)
            self.dirty = True
            return
        if self._is_demon_knocker(port):
            port.command(command, now_ms)
            self.dirty = True
            return
        if self._is_neopixel_chase(port):
            port.command(command, now_ms)
            self.dirty = True
            return
        if self._is_latch_lock(port):
            log(
                "port{}".format(port_number),
                "ignored generic command for latch-lock port",
            )
            return
        signal_a_name = port.metadata.get("signal_a")
        signal_b_name = port.metadata.get("signal_b")
        value_a = (
            command.get(signal_a_name)
            if signal_a_name is not None and signal_a_name in command
            else command.get("a")
        )
        value_b = (
            command.get(signal_b_name)
            if signal_b_name is not None and signal_b_name in command
            else command.get("b")
        )
        self._apply_signal_command(port, "a", value_a, now_ms)
        self._apply_signal_command(port, "b", value_b, now_ms)
        self.dirty = True

    def command_audio(self, command):
        if self.dfplayer is None:
            log("audio", "ignored command; DFPlayer disabled")
            return
        log("audio", "command {}".format(command))
        reported = {}
        if "volume" in command:
            self.dfplayer.set_volume(command["volume"])
            reported["volume"] = max(0, min(30, int(command["volume"])))
        if "play_track" in command:
            self.dfplayer.play_track(command["play_track"])
            reported["play_track"] = int(command["play_track"])
        if command.get("stop"):
            self.dfplayer.stop()
            reported["stop"] = True
        if reported:
            self.events.append(("audio", {
                "status": "command_sent",
                "commands": reported,
                "feedback": "UART command sent; playback state is not confirmed",
            }))

    def command_latch_lock(self, lock_label, command, now_ms):
        if not command.get("open"):
            log("latch_lock", "ignored lock {} command without open=true".format(lock_label))
            return
        for port in self.ports:
            if not self._is_latch_lock(port):
                continue
            actual_duration_ms = port.open_lock(
                lock_label, now_ms, command.get("duration_ms")
            )
            if actual_duration_ms is None:
                continue
            if actual_duration_ms is False:
                return
            signal = port._signal_for_lock(lock_label)
            log(
                "latch_lock",
                "lock {} port {} signal {} pulse {} ms (requested {})".format(
                    lock_label,
                    port.port_number,
                    signal.upper(),
                    actual_duration_ms,
                    "default" if command.get("duration_ms") is None else command.get("duration_ms"),
                ),
            )
            self.dirty = True
            return
        log("latch_lock", "ignored unknown lock {}".format(lock_label))

    def reset_doorknob(self, now_ms):
        if self.doorknob is None:
            log("doorknob", "ignored reset; puzzle disabled")
            return
        self.events.append(("doorknob", self.doorknob.reset(now_ms)))
        self.dirty = True

    def configure_doorknob(self, command, now_ms):
        if self.doorknob is None:
            log("doorknob", "ignored config; puzzle disabled")
            return
        try:
            event = self.doorknob.update_config(command, now_ms)
        except Exception as exc:
            event = self.doorknob.state()
            event["reason"] = "config_error"
            event["error"] = repr(exc)
            log("doorknob", "config rejected {}".format(repr(exc)))
        self.events.append(("doorknob", event))
        self.dirty = True

    def command_demon_led(self, led_number, command):
        port = self._demon_knocker_by_number(int(led_number))
        if port is None:
            log("demon_led", "ignored invalid led {}".format(led_number))
            return
        if command.get("off"):
            port.set_pixel((0, 0, 0))
            self.dirty = True
            return
        color = self._command_pixel(command)
        if color is None:
            log("demon_led", "ignored led {} without pixel".format(led_number))
            return
        port.set_pixel(color)
        self.dirty = True

    def command_demon_knocker(self, knocker_number, command, now_ms):
        port = self._demon_knocker_by_number(int(knocker_number))
        if port is None:
            log("demon_knocker", "ignored invalid knocker {}".format(knocker_number))
            return
        if command.get("stop"):
            self.stop_sequence()
            return
        if command.get("off"):
            port.command({"off": True}, now_ms)
            self.dirty = True
            return

        step = dict(command)
        step["knocker"] = int(knocker_number)
        if self._command_pixel(step) is not None and "pixel_pulse" not in step:
            step["pixel_pulse"] = True
        self.command_sequence({"steps": [step]}, now_ms)

    def command_sequence(self, command, now_ms):
        if command.get("stop"):
            self.stop_sequence()
            return

        steps = command.get("steps")
        if steps is None:
            steps = command.get("sequence")
        if not steps:
            log("sequence", "ignored empty sequence")
            return

        defaults = {
            "knock_ms": command.get(
                "default_knock_ms",
                getattr(config, "DEMON_KNOCKER_PULSE_MS", 120),
            ),
            "pause_ms": command.get("default_pause_ms", 150),
            "after_ms": command.get("default_after_ms", 0),
            "pixel": command.get("default_pixel", [255, 255, 255]),
            "pixel_pulse": command.get("pixel_pulse", False),
        }

        normalized = []
        for step in steps:
            if not hasattr(step, "get"):
                log("sequence", "ignored invalid step")
                continue
            action = self._sequence_action(step)
            if action == "led":
                port = self._sequence_demon_port(step, led_step=True)
                if port is None:
                    log("sequence", "ignored invalid demon led step")
                    continue
                color = self._command_pixel(step)
                if color is None:
                    log("sequence", "ignored demon led step without pixel")
                    continue
                normalized.append({
                    "type": "led",
                    "port": port.port_number,
                    "knocker": port.metadata.get("knocker"),
                    "pixel": color,
                    "after_ms": self._nonnegative_int(
                        step.get("after_ms", defaults["after_ms"]),
                        defaults["after_ms"],
                    ),
                })
                continue

            port = self._sequence_demon_port(step, led_step=False)
            if port is not None:
                knocker_number = port.metadata.get("knocker")
            else:
                knocker_number = self._int_or_none(
                    step.get("knocker", step.get("demon_knocker")),
                )
                log("sequence", "ignored step without valid knocker")
                continue

            if port is None:
                log("sequence", "ignored invalid knocker {}".format(knocker_number))
                continue

            pulses = self._sequence_pulses(step, defaults)
            if not pulses:
                log("sequence", "ignored knocker {} with no pulses".format(knocker_number))
                continue
            normalized.append({
                "type": "knocker",
                "port": port.port_number,
                "knocker": knocker_number,
                "pulses": pulses,
                "after_ms": self._nonnegative_int(
                    step.get("after_ms", defaults["after_ms"]),
                    defaults["after_ms"],
                ),
            })

        if not normalized:
            log("sequence", "ignored sequence with no usable steps")
            return

        self.stop_sequence()
        self.sequence_steps = normalized
        self.sequence_index = 0
        self.sequence_phase = "start_step"
        self.sequence_deadline = now_ms
        self.dirty = True
        log("sequence", "started {} steps".format(len(normalized)))

    def stop_sequence(self):
        if self.sequence_phase is not None:
            log("sequence", "stopped")
        if self.sequence_current_port is not None:
            self.sequence_current_port.command({"off": True}, 0)
        self.sequence_steps = []
        self.sequence_index = 0
        self.sequence_knocks_remaining = 0
        self.sequence_pulse_index = 0
        self.sequence_phase = None
        self.sequence_deadline = None
        self.sequence_current_port = None
        self.sequence_current_step = None
        self.dirty = True

    def update(self, now_ms):
        changed = False
        changed_rfid_ports = []
        changed_switch_ports = []
        changed_candle_ports = []
        changed_tof_ports = []
        for port in self.ports:
            if port.update(now_ms):
                changed = True
                if self._is_rfid_input(port):
                    changed_rfid_ports.append(port)
                elif self._is_tof(port):
                    changed_tof_ports.append(port)
                elif self._is_switch_input(port) and (
                    not self._is_cross_drop(port) or port.reed_changed
                ):
                    changed_switch_ports.append(port)
                elif self._is_candle(port):
                    changed_candle_ports.append(port)
            if self._is_latch_lock(port):
                for event in port.consume_completed_pulses():
                    self.events.append(("latch_lock", event))
        if self.bookshelf is not None:
            bookshelf_changed, bookshelf_events = self.bookshelf.update(now_ms)
            if bookshelf_changed:
                changed = True
            for event in bookshelf_events:
                event["books"] = self.bookshelf.book_statuses()
                self.events.append(("bookshelf", event))
        if self.doorknob is not None:
            doorknob_changed, doorknob_events = self.doorknob.update(now_ms)
            if doorknob_changed:
                changed = True
            for event in doorknob_events:
                self.events.append(("doorknob", event))
        if self._update_sequence(now_ms):
            changed = True
        for port in changed_rfid_ports:
            event = port.event()
            event["readers"] = self.rfid_reader_statuses()
            event["all_correct"] = self.all_rfid_readers_correct()
            self.events.append(("rfid", event))
        for port in changed_switch_ports:
            event = port.event()
            event["switches"] = self.switch_statuses()
            self.events.append(("switch", event))
        for port in changed_candle_ports:
            event = port.event()
            event["candles"] = self.candle_statuses()
            self.events.append(("candle", event))
        for port in changed_tof_ports:
            event = port.event()
            event["sensors"] = self.tof_statuses()
            self.events.append(("tof", event))
        if changed:
            self.dirty = True
        return changed

    def rfid_reader_statuses(self):
        return [
            port.reader_status()
            for port in self.ports
            if self._is_rfid_input(port)
        ]

    def all_rfid_readers_correct(self):
        readers = self.rfid_reader_statuses()
        if not readers:
            return False
        for reader in readers:
            if reader["rfid"] != "correct":
                return False
        return True

    def candle_statuses(self):
        return [
            port.candle_status()
            for port in self.ports
            if self._is_candle(port)
        ]

    def switch_statuses(self):
        statuses = []
        for port in self.ports:
            if self._is_switch_input(port):
                statuses.extend(port.switch_statuses())
        return statuses

    def tof_statuses(self):
        return [
            port.tof_status()
            for port in self.ports
            if self._is_tof(port)
        ]

    def consume_events(self):
        events = self.events
        self.events = []
        return events

    def consume_dirty(self):
        was_dirty = self.dirty
        self.dirty = False
        return was_dirty

    def state(self):
        rfid_readers = self.rfid_reader_statuses()
        candles = self.candle_statuses()
        switches = self.switch_statuses()
        latch_locks = []
        for port in self.ports:
            if self._is_latch_lock(port):
                latch_locks.extend(port.lock_statuses())
        state = {
            "prop_5v_enabled": (
                bool(self.power_5v.value()) if self.power_5v is not None else None
            ),
            "relay_enabled": bool(self.relay.value()),
            "ports": {
                str(port.port_number): port.state()
                for port in self.ports
            },
            "demon_seals": {
                "readers": rfid_readers,
                "all_correct": self.all_rfid_readers_correct(),
            },
            "candles": candles,
            "switches": switches,
            "tof_sensors": self.tof_statuses(),
            "doorknob": self.doorknob.state() if self.doorknob is not None else None,
            "sequence": {
                "active": self.sequence_phase is not None,
                "step_index": self.sequence_index,
                "pulse_index": self.sequence_pulse_index,
                "phase": self.sequence_phase,
            },
        }
        if self.bookshelf is not None:
            state["bookshelf"] = self.bookshelf.state()
        if latch_locks:
            state["latch_locks"] = latch_locks
        return state

    def safe_defaults(self):
        if self.power_5v is not None:
            self.set_power(config.PROP_5V_ENABLED_AT_BOOT)
        self.set_relay(False)
        for port in self.ports:
            if self._is_reserved(port):
                port.safe_defaults()
            elif self._is_rfid_input(port):
                port.safe_defaults()
            elif self._is_tof(port):
                port.safe_defaults()
            elif self._is_switch_input(port):
                port.safe_defaults()
            elif self._is_candle(port):
                port.safe_defaults()
            elif self._is_demon_knocker(port):
                port.safe_defaults()
            elif self._is_neopixel_chase(port):
                port.safe_defaults()
            elif self._is_latch_lock(port):
                port.safe_defaults()
            else:
                port.safe_defaults()
        if self.bookshelf is not None:
            self.bookshelf.safe_defaults()
        if self.doorknob is not None:
            self.doorknob.reset(reason="startup_reset")
        self.stop_sequence()
        self.dirty = True

    def _apply_signal_command(self, port, signal_name, value, now_ms):
        if value is None:
            return
        if isinstance(value, dict):
            pulse_ms = value.get("pulse_ms")
            if pulse_ms is not None:
                if signal_name == "a":
                    port.pulse_a(now_ms, pulse_ms)
                else:
                    port.pulse_b(now_ms, pulse_ms)
            return
        if signal_name == "a":
            port.set_a(bool(value))
        else:
            port.set_b(bool(value))

    def _update_sequence(self, now_ms):
        if self.sequence_phase is None:
            return False
        if ticks_diff(now_ms, self.sequence_deadline) < 0:
            return False

        if self.sequence_phase == "start_step":
            if self.sequence_index >= len(self.sequence_steps):
                self.sequence_phase = None
                self.sequence_current_port = None
                self.sequence_current_step = None
                log("sequence", "complete")
                return True
            step = self.sequence_steps[self.sequence_index]
            self.sequence_current_step = step
            self.sequence_current_port = self.ports[step["port"] - 1]
            self.sequence_pulse_index = 0
            if step["type"] == "led":
                self.sequence_current_port.set_pixel(step["pixel"])
                self.sequence_phase = "after_step"
                self.sequence_deadline = ticks_add(now_ms, step["after_ms"])
                log(
                    "sequence",
                    "demon led {} pixel {}".format(step["knocker"], step["pixel"]),
                )
                return True
            self.sequence_phase = "knock"
            return self._update_sequence(now_ms)

        if self.sequence_phase == "knock":
            if self.sequence_pulse_index >= len(self.sequence_current_step["pulses"]):
                self.sequence_phase = "after_step"
                self.sequence_deadline = ticks_add(
                    now_ms,
                    self.sequence_current_step["after_ms"],
                )
                return True
            pulse = self.sequence_current_step["pulses"][self.sequence_pulse_index]
            if pulse["pixel_pulse"]:
                self.sequence_current_port.set_pixel(pulse["pixel"])
            self.sequence_current_port.knock(
                now_ms,
                pulse["knock_ms"],
            )
            self.sequence_phase = "pause"
            self.sequence_deadline = ticks_add(
                now_ms,
                pulse["knock_ms"],
            )
            log(
                "sequence",
                "knocker {} pulse {}".format(
                    self.sequence_current_step["knocker"],
                    self.sequence_pulse_index + 1,
                ),
            )
            return True

        if self.sequence_phase == "pause":
            pulse = self.sequence_current_step["pulses"][self.sequence_pulse_index]
            if pulse["pixel_pulse"]:
                self.sequence_current_port.set_pixel((0, 0, 0))
            self.sequence_pulse_index += 1
            if self.sequence_pulse_index < len(self.sequence_current_step["pulses"]):
                self.sequence_phase = "knock"
                self.sequence_deadline = ticks_add(
                    now_ms,
                    pulse["pause_ms"],
                )
            else:
                self.sequence_phase = "after_step"
                self.sequence_deadline = ticks_add(
                    now_ms,
                    self.sequence_current_step["after_ms"],
                )
            return True

        if self.sequence_phase == "after_step":
            self.sequence_index += 1
            self.sequence_phase = "start_step"
            self.sequence_deadline = now_ms
            return True

        self.stop_sequence()
        return True

    def _int_or_none(self, value):
        try:
            return int(value)
        except Exception:
            return None

    def _nonnegative_int(self, value, default):
        parsed = self._int_or_none(value)
        if parsed is None:
            parsed = self._int_or_none(default)
        if parsed is None:
            parsed = 0
        return max(0, parsed)

    def _demon_knocker_by_number(self, knocker_number):
        for port in self.ports:
            if (
                self._is_demon_knocker(port)
                and self._int_or_none(port.metadata.get("knocker")) == knocker_number
            ):
                return port
        return None

    def _demon_knocker_by_port(self, port_number):
        if port_number < 1 or port_number > len(self.ports):
            return None
        port = self.ports[port_number - 1]
        if self._is_demon_knocker(port):
            return port
        return None

    def _sequence_action(self, step):
        action = step.get("action", step.get("type"))
        if action:
            action = str(action).lower()
            if action in ("led", "demon_led", "pixel"):
                return "led"
            if action in ("knock", "knocker", "demon_knocker"):
                return "knocker"
        if step.get("demon_led") is not None or step.get("led") is not None:
            return "led"
        return "knocker"

    def _sequence_demon_port(self, step, led_step=False):
        key = "led" if led_step else "knocker"
        target = self._int_or_none(step.get(key))
        if target is None:
            target = self._int_or_none(step.get("demon_{}".format(key)))
        if target is not None:
            return self._demon_knocker_by_number(target)
        port_number = self._int_or_none(step.get("port"))
        if port_number is not None:
            return self._demon_knocker_by_port(port_number)
        return None

    def _command_pixel(self, command):
        for name in ("pixel", "rgb", "color", "colour"):
            if name in command:
                return command[name]
        return None

    def _sequence_pulses(self, step, defaults):
        pulses = step.get("pulses")
        if pulses:
            return [
                self._normalize_pulse(pulse, step, defaults)
                for pulse in pulses
            ]

        knock_values = step.get("knock_ms", step.get("duration_ms"))
        if not isinstance(knock_values, (list, tuple)):
            knocks = self._nonnegative_int(step.get("knocks", 1), 1)
            knock_values = [
                step.get("knock_ms", step.get("duration_ms", defaults["knock_ms"]))
            ] * knocks

        pause_values = step.get("pause_ms", defaults["pause_ms"])
        normalized = []
        for index, knock_ms in enumerate(knock_values):
            normalized.append(
                self._normalize_pulse(
                    {
                        "knock_ms": knock_ms,
                        "pause_ms": self._list_value(pause_values, index, defaults["pause_ms"]),
                    },
                    step,
                    defaults,
                )
            )
        return normalized

    def _normalize_pulse(self, pulse, step, defaults):
        if hasattr(pulse, "get"):
            knock_ms = pulse.get("knock_ms", defaults["knock_ms"])
            if "duration_ms" in pulse:
                knock_ms = pulse.get("duration_ms")
            pause_ms = pulse.get("pause_ms", step.get("pause_ms", defaults["pause_ms"]))
            pixel = self._command_pixel(pulse)
            if pixel is None:
                pixel = self._command_pixel(step)
            if pixel is None:
                pixel = defaults["pixel"]
            pixel_pulse = pulse.get(
                "pixel_pulse",
                step.get("pixel_pulse", defaults["pixel_pulse"]),
            )
        else:
            knock_ms = pulse
            pause_ms = step.get("pause_ms", defaults["pause_ms"])
            pixel = self._command_pixel(step)
            if pixel is None:
                pixel = defaults["pixel"]
            pixel_pulse = step.get("pixel_pulse", defaults["pixel_pulse"])
        return {
            "knock_ms": self._nonnegative_int(knock_ms, defaults["knock_ms"]),
            "pause_ms": self._nonnegative_int(pause_ms, defaults["pause_ms"]),
            "pixel": pixel,
            "pixel_pulse": bool(pixel_pulse),
        }

    def _list_value(self, value, index, default):
        if isinstance(value, (list, tuple)):
            if index < len(value):
                return value[index]
            return default
        return value
