"""JST log writer with independent recovery and conservative retention."""
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")
import re
import sys

NAME = re.compile(r"\d{4}-\d{2}-\d{2}\.log")

class LogWriter:
    def __init__(self, folder, clock=None):
        self.folder = Path(folder)
        self.clock = clock or (lambda: datetime.now(JST))
        self.cleaned_day = None

    def prune(self, today):
        errors = []
        for path in self.folder.iterdir():
            if path.is_symlink() or not path.is_file() or not NAME.fullmatch(path.name):
                continue
            try:
                day = datetime.strptime(path.stem, "%Y-%m-%d").date()
            except ValueError:
                continue
            if day < today - timedelta(days=30):
                try:
                    path.unlink()
                except OSError as exc:
                    errors.append(f"ログ削除失敗 {path.name}: {exc}")
        return errors

    def write(self, text, level="INFO"):
        now = self.clock().astimezone(JST)
        self.folder.mkdir(parents=True, exist_ok=True)
        warnings = []
        if self.cleaned_day != now.date():
            try:
                warnings = self.prune(now.date())
            except OSError as exc:
                warnings = [f"ログ削除対象の確認失敗: {exc}"]
            self.cleaned_day = now.date()
        lines = [(level, text)] + [("WARNING", warning) for warning in warnings]
        with (self.folder / f"{now:%Y-%m-%d}.log").open("a", encoding="utf-8") as stream:
            for severity, message in lines:
                safe = str(message).replace("\r", "\\r").replace("\n", "\\n")
                stamp = now.isoformat(sep=" ", timespec="milliseconds")
                stream.write(f"{stamp} {severity} {safe}\n")
        for warning in warnings:
            print(warning, file=sys.stderr, flush=True)

def logging_worker(conn, folder):
    writer = LogWriter(folder)
    try:
        while True:
            command = conn.recv()
            if command["kind"] == "stop":
                return
            try:
                writer.write(command["text"], command.get("level", "INFO"))
                conn.send({"kind": "log_status", "ok": True})
            except Exception as exc:
                print(f"Log write failed: {exc}", file=sys.stderr, flush=True)
                conn.send({"kind": "log_status", "ok": False, "error": str(exc)})
    except (EOFError, BrokenPipeError):
        pass
    finally:
        conn.close()
