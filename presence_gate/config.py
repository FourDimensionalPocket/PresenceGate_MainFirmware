"""Strict JSON configuration; no GPIO or Qt imports."""
from dataclasses import dataclass, replace
from pathlib import Path, PureWindowsPath
import copy
import json
import math

WEATHERS = frozenset(("SUNNY", "CLOUDY", "FOG", "RAIN", "SNOW", "THUNDER"))
DEFAULT_APPEARANCE = {
    "font_sizes": {"selected": 56, "candidate": 32, "guide": 24, "video_info": 28},
    "colors": {"background": "#000000", "text": "#FFFFFF", "secondary": "#808080",
               "error": "#FF0000", "warning": "#FFFF00", "overlay": "#000000"},
    "overlay": {"top_height": 140, "bottom_height": 80, "opacity": 0.6},
}

class ConfigError(ValueError):
    pass

@dataclass(frozen=True)
class Location:
    id: str
    name: str
    latitude: float
    longitude: float

@dataclass(frozen=True)
class Config:
    locations: tuple
    videos: dict
    weather_videos: dict
    appearance: dict
    land: tuple = ()

def object_keys(value, allowed, required=()):
    if not isinstance(value, dict):
        raise ConfigError("オブジェクトが必要です")
    if set(value) - set(allowed) or set(required) - set(value):
        raise ConfigError(f"不明または不足した項目: {set(value) ^ set(allowed)}")
    return value

def string(value):
    if not isinstance(value, str) or not value.strip():
        raise ConfigError("空でない文字列が必要です")
    return value.strip()

def number(value, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ConfigError(f"数値の範囲は{low}～{high}です")
    return value

def integer(value, low):
    if type(value) is not int or value < low:
        raise ConfigError(f"{low}以上の整数が必要です")
    return value

def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ConfigError(f"JSONキー重複: {key}")
        result[key] = value
    return result

def validate(raw, root):
    root = Path(root).resolve()
    object_keys(raw, ("locations", "videos", "weather_videos", "appearance"),
                ("locations", "videos", "weather_videos"))
    locs = raw["locations"]
    if not isinstance(locs, list) or not locs:
        raise ConfigError("場所は1件以上必要です")
    locations = []
    ids = set()
    for loc in locs:
        object_keys(loc, ("id", "name", "latitude", "longitude"),
                    ("id", "name", "latitude", "longitude"))
        ident = string(loc["id"])
        if ident in ids:
            raise ConfigError("場所ID重複")
        ids.add(ident)
        locations.append(Location(ident, string(loc["name"]),
                                  number(loc["latitude"], -90, 90),
                                  number(loc["longitude"], -180, 180)))
    if "tokyo" not in ids:
        raise ConfigError("初期場所tokyoが必要です")
    videos = {}
    object_keys(raw["videos"], raw["videos"] if isinstance(raw["videos"], dict) else ())
    for ident, name in raw["videos"].items():
        ident, name = string(ident), string(name)
        if ident in videos:
            raise ConfigError("動画ID重複")
        path = Path(name)
        if path.is_absolute() or PureWindowsPath(name).is_absolute() or ".." in path.parts or "\\" in name:
            raise ConfigError("GIFはassets/weather内の相対パスが必要です")
        full = (root / path).resolve()
        if not full.is_relative_to((root / "assets/weather").resolve()) or not full.is_file() or full.suffix.lower() != ".gif":
            raise ConfigError(f"GIFが不正です: {name}")
        videos[ident] = str(full)
    mapping = raw["weather_videos"]
    object_keys(mapping, WEATHERS, WEATHERS)
    mapping = {key: string(value) for key, value in mapping.items()}
    if any(value not in videos for value in mapping.values()):
        raise ConfigError("参照する動画IDが存在しません")
    appearance = copy.deepcopy(DEFAULT_APPEARANCE)
    source = raw.get("appearance", {})
    object_keys(source, (*appearance, "font_family"))
    for group in ("font_sizes", "colors", "overlay"):
        if group in source:
            object_keys(source[group], appearance[group])
            appearance[group].update(source[group])
    if "font_family" in source:
        appearance["font_family"] = string(source["font_family"])
    for value in appearance["font_sizes"].values():
        integer(value, 1)
    for value in appearance["colors"].values():
        if not isinstance(value, str) or len(value) != 7 or value[0] != "#" or any(c not in "0123456789abcdefABCDEF" for c in value[1:]):
            raise ConfigError("色は#RRGGBB形式です")
    overlay = appearance["overlay"]
    for key in ("top_height", "bottom_height"):
        integer(overlay[key], 0)
    if overlay["top_height"] + overlay["bottom_height"] >= 1024:
        raise ConfigError("帯高さ合計は1024未満です")
    number(overlay["opacity"], 0, 1)
    return Config(tuple(locations), videos, mapping, appearance)

def load_land(path=Path(__file__).with_name("japan_map.json")):
    with Path(path).open(encoding="utf-8") as stream:
        rings = json.load(stream)["rings"]
    land = tuple(tuple((number(lon, -180, 180), number(lat, -90, 90)) for lon, lat in ring) for ring in rings)
    if not land or any(len(ring) < 3 for ring in land):
        raise ConfigError("地図データが不正です")
    return land

def load_config(path):
    path = Path(path)
    try:
        with path.open(encoding="utf-8") as stream:
            config = validate(json.load(stream, object_pairs_hook=pairs,
                                        parse_constant=lambda s: (_ for _ in ()).throw(ConfigError(s))),
                              path.parent)
        return replace(config, land=load_land())
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ConfigError(str(exc)) from exc
