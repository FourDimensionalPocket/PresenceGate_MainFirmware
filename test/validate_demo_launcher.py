"""Windows-only actual launcher validation using native key messages and logs."""
import ctypes
from datetime import datetime
import os
from pathlib import Path
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

def main():
    root=Path(__file__).resolve().parents[1]
    user=ctypes.windll.user32
    user.FindWindowW.argtypes=[ctypes.c_wchar_p,ctypes.c_wchar_p]
    user.FindWindowW.restype=ctypes.c_void_p
    user.PostMessageW.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_size_t,ctypes.c_ssize_t]
    assert not user.FindWindowW(None,"PresenceGate - DEMO"),"another demo is running"
    log=root/"logs/demo"/f"{datetime.now(ZoneInfo('Asia/Tokyo')):%Y-%m-%d}.log"
    offset=len(log.read_text(encoding="utf-8")) if log.exists() else 0
    args=["powershell.exe","-NoProfile","-File",str(root/"RunDemo.ps1"),"-Python",sys.executable]
    fixed=os.environ.get("DEMO_LAUNCH_WEATHER")
    if fixed:args += ["-Weather",fixed]
    proc=subprocess.Popen(args,cwd=root)
    deadline=time.monotonic()+45
    stage=0
    hwnd=None
    def key(code):
        assert user.PostMessageW(hwnd,0x100,code,0)
        assert user.PostMessageW(hwnd,0x101,code,0)
    try:
        while proc.poll() is None and time.monotonic()<deadline:
            hwnd=user.FindWindowW(None,"PresenceGate - DEMO")
            text=log.read_text(encoding="utf-8")[offset:] if log.exists() else ""
            if hwnd:
                if stage==0:
                    time.sleep(1);key(13);stage=1
                elif stage==1 and "mode: location" in text and "door done: -120" in text:
                    key(39);key(37);key(13);stage=2
                elif stage==2 and "mode: date" in text:
                    key(40);key(38);key(13);stage=3
                elif stage==3 and "mode: video" in text:
                    time.sleep(1);key(27);stage=4
            time.sleep(.05)
        assert proc.poll() is not None,"launcher timeout"
        assert proc.returncode==0,proc.returncode
        text=log.read_text(encoding="utf-8")[offset:]
        assert stage==4 and "weather:" in text and "mode: video" in text,text
        if fixed:assert f"weather: {fixed.upper()} " in text,text
        assert "shutdown code=0" in text,text
        assert not user.FindWindowW(None,"PresenceGate - DEMO")
        print(text)
        print("LAUNCHER_OK")
    finally:
        if proc.poll() is None:
            if hwnd:key(27)
            try:proc.wait(8)
            except subprocess.TimeoutExpired:proc.terminate()

if __name__=="__main__":main()
