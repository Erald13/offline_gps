"""usage: make_road_map.py input.osm.pbf output.mbtiles south,west,north,east [maxzoom]"""
import io, math, sqlite3, sys
from collections import defaultdict
from pathlib import Path
import osmium
from PIL import Image, ImageDraw, ImageFont

SIZE = 512
ZOOMS = range(11, (int(sys.argv[4]) if len(sys.argv) > 4 else 16) + 1)
src, out = sys.argv[1], Path(sys.argv[2])
south, west, north, east = map(float, sys.argv[3].split(","))
if not (south < north and west < east) or (north - south) * (east - west) > 4:
    sys.exit("Use south,west,north,east covering at most 4 square degrees")

MAJOR = {"motorway": (245, 140, 70), "trunk": (250, 165, 80),
         "primary": (252, 195, 90), "secondary": (250, 225, 120),
         "tertiary": (255, 255, 255)}
PATHS = {"footway", "path", "steps", "cycleway", "pedestrian", "track"}


def merc(lon, lat):
    return ((lon + 180) / 360,
            (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2)


class Roads(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.ways = []

    def way(self, w):
        kind = w.tags.get("highway")
        if not kind or kind in ("proposed", "construction"):
            return
        ll = [(n.lon, n.lat) for n in w.nodes if n.location.valid()]
        if len(ll) < 2:
            return
        lons, lats = zip(*ll)
        if max(lons) < west or min(lons) > east or max(lats) < south or min(lats) > north:
            return
        self.ways.append((kind.removesuffix("_link"), w.tags.get("name"),
                          [merc(*p) for p in ll]))


roads = Roads()
roads.apply_file(src, locations=True)
if not roads.ways:
    sys.exit("No roads found in that area")
order = list(MAJOR)[::-1]  # bigger roads are drawn last, on top
roads.ways.sort(key=lambda w: order.index(w[0]) + 1 if w[0] in order else 0)

out.parent.mkdir(parents=True, exist_ok=True)
out.unlink(missing_ok=True)
db = sqlite3.connect(out)
db.executescript("""
CREATE TABLE metadata(name TEXT, value TEXT);
CREATE TABLE tiles(zoom_level INT, tile_column INT, tile_row INT, tile_data BLOB);
CREATE UNIQUE INDEX tile_index ON tiles(zoom_level, tile_column, tile_row);
""")
db.executemany("INSERT INTO metadata VALUES(?,?)", [
    ("name", "Roads"), ("format", "png"), ("minzoom", str(ZOOMS[0])),
    ("maxzoom", str(ZOOMS[-1])), ("attribution", "© OpenStreetMap contributors")])
font = ImageFont.load_default(size=18)

for z in ZOOMS:
    n = 2 ** z
    buckets = defaultdict(list)
    for way in roads.ways:
        if z < 13 and way[0] not in MAJOR:
            continue
        xs, ys = zip(*way[2])
        for x in range(int(min(xs) * n - 0.05), int(max(xs) * n + 0.05) + 1):
            for y in range(int(min(ys) * n - 0.05), int(max(ys) * n + 0.05) + 1):
                buckets[x, y].append(way)
    (x0, y0), (x1, y1) = merc(west, north), merc(east, south)
    for x in range(int(x0 * n), int(x1 * n) + 1):
        for y in range(int(y0 * n), int(y1 * n) + 1):
            img = Image.new("RGB", (SIZE, SIZE), (232, 229, 220))
            draw = ImageDraw.Draw(img)
            labels = []
            for kind, name, pts in buckets.get((x, y), []):
                line = [((a * n - x) * SIZE, (b * n - y) * SIZE) for a, b in pts]
                width = max(1, (z - 10) * (2 if kind in MAJOR else 1))
                if kind in PATHS:
                    draw.line(line, fill=(150, 110, 90), width=1)
                else:
                    color = MAJOR.get(kind, (255, 255, 255))
                    draw.line(line, fill=(135, 130, 120), width=width + 2, joint="curve")
                    draw.line(line, fill=color, width=width, joint="curve")
                if name and z >= 15:
                    labels.append((line[len(line) // 2], name))
            for pos, name in labels:
                draw.text(pos, name, font=font, anchor="mm", fill=(40, 40, 40),
                          stroke_width=2, stroke_fill=(255, 255, 255))
            buf = io.BytesIO()
            img.quantize(64).save(buf, "PNG")
            db.execute("INSERT INTO tiles VALUES(?,?,?,?)",
                       (z, x, n - 1 - y, buf.getvalue()))
    db.commit()
    print("zoom", z, "done", flush=True)
db.close()
print(f"{out.stat().st_size / 1e6:.1f} MB")