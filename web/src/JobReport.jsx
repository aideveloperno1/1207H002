import React, { useCallback, useMemo, useState } from "react";
import { HousingTable } from "./HousingPrices.jsx";
import FareRoutes, { FareRoutePicker } from "./FareRoutes.jsx";
import LocationMap from "./LocationMap.jsx";
import OriginMapEditor from "./OriginMapEditor.jsx";
import PostingBrief from "./PostingBrief.jsx";
import NearbyCare, { careLabels, useNearbyCare } from "./NearbyCare.jsx";

export const won = (n) =>
  n == null ? "미확인" : Number(n).toLocaleString("ko-KR") + "원";
export const date = (s) =>
  s?.replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3") || "미확인";
export const routeOf = (b) =>
  b.sections.transit.data?.routes?.[b.routeIndex || 0];
const dist = (n) => (n >= 1000 ? (n / 1000).toFixed(1) + "km" : n + "m");
const sources = {
  transit: "교통편",
  meals: "주변 가성비 식당",
  stays: "주변 숙박업소",
  housing: "주변 부동산",
};
const deals = { jeonse: "전세", monthly: "월세", sale: "매매" };
const when = (s) =>
  s
    ? new Date(s).toLocaleString("ko-KR", {
        timeZone: "Asia/Seoul",
        month: "long",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "";
export default function JobReport({
  body: b,
  api,
  onUpdate,
  readonly = false,
  actions,
}) {
  const [deal, setDeal] = useState("jeonse"),
    [layer, setLayer] = useState("transit"),
    [map, setMap] = useState(false);
  const [editor, setEditor] = useState(false),
    [message, setMessage] = useState(""),
    [changing, setChanging] = useState(false);
  const [selected, setSelected] = useState("");
  const care = useNearbyCare(b.destination, map && Object.hasOwn(careLabels, layer));
  const pin = useCallback((id) => {
    setSelected(id);
    document
      .getElementById("place-" + id)
      ?.scrollIntoView({ block: "nearest" });
  }, []);
  const route = routeOf(b),
    sections = b.sections,
    base = "reports/" + b.id;
  const [stayType, setStayType] = useState(null);
  const staysByType = useMemo(() => {
    const groups = new Map();
    // Report items arrive nearest first, including in saved snapshots.
    for (const place of sections.stays.data?.items || []) {
      const type = place.stayType || "기타 숙소";
      if (!groups.has(type)) groups.set(type, []);
      groups.get(type).push(place);
    }
    return groups;
  }, [sections.stays.data?.items]);
  const activeType = staysByType.has(stayType) ? stayType : staysByType.keys().next().value;
  const visibleStays = staysByType.get(activeType);
  async function change(path, method, values) {
    if (changing) return;
    setChanging(true);
    setMessage("");
    try {
      onUpdate(
        await api(base + path, method, { revision: b.revision, ...values }),
      );
      setEditor(false);
    } catch (e) {
      setMessage(e.message);
    } finally {
      setChanging(false);
    }
  }
  return (
    <article className="report">
      <header className="report-head">
        <div className="meta">
          {b.company} · {b.role}
        </div>
        <div className="report-title">
          <h1>{b.title}</h1>
          {b.url && <a className="button source-link" href={b.url} target="_blank" rel="noreferrer">
            {/^https?:\/\/(?:www\.)?work24\.go\.kr\//i.test(b.url) ? "고용24 공고 원문 보기" : "공고 원문 보기"} <span aria-hidden="true">↗</span>
          </a>}
        </div>
        <div className="report-date">
          접수 마감 · {b.deadlineLabel || (b.postingVersion || !b.end ? "원문 확인 필요" : date(b.end))}
          {b.checkedAt && <small> · 공고 확인 {when(b.checkedAt)}</small>}
        </div>
        {b.commuteMatch && <p>추천 당시 출발지에서 직선 {(b.commuteMatch.meters / 1000).toFixed(1)}km
          {" · "}{b.commuteMatch.minutes ? `대중교통 편도 ${b.commuteMatch.minutes}분` : "대중교통 시간 미확인"}</p>}
        {actions && <div className="report-actions">{actions}</div>}
      </header>
      <section className="report-section">
        <PostingBrief key={b.id} body={b} api={api} readonly={readonly} />
        <h4>전형 일정</h4>
        <p>{b.schedule}</p>
        {b.stages.map((s, i) => (
          <p key={i}>
            {s.name} · {s.start?.replace("T", " ") || "일시 미확인"}
          </p>
        ))}
        {!readonly && !b.remote && (
          <>
            <h4>교통·주변 정보 조회 위치</h4>
            {b.destination?.address && <p>{b.destination.address}</p>}
            <div className="pills">
              {b.places.map((p) => (
                <button
                  key={p.address}
                  aria-pressed={p.address === b.destination?.address}
                  disabled={changing}
                  onClick={() =>
                    change("/destination", "PATCH", {
                      point: {
                        name: p.name,
                        address: p.address,
                        lat: p.lat,
                        lng: p.lng,
                      },
                    })
                  }
                >
                  {p.confirmed ? "" : "지도 후보 · "}
                  {p.address}
                </button>
              ))}
              <button onClick={() => setEditor(!editor)}>
                {editor ? "선택 닫기" : "근무지 직접 선택"}
              </button>
            </div>
            {editor && (
              <OriginMapEditor
                label="근무지"
                onConfirm={(p) => change("/destination", "PATCH", { point: p })}
              />
            )}
          </>
        )}
      </section>
      {Object.entries(sources).map(([name, title]) => {
        const s = sections[name],
          data = s.data;
        return (
          <section key={name} className="report-section">
            <h2>{title}</h2>
            {s.status === "loading" && (
              <p role="status" className="loading-line">자료를 확인하고 있습니다…</p>
            )}
            {s.message && <p>{s.message}</p>}
            {s.status === "unavailable" && !readonly && (
              <button
                onClick={() =>
                  change("/sections/" + name + "/retry", "POST", {})
                }
              >
                이 항목 다시 조회
              </button>
            )}
            {s.status === "empty" && <p>조회 반경에서 확인된 곳이 없습니다.</p>}
            {name === "transit" && route && (
              <>
                <h3>
                  {route.minutes}분 · 예상 왕복 {won(route.roundTrip)}
                </h3>
                <small>편도 운임 × 2</small>
                {!readonly && (
                  <FareRoutePicker
                    routes={data.routes}
                    index={b.routeIndex}
                    onSelect={(i) =>
                      change("/options", "PATCH", { routeIndex: i })
                    }
                  />
                )}
                <FareRoutes route={route} />
              </>
            )}
            {name === "meals" && data && (
              <>
                <small>
                  반경 {dist(data.radius)} · 등록 메뉴 기준 {data.asOf}
                </small>
                {data.items.map((p) => (
                  <div className="result-row" id={"place-" + p.id} key={p.id}>
                    <b>{p.name}</b>
                    <span>
                      {p.cheapest.name} · {won(p.cheapest.price)}
                    </span>
                    <small>직선 {dist(p.distance)}</small>
                  </div>
                ))}
              </>
            )}
            {name === "stays" && (
              <>
                {b.destination && !readonly && (
                  <label>
                    조회 반경{" "}
                    <select
                      value={b.radius || 3000}
                      disabled={changing}
                      onChange={(e) =>
                        change("/options", "PATCH", {
                          radius: Number(e.target.value),
                        })
                      }
                    >
                      {[3000, 5000, 10000].map((n) => (
                        <option key={n} value={n}>
                          {dist(n)}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                {visibleStays && (
                  <>
                    <div className="pills" role="group" aria-label="숙박업소 유형">
                      {Array.from(staysByType, ([type, places]) => (
                        <button
                          key={type}
                          aria-pressed={activeType === type}
                          onClick={() => {
                            setStayType(type);
                            setLayer("stays");
                            setSelected("");
                          }}
                        >
                          {type} {places.length}곳
                        </button>
                      ))}
                    </div>
                    {visibleStays.map((p) => (
                      <div
                        className="result-row"
                        id={"place-" + p.id}
                        key={p.id}
                      >
                        <b>{p.name}</b>
                        <span>직선 {dist(p.distance)}</span>
                        {p.typeSource && <a href={p.typeSource} target="_blank" rel="noreferrer">숙소 유형 출처 ↗</a>}
                        <a
                          href={p.booking?.url || p.searchUrl}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {p.booking?.url
                            ? "예약 페이지"
                            : "숙소 검색하기"}{" "}
                          ↗
                        </a>
                      </div>
                    ))}
                  </>
                )}
              </>
            )}
            {name === "housing" && data && (
              <>
                <div className="pills">
                  {Object.entries(deals).map(([k, v]) => (
                    <button
                      key={k}
                      aria-pressed={deal === k}
                      onClick={() => setDeal(k)}
                    >
                      {v}
                    </button>
                  ))}
                </div>
                {data[deal]?.homes ? (
                  <HousingTable deal={deal} data={data[deal]} />
                ) : (
                  <p>{data[deal]?.error || "자료 미확인"}</p>
                )}
              </>
            )}
            {s.source && (
              <small className="at">
                {s.source} · {when(s.at)} 조회
              </small>
            )}
          </section>
        );
      })}
      <NearbyCare point={b.destination} care={care} />
      {b.destination && (
        <section className="report-section">
          <button onClick={() => setMap(!map)}>
            {map ? "지도 닫기" : "근무지 주변 지도 보기"}
          </button>
          {map && (
            <>
              <div className="pills">
                {["transit", "meals", "stays", ...Object.keys(careLabels)].map((k) => (
                  <button
                    key={k}
                    aria-pressed={layer === k}
                    onClick={() => setLayer(k)}
                  >
                    {sources[k] || careLabels[k]}
                  </button>
                ))}
              </div>
              <LocationMap
                destination={b.destination}
                facilities={care.groups?.[layer]?.items}
                origin={layer === "transit" ? b.originPoint : null}
                route={layer === "transit" ? route : null}
                restaurants={
                  layer === "meals" ? sections.meals.data?.items : undefined
                }
                lodgings={
                  layer === "stays" ? visibleStays : undefined
                }
                selected={selected}
                selectedLodging={selected}
                onRestaurant={pin}
                onLodging={pin}
              />
            </>
          )}
        </section>
      )}
      {message && <p role="alert">{message}</p>}
    </article>
  );
}
