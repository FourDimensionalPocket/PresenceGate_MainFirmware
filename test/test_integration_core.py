import copy
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from presence_gate.config import load_config, validate, ConfigError
from presence_gate.state_machine import Machine

ROOT = Path(__file__).resolve().parents[1]

class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.raw = json.loads((ROOT / "test/fixtures/settings.json").read_text(encoding="utf-8"))
    def test_initial_and_defaults(self):
        c = validate(self.raw, ROOT)
        self.assertEqual([x.id for x in c.locations], ["tokyo", "nagoya", "osaka"])
        self.assertEqual(c.appearance["overlay"]["opacity"], .6)
    def test_bad_shapes_and_types(self):
        changes = [("locations", []), ("locations", {}), ("videos", None),
                   ("weather_videos", {}), ("appearance", None)]
        for key, value in changes:
            with self.subTest(key=key,value=value), self.assertRaises(ConfigError):
                raw=copy.deepcopy(self.raw);raw[key]=value;validate(raw,ROOT)
    def test_location_validation(self):
        for key,value in [("latitude",True),("latitude",float("nan")),("latitude",91),
                          ("longitude",-181),("id"," "),("name","")]:
            with self.subTest(key=key,value=value),self.assertRaises(ConfigError):
                raw=copy.deepcopy(self.raw);raw["locations"][0][key]=value;validate(raw,ROOT)
        for change in ("duplicate","unknown"):
            raw=copy.deepcopy(self.raw)
            if change=="duplicate":raw["locations"][1]["id"]=" tokyo "
            else:raw["locations"][0]["extra"]=1
            with self.assertRaises(ConfigError):validate(raw,ROOT)
    def test_custom_locations_without_tokyo(self):
        self.raw["locations"]=[dict(self.raw["locations"][1],id="custom",name="任意地点")]
        c=validate(self.raw,ROOT)
        self.assertEqual([loc.id for loc in c.locations],["custom"])

    def test_paths(self):
        for path in ["/tmp/test.gif","../assets/weather/sunny.gif","assets/weather/missing.gif",
                     "C:\\test.gif","README.md"]:
            raw=copy.deepcopy(self.raw);raw["videos"]["sunny"]=path
            with self.subTest(path=path),self.assertRaises(ConfigError):validate(raw,ROOT)
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/"assets/weather").mkdir(parents=True)
            (root/"outside.gif").write_bytes(b"GIF89a")
            (root/"assets/weather/link.gif").symlink_to(root/"outside.gif")
            raw=copy.deepcopy(self.raw);raw["videos"]={"sunny":"assets/weather/link.gif","rain":"assets/weather/link.gif"}
            with self.assertRaises(ConfigError):validate(raw,root)
    def test_display_and_mapping(self):
        for appearance in [{"font_sizes":{"selected":True}},{"font_sizes":{"guide":0}},
                           {"colors":{"text":"red"}},{"overlay":{"opacity":float("inf")}},
                           {"overlay":{"top_height":1024}},{"overlay":{"bottom_height":-1}},
                           {"font_family":" "},{"unknown":1}]:
            raw=copy.deepcopy(self.raw);raw["appearance"]=appearance
            with self.subTest(appearance=appearance),self.assertRaises(ConfigError):validate(raw,ROOT)
        raw=copy.deepcopy(self.raw);raw["weather_videos"]["UNKNOWN"]="sunny"
        with self.assertRaises(ConfigError):validate(raw,ROOT)
        raw=copy.deepcopy(self.raw);raw["weather_videos"]["RAIN"]="missing"
        with self.assertRaises(ConfigError):validate(raw,ROOT)
    def test_duplicate_json_key(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"s.json";path.write_text('{"locations":[],"locations":[]}')
            with self.assertRaises(ConfigError):load_config(path)

class InitialLocationTests(unittest.TestCase):
    def test_first_location_on_every_entry(self):
        raw=json.loads((ROOT/"test/fixtures/settings.json").read_text(encoding="utf-8"))
        for locations in ([raw["locations"][1],raw["locations"][0]],
                          [dict(raw["locations"][2],id="custom",name="任意地点")]):
            with self.subTest(ids=[loc["id"] for loc in locations]):
                raw["locations"]=locations
                machine=Machine(validate(raw,ROOT))
                self.assertEqual(machine.location,0)
                machine.handle({"kind":"pressed"},1)
                ident=machine.pending["move"][0]
                machine.handle({"kind":"move_done","id":ident},2)
                self.assertEqual(machine.config.locations[machine.location].id,locations[0]["id"])
                machine.handle({"kind":"rotate","delta":-1},3)
                self.assertEqual(machine.location,len(locations)-1)
                # Re-enter from wait with a prior selection still present.
                machine.mode="wait"
                machine.handle({"kind":"pressed"},4)
                self.assertEqual(machine.location,0)

class MachineTests(unittest.TestCase):
    def setUp(self):
        self.m=Machine(validate(json.loads((ROOT/"test/fixtures/settings.json").read_text(encoding="utf-8")),ROOT),today=lambda:date(2026,12,8))
        self.now=1
        self.m.take_effects()
    def send(self, kind, **kw):
        self.now+=.1
        self.m.handle(dict(kind=kind,**kw),self.now)
        return self.m.take_effects()
    def done(self, operation, result, **kw):
        return self.send(result,id=self.m.pending[operation][0],**kw)
    def enter_date(self):
        self.send("pressed")
        self.done("move","move_done")
        self.send("pressed")
    def fetch(self):
        self.enter_date()
        self.send("pressed")
        self.done("move","move_done")
    def play(self):
        self.fetch()
        self.done("weather","weather_done",weather="SUNNY",label="晴れ")
        self.done("prepare","prepared")
    def test_normal_cycle(self):
        self.play()
        self.assertEqual((self.m.mode,self.m.door),("video","closed"))
        self.done("move","move_done")
        effects=self.send("pressed")
        self.assertEqual([e["angle"] for e in effects if e["kind"]=="move"],[120])
        self.done("move","move_done")
        self.assertIn("stop_media",self.m.pending)
        self.assertEqual(self.m.mode,"video")
        effects=self.done("stop_media","stopped")
        self.assertEqual((self.m.mode,self.m.door),("wait","closed"))
        self.assertIn(dict(kind="ena",level=1),effects)
    def test_location_cycle_date_range_and_fixed_base(self):
        self.send("pressed");self.done("move","move_done")
        self.send("rotate",delta=-1);self.assertEqual(self.m.location,2)
        self.send("rotate",delta=1);self.assertEqual(self.m.location,0)
        self.send("pressed")
        self.m.today=lambda:date(2026,12,9)
        self.send("rotate",delta=100);self.assertEqual(self.m.day_offset,15)
        self.send("rotate",delta=-100);self.assertEqual(self.m.selected_date,date(2026,12,8))
    def test_old_and_busy_input_discard(self):
        self.send("pressed")
        self.send("pressed");self.send("rotate",delta=1)
        self.assertEqual(self.m.location,0)
        self.done("move","move_done")
        self.send("pressed",at=self.now-1)
        self.assertEqual(self.m.mode,"location")
        self.send("pressed");self.assertEqual(self.m.mode,"date")
    def test_weather_late_result_after_exit(self):
        self.fetch();ident=self.m.pending["weather"][0]
        self.send("exit")
        self.assertNotIn("weather",self.m.pending)
        effects=self.send("weather_done",id=ident,weather="SUNNY")
        self.assertFalse(any(x["kind"] in ("prepare","move") for x in effects))
    def test_exit_during_open_then_close_once(self):
        self.send("pressed");self.send("exit");self.send("exit")
        effects=self.done("move","move_done")
        self.assertEqual([e["angle"] for e in effects if e["kind"]=="move"],[120])
        self.done("move","move_done")
        self.done("stop_media","stopped")
        self.assertIn("release",self.m.pending)
        self.done("release","released")
        self.assertEqual(self.m.mode,"done")
    def test_fault_after_exit_does_not_wait_or_move(self):
        self.play();self.send("exit")
        effects=self.send("fault",error="GPIO failure")
        self.assertEqual(self.m.door,"unknown")
        self.assertNotIn("move",self.m.pending)
        self.assertIn("stop_media",self.m.pending)
        self.assertFalse(any(e["kind"]=="move" for e in effects))
        self.done("stop_media","stopped");self.done("release","released")
        self.assertEqual(self.m.exit_code,1)
    def test_weather_deadline_and_no_late_success(self):
        self.fetch();ident,deadline=self.m.pending["weather"]
        self.m.handle(dict(kind="weather_done",id=ident,weather="SUNNY"),deadline)
        self.assertEqual(self.m.moving,(-120,"error"))
        self.assertIsNone(self.m.media_id)
    def test_unknown_weather_and_recovery(self):
        self.fetch();self.done("weather","weather_done",weather="UNKNOWN")
        self.done("move","move_done")
        self.assertEqual(self.m.mode,"error")
        self.send("pressed");self.done("move","move_done");self.done("stop_media","stopped")
        self.assertEqual(self.m.mode,"wait")
    def test_media_failure_during_close_never_reopens(self):
        self.play();self.done("move","move_done")
        ident=self.m.media_id
        self.send("pressed")
        self.send("media_error",id=ident,error="decode error")
        self.assertEqual(self.m.moving,(120,"wait"))
        self.done("move","move_done");self.done("stop_media","stopped")
        self.assertEqual(self.m.mode,"wait")
    def test_media_failure_while_opening_waits(self):
        self.play();self.send("media_error",id=self.m.media_id,error="decode")
        self.assertEqual(self.m.moving,(-120,"error"))
        self.done("move","move_done");self.assertEqual(self.m.mode,"error")
    def test_selection_and_error_idle_deadlines(self):
        self.send("pressed");self.done("move","move_done")
        self.m.handle({"kind":"tick"},self.m.activity+600)
        self.assertEqual(self.m.mode,"error")
        self.m.handle({"kind":"tick"},self.m.activity+60)
        self.assertEqual(self.m.moving,(120,"wait"))
    def test_door_timeout_and_release_deadline(self):
        self.send("pressed")
        self.m.handle({"kind":"tick"},self.m.pending["move"][1])
        self.assertEqual(self.m.mode,"fault");self.assertEqual(self.m.door,"unknown")
        self.send("exit");self.done("stop_media","stopped")
        self.m.handle({"kind":"tick"},self.m.pending["release"][1])
        self.assertEqual((self.m.mode,self.m.exit_code),("done",1))
    def test_prepare_timeout_and_stop_timeout(self):
        self.fetch();self.done("weather","weather_done",weather="RAIN")
        self.m.handle({"kind":"tick"},self.m.pending["prepare"][1])
        self.assertEqual(self.m.moving,(-120,"error"))
        self.done("move","move_done");self.send("exit");self.done("move","move_done")
        self.m.handle({"kind":"tick"},self.m.pending["stop_media"][1])
        self.assertIn("release",self.m.pending)

    def test_video_idle_timeout_closes_before_stopping(self):
        self.play();self.done("move","move_done")
        self.m.handle({"kind":"tick"},self.m.activity+60)
        effects=self.m.take_effects()
        self.assertEqual(self.m.moving,(120,"wait"))
        self.assertFalse(any(e["kind"]=="stop_media" for e in effects))
    def test_failed_release_is_abnormal(self):
        self.send("exit");self.done("stop_media","stopped")
        effects=self.done("release","released",error="release failed")
        self.assertEqual(self.m.exit_code,1)
        self.assertTrue(any(e["kind"]=="quit" and e["code"]==1 for e in effects))
    def test_fault_during_release_does_not_extend_deadline(self):
        self.send("exit");self.done("stop_media","stopped")
        deadline=self.m.pending["release"]
        self.send("fault",error="gpio failure during release")
        self.assertEqual(self.m.pending["release"],deadline)
        self.assertEqual(self.m.mode,"shutdown")

if __name__=="__main__":unittest.main()
