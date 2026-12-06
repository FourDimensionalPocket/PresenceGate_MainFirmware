"""Rotary encoder input for Raspberry Pi (BCM GPIO numbering).

Connect A/B/common and switch to GPIO24/GPIO25/GND and GPIO5/GND.
Internal pull-ups are enabled. Use 3.3 V compatible hardware only.
Contact debounce is provided by the circuit; no software debounce is applied.
GUI: call start(), drain get_events() from the GUI timer, then close().
Never update widgets from the input thread. No GUI framework is required.
"""

import argparse
from dataclasses import dataclass
import math
from queue import Empty, Queue
import threading
import time

PIN_ENC_A = 24
PIN_ENC_B = 25
PIN_SW = 5
GPIO_CHIP = 0


@dataclass(frozen=True)
class EncoderEvent:
    kind: str  # "rotate", "pressed", "released"
    timestamp: float  # monotonic seconds
    delta: int = 0  # rotate: +1 / -1; switch: 0


class EncoderDecoder:
    """Hardware-independent quadrature decoding and switch edge detection.

    Positive sequence: 11 -> 01 -> 00 -> 10 -> 11.
    steps_per_detent is the number of valid A/B transitions per click.
    """

    _TRANSITIONS = { (3, 1): 1, (1, 0): 1, (0, 2): 1, (2, 3): 1,
                     (1, 3): -1, (0, 1): -1, (2, 0): -1, (3, 2): -1 }

    def __init__(self, a, b, switch, *, steps_per_detent=4,
                 reverse=False):
        if steps_per_detent not in (1, 2, 4):
            raise ValueError("steps_per_detent must be 1, 2 or 4")
        self.steps = steps_per_detent
        self.direction = -1 if reverse else 1
        self._state = (a << 1) | b
        self._accumulator = 0
        self._switch = switch

    def update(self, a, b, switch, now):
        events = []
        state = (a << 1) | b
        if state != self._state:
            increment = self._TRANSITIONS.get((self._state, state))
            if increment is None:
                self._accumulator = 0  # Both bits changed: lost/invalid transition.
            else:
                self._accumulator += increment
                if abs(self._accumulator) >= self.steps:
                    delta = (1 if self._accumulator > 0 else -1) * self.direction
                    events.append(EncoderEvent("rotate", now, delta))
                    self._accumulator = 0
            self._state = state
        if switch != self._switch:
            self._switch = switch
            events.append(EncoderEvent("pressed" if switch == 0 else "released", now))
        return events


class EncoderCtrl:
    """Single-owner lifecycle; events may be consumed on the GUI thread.

    Sampling defaults to 1 ms; Linux scheduling and fast rotation can cause
    missed edges. get_events() raises RuntimeError if the worker failed.
    Call get_events regularly; queued events are retained until consumed.
    """

    def __init__(self, pin_a=PIN_ENC_A, pin_b=PIN_ENC_B, pin_sw=PIN_SW,
                 *, chip=GPIO_CHIP, steps_per_detent=4,
                 reverse=False, sample_interval=0.001):
        if len({pin_a, pin_b, pin_sw}) != 3:
            raise ValueError("GPIO pins must be distinct")
        if not math.isfinite(sample_interval) or sample_interval <= 0:
            raise ValueError("sample_interval must be finite and positive")
        # Validate decoder settings before acquiring hardware.
        EncoderDecoder(1, 1, 1, steps_per_detent=steps_per_detent)
        self.pins = (pin_a, pin_b, pin_sw)
        self.chip = chip
        self.interval = sample_interval
        self.settings = dict(steps_per_detent=steps_per_detent,
                             reverse=reverse)
        self._events = Queue()
        self._stop = threading.Event()
        self._thread = None
        self._handle = None
        self._error = None

    def _checked(self, result):
        if result < 0:
            raise RuntimeError(self._gpio.error_text(result))
        return result

    def _read(self):
        return tuple(self._checked(self._gpio.gpio_read(self._handle, pin))
                     for pin in self.pins)

    def start(self):
        if self._handle is not None:
            raise RuntimeError("Encoder is already started; close it before restarting")
        import lgpio
        self._gpio = lgpio
        self._handle = self._checked(lgpio.gpiochip_open(self.chip))
        try:
            for pin in self.pins:
                self._checked(lgpio.gpio_claim_input(self._handle, pin, lgpio.SET_PULL_UP))
            self._decoder = EncoderDecoder(*self._read(), **self.settings)
            self._events = Queue()
            self._error = None
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="encoder-input", daemon=True)
            self._thread.start()
        except BaseException:
            self.close()
            raise
        return self

    def _run(self):
        try:
            while not self._stop.is_set():
                levels = self._read()
                for event in self._decoder.update(*levels, time.monotonic()):
                    self._events.put(event)
                self._stop.wait(self.interval)
        except Exception as exc:
            self._error = exc
            self._stop.set()

    def get_events(self, limit=100):
        """Return at most limit events without blocking (bounded GUI workload)."""
        if limit <= 0:
            raise ValueError("limit must be positive")
        if self._error is not None:
            raise RuntimeError("Encoder input monitoring failed") from self._error
        events = []
        for _ in range(limit):
            try:
                events.append(self._events.get_nowait())
            except Empty:
                break
        return events

    def close(self):
        self._stop.set()
        if self._thread is not None:
            if self._thread.ident is not None:
                self._thread.join()
            self._thread = None
        if self._handle is not None:
            handle = self._handle
            self._handle = None
            self._checked(self._gpio.gpiochip_close(handle))

    def __enter__(self):
        return self.start()

    def __exit__(self, exc_type, exc, traceback):
        self.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chip", type=int, default=GPIO_CHIP)
    parser.add_argument("--steps-per-detent", type=int, choices=(1, 2, 4), default=4)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    try:
        with EncoderCtrl(chip=args.chip, steps_per_detent=args.steps_per_detent,
                         reverse=args.reverse) as encoder:
            print("Listening: A=24 B=25 SW=5 (BCM). Ctrl+C to stop.")
            position = 0
            while True:
                for event in encoder.get_events():
                    position += event.delta
                    print(f"{event.kind}: delta={event.delta:+d}, position={position}")
                time.sleep(0.01)
    except KeyboardInterrupt:
        print("Stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
