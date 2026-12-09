"""Fault integration validation. Fake GPIO only; full real monotonic deadlines."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import sys
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
ARTIFACTS=ROOT/"test/artifacts/20261208-t014-faults"

def ok_weather(conn,command):
    conn.send({"kind":"weather_done","id":command["id"],"weather":"SUNNY","label":"晴れ"});conn.close()

def bad_weather(conn,command):
    conn.send({"kind":"weather_done","id":command["id"],"error":"injected network error"});conn.close()

def unknown_weather(conn,command):
    conn.send({"kind":"weather_done","id":command["id"],"weather":"UNKNOWN","label":"不明"});conn.close()

def hang_weather(conn,command):
    time.sleep(60)

def hang_media(conn,path,ident,shared):
    time.sleep(60)

class SlowStopConnection:
    def __init__(self,conn):self.conn=conn
    def send(self,message):self.conn.send(message)
    def recv(self):
        message=self.conn.recv()
        if message["kind"]=="stop":time.sleep(30)
        return message
    def close(self):self.conn.close()

def slow_stop_media(conn,path,ident,shared):
    from presence_gate.media_worker import media_worker
    media_worker(SlowStopConnection(conn),path,ident,shared)

def silent_move_gpio(conn):
    conn.send({"kind":"gpio_ready"})
    try:
        while True:
            command=conn.recv()
            if command["kind"]=="release":
                conn.send({"kind":"released","id":command["id"]});return
    finally:conn.close()

def hang_release_gpio(conn):
    conn.send({"kind":"gpio_ready"})
    try:
        while True:
            command=conn.recv()
            if command["kind"]=="release":time.sleep(30);return
    finally:conn.close()

def failed_release_gpio(conn):
    conn.send({"kind":"gpio_ready"})
    try:
        while True:
            command=conn.recv()
            if command["kind"]=="release":
                conn.send({"kind":"released","id":command["id"],"error":"injected cleanup failure"});return
    finally:conn.close()

def delayed_fault_gpio(conn):
    conn.send({"kind":"gpio_ready"})
    try:
        while True:
            command=conn.recv()
            if command["kind"]=="move":
                time.sleep(.25);conn.send({"kind":"fault","error":"injected motor failure"})
            elif command["kind"]=="release":
                conn.send({"kind":"released","id":command["id"]});return
    finally:conn.close()

class FaultIntegrationTests(unittest.TestCase):
    def run_scenario(self,name,weather=ok_weather,gpio=None,media=None,limit=80):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        import presence_gate.runtime as module
        app=QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(False)
        ARTIFACTS.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="presencegate-fault-") as folder:
            root=Path(folder);shutil.copy(ROOT/"settings.json",root/"settings.json")
            (root/"assets").mkdir()
            if name=="corrupt_gif":
                shutil.copytree(ROOT/"assets/weather",root/"assets/weather")
                (root/"assets/weather/sunny.gif").write_bytes(b"GIF89a broken")
            else:(root/"assets/weather").symlink_to(ROOT/"assets/weather",target_is_directory=True)
            if name=="log_recovery":(root/"logs").write_text("injected blocker")
            gpatch=patch.object(module,"simulated_gpio",gpio or module.simulated_gpio)
            mpatch=patch.object(module,"media_worker",media or module.media_worker)
            with gpatch,mpatch:
                runtime=module.Runtime(app,root,simulate=True,windowed=True,weather_target=weather)
                start=time.monotonic()
                record={"name":name,"expected_guard_s":limit,"moves":[],"effects":[],"states":[],
                        "deadlines":{},"observed":{},"failures":[]}
                control={"stage":0,"last":None,"injected":False,"saw_error":False,
                         "last_state":None,"saw_warning":False,"done":False}
                original_send=runtime.send
                def send(key,message):
                    if key=="gpio" and message["kind"]=="move":record["moves"].append(message["angle"])
                    return original_send(key,message)
                runtime.send=send
                original_effects=runtime.effects
                def effects():
                    if runtime.machine:
                        for kind,(ident,deadline) in runtime.machine.pending.items():
                            record["deadlines"].setdefault(kind,{"at_s":deadline-start,"id":ident})
                    original_effects()
                runtime.effects=effects
                original_log=runtime.log
                def log(text,level="INFO"):
                    record["effects"].append({"at_s":round(time.monotonic()-start,4),"level":level,"text":text})
                    original_log(text,level)
                runtime.log=log
                def go():
                    runtime.event({"kind":"pressed"})
                def monitor():
                    now=time.monotonic()
                    m=runtime.machine
                    if now-start>limit and not control["done"]:
                        control["done"]=True
                        record["failures"].append("scenario guard exceeded")
                        runtime.request_exit()
                    if not m:
                        if runtime.boot_error:
                            record["failures"].append(runtime.boot_error);runtime.request_exit()
                        return
                    status=(m.mode,m.door,m.moving)
                    if status!=control["last_state"]:
                        control["last_state"]=status
                        record["states"].append({"at_s":round(now-start,4),"mode":m.mode,"door":m.door,"moving":m.moving})
                        print("FAULT_CASE",name,round(now-start,2),status,flush=True)
                        if m.mode in ("fault","error"):
                            record["observed"].setdefault(m.mode,round(now-start,4))
                    if control["done"]:return
                    if name in ("release_timeout","release_failure"):
                        if control["stage"]==0:
                            control["stage"]=1;runtime.request_exit()
                        return
                    if name in ("log_recovery","log_worker_death"):
                        if name=="log_worker_death" and control["stage"]==0:
                            control["stage"]=1;runtime.workers["log"].process.terminate()
                        if runtime.window.warning and not control["saw_warning"]:
                            control["saw_warning"]=True
                            if name=="log_recovery":(root/"logs").rename(root/"blocked-log-path")
                            runtime.log("recovery-event")
                        elif control["saw_warning"] and not runtime.window.warning:
                            record["observed"]["log_warning_recovered"]=True
                            control["done"]=True;runtime.request_exit()
                        return
                    if name=="fault_after_exit" and m.moving and not control["injected"]:
                        control["injected"]=True;runtime.request_exit()
                    if name=="weather_exit_late" and "weather" in m.pending and not control["injected"]:
                        ident=m.pending["weather"][0];control["injected"]=True
                        record["observed"]["exit_request_at_s"]=now-start
                        runtime.request_exit()
                        runtime.receive("weather",{"kind":"weather_done","id":ident,"weather":"SUNNY","label":"晴れ"})
                        record["observed"]["late_result_ignored"]=runtime.media is None and m.door=="closed"
                        return
                    if m.mode=="fault":
                        control["done"]=True;runtime.request_exit();return
                    if m.mode=="error" and not m.moving:
                        control["saw_error"]=True
                        if name!="selection_error_idle":go()
                        else:record["deadlines"].setdefault("error_idle",{"at_s":m.activity+60-start})
                        return
                    if m.mode=="wait":
                        if control["stage"]==0:
                            control["stage"]=1;go()
                        elif control["stage"]>=3 or control["saw_error"]:
                            control["done"]=True;runtime.request_exit()
                        return
                    if m.mode=="location" and not m.moving and control["stage"]==1:
                        if name=="selection_error_idle":
                            control["stage"]=2
                            record["deadlines"]["selection"]={"at_s":m.activity+600-start}
                        else:control["stage"]=2;go()
                    elif m.mode=="date" and control["stage"]==2:
                        control["stage"]=3;go()
                    elif m.mode=="video" and not m.moving and not control["injected"]:
                        control["injected"]=True
                        if name=="media_death":runtime.workers["media"].process.terminate()
                        elif name=="media_death_closing":
                            go();runtime.workers["media"].process.terminate()
                        elif name=="video_idle":
                            record["deadlines"]["video_idle"]={"at_s":m.activity+60-start}
                        else:go()
                    # Record real error-idle deadline without changing the clock.
                    if name=="selection_error_idle" and control["saw_error"]:
                        record["deadlines"].setdefault("error_idle",{"at_s":m.activity+60-start})
                timer=QTimer();timer.timeout.connect(monitor);timer.start(20)
                result=app.exec();timer.stop()
                record["exit"]=result;record["elapsed_s"]=round(time.monotonic()-start,4)
                record["final_door"]=runtime.machine.door if runtime.machine else None
                record["final_error"]=runtime.machine.error if runtime.machine else runtime.boot_error
                for file in (root/"logs").glob("*.log") if (root/"logs").is_dir() else ():
                    record.setdefault("logs",[]).append(file.read_text())
                runtime.window.repaint_timer.stop()
                runtime.window.deleteLater();runtime.timer.deleteLater()
                app.processEvents()
            (ARTIFACTS/f"{name}.json").write_text(json.dumps(record,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            self.assertEqual(record["failures"],[],record)
            return record

    def assert_ordinary_recovery(self,record):
        self.assertEqual(record["exit"],0,record)
        self.assertEqual(record["final_door"],"closed")
        self.assertEqual(record["moves"],[-120,120,-120,120],record)

    def test_01_network_failure(self):
        self.assert_ordinary_recovery(self.run_scenario("weather_error",weather=bad_weather))
    def test_02_unknown_weather(self):
        self.assert_ordinary_recovery(self.run_scenario("weather_unknown",weather=unknown_weather))
    def test_03_corrupt_gif(self):
        self.assert_ordinary_recovery(self.run_scenario("corrupt_gif"))
    def test_04_weather_real_30s_deadline(self):
        r=self.run_scenario("weather_timeout",weather=hang_weather)
        self.assert_ordinary_recovery(r)
        self.assertGreaterEqual(r["observed"]["error"],r["deadlines"]["weather"]["at_s"])
    def test_05_prepare_real_10s_deadline(self):
        r=self.run_scenario("prepare_timeout",media=hang_media)
        self.assert_ordinary_recovery(r)
        self.assertGreaterEqual(r["observed"]["error"],r["deadlines"]["prepare"]["at_s"])
    def test_06_media_worker_death(self):
        self.assert_ordinary_recovery(self.run_scenario("media_death"))
    def test_07_media_failure_during_close(self):
        self.assert_ordinary_recovery(self.run_scenario("media_death_closing"))
    def test_08_stop_real_5s_deadline(self):
        r=self.run_scenario("stop_timeout",media=slow_stop_media)
        self.assert_ordinary_recovery(r)
        self.assertTrue(any("GIF停止が5秒" in x["text"] for x in r["effects"]),r)
    def test_09_motor_real_5s_deadline(self):
        r=self.run_scenario("motor_timeout",gpio=silent_move_gpio)
        self.assertEqual(r["exit"],1)
        self.assertEqual(r["moves"],[-120])
        self.assertEqual(r["final_door"],"unknown")
        self.assertGreaterEqual(r["observed"]["fault"],r["deadlines"]["move"]["at_s"])
    def test_10_release_real_5s_deadline(self):
        r=self.run_scenario("release_timeout",gpio=hang_release_gpio)
        self.assertEqual(r["exit"],1)
        self.assertEqual(r["moves"],[])
        self.assertIn("5秒",r["final_error"])
    def test_11_release_failure(self):
        r=self.run_scenario("release_failure",gpio=failed_release_gpio)
        self.assertEqual(r["exit"],1)
        self.assertIn("injected cleanup failure",r["final_error"])
    def test_12_fault_after_exit(self):
        r=self.run_scenario("fault_after_exit",gpio=delayed_fault_gpio)
        self.assertEqual(r["exit"],1)
        self.assertEqual(r["moves"],[-120])
        self.assertEqual(r["final_door"],"unknown")
    def test_13_exit_while_weather_and_late_result(self):
        r=self.run_scenario("weather_exit_late",weather=hang_weather)
        self.assertEqual(r["exit"],0)
        self.assertEqual(r["moves"],[-120,120])
        self.assertTrue(r["observed"]["late_result_ignored"])
    def test_14_log_write_recovery(self):
        r=self.run_scenario("log_recovery")
        self.assertEqual(r["exit"],0)
        self.assertTrue(r["observed"]["log_warning_recovered"])
        self.assertIn("recovery-event","".join(r.get("logs",[])))
    def test_15_log_worker_recovery(self):
        r=self.run_scenario("log_worker_death")
        self.assertEqual(r["exit"],0)
        self.assertTrue(r["observed"]["log_warning_recovered"])
    def test_16_video_idle_real_60s(self):
        r=self.run_scenario("video_idle",limit=100)
        self.assert_ordinary_recovery(r)
    def test_17_selection_600s_and_error_60s(self):
        r=self.run_scenario("selection_error_idle",limit=710)
        self.assertEqual(r["exit"],0)
        self.assertEqual(r["moves"],[-120,120])
        self.assertGreaterEqual(r["observed"]["error"],r["deadlines"]["selection"]["at_s"])

if __name__=="__main__":unittest.main()
