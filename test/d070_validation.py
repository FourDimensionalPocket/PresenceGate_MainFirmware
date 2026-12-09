"""Real-clock D-070 integration tests: no physical GPIO and no HTTP."""
import json,os,shutil,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
OUTPUT=ROOT/"test/artifacts/20261208-d070/real_cases"

def weather(conn,command):
    conn.send({"kind":"weather_done","id":command["id"],"weather":"SUNNY","label":"晴れ"});conn.close()

class StallConnection:
    def __init__(self,conn,long=False):self.conn=conn;self.long=long
    def send(self,message):
        if self.long and message["kind"]=="frame":
            message=dict(message,delay=7000)
        self.conn.send(message)
    def recv(self):
        message=self.conn.recv()
        if message["kind"]=="next":time.sleep(60)
        return message
    def close(self):self.conn.close()

def stalled_media(conn,path,ident,shared):
    from presence_gate.media_worker import media_worker
    media_worker(StallConnection(conn),path,ident,shared)

def long_first_media(conn,path,ident,shared):
    from presence_gate.media_worker import media_worker
    media_worker(StallConnection(conn,True),path,ident,shared)

def no_initial_frame(conn,path,ident,shared):
    time.sleep(60)

def slow_close_gpio(conn):
    conn.send({"kind":"gpio_ready"})
    active=None
    try:
        while True:
            while conn.poll():
                c=conn.recv()
                if c["kind"]=="release":
                    conn.send({"kind":"released","id":c["id"]});return
                if c["kind"]=="move":
                    active=(c["id"],time.monotonic()+(.7 if c["angle"]>0 else .15))
                elif c["kind"]=="disable":active=None
            if active and time.monotonic()>=active[1]:
                conn.send({"kind":"move_done","id":active[0]});active=None
            time.sleep(.002)
    except (EOFError,BrokenPipeError):pass
    finally:conn.close()

