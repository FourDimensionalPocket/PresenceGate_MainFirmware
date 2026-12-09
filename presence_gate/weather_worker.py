"""One request per process; canceled requests can never update the UI."""
from datetime import datetime
from pathlib import Path
import sys

def fetch(command, getter=None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tobira-weather"))
    from tobira_weather.forecast import get_weather_at, JST
    when = datetime.fromisoformat(command["date"]).replace(hour=12, tzinfo=JST)
    result = (getter or get_weather_at)(command["latitude"], command["longitude"], when)
    return {"kind": "weather_done", "id": command["id"], "weather": result.weather.name,
            "label": str(result.weather)}

def weather_worker(conn, command):
    try:
        try:
            result = fetch(command)
        except Exception as exc:
            result = {"kind": "weather_done", "id": command["id"], "error": str(exc)}
        conn.send(result)
    finally:
        conn.close()
