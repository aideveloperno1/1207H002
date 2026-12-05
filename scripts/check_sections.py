"""Verify the four real providers at a public test address without assigning it to a posting."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import matching, reports
from app.config import configure


async def main():
    configure()
    start, finish = await asyncio.gather(
        matching.point_for("서울 중구 세종대로 110"),
        matching.point_for("서울 마포구 성암로 189"),
    )
    if not start or not finish:
        raise RuntimeError("검증 지점의 지도 좌표를 확인하지 못했습니다.")
    body = {"destination": finish, "originPoint": start}

    async def check(name):
        try:
            part = await asyncio.wait_for(reports.section_data(body, name), timeout=85)
            data = part.get("data", {})
            if name == "housing":
                result = {
                    k: sum(g["count"] for h in v.get("homes", []) for g in h["groups"])
                    for k, v in data.items()
                }
            elif name == "transit":
                result = {
                    "routes": len(data.get("routes", [])),
                    "minutes": data.get("minutes"),
                    "roundTrip": data.get("roundTrip"),
                }
            else:
                result = {"items": len(data.get("items", []))}
            print(name, part["status"], result, part.get("message", ""), flush=True)
        except Exception as exc:
            print(name, "unavailable", type(exc).__name__, flush=True)

    await asyncio.gather(*(check(n) for n in reports.SECTIONS))


if __name__ == "__main__":
    asyncio.run(main())
