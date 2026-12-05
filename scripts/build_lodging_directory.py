"""Build and atomically replace the public nationwide lodging directory."""
import argparse
import csv
import json
import os
import sqlite3
import tempfile
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

import httpx
from pyproj import Transformer

from scripts.build_goodprice import BOUNDS, identity
from app.meals import distance

DATA = Path(__file__).resolve().parents[1] / "data"
SOURCES = {"lodgings": "숙박업", "rural_homestays": "농어촌민박업",
           "tourist_accommodations": "관광숙박업", "tourist_pensions": "관광펜션업",
           "hanok_experience": "한옥체험업"}
BASE = "https://file.localdata.go.kr"
TRANSFORM = Transformer.from_crs(5175, 4326, always_xy=True)


def download(folder):
    with httpx.Client(timeout=90, follow_redirects=True) as client:
        for key in SOURCES:
            page = f"{BASE}/file/{key}/info"
            client.get(page, headers={"Referer": "https://www.data.go.kr/"}).raise_for_status()
            headers = {"Referer": page}
            client.get(BASE + "/file/validate/download-count", headers=headers).raise_for_status()
            with client.stream("GET", f"{BASE}/file/download/{key}/info", headers=headers) as response:
                response.raise_for_status()
                if "attachment" not in response.headers.get("content-disposition", ""):
                    raise ValueError(f"{key} 전국 파일을 받지 못했습니다.")
                with (folder / f"{key}.csv").open("wb") as file:
                    for chunk in response.iter_bytes():
                        file.write(chunk)


def coordinates(row):
    try:
        lng, lat = TRANSFORM.transform(float(row["좌표정보(X)"]), float(row["좌표정보(Y)"]))
    except (TypeError, ValueError):
        return None, None
    south, west, north, east = BOUNDS
    if south <= lat <= north and west <= lng <= east:
        return round(lat, 6), round(lng, 6)
    return None, None


def build(folder, db, prices):
    db.executescript("""
        CREATE TABLE places(id TEXT UNIQUE NOT NULL, name TEXT, address TEXT, category TEXT,
                            phone TEXT, lat REAL, lng REAL, rate_id TEXT);
        CREATE TABLE permits(source TEXT, authority TEXT, permit TEXT, place_id TEXT,
                             PRIMARY KEY(source,authority,permit)) WITHOUT ROWID;
        CREATE VIRTUAL TABLE area USING rtree(rowid,south,north,west,east);
        CREATE TABLE metadata(value TEXT);
    """)
    grouped = defaultdict(list)
    counts = {}
    regions = set()
    for key, category in SOURCES.items():
        stats = Counter()
        latest = ""
        path = folder / f"{key}.csv"
        with path.open("rb") as raw:
            first = raw.readline()
        try:
            first.decode("utf-8-sig")
            encoding = "utf-8-sig"
        except UnicodeDecodeError:
            encoding = "cp949"
        with path.open(encoding=encoding, newline="") as csvfile:
            for row in csv.DictReader(csvfile):
                stats["rows"] += 1
                latest = max(latest, row["데이터갱신시점"][:10])
                if row["영업상태코드"] != "01" or row["상세영업상태명"] not in {"정상","영업","영업중"}:
                    continue
                stats["active"] += 1
                name = row["사업장명"].strip()
                address = (row["도로명주소"].strip() or row["지번주소"].strip())
                authority, permit = row["개방자치단체코드"], row["관리번호"]
                if not all((authority, permit, name, address)):
                    stats["incomplete"] += 1
                    continue
                lat, lng = coordinates(row)
                uid = f"{key}/{authority}/{permit}"
                match = identity(name, address)
                if lat is None:
                    stats["unlocated"] += 1
                else:
                    regions.add(address.split()[0])
                # A shared building can have separately licensed rooms. Require full
                # premises/address agreement in addition to a very close coordinate.
                group_key = (match, "".join(address.split())) if match else (uid,)
                candidates = grouped[group_key]
                same = [entry for entry in candidates if lat is not None and entry["lat"] is not None
                        and distance(lat, lng, entry) <= 30 and key not in entry["sources"]]
                if len(same) == 1:
                    place = same[0]
                    place["sources"].add(key)
                    stats["merged"] += 1
                else:
                    phone = row["전화번호"].strip()
                    place = {"id":uid, "lat":lat, "lng":lng, "sources":{key}}
                    candidates.append(place)
                    db.execute("INSERT INTO places VALUES (?,?,?,?,?,?,?,NULL)",
                               (uid,name,address,row.get("업태구분명") or category,phone,lat,lng))
                db.execute("INSERT INTO permits VALUES (?,?,?,?)",(key,authority,permit,place["id"]))
        if not stats["active"] or not latest:
            raise ValueError(f"{category} 원본의 영업 상태·갱신일을 확인하세요.")
        counts[key] = {**stats, "latest":latest}
    # Recover a missing point only when the same complete road address maps
    # to one tight cluster of official coordinates in these nationwide files.
    addresses = defaultdict(list)
    for address,lat,lng in db.execute("SELECT address,lat,lng FROM places WHERE lat IS NOT NULL"):
        addresses["".join(address.split())].append({"lat":lat,"lng":lng})
    recovered = 0
    for uid,name,address in db.execute("SELECT id,name,address FROM places WHERE lat IS NULL").fetchall():
        locations = addresses.get("".join(address.split()), [])
        if not identity(name,address) or not locations:
            continue
        first = locations[0]
        if all(distance(first["lat"],first["lng"],pos)<=20 for pos in locations):
            db.execute("UPDATE places SET lat=?,lng=? WHERE id=?", (first["lat"],first["lng"],uid))
            recovered += 1
    db.execute("INSERT INTO area SELECT rowid,lat,lat,lng,lng FROM places WHERE lat IS NOT NULL")
    rates = defaultdict(list)
    for item in prices:
        rates[identity(item["name"],item["address"])].append(item)
    pairs = defaultdict(list)
    for uid,name,address,lat,lng in db.execute("SELECT id,name,address,lat,lng FROM places WHERE lat IS NOT NULL"):
        match = identity(name,address)
        hits = [item for item in rates.get(match, []) if match and distance(lat,lng,item)<=100]
        if len(hits)==1:
            pairs[hits[0]["id"]].append(uid)
    for rate_id, matches in pairs.items():
        if len(matches)==1:
            db.execute("UPDATE places SET rate_id=? WHERE id=?", (rate_id,matches[0]))
    meta = {"recovered":recovered, "sources":counts,"regions":sorted(regions),
            "places":db.execute("SELECT count(*) FROM places").fetchone()[0],
            "mapped":db.execute("SELECT count(*) FROM area").fetchone()[0]}
    db.execute("INSERT INTO metadata VALUES (?)",(json.dumps(meta,ensure_ascii=False),))
    return meta


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv-dir",type=Path,help="Use the five previously downloaded nationwide CSV files")
    args = parser.parse_args()
    prices = json.loads((DATA/"national_lodgings.json").read_text("utf-8"))["places"]
    with tempfile.TemporaryDirectory() as temp, tempfile.TemporaryDirectory(dir=DATA) as stage:
        folder = args.csv_dir or Path(temp)
        if args.csv_dir is None:
            download(folder)
        out = Path(stage)/"lodging_directory.sqlite"
        with closing(sqlite3.connect(out)) as db, db:
            meta = build(folder,db,prices)
            if len(meta["regions"]) < 16 or db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("전국 색인의 지역 범위와 무결성을 확인하세요.")
        os.replace(out, DATA/out.name)
        print(json.dumps(meta,ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
