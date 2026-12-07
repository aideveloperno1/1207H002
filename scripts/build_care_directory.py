"""Build the Seoul facility index from two official CSV exports."""
import argparse
import csv
from collections import Counter
from contextlib import closing
from datetime import date
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

OUTPUT = Path(__file__).resolve().parents[1] / "data" / "seoul_care.sqlite"
DAY = ("어린이집코드", "어린이집명", "어린이집유형", "상세주소", "시설 위도(좌표값)", "시설 경도(좌표값)",
       "전화번호", "홈페이지주소", "운영현황", "폐지일자", "휴지시작일자", "휴지종료일자", "데이터기준일자", "통학차량운영여부", "시군구명")
KINDER = ("교육청명", "유치원명", "설립유형", "주소", "위도", "경도", "전화번호", "홈페이지")

def iso(value):
    return date.fromisoformat(value.strip()).isoformat() if value.strip() else ""

def safe_site(value):
    value = value.strip()
    if not value or any(ch.isspace() for ch in value):
        return ""
    if value.startswith("www."):
        value = "https://" + value
    url = urlsplit(value)
    return value if url.scheme in {"http", "https"} and url.hostname and not url.username else ""

def extract(path, kind, disclosure):
    day = kind == "daycare"
    fields = DAY if day else KINDER
    records, districts, counts = [], set(), Counter()
    with path.open(encoding="cp949" if day else "utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not set(fields).issubset(reader.fieldnames or []):
            raise ValueError(f"{kind}: official CSV columns missing")
        for row in reader:
            values = [row[k].strip() for k in fields]
            code, name, category, address, lat, lng, phone, site = values[:8]
            if day:
                status, closed, start, end, asof, bus, district = values[8:]
                if status not in {"정상", "재개"}:
                    counts["inactive"] += 1
                    continue
                asof = iso(asof)
                if not asof or not code:
                    raise ValueError("missing daycare date or code")
                if (closed and iso(closed) <= asof) or (start and iso(start) <= asof and (not end or asof <= iso(end))):
                    counts["inactive"] += 1
                    continue
                bus = bus if bus in {"운영", "미운영"} else ""
            else:
                if "서울" not in code:
                    raise ValueError("expected Seoul disclosure")
                code = sha256((name + "|" + address).encode()).hexdigest()[:20]
                bus, asof = "", disclosure
                district = next((w for w in address.split()[:3] if w.endswith("구")), "")
            try:
                lat, lng = float(lat), float(lng)
            except ValueError:
                lat = lng = 0
            if not (37.40 < lat < 37.71 and 126.70 < lng < 127.21) or (lat, lng) == (37.566470, 126.977963):
                counts["unverified_coordinates"] += 1
                continue
            if not name or not address:
                raise ValueError("missing facility name or address")
            if district:
                districts.add(district)
            records.append((kind + "-" + code, kind, name, category, address, lat, lng,
                            phone, safe_site(site), bus, asof))
    if len(districts) < 25 or len(records) < (3000 if day else 600):
        raise ValueError(f"incomplete Seoul {kind} export")
    print(kind, "mapped", len(records), dict(counts))
    return records

def build(daycare, kindergarten, disclosure, output):
    rows = extract(daycare, "daycare", disclosure) + extract(kindergarten, "kindergarten", disclosure)
    if output.exists():
        with closing(sqlite3.connect(output.resolve().as_uri() + "?mode=ro", uri=True)) as old:
            counts = Counter(r[1] for r in rows)
            for kind, old_count in old.execute("SELECT kind,count(*) FROM places GROUP BY kind"):
                if counts[kind] < old_count * .9:
                    raise ValueError(f"{kind}: more than 10% decrease; review export")
    with NamedTemporaryFile(dir=output.parent, delete=False) as file:
        temp = Path(file.name)
    try:
        with closing(sqlite3.connect(temp)) as db, db:
            db.execute("""CREATE TABLE places(id TEXT PRIMARY KEY,kind TEXT,name TEXT,type TEXT,address TEXT,
                lat REAL,lng REAL,phone TEXT,website TEXT,bus TEXT,asOf TEXT)""")
            db.executemany("INSERT INTO places VALUES(?,?,?,?,?,?,?,?,?,?,?)", sorted(rows))
            db.execute("CREATE INDEX coords ON places(lat,lng)")
            db.execute("CREATE TABLE metadata(kind TEXT PRIMARY KEY, asOf TEXT)")
            db.execute("INSERT INTO metadata SELECT kind,max(asOf) FROM places GROUP BY kind")
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("invalid index")
        os.replace(temp, output)
    finally:
        temp.unlink(missing_ok=True)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--daycare", type=Path, required=True)
    parser.add_argument("--kindergarten", type=Path, required=True)
    parser.add_argument("--disclosure", required=True, help="유치원 공시차수, 예: 2026년 2차")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    build(args.daycare, args.kindergarten, args.disclosure, args.output)
