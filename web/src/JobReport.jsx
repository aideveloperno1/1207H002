import React, { useCallback, useState } from "react";
import { HousingTable } from "./HousingPrices.jsx";
import FareRoutes, { FareRoutePicker } from "./FareRoutes.jsx";
import LocationMap from "./LocationMap.jsx";
import OriginMapEditor from "./OriginMapEditor.jsx";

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
function List({ title, rows }) {
  return (
    rows?.length > 0 && (
      <div>
        <h4>{title}</h4>
        <ul>
          {rows.map((x, i) => (
            <li key={i}>{x}</li>
          ))}
        </ul>
      </div>
    )
  );
}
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
  const pin = useCallback((id) => {
    setSelected(id);
    document
      .getElementById("place-" + id)
      ?.scrollIntoView({ block: "nearest" });
  }, []);
  const route = routeOf(b),
    sections = b.sections,
    base = "reports/" + b.id;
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
        <h1>{b.title}</h1>
        <div className="report-date">
          {b.deadlineLabel ? "접수 마감 · " + b.deadlineLabel : `접수 ${date(b.start)} ~ ${date(b.end)}`}
          {b.checkedAt && <small> · 공고 확인 {when(b.checkedAt)}</small>}
        </div>
        {b.intro && <p className="intro">{b.intro}</p>}
        <a
          className="source-link"
          href={b.url}
          target="_blank"
          rel="noreferrer"
        >
          공고 원문 보기 ↗
        </a>
        {actions && <div className="report-actions">{actions}</div>}
      </header>
      <section className="report-section">
        <h2>공고 주요 내용</h2>
        <List title="담당 업무" rows={b.duties} />
        <List title="근무 조건" rows={b.conditions} />
        <List title="지원 자격" rows={b.requirements} />
        <List title="우대 사항" rows={b.preferred} />
        <List title="제출 서류" rows={b.documents} />
        {b.method && (
          <p>
            <b>지원 방법</b> {b.method}
          </p>
        )}
        <h4>전형 일정</h4>
        <p>{b.schedule}</p>
        {b.stages.map((s, i) => (
          <p key={i}>
            {s.name} · {s.start?.replace("T", " ") || "일시 미확인"}
          </p>
        ))}
        <h4>근무지</h4>
        <p>
          {b.remote
            ? "원격 근무"
            : b.destination?.address || b.workplace ||
              b.regions.join(" · ") ||
              "상세 주소 미확인"}
        </p>
        {b.remotePossible && <p>재택근무 가능</p>}
        {!readonly && !b.remote && (
          <>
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
              <p role="status">자료를 확인하고 있습니다…</p>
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
                {data &&
                  [...new Set(data.items.map((p) => p.stayType))].map(
                    (type) => (
                      <div key={type}>
                        <h4>{type}</h4>
                        {data.items
                          .filter((p) => p.stayType === type)
                          .map((p) => (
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
                      </div>
                    ),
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
      {b.destination && (
        <section className="report-section">
          <button onClick={() => setMap(!map)}>
            {map ? "지도 닫기" : "근무지 주변 지도 보기"}
          </button>
          {map && (
            <>
              <div className="pills">
                {["transit", "meals", "stays"].map((k) => (
                  <button
                    key={k}
                    aria-pressed={layer === k}
                    onClick={() => setLayer(k)}
                  >
                    {sources[k]}
                  </button>
                ))}
              </div>
              <LocationMap
                destination={b.destination}
                origin={layer === "transit" ? b.originPoint : null}
                route={layer === "transit" ? route : null}
                restaurants={
                  layer === "meals" ? sections.meals.data?.items : undefined
                }
                lodgings={
                  layer === "stays" ? sections.stays.data?.items : undefined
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
