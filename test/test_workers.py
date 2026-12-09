from datetime import datetime, timedelta
import importlib
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from presence_gate.gpio_worker import GPIOController
from presence_gate.logging_worker import LogWriter, JST
from presence_gate.weather_worker import fetch

class FakeGPIO:
    SET_PULL_UP=32
    TX_PWM=0
    def __init__(self):
        self.calls=[]
        self.busy=0
        self.fail=None
    def __getattr__(self,name):
        def call(*args,**kw):
            self.calls.append((name,args,kw))
            if self.fail==name:raise OSError("injected failure")
            if name=="gpiochip_open":return 42
            if name=="gpio_read":return 1
            if name=="tx_busy":return self.busy
            return 0
        return call

class GPIOTests(unittest.TestCase):
    def setUp(self):
        self.fake=FakeGPIO()
        self.controller=GPIOController(self.fake)
        self.controller.start()
    def tearDown(self):
        self.controller.release()
    def test_enable_first_high_and_no_automatic_disable_after_move(self):
        self.assertEqual(self.fake.calls[1],("gpio_claim_output",(42,23,1),{}))
        with patch.dict(sys.modules,{"lgpio":self.fake}):
            self.controller.ena(0)
            self.controller.move({"id":1,"angle":-120,"rpm":20})
            result=self.controller.poll_move()
        self.assertEqual(result["id"],1)
        enables=[args for name,args,_ in self.fake.calls if name=="gpio_write" and args[1]==23]
        self.assertEqual(enables,[(42,23,0)])
    def test_no_overlap(self):
        self.controller.active={"id":1}
        with patch.dict(sys.modules,{"lgpio":self.fake}),self.assertRaises(RuntimeError):
            self.controller.move({"id":2,"angle":120,"rpm":20})
    def test_cleanup_attempts_every_action_once(self):
        self.fake.fail="gpio_free"
        errors=self.controller.release()
        self.assertEqual(len(errors),6)
        self.assertEqual(sum(name=="gpiochip_close" for name,_,_ in self.fake.calls),1)
        self.controller.release()
        self.assertEqual(sum(name=="gpiochip_close" for name,_,_ in self.fake.calls),1)
    def test_partial_start_cleanup(self):
        gpio=FakeGPIO();controller=GPIOController(gpio)
        gpio.fail="gpio_claim_input"
        with self.assertRaises(OSError):controller.start()
        controller.release()
        self.assertIn(("gpio_write",(42,23,1),{}),gpio.calls)

class LoggingTests(unittest.TestCase):
    def test_jst_retention_and_non_targets(self):
        now=datetime(2026,12,8,12,tzinfo=JST)
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)
            for n in ["2026-11-07.log","2026-11-08.log","invalid.log","2026-99-99.log"]:
                (p/n).write_text("keep")
            (p/"linked.log").symlink_to(p/"2026-11-08.log")
            writer=LogWriter(p,lambda:now)
            writer.write("line1\nline2")
            self.assertFalse((p/"2026-11-07.log").exists())
            self.assertTrue((p/"2026-11-08.log").exists())
            self.assertTrue((p/"linked.log").is_symlink())
            self.assertTrue((p/"invalid.log").exists())
            text=(p/"2026-12-08.log").read_text()
            self.assertIn("+09:00 INFO line1\\nline2",text)
            self.assertEqual(len(text.splitlines()),1)
    def test_write_failure_then_recovery_no_replay(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/"logs";p.write_text("not directory")
            writer=LogWriter(p,lambda:datetime(2026,12,8,tzinfo=JST))
            with self.assertRaises(OSError):writer.write("lost")
            p.unlink();p.mkdir();writer.write("new")
            self.assertNotIn("lost",(p/"2026-12-08.log").read_text())
    def test_delete_failure_continues_and_next_day_retries(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)
            for name in ["2026-01-01.log","2026-01-02.log"]:(p/name).touch()
            original=Path.unlink
            def fail_one(path,*a,**k):
                if path.name=="2026-01-01.log":raise PermissionError("injected")
                return original(path,*a,**k)
            writer=LogWriter(p,lambda:datetime(2026,12,8,tzinfo=JST))
            with patch.object(Path,"unlink",fail_one):writer.write("event")
            self.assertTrue((p/"2026-01-01.log").exists())
            self.assertFalse((p/"2026-01-02.log").exists())
            writer.clock=lambda:datetime(2026,12,9,tzinfo=JST)
            writer.write("next")
            self.assertFalse((p/"2026-01-01.log").exists())

    def test_directory_scan_failure_does_not_prevent_writing(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)
            writer=LogWriter(p,lambda:datetime(2026,12,8,tzinfo=JST))
            with patch.object(writer,"prune",side_effect=PermissionError("scan denied")):
                writer.write("event")
            text=(p/"2026-12-08.log").read_text()
            self.assertIn("INFO event",text)
            self.assertIn("WARNING",text)

class WeatherTests(unittest.TestCase):
    def test_coordinates_noon_and_category(self):
        calls=[]
        def getter(lat,lon,when):
            calls.append((lat,lon,when))
            return SimpleNamespace(weather=SimpleNamespace(name="RAIN",__str__=lambda s:"雨"))
        result=fetch({"id":7,"date":"2026-12-09","latitude":35,"longitude":139},getter)
        self.assertEqual(result["id"],7)
        self.assertEqual(result["weather"],"RAIN")
        self.assertEqual(calls[0][2].hour,12)
        self.assertEqual(calls[0][2].utcoffset(),timedelta(hours=9))

if __name__=="__main__":unittest.main()
