import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from presence_gate.frame_watchdog import FrameWatchdog
from presence_gate.config import load_config
from presence_gate.state_machine import Machine

ROOT=Path(__file__).resolve().parents[1]

class FrameDeadlineTests(unittest.TestCase):
    def test_no_request_no_timeout(self):
        watch=FrameWatchdog()
        self.assertFalse(watch.expired(100000))
    def test_exact_five_second_boundary(self):
        watch=FrameWatchdog();self.assertEqual(watch.request(7,10),15)
        self.assertFalse(watch.expired(14.999999))
        self.assertTrue(watch.expired(15))
    def test_timely_response_clears(self):
        watch=FrameWatchdog();watch.request(7,10)
        self.assertTrue(watch.acknowledge(7,14.999))
        self.assertFalse(watch.expired(100))
    def test_late_or_exact_deadline_response_rejected(self):
        for now in (15,15.001):
            watch=FrameWatchdog();watch.request(7,10)
            self.assertFalse(watch.acknowledge(7,now))
            self.assertTrue(watch.expired(now))
    def test_stale_generation_does_not_clear_or_extend(self):
        watch=FrameWatchdog();watch.request(8,10)
        self.assertFalse(watch.acknowledge(7,11))
        self.assertEqual(watch.deadline,15)
    def test_duplicate_request_cannot_extend_deadline(self):
        watch=FrameWatchdog();watch.request(8,10)
        self.assertEqual(watch.request(8,14),15)
    def test_stop_and_replacement_clear_old_request(self):
        watch=FrameWatchdog();watch.request(8,10);watch.clear()
        self.assertFalse(watch.expired(100))
        watch.request(9,100)
        self.assertFalse(watch.acknowledge(8,101))
        self.assertTrue(watch.acknowledge(9,101))

class RuntimeFrameTests(unittest.TestCase):
    def setUp(self):
        from presence_gate.runtime import Runtime
        from presence_gate.media_worker import FRAME_BYTES
        self.r=Runtime.__new__(Runtime)
        self.r.machine=SimpleNamespace(exit_requested=False)
        self.r.media=7
        self.r.frame_requested=True
        self.r.first_frame=False
        self.r.frame_deadline=100
        self.r.frame_watchdog=FrameWatchdog()
        self.r.frame_watchdog.request(7,100)
        self.r.shared=SimpleNamespace(buf=bytearray(FRAME_BYTES*2))
        self.r.window=Mock()
        self.r.event=Mock()
        self.r.log=Mock()
        self.r.workers={}
        self.r.stopping_media=[]
        self.r.closing_logs=None
        self.r.send=Mock(return_value=True)
    def frame(self,received,ident=7):
        return {"kind":"frame","id":ident,"slot":0,"delay":100,"_received_at":received}
    def test_arrival_before_deadline_processed_late_is_valid(self):
        with patch("presence_gate.runtime.time.monotonic",return_value=200):
            self.r.receive("media",self.frame(104.999))
        self.assertFalse(self.r.frame_watchdog.pending)
        self.r.event.assert_not_called()
    def test_late_response_triggers_error_without_drawing(self):
        with patch("presence_gate.runtime.time.monotonic",return_value=106):
            self.r.receive("media",self.frame(105))
        self.r.event.assert_called_once()
        self.assertEqual(self.r.event.call_args.args[0]["kind"],"media_error")
        self.r.window.set_frame.assert_not_called()
        self.assertFalse(self.r.expire_frame_request(200))
    def test_old_generation_cannot_satisfy_current_request(self):
        self.r.receive("media",self.frame(101,ident=6))
        self.assertEqual(self.r.frame_watchdog.deadline,105)
        self.r.event.assert_not_called()
    def test_unsolicited_duplicate_frame_is_ignored(self):
        self.r.frame_watchdog.clear()
        self.r.receive("media",self.frame(101))
        self.r.window.set_frame.assert_not_called()
        self.assertEqual(self.r.frame_deadline,100)
    def test_long_display_duration_has_no_request_watchdog(self):
        self.r.frame_watchdog.clear()
        self.r.frame_requested=False
        self.r.frame_deadline=200
        with patch("presence_gate.runtime.time.monotonic",return_value=150):
            self.r.poll()
        self.r.send.assert_not_called()
        self.assertFalse(self.r.frame_watchdog.pending)
    def test_deadline_starts_when_next_request_is_issued(self):
        self.r.frame_watchdog.clear()
        self.r.frame_requested=False
        with patch("presence_gate.runtime.time.monotonic",return_value=101):
            self.r.poll()
        self.r.send.assert_called_once_with("media",{"kind":"next"})
        self.assertEqual(self.r.frame_watchdog.deadline,106)
    def test_stop_media_clears_watchdog(self):
        self.r.stop_media()
        self.assertFalse(self.r.frame_watchdog.pending)
        self.assertFalse(self.r.frame_requested)
        self.assertIsNone(self.r.media)
    def test_expired_old_generation_does_not_error_current_media(self):
        self.r.media=8
        self.assertTrue(self.r.expire_frame_request(106))
        self.r.event.assert_not_called()
    def test_failed_send_is_a_media_error(self):
        self.r.frame_watchdog.clear();self.r.frame_requested=False
        self.r.send.return_value=False
        with patch("presence_gate.runtime.time.monotonic",return_value=101):self.r.poll()
        self.assertTrue(any(e.args[0]["kind"]=="media_error" for e in self.r.event.call_args_list))
        self.assertFalse(self.r.frame_watchdog.pending)

