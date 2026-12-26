"""Built-in Pitwall routes for the optional standalone iRacing SDK bridge.

The SimHub plugin additionally maintains the user's local .ibt/.shtl index.
Match the same rotation, rounding and four-chunk wire format for the offline layer.
"""
from functools import lru_cache
import gzip
import json
import os
import zlib
from pathlib import Path

CATALOG = Path(__file__).resolve().parents[1] / "assets/iracing/pitwall-iracing.json.gz"
EMPTY = (0, b"")


def _read(path):
    """Bound both the archive and its expansion. Ignore incomplete local files."""
    try:
        if path.stat().st_size > 4 * 1024 * 1024:
            return {}
        with gzip.open(path, "rb") as stream:
            raw = stream.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            return {}
        rows = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(rows, list):
            return {}
        result = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            number, xy = row.get("id"), row.get("points")
            if (type(number) is not int or not 1 <= number <= 9999999 or
                    not isinstance(xy, list) or len(xy) != 512 or
                    any(type(v) is not int or not 0 <= v <= 12000 for v in xy) or
                    min(xy[::2]) or min(xy[1::2]) or not max(xy[::2]) or
                    not max(xy[1::2]) or max(xy) != 12000):
                continue
            fields = [row.get(k) for k in ("path", "name", "venue")]
            if any(not isinstance(v, str) or not v.strip() for v in fields):
                continue
            fields.append(row.get("layout") or "")
            if any(not isinstance(v, str) or len(v) > 200 or "|" in v or
                   any(ord(c) < 32 for c in v) for v in fields):
                continue
            result.setdefault(number, xy)
            if len(result) > 2000:
                return {}
        return result
    except (OSError, TypeError, ValueError, EOFError, RecursionError, zlib.error):
        return {}


@lru_cache(maxsize=1)
def catalog():
    # The standalone bridge reads extras once on startup. The SimHub plugin
    # additionally hot-reloads this file and the .ibt / .shtl sources.
    data = _read(CATALOG)
    profile = os.environ.get("LOCALAPPDATA")
    if profile:
        for key, route in _read(Path(profile) / "Pitwall" / "extra-circuits.json.gz").items():
            data.setdefault(key, route)
    return data


@lru_cache(maxsize=12)
def packets(track_id):
    xy = catalog().get(track_id)
    if (not isinstance(xy, list) or len(xy) != 512 or
            any(type(v) is not int or not 0 <= v <= 12000 for v in xy)):
        return EMPTY
    w, h = max(xy[::2]), max(xy[1::2])
    if not (w and h and max(w, h) == 12000):
        return EMPTY
    rotate = h > w * 1.05
    width, height = (h, w) if rotate else (w, h)
    scale = min(1000 / width, 628 / height)
    points = []
    for x, y in zip(xy[::2], xy[1::2]):
        u, v = (y, w-x) if rotate else (x, y)
        points.append(f"{round(500+scale*(u-width*.5))},{round(314+scale*(v-height*.5))}")
    lines = [f"MAP1|{track_id}|256|{i}|" + ";".join(points[i:i+64]) for i in range(0, 256, 64)]
    return track_id, ("\n".join(lines)+"\n").encode("ascii")


def map_for_frame(packet):
    fields = packet.split(b"|", 2)
    if len(fields) != 3 or not fields[0].startswith((b"RACE", b"REPLAY")):
        return EMPTY
    number, colon, label = fields[1].partition(b":")
    # The unlabelled 523 code selects the original board-resident Spa map.
    if not colon or not label or not number.isdigit() or len(number) > 10:
        return EMPTY
    return packets(int(number))