class D070RuntimeTests(unittest.TestCase):
    def run_case(self,case):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        import presence_gate.runtime as module
        app=QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(False)
        OUTPUT.mkdir(parents=True,exist_ok=True)
        media=no_initial_frame if case=="initial_prepare" else long_first_media if case=="long_frame" else stalled_media
        with tempfile.TemporaryDirectory(prefix="presencegate-d070-") as folder:
            root=Path(folder);shutil.copy(ROOT/"settings.json",root/"settings.json")
            (root/"assets").mkdir();(root/"assets/weather").symlink_to(ROOT/"assets/weather",target_is_directory=True)
            with patch.object(module,"simulated_gpio",slow_close_gpio),patch.object(module,"media_worker",media):
                r=module.Runtime(app,root,simulate=True,windowed=True,weather_target=weather)
                start=time.monotonic()
                record={"case":case,"moves":[],"states":[],"logs":[],"failures":[]}
                control={"stage":0,"injected":False,"last":None,"late_tested":False}
                original_send=r.send
                def send(key,msg):
                    if key=="gpio" and msg["kind"]=="move":record["moves"].append(msg["angle"])
                    return original_send(key,msg)
                r.send=send
                original_log=r.log
                def log(text,level="INFO"):
                    record["logs"].append({"at_s":time.monotonic()-start,"text":text,"level":level})
                    original_log(text,level)
                r.log=log
                original_expire=r.expire_frame_request
                def expire(now):
                    if r.frame_watchdog.expired(now) and "timeout_at_s" not in record:
                        m=r.machine
                        record["timeout_at_s"]=now-start
                        record["timeout_before"]={"mode":m.mode,"moving":m.moving,"door":m.door,"error":m.error,"exit_requested":m.exit_requested}
                    result=original_expire(now)
                    if result:
                        m=r.machine
                        record["timeout_after"]={"mode":m.mode,"moving":m.moving,"door":m.door,"error":m.error,"exit_requested":m.exit_requested}
                    return result
                r.expire_frame_request=expire
                def monitor():
                    now=time.monotonic();m=r.machine
                    if now-start>45 and not (m and m.exit_requested):
                        record["failures"].append("scenario guard exceeded");r.request_exit();return
                    if not m:
                        if r.boot_error:record["failures"].append(r.boot_error);r.request_exit()
                        return
                    state=(m.mode,m.door,m.moving)
                    if state!=control["last"]:
                        control["last"]=state;record["states"].append({"at_s":now-start,"mode":m.mode,"door":m.door,"moving":m.moving})
                        print("D070",case,round(now-start,3),state,flush=True)
                    if r.frame_watchdog.pending and "request_deadline_s" not in record:
                        record["request_deadline_s"]=r.frame_watchdog.deadline-start
                        record["media_id"]=r.media
                    if m.mode=="fault":
                        if "timeout_at_s" in record:r.request_exit()
                        return
                    if m.mode=="error" and not m.moving:
                        if case=="late_frame" and not control["late_tested"]:
                            control["late_tested"]=True
                            ident=record["media_id"]
                            before=(m.mode,m.error,len(record["moves"]))
                            r.receive("media",{"kind":"frame","id":ident,"slot":0,"delay":100,"_received_at":now})
                            r.event({"kind":"prepared","id":ident})
                            r.receive("media",{"kind":"media_error","id":ident,"error":"late obsolete error"})
                            record["late_ignored"]=before==(m.mode,m.error,len(record["moves"])) and not r.frame_watchdog.pending
                        r.event({"kind":"pressed"});return
                    if m.mode=="wait":
                        if control["stage"]==0:
                            control["stage"]=1;r.event({"kind":"pressed"})
                        elif control["stage"]>=3:r.request_exit()
                        return
                    if m.mode=="location" and not m.moving and control["stage"]==1:
                        control["stage"]=2;r.event({"kind":"pressed"})
                    elif m.mode=="date" and control["stage"]==2:
                        control["stage"]=3;r.event({"kind":"pressed"})
                    elif m.mode=="video":
                        if case=="long_frame" and not r.frame_watchdog.pending and r.frame_deadline:
                            if now>=r.frame_deadline-2:
                                record["long_frame_protected"]=not bool(m.error)
                        if r.frame_watchdog.pending and not control["injected"]:
                            deadline=r.frame_watchdog.deadline
                            if case=="close_race" and now>=deadline-.35:
                                control["injected"]=True;r.event({"kind":"pressed"})
                            elif case=="exit_race" and now>=deadline-.35:
                                control["injected"]=True;r.request_exit(130)
                            elif case=="control_fault" and now>=deadline-.2:
                                control["injected"]=True;r.event({"kind":"fault","error":"primary injected GPIO failure"})
                            elif case=="stop_race" and now>=deadline-2:
                                control["injected"]=True;r.request_exit()
                timer=QTimer();timer.timeout.connect(monitor);timer.start(20)
                result=app.exec();timer.stop()
                record["exit"]=result;record["elapsed_s"]=time.monotonic()-start
                record["final_mode"]=r.machine.mode if r.machine else None
                record["final_door"]=r.machine.door if r.machine else None
                record["final_error"]=r.machine.error if r.machine else r.boot_error
                record["watchdog_cleared"]=not r.frame_watchdog.pending
                if "timeout_at_s" in record and "request_deadline_s" in record:
                    record["overrun_ms"]=(record["timeout_at_s"]-record["request_deadline_s"])*1000
                for file in (root/"logs").glob("*.log"):
                    record.setdefault("saved_logs",[]).append(file.read_text())
                r.window.repaint_timer.stop();r.window.deleteLater();r.timer.deleteLater();app.processEvents()
            (OUTPUT/(case+".json")).write_text(json.dumps(record,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            self.assertEqual(record["failures"],[],record)
            self.assertTrue(record["watchdog_cleared"],record)
            return record

    def test_01_detects_stall_and_recovers(self):
        d=self.run_case("detect")
        self.assertEqual(d["exit"],0)
        self.assertEqual(d["moves"],[-120,120,-120,120])
        self.assertEqual(d["timeout_after"]["mode"],"error")
        self.assertGreaterEqual(d["overrun_ms"],0)
    def test_02_timeout_during_close_does_not_reopen(self):
        d=self.run_case("close_race")
        self.assertEqual(d["exit"],0)
        self.assertEqual(d["moves"],[-120,120,-120,120])
        self.assertEqual(d["timeout_before"]["moving"],(120,"wait") if isinstance(d["timeout_before"]["moving"],tuple) else [120,"wait"])
        self.assertEqual(d["timeout_after"]["moving"],d["timeout_before"]["moving"])
    def test_03_timeout_during_exit_preserves_exit(self):
        d=self.run_case("exit_race")
        self.assertEqual(d["exit"],130)
        self.assertEqual(d["moves"],[-120,120,-120,120])
        self.assertTrue(d["timeout_after"]["exit_requested"])
        self.assertEqual(d["timeout_after"]["moving"],(120,"exit"))
    def test_04_control_fault_is_primary(self):
        d=self.run_case("control_fault")
        self.assertEqual(d["exit"],1)
        self.assertEqual(d["moves"],[-120,120,-120])
        self.assertEqual(d["timeout_after"]["mode"],"fault")
        self.assertEqual(d["final_door"],"unknown")
        self.assertEqual(d["final_error"],"primary injected GPIO failure")
    def test_05_late_frames_do_not_restart(self):
        d=self.run_case("late_frame")
        self.assertEqual(d["exit"],0)
        self.assertTrue(d["late_ignored"])
        self.assertEqual(d["moves"],[-120,120,-120,120])
    def test_06_stop_cancels_watchdog(self):
        d=self.run_case("stop_race")
        self.assertEqual(d["exit"],0)
        self.assertNotIn("timeout_at_s",d)
        self.assertTrue(any("GIF停止が5秒" in e["text"] for e in d["logs"]))
        self.assertEqual(d["moves"],[-120,120,-120,120])
    def test_07_initial_prepare_keeps_ten_seconds(self):
        d=self.run_case("initial_prepare")
        self.assertEqual(d["exit"],0)
        self.assertNotIn("request_deadline_s",d)
        self.assertTrue(any("GIF準備が10秒" in e["text"] for e in d["logs"]))
    def test_08_seven_second_frame_is_not_shortened(self):
        d=self.run_case("long_frame")
        self.assertEqual(d["exit"],0)
        self.assertTrue(d["long_frame_protected"])
        self.assertEqual(d["timeout_after"]["mode"],"error")

if __name__=="__main__":unittest.main()
