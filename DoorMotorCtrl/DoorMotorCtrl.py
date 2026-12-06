"""A4988 angle control. GPIO numbers use BCM numbering.

Set the physical MS1/MS2/MS3 switches to match MICROSTEPS before running.
Uses local lgpio software-timed pulses; no daemon is required.
"""

import argparse
import math
import time
import sys

import lgpio

GPIO_CHIP = 0  # /dev/gpiochip0 on Raspberry Pi 3B+
PIN_ENA = 23
PIN_DIR = 22
PIN_STEP = 0
MOTOR_STEPS = 400
MICROSTEPS = 16  # Manual MS switch setting: 1, 2, 4, 8 or 16.


def motion_plan(angle, rpm, microstep):
    """Return pulse count, period in microseconds and quantized angle."""
    if not math.isfinite(angle):
        raise ValueError("Angle must be finite.")
    if not math.isfinite(rpm) or rpm <= 0:
        raise ValueError("RPM must be finite and greater than zero.")
    if microstep not in (1, 2, 4, 8, 16):
        raise ValueError("Microstep must be 1, 2, 4, 8 or 16.")
    steps_per_rev = MOTOR_STEPS * microstep
    raw_period = 60_000_000 / (rpm * steps_per_rev)
    # Software timing: limit requested frequency to 10 kHz.
    if not math.isfinite(raw_period) or not 100 <= raw_period <= 1_000_000:
        raise ValueError("Requested speed is outside the configured pulse range (1 Hz to 10 kHz).")
    period = round(raw_period)
    raw_count = abs(angle) / 360 * steps_per_rev
    if not math.isfinite(raw_count) or raw_count > 100_000_000:
        raise ValueError("Requested angle exceeds the 100,000,000 pulse limit.")
    count = math.floor(raw_count + 0.5)
    actual_angle = math.copysign(count * 360 / steps_per_rev, angle)
    return count, period, actual_angle


def checked(result):
    if result < 0:
        raise RuntimeError(lgpio.error_text(result))
    return result


def rotate(angle, rpm, hold=False):
    """Blocking relative move; positive angle sets DIR high, negative low."""
    count, period, actual_angle = motion_plan(angle, rpm, MICROSTEPS)
    actual_rpm = 60_000_000 / (period * MOTOR_STEPS * MICROSTEPS)
    print(f"Pulses: {count}, angle: {actual_angle:g} deg, speed: {actual_rpm:g} rpm")
    if count == 0:
        return
    handle = checked(lgpio.gpiochip_open(GPIO_CHIP))
    claimed = []
    try:
        # Claim ENABLE first, initially disabled (active low).
        for pin, level in ((PIN_ENA, 1), (PIN_DIR, int(angle > 0)), (PIN_STEP, 0)):
            checked(lgpio.gpio_claim_output(handle, pin, level))
            claimed.append(pin)
        checked(lgpio.gpio_write(handle, PIN_ENA, 0))
        time.sleep(0.001)
        high = period // 2
        checked(lgpio.tx_pulse(handle, PIN_STEP, high, period - high,
                               pulse_cycles=count))
        while checked(lgpio.tx_busy(handle, PIN_STEP, lgpio.TX_PWM)):
            time.sleep(0.001)
        checked(lgpio.gpio_write(handle, PIN_STEP, 0))
        if hold:
            # Keep ownership of ENABLE; releasing GPIO cannot guarantee its level.
            print("Move complete. Holding position; press Ctrl+C to release.")
            while True:
                time.sleep(0.1)
    finally:
        # Try every cleanup operation, even if a previous one fails.
        actions = []
        if PIN_ENA in claimed:
            actions.append((lgpio.gpio_write, (handle, PIN_ENA, 1)))
        if PIN_STEP in claimed:
            actions.extend([
                # gpio_free below stops any remaining pulse transmission.
                (lgpio.gpio_write, (handle, PIN_STEP, 0)),
            ])
        actions.extend((lgpio.gpio_free, (handle, pin)) for pin in reversed(claimed))
        actions.append((lgpio.gpiochip_close, (handle,)))
        for action, arguments in actions:
            try:
                checked(action(*arguments))
            except (lgpio.error, RuntimeError, OSError) as exc:
                print(f"Cleanup error: {exc}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--angle", type=float, required=True,
                        help="Relative angle in degrees; negative reverses DIR")
    parser.add_argument("--rpm", type=float, required=True)
    parser.add_argument("--hold", action="store_true",
                        help="Hold after the move until Ctrl+C, then release")
    args = parser.parse_args()
    try:
        rotate(args.angle, args.rpm, args.hold)
    except KeyboardInterrupt:
        print("Stopped.")
        return 130
    except (ValueError, RuntimeError, OSError, lgpio.error) as exc:
        parser.exit(1, f"Error: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
