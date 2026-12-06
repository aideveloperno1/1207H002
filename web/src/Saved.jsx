import React, { useEffect, useState } from "react";
import JobReport, { date, routeOf, won } from "./JobReport.jsx";
const loading = (b) =>
  Object.values(b.sections).some((s) => s.status === "loading");
function HomePrice({ body, home, area }) {
  const h = body.sections.housing.data?.jeonse;
  const ref = h?.homes?.find((r) => r.home === home);
  const g = ref?.groups.find((g) => g.area === area);
  return g ? (
    <>
      {(g.middle >= 10000 ? Math.floor(g.middle / 10000) + "억 " : "") +
        (g.middle % 10000
          ? (g.middle % 10000).toLocaleString() + "만"
          : "")}{" "}
      원 · {g.count}건
      <small>
        {h.region} · {h.fromMonth}~{h.toMonth}
      </small>
    </>
  ) : ref && !ref.unavailable ? (
    "거래 없음"
  ) : (
    "미확인"
  );
}
function Comparison({ items }) {
  const [home, setHome] = useState("apartment"),
    [area, setArea] = useState(1);
  const rows = [
    ["직무", (b) => b.role],
    ["담당 업무", (b) => b.duties.slice(0, 2).join(" · ") || "미확인"],
    ["마감일", (b) => b.deadlineLabel || date(b.end)],
    ["전형 일정", (b) => b.schedule],
    ["조회 근무지", (b) => b.destination?.address || b.workplace || "미확인"],
    [
      "편도 통근",
      (b) =>
        routeOf(b)
          ? routeOf(b).minutes +
            "분 · 환승 " +
            (routeOf(b).transfers ?? "미확인") +
            "회"
          : "미확인",
    ],
    ["예상 왕복 교통비", (b) => won(routeOf(b)?.roundTrip)],
    [
      "가장 저렴한 식사",
      (b) => {
        const p = b.sections.meals.data?.items[0];
        return p ? p.cheapest.name + " · " + won(p.cheapest.price) : "미확인";
      },
    ],
    [
      "가까운 숙소",
      (b) => {
        const p = b.sections.stays.data?.items[0];
        return p
          ? p.name + " · " + p.stayType + " · " + p.distance + "m"
          : "미확인";
      },
    ],
    ["전세 중앙값", (b) => <HomePrice body={b} home={home} area={area} />],
    ["보고서 작성일", (b) => b.createdAt.slice(0, 10)],
  ];
  return (
    <>
      <h2>저장한 공고 비교</h2>
      {new Set(items.map((b) => b.originVersion)).size > 1 && (
        <p>서로 다른 출발지를 기준으로 조회한 보고서입니다.</p>
      )}
      <div className="pills">
        <label>
          주택 유형{" "}
          <select value={home} onChange={(e) => setHome(e.target.value)}>
            {Object.entries({
              apartment: "아파트",
              officetel: "오피스텔",
              villa: "연립·다세대",
              house: "단독·다가구",
            }).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label>
          면적{" "}
          <select value={area} onChange={(e) => setArea(+e.target.value)}>
            {["30㎡ 미만", "30~60㎡ 미만", "60~85㎡ 미만", "85㎡ 이상"].map(
              (v, i) => (
                <option key={i} value={i}>
                  {v}
                </option>
              ),
            )}
          </select>
        </label>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>항목</th>
              {items.map((b) => (
                <th key={b.id}>
                  {b.company}
                  <small>{b.title}</small>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(([title, f]) => (
              <tr key={title}>
                <th>{title}</th>
                {items.map((b) => (
                  <td key={b.id}>{f(b)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
export default function Saved({ api }) {
  const [list, setList] = useState([]),
    [selected, setSelected] = useState([]),
    [body, setBody] = useState(null),
    [items, setItems] = useState(null),
    [error, setError] = useState("");
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let active = true;
    api("saved")
      .then((r) => {
        if (active) setList(r.items);
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [api, tick]);
  useEffect(() => {
    if (!((body && loading(body)) || items?.some(loading))) return;
    let active = true;
    const timer = setTimeout(async () => {
      try {
        if (body) {
          const next = await api("saved/" + body.savedId);
          if (active) setBody(next);
        } else {
          const next = await api("saved/compare", "POST", {
            ids: items.map((b) => b.savedId),
          });
          if (active) setItems(next.items);
        }
      } catch (e) {
        if (active) setError(e.message);
      }
    }, 1500);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [body, items, api]);
  async function act(fn) {
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(e.message);
    }
  }
  const kstDay = new Date().toLocaleDateString("sv-SE", {
    timeZone: "Asia/Seoul",
  });
  return (
    <main className="page">
      <a className="back" href="#home">
        ← 추천 홈
      </a>
      <h1>저장한 공고</h1>
      {(body || items) && (
        <button
          onClick={() => {
            setBody(null);
            setItems(null);
          }}
        >
          저장 목록으로
        </button>
      )}
      {error && <p role="alert">{error}</p>}
      {body ? (
        <JobReport body={body} readonly api={api} />
      ) : items ? (
        <Comparison items={items} />
      ) : (
        <>
          {list.length === 0 ? (
            <div className="panel">
              <h2>저장한 공고가 없습니다</h2>
              <p>
                추천 보고서에서 저장한 공고를 여기서 다시 읽고 비교할 수
                있습니다.
              </p>
              <a href="#home">추천받기 →</a>
            </div>
          ) : (
            <>
              <div className="toolbar">
                <p>비교할 공고를 2~3개 선택하세요.</p>
                <button
                  className="primary"
                  disabled={selected.length < 2}
                  onClick={() =>
                    act(async () =>
                      setItems(
                        (await api("saved/compare", "POST", { ids: selected }))
                          .items,
                      ),
                    )
                  }
                >
                  선택한 공고 비교 ({selected.length})
                </button>
              </div>
              {list.map((b) => (
                <div key={b.id} className="saved-row">
                  <input
                    type="checkbox"
                    aria-label={b.title + " 비교 선택"}
                    checked={selected.includes(b.id)}
                    disabled={!selected.includes(b.id) && selected.length >= 3}
                    onChange={(e) =>
                      setSelected(
                        e.target.checked
                          ? [...selected, b.id]
                          : selected.filter((i) => i !== b.id),
                      )
                    }
                  />
                  <div>
                    <small>
                      {b.company} ·{" "}
                      {b.closesAt && Date.parse(b.closesAt) <= Date.now() ? "마감" : b.deadlineLabel || (date(b.end) < kstDay ? "마감" : date(b.end) + " 마감")}
                    </small>
                    <button
                      className="title-link"
                      onClick={() =>
                        act(async () => setBody(await api("saved/" + b.id)))
                      }
                    >
                      {b.title}
                    </button>
                  </div>
                  <button
                    className="link"
                    onClick={() =>
                      act(async () => {
                        await api("saved/" + b.id, "DELETE");
                        setSelected(selected.filter((i) => i !== b.id));
                        setTick(tick + 1);
                      })
                    }
                  >
                    저장 해제
                  </button>
                </div>
              ))}
            </>
          )}
        </>
      )}
    </main>
  );
}
