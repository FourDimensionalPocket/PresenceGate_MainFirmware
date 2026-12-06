"""Door integration test: each switch press moves -120/+120 degrees at 20 rpm.

Run on Raspberry Pi: python3 DoorTest.py
Press Ctrl+C to stop. Presses during a move are queued by EncoderCtrl.
Switch debounce is provided by the existing hardware circuit.
"""

import time

from DoorMotorCtrl import DoorMotorCtrl
from EncoderCtrl.EncoderCtrl import EncoderCtrl

RPM = 20
FIRST_ANGLE = -120


def main():
    next_angle = FIRST_ANGLE
    with EncoderCtrl() as encoder:
        print("Press encoder switch: -120 / +120 deg alternately, 20 rpm. Ctrl+C to stop.")
        while True:
            for event in encoder.get_events():
                if event.kind == "pressed":
                    print(f"Moving {next_angle:+d} deg at {RPM} rpm")
                    DoorMotorCtrl.rotate(angle=next_angle, rpm=RPM)
                    next_angle = -next_angle
            time.sleep(0.01)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Stopped.")
        raise SystemExit(130)
