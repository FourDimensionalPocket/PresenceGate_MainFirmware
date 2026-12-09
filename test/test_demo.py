"""Run separately: no real GPIO and no Internet requests."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from pathlib import Path
import tempfile
import shutil
import time
import unittest

def fake_weather(conn, command):
    conn.send({"kind":"weather_done","id":command["id"],"weather":"SUNNY","label":"晴れ"})
    conn.close()

class DemoTests(unittest.TestCase):
    def test_keyboard_cycle(self):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import QTimer, Qt
        try:
            from PySide6.QtTest import QTest
        except ImportError:
            self.skipTest("QtTest unavailable; Windows demo test")
        from presence_gate.runtime import Runtime
        app=QApplication.instance() or QApplication([])
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)
            shutil.copy(root/"settings.json",target/"settings.json")
            (target/"assets").mkdir()
            shutil.copytree(root/"assets/weather",target/"assets/weather")
            runtime=Runtime(app,target,demo=True,windowed=True,demo_weather=os.environ.get("DEMO_TEST_WEATHER"))
            stage=[0]
            history=[]
            failure=[]
            deadline=time.monotonic()+35
            def monitor():
                m=runtime.machine
                if time.monotonic()>deadline:
                    failure.append("timeout:"+str((stage[0],m.mode if m else runtime.boot_error)))
                    runtime.begin_quit(1);return
                if not m:
                    if runtime.boot_error:
                        failure.append(runtime.boot_error);runtime.request_exit()
                    return
                history.append((m.mode,m.door))
                if stage[0]==0 and m.mode=="wait":
                    stage[0]=1;QTest.keyClick(runtime.window,Qt.Key_Return)
                elif stage[0]==1 and m.mode=="location" and not m.moving:
                    QTest.keyClick(runtime.window,Qt.Key_Right);QTest.keyClick(runtime.window,Qt.Key_Left);stage[0]=2;QTest.keyClick(runtime.window,Qt.Key_Return)
                elif stage[0]==2 and m.mode=="date":
                    QTest.keyClick(runtime.window,Qt.Key_Down);QTest.keyClick(runtime.window,Qt.Key_Up);stage[0]=3;QTest.keyClick(runtime.window,Qt.Key_Return)
                elif stage[0]==3 and m.mode=="video" and not m.moving:
                    if runtime.window.image.isNull():failure.append("missing video frame")
                    stage[0]=4;QTest.keyClick(runtime.window,Qt.Key_Return)
                elif stage[0]==4 and m.mode=="wait":
                    stage[0]=5;runtime.window.grab().save(str(root/"test/artifacts/demo-windows.png"));QTest.keyClick(runtime.window,Qt.Key_Escape)
            timer=QTimer();timer.timeout.connect(monitor);timer.start(25)
            result=app.exec();timer.stop()
            self.assertFalse(any(x in __import__("sys").modules for x in ("lgpio","pigpio","presence_gate.gpio_worker")))
            self.assertEqual(failure,[])
            self.assertEqual(result,0)
            self.assertEqual(stage[0],5)
            self.assertIn(("video","open"),history)
            self.assertEqual(runtime.machine.door,"closed")
            self.assertTrue((target/"logs/demo").exists())
            logs="\n".join(x.read_text(encoding="utf-8") for x in (target/"logs/demo").glob("*.log"))
            self.assertIn("shutdown code=0",logs)


if __name__=="__main__":unittest.main()
