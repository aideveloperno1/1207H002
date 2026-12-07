import React, { useEffect, useRef, useState } from "react";
import { fetchJson } from "./api.js";

export const careLabels = { daycare: "어린이집", kindergarten: "유치원" };
const sources = {
  daycare: ["서울 열린데이터광장", "https://data.seoul.go.kr/dataList/OA-20300/S/1/datasetView.do"],
  kindergarten: ["유치원알리미", "https://e-childschoolinfo.moe.go.kr/openData.do"],
};

export function useNearbyCare(point, mapRequested) {
  const ref = useRef(null);
  const [visible, setVisible] = useState(false);
  const [radius, setRadius] = useState(1000);
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState(null);
  const lat = point?.lat, lng = point?.lng;
  const located = Number.isFinite(lat) && Number.isFinite(lng);
  const key = [lat, lng, radius, attempt].join("/");
  const enabled = located && (visible || mapRequested);
  useEffect(() => {
    if (!ref.current || !("IntersectionObserver" in window)) {
      setVisible(true);
      return;
    }
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        setVisible(true);
        observer.disconnect();
      }
    }, { rootMargin: "100px" });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    fetchJson("care/nearby", { lat, lng, radius }, controller.signal)
      .then(groups => { if (!controller.signal.aborted) setResult({ key, groups }); })
      .catch(() => { if (!controller.signal.aborted) setResult({ key, error: true }); });
    return () => controller.abort();
  }, [enabled, lat, lng, radius, key]);
  return { ref, radius, setRadius, located, retry: () => setAttempt(n => n + 1),
    ...(result?.key === key ? result : {}) };
}

export default function NearbyCare({ point, care }) {
  const { radius, groups, located } = care;
  const outside = /^(?:부산|인천|경기|강원|충청|경상|전라|대구|대전|광주|울산|세종|제주|전북|전남|충북|충남|경북|경남)/.test(point?.address || "");
  return <section ref={care.ref} className="report-section care-section" aria-label="근무지 주변 어린이집과 유치원">
    <div className="care-heading"><h2>주변 어린이집 · 유치원</h2>
      {located && <div className="pills" role="group" aria-label="시설 조회 반경">
        {[1000, 3000].map(m => <button key={m} aria-pressed={radius === m}
          onClick={() => care.setRadius(m)}>{m / 1000}km</button>)}
      </div>}
    </div>
    <small>서울 소재 시설 · 근무지 기준 직선거리</small>
    {!located ? <p>근무지 위치가 정해지면 주변 시설을 볼 수 있습니다.</p> :
      care.error ? <p role="alert">시설 자료를 불러오지 못했습니다. <button onClick={care.retry}>다시 조회</button></p> :
      !groups ? <p role="status">주변 시설을 확인하고 있습니다.</p> :
      Object.entries(careLabels).map(([kind, label]) => {
        const { items, count, asOf } = groups[kind];
        return <div key={kind} className="care-group">
          <h3>{label} <small>{count}곳</small></h3>
          {count > 3 && <small>가까운 3곳</small>}
          {items.length === 0 && <p>{outside ? "서울 외 지역은 아직 제공하지 않습니다. 이 반경에 수록된 서울 시설도 없습니다." : "이 반경에 수록된 서울 시설이 없습니다."}</p>}
          {items.map(p => <details key={p.id}>
            <summary><strong>{p.name}</strong> · {p.type} · {p.distance.toLocaleString("ko-KR")}m</summary>
            <p>{p.address}</p>
            {p.phone && <p>전화 {p.phone}</p>}
            {p.bus && <p>통학차량 {p.bus}</p>}
            {p.website && <p><a href={p.website} target="_blank" rel="noreferrer">시설 홈페이지 ↗</a></p>}
            <small>{kind === "daycare" ? "자료 기준일" : "공시"} {p.asOf}</small>
          </details>)}
          <small className="at"><a href={sources[kind][1]} target="_blank" rel="noreferrer">{sources[kind][0]}</a> · {kind === "daycare" ? "최신 기준일 " : ""}{asOf}</small>
        </div>;
      })}
  </section>;
}
