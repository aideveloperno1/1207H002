from contextlib import closing
import sqlite3

import pytest

from app import nearby_care
from app.errors import ApiError
from app.meals import Nearby, distance


@pytest.mark.parametrize("lat,lng", [
    (37.5663, 126.9779), (37.5795, 126.8923), (37.478, 126.867), (35.115, 129.04),
])
@pytest.mark.parametrize("radius", [1000, 3000])
def test_nearby_matches_full_directory(lat, lng, radius):
    result = nearby_care.nearby(Nearby(lat=lat, lng=lng, radius=radius))
    assert set(result) == {"daycare", "kindergarten"}
    with closing(sqlite3.connect(nearby_care.INDEX)) as db:
        db.row_factory = sqlite3.Row
        for kind, group in result.items():
            rows = db.execute("SELECT * FROM places WHERE kind=?", (kind,))
            expected = sorted((distance(lat, lng, row), row["id"]) for row in rows)
            hits = [(meters, key) for meters, key in expected if meters <= radius]
            assert group["asOf"]
            assert group["count"] == len(hits)
            assert [(p["distance"], p["id"]) for p in group["items"]] == [(round(m), k) for m, k in hits[:3]]


def test_missing_directory_is_an_error(tmp_path, monkeypatch):
    missing = tmp_path / "missing.sqlite"
    monkeypatch.setattr(nearby_care, "INDEX", missing)
    with pytest.raises(ApiError) as exc:
        nearby_care.nearby(Nearby(lat=37.5663, lng=126.9779))
    assert exc.value.status == 503
    assert not missing.exists()
