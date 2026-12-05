"""Route to the exact map pins selected for this report."""

import asyncio
import os
import httpx

from .transit import route_response


async def routes(origin, places):
    if not origin or not places:
        return {}
    key = os.getenv("TMAP_APP_KEY")
    if not key:
        return {
            p["address"]: {"status": "TMAP 연결 설정이 필요합니다."} for p in places
        }
    gate = asyncio.Semaphore(3)
    async with httpx.AsyncClient(timeout=12) as client:

        async def one(p):
            try:
                async with gate:
                    answer = await client.post(
                        "https://apis.openapi.sk.com/transit/routes",
                        headers={"appKey": key},
                        json={
                            "startX": str(origin["lng"]),
                            "startY": str(origin["lat"]),
                            "endX": str(p["lng"]),
                            "endY": str(p["lat"]),
                            "count": 5,
                            "lang": 0,
                            "format": "json",
                        },
                    )
                value = route_response(answer, compare=True)
            except (httpx.HTTPError, KeyError, ValueError, TypeError):
                value = {"status": "대중교통 경로 조회 실패"}
            return p["address"], value

        return dict(await asyncio.gather(*(one(p) for p in places)))
