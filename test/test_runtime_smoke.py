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

class RuntimeSmokeTests(unittest.TestCase):
    def test_complete_cycle_with_real_media_and_simulated_gpio(self):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import QTimer
        from presence_gate.runtime import Runtime
        app=QApplication.instance() or QApplication([])
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)
            shutil.copy(root/"settings.json",target/"settings.json")
            (target/"assets").mkdir()
            (target/"assets/weather").symlink_to(root/"assets/weather",target_is_directory=True)
            runtime=Runtime(app,target,simulate=True,windowed=True,weather_target=fake_weather)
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
                    stage[0]=1;runtime.event({"kind":"pressed"})
                elif stage[0]==1 and m.mode=="location" and not m.moving:
                    stage[0]=2;runtime.event({"kind":"pressed"})
                elif stage[0]==2 and m.mode=="date":
                    stage[0]=3;runtime.event({"kind":"pressed"})
                elif stage[0]==3 and m.mode=="video" and not m.moving:
                    if runtime.window.image.isNull():failure.append("missing video frame")
                    stage[0]=4;runtime.event({"kind":"pressed"})
                elif stage[0]==4 and m.mode=="wait":
                    stage[0]=5;runtime.request_exit()
            timer=QTimer();timer.timeout.connect(monitor);timer.start(25)
            result=app.exec();timer.stop()
            self.assertEqual(failure,[])
            self.assertEqual(result,0)
            self.assertEqual(stage[0],5)
            self.assertIn(("video","open"),history)
            self.assertEqual(runtime.machine.door,"closed")
            self.assertTrue((target/"logs").exists())
            logs="\n".join(x.read_text() for x in (target/"logs").glob("*.log"))
            self.assertIn("shutdown code=0",logs)

    def test_gpio_worker_disappearance_is_fault_and_exits_without_motion(self):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import QTimer
        from presence_gate.runtime import Runtime
        app=QApplication.instance() or QApplication([])
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder);shutil.copy(root/"settings.json",target/"settings.json")
            (target/"assets").mkdir()
            (target/"assets/weather").symlink_to(root/"assets/weather",target_is_directory=True)
            runtime=Runtime(app,target,simulate=True,windowed=True,weather_target=fake_weather)
            stage=[0];observed=[];deadline=time.monotonic()+20
            def monitor():
                m=runtime.machine
                if time.monotonic()>deadline:runtime.begin_quit(3);return
                if m and stage[0]==0:
                    stage[0]=1;runtime.workers["gpio"].process.terminate()
                elif m and stage[0]==1 and m.mode=="fault":
                    observed.append((m.door,m.moving))
                    stage[0]=2;runtime.request_exit()
            timer=QTimer();timer.timeout.connect(monitor);timer.start(25)
            result=app.exec();timer.stop()
            self.assertEqual(result,1)
            self.assertEqual(observed,[("unknown",None)])
            self.assertEqual(stage[0],2)

    def test_invalid_config_does_not_enter_normal_operation(self):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import QTimer
        from presence_gate.runtime import Runtime
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/"settings.json").write_text('{"invalid":true}')
            runtime=Runtime(app,root,simulate=True,windowed=True)
            observed=[];deadline=time.monotonic()+20
            def monitor():
                if runtime.boot_error and not observed:
                    observed.append(runtime.boot_error);runtime.request_exit()
                elif time.monotonic()>deadline:runtime.begin_quit(3)
            timer=QTimer();timer.timeout.connect(monitor);timer.start(25)
            result=app.exec();timer.stop()
            self.assertEqual(result,1)
            self.assertTrue(observed)
            self.assertIsNone(runtime.machine)

if __name__=="__main__":unittest.main()
