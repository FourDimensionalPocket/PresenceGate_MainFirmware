"""Fan GPIO behavior without importing lgpio or touching physical pins."""
from datetime import date
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from presence_gate.config import validate
from presence_gate.state_machine import Machine
from presence_gate.gpio_worker import GPIOController
from test_workers import FakeGPIO

ROOT=Path(__file__).resolve().parents[1]

class FanStateTests(unittest.TestCase):
    def setUp(self):
        raw=json.loads((ROOT/"test/fixtures/settings.json").read_text())
        self.m=Machine(validate(raw,ROOT),today=lambda:date(2026,12,14))
        self.now=1
    def send(self,kind,**kw):
        self.now+=.1
        self.m.handle(dict(kind=kind,**kw),self.now)
        return self.m.take_effects()
    def done(self,operation,result,**kw):
        return self.send(result,id=self.m.pending[operation][0],**kw)
    def prepare(self):
        self.send("pressed");self.done("move","move_done");self.send("pressed")
        self.send("pressed");self.done("move","move_done")
        self.done("weather","weather_done",weather="SUNNY",label="晴れ")
    def play(self):
        self.prepare()
        return self.done("prepare","prepared")
    def test_starts_low_and_only_first_painted_frame_turns_on(self):
        self.assertIn({"kind":"fan","level":0},self.m.take_effects())
        self.prepare()
        self.assertFalse(self.m.fan_on)
        effects=self.done("prepare","prepared")
        self.assertEqual([x for x in effects if x["kind"]=="fan"],[{"kind":"fan","level":1}])
    def test_normal_stop_turns_off_before_close(self):
        self.play();self.done("move","move_done")
        effects=self.send("pressed")
        self.assertFalse(self.m.fan_on)
        self.assertLess(next(i for i,x in enumerate(effects) if x["kind"]=="fan"),next(i for i,x in enumerate(effects) if x["kind"]=="move"))
        self.done("move","move_done");self.done("stop_media","stopped")
        self.assertEqual(self.m.mode,"wait");self.assertFalse(self.m.fan_on)
    def test_exit_while_opening_turns_off_immediately(self):
        self.play()
        effects=self.send("exit")
        self.assertIn({"kind":"fan","level":0},effects)
        self.assertIsNotNone(self.m.moving)
        self.done("move","move_done")
        self.assertFalse(self.m.fan_on)
    def test_media_error_while_opening_turns_off(self):
        self.play()
        self.send("media_error",id=self.m.media_id,error="injected")
        self.assertFalse(self.m.fan_on)
        self.done("move","move_done")
        self.assertEqual(self.m.mode,"error");self.assertFalse(self.m.fan_on)
    def test_fault_turns_off_and_disables(self):
        self.play()
        effects=self.send("fault",error="injected")
        self.assertIn({"kind":"fan","level":0},effects)
        self.assertIn({"kind":"disable"},effects)
        self.assertFalse(self.m.fan_on)
    def test_idle_timeout_turns_off(self):
        self.play();self.done("move","move_done")
        self.m.handle({"kind":"tick"},self.now+61)
        self.assertFalse(self.m.fan_on)
    def test_exit_during_prepare_never_turns_on_for_late_frame(self):
        self.prepare();ident=self.m.pending["prepare"][0]
        self.send("exit")
        effects=self.send("prepared",id=ident)
        self.assertNotIn({"kind":"fan","level":1},effects)
        self.assertFalse(self.m.fan_on)

class FanGPIOTests(unittest.TestCase):
    def test_start_claims_low_then_on_disable_off(self):
        g=FakeGPIO();c=GPIOController(g)
        c.start()
        self.assertIn(("gpio_claim_output",(42,12,0),{}),g.calls)
        c.fan(1);c.disable()
        writes=[a for n,a,_ in g.calls if n=="gpio_write" and a[1]==12]
        self.assertEqual(writes,[(42,12,1),(42,12,0)])
        c.release()
    def test_release_low_before_free_even_when_free_fails(self):
        g=FakeGPIO();c=GPIOController(g);c.start();c.fan(1)
        start=len(g.calls);g.fail="gpio_free";errors=c.release()
        calls=g.calls[start:]
        self.assertEqual(calls[0],("gpio_write",(42,12,0),{}))
        self.assertEqual(len(errors),7)
        self.assertEqual(calls[-1][0],"gpiochip_close")
    def test_disable_write_error_still_attempts_motor_disable(self):
        g=FakeGPIO();c=GPIOController(g);c.start();g.fail="gpio_write"
        start=len(g.calls)
        with self.assertRaises(RuntimeError):c.disable()
        self.assertEqual([a for n,a,_ in g.calls[start:] if n=="gpio_write"],[(42,12,0),(42,23,1)])
        c.release()

class FanRoutingTests(unittest.TestCase):
    def test_runtime_forwards_fan_and_faults_on_failed_send(self):
        from presence_gate.runtime import Runtime
        for success in (True,False):
            sent=[];events=[]
            fake=SimpleNamespace(machine=SimpleNamespace(take_effects=lambda:[{"kind":"fan","level":1}]),
                 send=lambda key,e:sent.append((key,e)) or success,event=events.append,
                 window=SimpleNamespace(update=lambda:None))
            Runtime.effects(fake)
            self.assertEqual(sent,[("gpio",{"kind":"fan","level":1})])
            self.assertEqual(bool(events),not success)
            if events:self.assertEqual(events[0]["kind"],"fault")

if __name__=="__main__":unittest.main()
