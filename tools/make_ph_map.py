"""Build app/assets/maps/philippines.mbtiles from Natural Earth GeoJSON files."""
import io, json, math, sqlite3, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

src, out = Path(sys.argv[1]), Path(sys.argv[2])


def merc(lon, lat):
    lat = max(-85.0, min(85.0, lat))
    return ((lon + 180) / 360,
            (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2)


def load(name):
    return json.loads((src / f"ne_10m_{name}.geojson").read_text())["features"]


def rings(features):
    result = []
    for f in features:
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for poly in polys:
            pts = [merc(*c[:2]) for c in poly[0]]
            xs, ys = zip(*pts)
            result.append((min(xs), min(ys), max(xs), max(ys), pts))
    return result


land = rings(load("admin_0_countries") + load("minor_islands"))
provinces = rings([f for f in load("admin_1_states_provinces")
                   if f["properties"].get("adm0_a3") == "PHL"])
cities = [(merc(*f["geometry"]["coordinates"]), f["properties"]["name"],
           f["properties"]["scalerank"])
          for f in load("populated_places_simple")
          if f["properties"].get("adm0_a3") == "PHL"]
font = ImageFont.load_default(size=13)

out.unlink(missing_ok=True)
db = sqlite3.connect(out)
db.executescript("""
CREATE TABLE metadata(name TEXT, value TEXT);
CREATE TABLE tiles(zoom_level INT, tile_column INT, tile_row INT, tile_data BLOB);
CREATE UNIQUE INDEX tile_index ON tiles(zoom_level, tile_column, tile_row);
""")
db.executemany("INSERT INTO metadata VALUES(?,?)", [
    ("name", "Philippines overview"), ("format", "png"),
    ("minzoom", "4"), ("maxzoom", "10"), ("attribution", "Natural Earth")])

for z in range(4, 11):
    n = 2 ** z
    west, east, south, north = (95, 150, -10, 35) if z <= 6 else (114, 129, 3, 22)
    x0, y0 = merc(west, north)
    x1, y1 = merc(east, south)
    for x in range(int(x0 * n), int(x1 * n) + 1):
        for y in range(int(y0 * n), int(y1 * n) + 1):
            img = Image.new("RGB", (256, 256), (170, 208, 230))
            draw = ImageDraw.Draw(img)

            def px(p):
                return ((p[0] * n - x) * 256, (p[1] * n - y) * 256)

            def visible(r):
                return (r[2] * n >= x and r[0] * n <= x + 1
                        and r[3] * n >= y and r[1] * n <= y + 1)

            for r in filter(visible, land):
                draw.polygon([px(p) for p in r[4]], fill=(240, 236, 220),
                             outline=(90, 120, 130))
            if z >= 7:
                for r in filter(visible, provinces):
                    draw.line([px(p) for p in r[4]], fill=(180, 165, 140))
            for pos, name, rank in cities:
                cx, cy = px(pos)
                if rank <= z - 2 and -200 < cx < 260 and -20 < cy < 276:
                    draw.ellipse((cx - 3, cy - 3, cx + 3, cy + 3), fill=(60, 60, 60))
                    draw.text((cx + 6, cy - 8), name, font=font, fill=(30, 30, 30))
            buf = io.BytesIO()
            img.quantize(32).save(buf, "PNG", optimize=True)
            db.execute("INSERT INTO tiles VALUES(?,?,?,?)",
                       (z, x, n - 1 - y, buf.getvalue()))
    db.commit()
db.close()