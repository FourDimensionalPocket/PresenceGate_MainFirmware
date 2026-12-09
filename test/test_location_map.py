"""Location screen map (D-075): land data, projection, labels and highlight."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from presence_gate.config import load_config, load_land, validate, ConfigError, Location
from dataclasses import replace

ROOT = Path(__file__).resolve().parents[1]

def fixture_config():
    raw=json.loads((ROOT/"test/fixtures/settings.json").read_text(encoding="utf-8"))
    return replace(validate(raw,ROOT),land=load_land())

class LandTests(unittest.TestCase):
    def test_bundled_map_is_loaded_with_settings(self):
        config=load_config(ROOT/"settings.json")
        self.assertGreater(len(config.land),10)
        lons=[p[0] for ring in config.land for p in ring];lats=[p[1] for ring in config.land for p in ring]
        self.assertTrue(128<min(lons)<130 and 145<max(lons)<146.5)
        self.assertTrue(30.9<=min(lats)<32 and 45<max(lats)<46)
    def test_invalid_map_is_config_error(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"map.json"
            for rings in ([],[[[135,35],[136,35]]],[[[135,35],[136,35],[181,35]]],[[[135,35],[136,35],["x",35]]]):
                path.write_text(json.dumps({"rings":rings}))
                with self.subTest(rings=rings),self.assertRaises(ConfigError):load_land(path)

class ScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app=QApplication.instance() or QApplication([])
    def test_cities_inside_map_and_labels_do_not_overlap(self):
        from presence_gate.ui import map_layout, place_labels, MAP_RECT
        from PySide6.QtGui import QFont, QFontMetrics
        config=fixture_config()
        path,points=map_layout(config.land,config.locations)
        self.assertTrue(MAP_RECT.contains(path.boundingRect()))
        self.assertTrue(all(MAP_RECT.contains(p) for p in points))
        tokyo,nagoya,osaka=points
        self.assertTrue(osaka.x()<nagoya.x()<tokyo.x() and tokyo.y()<nagoya.y()<osaka.y())
        self.assertGreater(tokyo.x()-osaka.x(),100)
        font=QFont();font.setPixelSize(24)
        boxes=place_labels([loc.name for loc in config.locations],points,QFontMetrics(font))
        for i,box in enumerate(boxes):
            self.assertTrue(MAP_RECT.contains(box))
            for j,other in enumerate(boxes):
                if i!=j:self.assertFalse(box.intersects(other))
    def test_location_outside_land_extends_map(self):
        from presence_gate.ui import map_layout, MAP_RECT
        config=fixture_config()
        naha=Location("naha","那覇",26.2125,127.68111)
        _,points=map_layout(config.land,(*config.locations,naha))
        self.assertTrue(MAP_RECT.contains(points[-1]))
    def test_only_selected_city_is_bright(self):
        from presence_gate.ui import GateWindow
        config=fixture_config()
        window=GateWindow(lambda code:None,lambda ident:None)
        window.configure(config)
        for index,point in enumerate(window.city_points):
            window.machine=SimpleNamespace(mode="location",moving=False,config=config,location=index)
            image=window.grab().toImage()
            artifacts=ROOT/"test/artifacts"
            artifacts.mkdir(parents=True,exist_ok=True)
            image.save(str(artifacts/"merge-location-map.png"))
            with self.subTest(index=index):
                self.assertEqual(image.pixelColor(round(point.x()*image.devicePixelRatio()),round(point.y()*image.devicePixelRatio())).lightness(),255)
                for other,p in enumerate(window.city_points):
                    if other!=index:
                        self.assertLess(image.pixelColor(round(p.x()*image.devicePixelRatio()),round(p.y()*image.devicePixelRatio())).lightness(),200)

if __name__=="__main__":
    unittest.main()
