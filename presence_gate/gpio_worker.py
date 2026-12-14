"""Single process owns all pins. Standalone legacy CLI remains unchanged."""
import time
from EncoderCtrl.EncoderCtrl import EncoderDecoder
# Direction can be adjusted here after the hardware acceptance check.
ENCODER_REVERSE = False

class GPIOController:
    def __init__(self, gpio, clock=time.monotonic):
        self.gpio, self.clock = gpio, clock
        self.handle = None
        self.claimed = []
        self.active = None

    def check(self, value):
        if value < 0:
            raise RuntimeError(self.gpio.error_text(value))
        return value

    def start(self):
        g = self.gpio
        self.handle = self.check(g.gpiochip_open(0))
        for pin, level in ((23, 1), (12, 0), (22, 0), (0, 0)):
            self.check(g.gpio_claim_output(self.handle, pin, level))
            self.claimed.append(pin)
        for pin in (24, 25, 5):
            self.check(g.gpio_claim_input(self.handle, pin, g.SET_PULL_UP))
            self.claimed.append(pin)
        self.decoder = EncoderDecoder(*self.read(), reverse=ENCODER_REVERSE)

    def read(self):
        return tuple(self.check(self.gpio.gpio_read(self.handle, pin)) for pin in (24, 25, 5))

    def ena(self, level):
        self.check(self.gpio.gpio_write(self.handle, 23, level))

    def fan(self, level):
        self.check(self.gpio.gpio_write(self.handle, 12, int(bool(level))))

    def move(self, command):
        from DoorMotorCtrl.DoorMotorCtrl import motion_plan, MICROSTEPS
        if self.active:
            raise RuntimeError("Overlapping motor command")
        count, period, _ = motion_plan(command["angle"], command["rpm"], MICROSTEPS)
        self.check(self.gpio.gpio_write(self.handle, 22, int(command["angle"] > 0)))
        time.sleep(.001)
        high = period // 2
        self.check(self.gpio.tx_pulse(self.handle, 0, high, period-high, pulse_cycles=count))
        self.active = command

    def poll_move(self):
        if self.active and not self.check(self.gpio.tx_busy(self.handle, 0, self.gpio.TX_PWM)):
            command, self.active = self.active, None
            self.check(self.gpio.gpio_write(self.handle, 0, 0))
            return command

    def disable(self):
        errors = []
        if self.handle is not None:
            for pin, level in ((12, 0), (23, 1)):
                if pin in self.claimed:
                    try:
                        self.check(self.gpio.gpio_write(self.handle, pin, level))
                    except Exception as exc:
                        errors.append(str(exc))
        if errors:
            raise RuntimeError("; ".join(errors))

    def release(self):
        errors = []
        if self.handle is None:
            return errors
        operations = []
        if 12 in self.claimed:
            operations.append((self.gpio.gpio_write, (self.handle, 12, 0)))
        if 23 in self.claimed:
            operations.append((self.gpio.gpio_write, (self.handle, 23, 1)))
        if 0 in self.claimed:
            operations.append((self.gpio.gpio_write, (self.handle, 0, 0)))
        operations += [(self.gpio.gpio_free, (self.handle, pin)) for pin in reversed(self.claimed)]
        operations.append((self.gpio.gpiochip_close, (self.handle,)))
        for operation, args in operations:
            try:
                self.check(operation(*args))
            except Exception as exc:
                errors.append(f"{operation.__name__}: {exc}")
        self.handle, self.claimed, self.active = None, [], None
        return errors

def gpio_worker(conn):
    import lgpio
    import sys
    controller = GPIOController(lgpio)
    failed = False
    try:
        try:
            controller.start()
            conn.send({"kind": "gpio_ready", "at": time.monotonic()})
        except Exception as exc:
            failed = True
            detail = f"GPIO起動異常: {exc}"
            try:
                controller.disable()
            except Exception as error:
                detail += f"; 出力無効化失敗: {error}"
                print(f"Disable failed: {error}", file=sys.stderr, flush=True)
            conn.send({"kind": "fault", "error": detail})
        while True:
            while conn.poll():
                command = conn.recv()
                kind = command["kind"]
                if kind == "release":
                    errors = controller.release()
                    conn.send({"kind": "released", "id": command["id"], "error": "; ".join(errors)})
                    return
                if kind == "disable":
                    controller.disable()
                    failed = True
                elif not failed and kind == "ena":
                    controller.ena(command["level"])
                elif not failed and kind == "fan":
                    controller.fan(command["level"])
                elif not failed and kind == "move":
                    controller.move(command)
            if not failed:
                try:
                    now = time.monotonic()
                    for event in controller.decoder.update(*controller.read(), now):
                        if controller.active is None:
                            conn.send({"kind": event.kind, "at": event.timestamp, "delta": event.delta})
                    done = controller.poll_move()
                    if done:
                        conn.send({"kind": "move_done", "id": done["id"]})
                except Exception as exc:
                    failed = True
                    errors = []
                    try:
                        controller.disable()
                    except Exception as error:
                        errors.append(str(error))
                    conn.send({"kind": "fault", "error": f"GPIO制御異常: {exc}; {'; '.join(errors)}"})
            time.sleep(.001)
    except (EOFError, BrokenPipeError):
        pass
    except Exception as exc:
        try:
            conn.send({"kind": "fault", "error": f"GPIOワーカー異常: {exc}"})
        except (EOFError, BrokenPipeError, OSError):
            pass
    finally:
        errors = controller.release()
        for error in errors:
            print(f"GPIO cleanup: {error}", file=sys.stderr, flush=True)
        conn.close()
