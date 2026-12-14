"""Fixed demo weather. No hardware packages or network access."""
DEMO_WEATHER = {
    "sunny": ("SUNNY", "晴れ（デモ）"),
    "rain": ("RAIN", "雨（デモ）"),
    "cloudy": ("CLOUDY", "くもり（デモ）"),
    "snow": ("SNOW", "雪（デモ）"),
}

def demo_weather_worker(conn, command):
    try:
        weather,label = DEMO_WEATHER[command.get("demo_weather", "sunny")]
        conn.send({"kind":"weather_done", "id":command["id"],
                   "weather":weather, "label":label})
    finally:
        conn.close()
