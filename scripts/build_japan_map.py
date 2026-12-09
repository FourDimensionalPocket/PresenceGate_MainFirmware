"""Build presence_gate/japan_map.json from Natural Earth ne_50m_admin_0_countries.geojson (public domain).

Usage: python -I scripts/build_japan_map.py ne_50m_admin_0_countries.geojson presence_gate/japan_map.json
Okinawa and southern islands below SOUTH are excluded (D-075).
"""
import json
import sys

SOUTH = 30.9
TOLERANCE = 0.02

def simplify(points, tolerance):
    if len(points) < 3:
        return points
    (x1, y1), (x2, y2) = points[0], points[-1]
    dx, dy = x2 - x1, y2 - y1
    length = (dx * dx + dy * dy) ** .5
    def distance(p):
        if not length:
            return ((p[0] - x1) ** 2 + (p[1] - y1) ** 2) ** .5
        return abs(dy * p[0] - dx * p[1] + x2 * y1 - y2 * x1) / length
    index, farthest = max(((i, distance(p)) for i, p in enumerate(points[1:-1], 1)), key=lambda item: item[1])
    if farthest <= tolerance:
        return [points[0], points[-1]]
    return simplify(points[:index + 1], tolerance)[:-1] + simplify(points[index:], tolerance)

def main(source, target):
    features = json.load(open(source, encoding="utf-8"))["features"]
    japan = next(f for f in features if f["properties"]["ADM0_A3"] == "JPN")
    geometry = japan["geometry"]
    polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    rings = []
    for polygon in polygons:
        outer = polygon[0]
        if min(lat for _, lat in outer) < SOUTH:
            continue
        # Split the closed ring so its endpoints are not the same point.
        half = len(outer) // 2
        ring = simplify(outer[:half + 1], TOLERANCE)[:-1] + simplify(outer[half:], TOLERANCE)[:-1]
        if len(ring) >= 3:
            rings.append([[round(lon, 3), round(lat, 3)] for lon, lat in ring])
    rings.sort(key=len, reverse=True)
    with open(target, "w", encoding="utf-8") as stream:
        json.dump({"source": "Natural Earth 1:50m Admin 0 Countries v5.1.2 (public domain)",
                   "rings": rings}, stream, separators=(",", ":"))
        stream.write("\n")
    print(f"{len(rings)} rings, {sum(map(len, rings))} points")

if __name__ == "__main__":
    main(*sys.argv[1:])
