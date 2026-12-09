"""Offline demo weather. No hardware packages or network access."""
def demo_weather_worker(conn, command):
    category = command.get("demo_weather", "sunny")
    try:
        conn.send({"kind":"weather_done", "id":command["id"],
                   "weather":"RAIN" if category=="rain" else "SUNNY",
                   "label":"雨（デモ）" if category=="rain" else "晴れ（デモ）"})
    finally:
        conn.close()
