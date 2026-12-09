"""Bounded GIF decoding. Pixels use two fixed-size shared-memory slots."""
from multiprocessing.shared_memory import SharedMemory
import time
WIDTH, HEIGHT = 600, 1024
FRAME_BYTES = WIDTH * HEIGHT * 4

def media_worker(conn, path, ident, shared_name):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImageReader, QImage
    shared = SharedMemory(name=shared_name)
    slot = 0
    reader = None
    try:
        while True:
            if reader is None:
                reader = QImageReader(path)
                reader.setAutoTransform(True)
            if not reader.canRead():
                # A decoder failure must not be silently treated as EOF.
                raise ValueError(f"GIFを読み込めません: {reader.errorString()}")
            frame = reader.read()
            if frame.isNull():
                raise ValueError(f"GIFデコード失敗: {reader.errorString()}")
            delay = reader.nextImageDelay()
            warning = delay <= 0
            delay = delay if delay > 0 else 100
            frame = frame.scaled(WIDTH, HEIGHT, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            frame = frame.copy((frame.width()-WIDTH)//2, (frame.height()-HEIGHT)//2, WIDTH, HEIGHT)
            frame = frame.convertToFormat(QImage.Format_RGB32)
            shared.buf[slot*FRAME_BYTES:(slot+1)*FRAME_BYTES] = bytes(frame.constBits())
            conn.send({"kind": "frame", "id": ident, "slot": slot, "delay": delay,
                       "warning": "GIF時間情報不正: 100msを使用" if warning else ""})
            slot = 1-slot
            command = conn.recv()  # Backpressure: at most one decoded frame ahead.
            if command["kind"] == "stop":
                return
            # imageCount is used only to detect a full successful cycle, not truncation.
            count = reader.imageCount()
            if count > 0 and reader.currentImageNumber() + 1 >= count:
                reader = None
            elif not reader.canRead():
                raise ValueError(f"GIF途中で読み込み終了: {reader.errorString()}")
    except (EOFError, BrokenPipeError):
        pass
    except Exception as exc:
        try:
            conn.send({"kind": "media_error", "id": ident, "error": str(exc)})
        except (EOFError, BrokenPipeError):
            pass
    finally:
        shared.close()
        conn.close()
