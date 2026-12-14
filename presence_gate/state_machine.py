"""Hardware-independent state machine. Effects are executed by the supervisor."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")


class Machine:
    def __init__(self, config, now=0, today=None):
        self.config = config
        self.today = today or (lambda: datetime.now(JST).date())
        self.mode = "wait"
        self.door = "closed"  # Operator closes before startup; not a measured position.
        self.location = 0
        self.base_date = None
        self.day_offset = 0
        self.weather = ""
        self.error = ""
        self.moving = None
        self.pending = {}
        self.serial = 0
        self.effects = []
        self.activity = now
        self.accept_since = now
        self.exit_requested = False
        self.exit_code = 0
        self.media_id = None
        self.finishing = None
        self.fan_on = False
        self.emit("fan", level=0)
        self.emit("ena", level=1)

    @property
    def selected_date(self):
        return self.base_date + timedelta(days=self.day_offset) if self.base_date else None

    def emit(self, kind, **data):
        self.effects.append(dict(kind=kind, **data))

    def take_effects(self):
        result, self.effects = self.effects, []
        return result

    def command(self, kind, now, timeout, **data):
        self.serial += 1
        self.pending[kind] = (self.serial, now + timeout)
        self.emit(kind, id=self.serial, at=now, **data)
        return self.serial

    def invalidate(self, kind):
        if kind in self.pending:
            self.emit("cancel", target=kind, id=self.pending.pop(kind)[0])

    def set_fan(self, level):
        level = bool(level)
        if self.fan_on != level:
            self.fan_on = level
            self.emit("fan", level=int(level))

    def screen(self, mode, now):
        self.mode = mode
        self.set_fan(mode == "video")
        self.activity = now
        self.accept_since = now
        self.emit("log", text=f"mode: {mode}")

    def move(self, angle, after, now):
        if self.moving or self.door == "unknown":
            return
        self.moving = (angle, after)
        self.command("move", now, 5, angle=angle, rpm=20)
        self.emit("log", text=f"door start: {angle}")

    def request_exit(self, now, code=0):
        if self.exit_requested or self.mode == "done":
            return
        self.set_fan(0)
        self.exit_requested = True
        self.exit_code = code if not self.exit_code else self.exit_code
        self.invalidate("weather")
        self.invalidate("prepare")
        if self.finishing == "wait":
            self.finishing = "exit"
        if not self.moving and not self.finishing:
            self.close_or_finish(now, "exit")

    def close_or_finish(self, now, destination="wait"):
        self.set_fan(0)
        if self.moving or self.finishing:
            return
        if self.door == "open":
            self.move(120, destination, now)
        else:
            self.finish(now, destination)

    def finish(self, now, destination):
        self.set_fan(0)
        self.finishing = destination
        self.activity = None
        self.accept_since = float("inf")
        self.invalidate("prepare")
        self.command("stop_media", now, 5)

    def after_stop(self, now):
        destination, self.finishing = self.finishing, None
        self.media_id = None
        if destination == "exit" or self.exit_requested:
            self.screen("shutdown", now)
            self.command("release", now, 5)
        else:
            self.error = ""
            self.screen("wait", now)
            self.emit("ena", level=1)

    def fault(self, text, now):
        if self.mode == "done":
            return
        self.set_fan(0)
        self.error = text
        self.exit_code = 1
        self.door = "unknown"
        self.moving = None
        self.invalidate("move")
        self.invalidate("weather")
        self.invalidate("prepare")
        self.emit("disable")
        self.emit("log", text=text, level="ERROR")
        if self.mode == "shutdown":
            # An in-progress release continues; never reset its deadline.
            return
        self.screen("fault", now)
        self.activity = None
        if self.exit_requested and not self.finishing:
            self.finish(now, "exit")

    def ordinary_error(self, text, now):
        self.set_fan(0)
        self.error = text
        self.emit("log", text=text, level="ERROR")
        self.invalidate("weather")
        self.invalidate("prepare")
        self.emit("discard_media")
        self.media_id = None
        if self.finishing or (self.moving and self.moving[0] > 0) or self.exit_requested:
            return
        if self.moving:
            self.moving = (self.moving[0], "error")
        elif self.door == "closed":
            self.move(-120, "error", now)
        else:
            self.screen("error", now)

    def handle(self, event, now):
        kind = event["kind"]
        if kind == "exit":
            self.request_exit(now, event.get("code", 0))
            return
        if kind == "fault":
            self.fault(event.get("error", "GPIO制御異常"), now)
            return
        if self.mode == "done":
            return
        if kind == "tick":
            self.tick(now)
            return
        if kind in ("move_done", "weather_done", "prepared", "stopped", "released"):
            operation = {"move_done": "move", "weather_done": "weather",
                         "prepared": "prepare", "stopped": "stop_media",
                         "released": "release"}[kind]
            current = self.pending.get(operation)
            if not current or event.get("id") != current[0]:
                return
            if now >= current[1]:
                self.tick(now)
                return
            self.pending.pop(operation)
            if kind == "move_done":
                angle, after = self.moving
                self.door = "open" if angle < 0 else "closed"
                self.moving = None
                self.emit("log", text=f"door done: {angle}")
                if self.exit_requested:
                    self.close_or_finish(now, "exit")
                elif after in ("wait", "exit"):
                    self.finish(now, after)
                elif after == "fetch":
                    loc = self.config.locations[self.location]
                    self.command("weather", now, 30, latitude=loc.latitude,
                                 longitude=loc.longitude, date=self.selected_date.isoformat())
                else:
                    if after == "location":
                        self.screen("location", now)
                    elif after == "error":
                        self.screen("error", now)
                    else:
                        self.activity = now
                    self.accept_since = now
            elif kind == "weather_done":
                category = event.get("weather")
                self.weather = event.get("label", category or "")
                self.emit("log", text=f"weather: {category} {self.weather}")
                if event.get("error") or category not in self.config.weather_videos:
                    self.ordinary_error(event.get("error") or "不明な天気です", now)
                else:
                    path = self.config.videos[self.config.weather_videos[category]]
                    self.media_id = self.command("prepare", now, 10, path=path)
            elif kind == "prepared":
                # Sent only after the first frame was actually painted.
                if not self.exit_requested:
                    self.screen("video", now)
                    self.move(-120, "video", now)
            elif kind == "stopped":
                if event.get("error"):
                    self.emit("log", text=event["error"], level="ERROR")
                self.after_stop(now)
            elif kind == "released":
                if event.get("error"):
                    self.exit_code = 1
                    self.error = event["error"]
                    self.emit("log", text=self.error, level="ERROR")
                self.screen("done", now)
                self.emit("quit", code=self.exit_code)
            return
        if kind == "media_error":
            if self.media_id is not None and event.get("id") == self.media_id:
                text = event.get("error", "GIF再生エラー")
                if self.mode == "fault" or self.door == "unknown":
                    self.emit("log", text=text, level="ERROR")
                    self.emit("discard_media")
                    self.media_id = None
                else:
                    self.ordinary_error(text, now)
            return
        if kind in ("pressed", "rotate"):
            stamp = event.get("at", now)
            if (self.exit_requested or self.finishing or self.moving or self.mode not in
                    ("wait", "location", "date", "video", "error") or stamp <= self.accept_since):
                return
            self.activity = now
            if kind == "rotate":
                delta = event.get("delta", 0)
                if self.mode == "location":
                    self.location = (self.location + delta) % len(self.config.locations)
                elif self.mode == "date":
                    self.day_offset = max(0, min(15, self.day_offset + delta))
                return
            if self.mode == "wait":
                self.location = 0
                self.screen("location", now)
                self.emit("ena", level=0)
                self.move(-120, "location", now)
            elif self.mode == "location":
                self.base_date, self.day_offset = self.today(), 0
                self.screen("date", now)
                self.emit("log", text=f"location: {self.config.locations[self.location].name}")
            elif self.mode == "date":
                self.screen("loading", now)
                self.emit("log", text=f"date: {self.selected_date}")
                self.move(120, "fetch", now)
            elif self.mode in ("video", "error"):
                self.close_or_finish(now)

    def tick(self, now):
        # Copy because failure transitions invalidate other requests.
        for kind, (ident, deadline) in list(self.pending.items()):
            if self.pending.get(kind) != (ident, deadline) or now < deadline:
                continue
            self.pending.pop(kind)
            self.emit("cancel", target=kind, id=ident)
            if kind == "move":
                self.fault("ドア動作が5秒以内に完了しませんでした", now)
            elif kind in ("weather", "prepare"):
                self.ordinary_error("天気取得が30秒を超えました" if kind == "weather" else "GIF準備が10秒を超えました", now)
            elif kind == "stop_media":
                self.emit("log", text="GIF停止が5秒を超えました", level="ERROR")
                self.after_stop(now)
            elif kind == "release":
                self.exit_code = 1
                self.error = "GPIO解放が5秒を超えました"
                self.emit("log", text=self.error, level="ERROR")
                self.screen("done", now)
                self.emit("quit", code=1)
        if self.moving or self.finishing or self.activity is None or self.exit_requested:
            return
        elapsed = now - self.activity
        if self.mode in ("location", "date") and elapsed >= 600:
            self.ordinary_error("選択操作がタイムアウトしました", now)
        elif self.mode in ("video", "error") and elapsed >= 60:
            self.close_or_finish(now)
