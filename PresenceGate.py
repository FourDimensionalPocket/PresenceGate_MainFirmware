"""PresenceGate entry point. Close the physical door before hardware startup."""
import argparse
import os
from pathlib import Path
import sys

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--simulate",action="store_true",help="No GPIO access; development only")
    parser.add_argument("--windowed",action="store_true",help="Development window instead of fullscreen")
    parser.add_argument("--demo",action="store_true",help="Keyboard demo with live weather; no GPIO")
    parser.add_argument("--demo-weather",choices=("sunny","rain","cloudy","snow"),help="Demo GIF selection")
    args=parser.parse_args()
    if args.demo_weather and not args.demo:
        parser.error("--demo-weather requires --demo")
    if sys.platform=="win32" and not args.demo:
        parser.error("Windowsでは --demo を指定してください")
    if not args.demo:
        os.environ["QT_QPA_PLATFORM"]="xcb"
    from PySide6.QtCore import QLockFile, QStandardPaths
    from PySide6.QtWidgets import QApplication
    app=QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    lock_name="presencegate-demo.lock" if args.demo else "presencegate.lock"
    lock=QLockFile(str(Path(QStandardPaths.writableLocation(QStandardPaths.RuntimeLocation))/lock_name))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        print("PresenceGate is already running. No GPIO accessed.",file=sys.stderr)
        return 1
    from presence_gate.runtime import Runtime
    runtime=Runtime(app,Path(__file__).resolve().parent,args.simulate,args.windowed or args.demo, demo=args.demo, demo_weather=args.demo_weather)
    try:
        return app.exec()
    finally:
        lock.unlock()

if __name__=="__main__":
    raise SystemExit(main())
