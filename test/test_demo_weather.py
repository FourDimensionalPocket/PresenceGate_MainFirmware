"""Fixed demo categories must select the intended real GIF assets."""
from pathlib import Path
import unittest
from presence_gate.config import load_config
from presence_gate.demo import demo_weather_worker

class Connection:
    def __init__(self):self.message=None;self.closed=False
    def send(self,message):self.message=message
    def close(self):self.closed=True

class DemoWeatherTests(unittest.TestCase):
    def test_categories_and_configured_assets(self):
        root=Path(__file__).resolve().parents[1]
        config=load_config(root/"settings.json")
        expected={"sunny":("SUNNY","晴れ（デモ）","sunny.gif"),
                  "rain":("RAIN","雨（デモ）","rain.gif"),
                  "cloudy":("CLOUDY","くもり（デモ）","Cloudy.gif"),
                  "snow":("SNOW","雪（デモ）","Snow.gif")}
        for option,(category,label,filename) in expected.items():
            with self.subTest(option=option):
                conn=Connection()
                demo_weather_worker(conn,{"id":7,"demo_weather":option})
                self.assertEqual(conn.message,{"kind":"weather_done","id":7,"weather":category,"label":label})
                self.assertTrue(conn.closed)
                path=Path(config.videos[config.weather_videos[category]])
                self.assertEqual(path.name,filename)
                # Case-sensitive check even on Windows.
                self.assertIn(filename,[p.name for p in path.parent.iterdir()])

if __name__=="__main__":unittest.main()