class MediaFaultPriorityTests(unittest.TestCase):
    def setUp(self):
        self.m=Machine(load_config(ROOT/"settings.json"))
        self.now=0
    def send(self,kind,**data):
        self.now+=.1;self.m.handle(dict(kind=kind,**data),self.now)
        return self.m.take_effects()
    def done(self,operation,result):
        return self.send(result,id=self.m.pending[operation][0])
    def opening_video(self):
        self.send("pressed");self.done("move","move_done");self.send("pressed")
        self.send("pressed");self.done("move","move_done")
        self.send("weather_done",id=self.m.pending["weather"][0],weather="SUNNY")
        self.done("prepare","prepared")
    def opened_video(self):
        self.opening_video();self.done("move","move_done")
    def test_timeout_while_opening_waits_for_completion(self):
        self.opening_video()
        self.send("media_error",id=self.m.media_id,error="frame timeout")
        self.assertEqual(self.m.moving,(-120,"error"))
        self.done("move","move_done");self.assertEqual(self.m.mode,"error")
    def test_timeout_during_close_never_reopens(self):
        self.opened_video();ident=self.m.media_id
        self.send("pressed")
        effects=self.send("media_error",id=ident,error="frame timeout")
        self.assertEqual(self.m.moving,(120,"wait"))
        self.assertFalse(any(e["kind"]=="move" for e in effects))
    def test_timeout_during_exit_keeps_exit_close(self):
        self.opened_video();ident=self.m.media_id
        self.send("exit",code=130)
        self.send("media_error",id=ident,error="frame timeout")
        self.assertEqual(self.m.moving,(120,"exit"))
        self.done("move","move_done");self.done("stop_media","stopped")
        self.done("release","released")
        self.assertEqual((self.m.mode,self.m.exit_code),("done",130))
    def test_control_fault_remains_primary(self):
        self.opened_video();ident=self.m.media_id
        self.send("fault",error="primary GPIO fault")
        effects=self.send("media_error",id=ident,error="frame timeout")
        self.assertEqual((self.m.mode,self.m.door,self.m.error),("fault","unknown","primary GPIO fault"))
        self.assertFalse(any(e["kind"]=="move" for e in effects))
        self.assertTrue(any(e["kind"]=="discard_media" for e in effects))
    def test_media_then_control_fault_becomes_control_fault(self):
        self.opened_video()
        self.send("media_error",id=self.m.media_id,error="frame timeout")
        self.send("fault",error="primary GPIO fault")
        self.assertEqual((self.m.mode,self.m.door),("fault","unknown"))
    def test_late_error_after_media_canceled_is_ignored(self):
        self.opened_video();ident=self.m.media_id
        self.send("media_error",id=ident,error="frame timeout")
        before=self.m.error
        effects=self.send("media_error",id=ident,error="late")
        self.assertEqual(self.m.error,before);self.assertFalse(effects)
    def test_missing_generation_does_not_create_an_error(self):
        self.m.take_effects()
        self.assertFalse(self.send("media_error",id=None,error="late"))
        self.assertEqual(self.m.mode,"wait")

if __name__=="__main__":unittest.main()
