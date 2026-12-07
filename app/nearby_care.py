"""Read public Seoul facilities near the selected workplace."""
import math
import sqlite3
from contextlib import closing
from pathlib import Path

from fastapi import APIRouter, Depends

from .accounts import local_action
from .errors import ApiError
from .meals import Nearby, distance

router = APIRouter(prefix="/api/care")
INDEX = Path(__file__).resolve().parents[1] / "data" / "seoul_care.sqlite"

@router.post("/nearby", dependencies=[Depends(local_action)])
def nearby(point: Nearby):
    span = math.degrees(point.radius / 6371000)
    lon_span = span / math.cos(math.radians(point.lat) + math.radians(span))
    try:
        with closing(sqlite3.connect(INDEX.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            groups = {r["kind"]: {"asOf": r["asOf"], "count": 0, "items": []}
                      for r in db.execute("SELECT kind,asOf FROM metadata")}
            candidates = db.execute("""SELECT * FROM places WHERE lat BETWEEN ? AND ? AND lng BETWEEN ? AND ?""",
                                    (point.lat-span, point.lat+span, point.lng-lon_span, point.lng+lon_span))
            closest = []
            for row in candidates:
                meters = distance(point.lat, point.lng, row)
                if meters <= point.radius:
                    closest.append((meters, row["id"], row))
            for meters, _, row in sorted(closest):
                group = groups[row["kind"]]
                group["count"] += 1
                if len(group["items"]) < 3:
                    group["items"].append({**dict(row), "distance": round(meters)})
    except sqlite3.Error as exc:
        raise ApiError(503, "CARE_INDEX", "시설 자료를 불러오지 못했습니다.") from exc
    return groups
