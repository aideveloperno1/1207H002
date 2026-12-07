import React, { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  AccountMenu,
  AccountProvider,
  accountApi,
  useAccount,
} from "./Account.jsx";
import Profile from "./Profile.jsx";
import WrittenResume from "./WrittenResume.jsx";
import JobReport from "./JobReport.jsx";
import Saved from "./Saved.jsx";
import { selectMaterial } from "./resumeSelection.js";
import "./style.css";

const MAX_AUTO_CONTINUATIONS = 5;
const AUTO_SEARCH_WINDOW_MS = 120_000;
const sections = [
  "공고 주요 내용",
  "교통편",
  "가성비 식당",
  "주변 숙소",
  "주변 부동산",
  "어린이집·유치원",
];
const howSteps = [
  ["내 경험 등록", "이력서·포트폴리오 PDF를 올리거나 직접 작성해요."],
  ["공고 한 건 추천", "내 경험과 맞는 이유와 함께 한 번에 한 건씩 보여줘요."],
  ["저장하고 비교", "저장한 2~3건을 통근·식사·숙소·주거 기준으로 비교해요."],
];
function Cover({ state, user, origin, onStart, working, finding }) {
  const hint = !user
    ? "로그인하면 내 경험으로 공고를 추천받을 수 있어요."
    : state && !state.hasDocument
      ? state.writtenRevision
        ? "저장한 작성 이력서로 추천받을 수 있어요."
        : state.hasResumePdf
          ? "등록한 이력서 PDF로 추천받을 수 있어요."
          : state.portfolioRevision
            ? "등록한 포트폴리오로 추천받을 수 있어요."
            : "이력서나 포트폴리오 중 하나를 먼저 등록해 주세요."
      : state && !state.consent
        ? "내 정보에서 AI 추천 활용에 동의해 주세요."
        : "";
  return (
    <main className="cover">
      <div className="cover-copy">
        <div className="eyebrow">
          <i />
          개인 맞춤 채용 보고서
        </div>
        <h1>
          내 경험에 맞는 공고,
          <br />
          <em>일할 곳까지</em> 한눈에.
        </h1>
        <p>
          {origin ? "내 경험과 맞는 근무지를 출발지 반경 30km에서 찾습니다."
            : "이력서와 포트폴리오를 바탕으로 전국에서 일자리 한 곳을 소개합니다."}
          <br className="desktop" />{origin ? "대중교통 시간이 확인되면 편도 60분 이내인 곳을 추천합니다."
            : "출발지를 등록하면 주변 공고를 추천받을 수 있습니다."}
        </p>
        {finding ? (
          <a className="button primary hero-btn" href="#report">
            추천 진행 상황 보기 <span aria-hidden="true">→</span>
          </a>
        ) : (
          <>
            <div className="cover-actions">
              <button className="primary hero-btn" onClick={onStart} disabled={working}
                aria-describedby={hint ? "recommendation-hint" : undefined}>
                {state?.reportId ? "다른 공고 추천받기" : "내 공고 추천받기"} <span aria-hidden="true">→</span>
              </button>
              {state?.reportId && <a href="#report">최근 추천 공고 보기</a>}
            </div>
            {hint && <small id="recommendation-hint">{hint}</small>}
          </>
        )}
      </div>
      <aside className="contents">
        <div className="contents-head">
          <span className="paper-icon" aria-hidden="true">
            ▤
          </span>
          <h2>추천 보고서 목차</h2>
        </div>
        <ol>
          {sections.map((x, i) => (
            <li key={x}>
              <span>{String(i + 1).padStart(2, "0")}</span>
              {x}
            </li>
          ))}
        </ol>
      </aside>
      <section className="how" aria-label="이용 방법">
        {howSteps.map(([title, text], i) => (
          <div key={title}>
            <b>{i + 1}</b>
            <h3>{title}</h3>
            <p>{text}</p>
          </div>
        ))}
      </section>
    </main>
  );
}
function Workspace({ page }) {
  const account = useAccount(),
    user = account.user;
  const api = useCallback(
    (p, m = "GET", b, key) => accountApi(p, m, b, user, undefined, key),
    [user],
  );
  const [state, setState] = useState(null),
    [body, setBody] = useState(null),
    [request, setRequest] = useState(null),
    [starting, setStarting] = useState(false),
    [hasMore, setHasMore] = useState(false),
    [loadAttempt, setLoadAttempt] = useState(0);
  const run = request?.runId || state?.run?.runId;
  const finding = starting || !!run;
  const reportId = state?.reportId;
  const [busy, setBusy] = useState(false),
    [message, setMessage] = useState("");
  const epoch = useRef(0),
    lock = useRef(false);
  const reserveRequest = useRef(null);
  useEffect(() => {
    if (!user || page !== "report" || !reportId || body?.id !== reportId || finding
        || !state?.consent || !state?.hasDocument) return;
    let active = true;
    async function replenish() {
      await reserveRequest.current;
      while (active) {
        const promise = api("recommendation-reserve", "POST", {
          reportId, expectedVersion: state.version,
        }).catch(() => null);
        reserveRequest.current = promise;
        const result = await promise;
        if (reserveRequest.current === promise) reserveRequest.current = null;
        if (result?.status === "continue") continue;
        if (result?.status !== "busy") return;
        await new Promise(resolve => setTimeout(resolve, 1800));
      }
    }
    const timer = setTimeout(replenish, 0);
    return () => { active = false; clearTimeout(timer); };
  }, [api, user, page, reportId, body?.id, finding, state?.version, state?.consent, state?.hasDocument]);

  const startRun = useCallback(async (args, key) => {
    // The same command joins the reserve request, including one started in another tab.
    for (;;) {
      const result = await api("recommendation-runs", "POST", args, key);
      if (!result.preparing) return result;
      if (location.hash !== "#report") throw new Error("추천 화면에서 다시 조회해 주세요.");
      if (result.prepareReport && !reserveRequest.current) {
        await api("recommendation-reserve", "POST", { reportId: result.prepareReport, expectedVersion: args.expectedVersion });
      }
      const delay = new Promise(resolve => setTimeout(resolve, 1500));
      await (reserveRequest.current ? Promise.race([reserveRequest.current, delay]) : delay);
    }
  }, [api]);
  const refresh = useCallback(async () => {
    const token = ++epoch.current;
    const { report, ...s } = await api(location.hash === "#report"
      ? "recommendation-state?include_report=true" : "recommendation-state");
    if (epoch.current === token) {
      setState(s);
      if (report) setBody(report);
    }
    return s;
  }, [api]);
  useEffect(() => {
    if (user) refresh().catch((e) => setMessage(e.message));
    return () => {
      epoch.current++;
    };
  }, [refresh, user, page, loadAttempt]);
  useEffect(() => {
    if (page !== "report" || !reportId) {
      setBody(null);
      return;
    }
    let active = true;
    if (body?.id === reportId) return;
    api("reports/" + reportId + "?load_sections=false")
      .then((b) => { if (active) setBody(b); })
      .catch((e) => { if (active) setMessage(e.message); });
    return () => { active = false; };
  }, [api, page, reportId, loadAttempt, body?.id]);
  useEffect(() => {
    if (!run || starting) return;
    let active = true,
      timer;
    async function poll() {
      try {
        const v = request?.outcome || await api("recommendation-runs/" + run);
        if (!active) return;
        if (v.status === "running") {
          timer = setTimeout(poll, 1100);
          return;
        }
        if (v.status === "done" && v.report && v.state?.reportId === v.report.id && location.hash === "#report") {
          // The server returned the committed report and current state together.
          ++epoch.current;
          setState(v.state);
          setBody(v.report);
          setHasMore(false);
          setMessage("");
          setRequest(null);
          return;
        }
        const current = await refresh();
        if (!active) return;
        const more = v.status === "continue" && !current.run &&
          current.version === v.nextVersion && (!request || current.reportId === request.fromReport);
        if (more && request && current.hasDocument && current.consent && location.hash === "#report" &&
            request.remaining > 0 && Date.now() < request.until) {
          // All tabs resuming the same completed batch reuse the same command.
          const resumed = await startRun({
            mode: request.fromReport ? "next" : "first", expectedVersion: v.nextVersion,
          }, "continue-" + run);
          if (active) setRequest({ ...request, runId: resumed.runId, outcome: resumed.outcome, remaining: request.remaining - 1 });
          return;
        }
        setHasMore(more);
        setMessage(more
          ? "이번에 확인한 공고에서 적합한 공고를 찾지 못했습니다. 남은 공고를 이어서 확인할 수 있습니다."
          : v.status === "continue" ? "" : v.message || "");
        setRequest(null);
      } catch (e) {
        if (active) {
          setMessage(e.message);
          if (e.code) {
            setRequest(null);
            refresh().catch(() => {});
          } else {
            timer = setTimeout(poll, 3500);
          }
        }
      }
    }
    timer = setTimeout(poll, request?.outcome ? 0 : 350);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [api, run, request, starting, refresh, startRun]);
  useEffect(() => {
    if (
      page !== "report" ||
      !body ||
      body.id !== reportId ||
      !Object.values(body.sections).some((s) => s.status === "loading")
    )
      return;
    let active = true;
    const timer = setTimeout(
      () =>
        api("reports/" + body.id)
          .then((v) => {
            if (active) setBody(v);
          })
          .catch((e) => {
            if (active) setMessage(e.message);
          }),
      1500,
    );
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [body, api, page, reportId]);
  async function act(fn) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setMessage("");
    try {
      await fn();
    } catch (e) {
      setMessage(e.message);
      if (e.code === "STALE") await refresh();
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  function next() {
    if (!user) {
      const box = document.querySelector(".account-menu");
      box.open = true;
      box.querySelector("button")?.focus();
      return;
    }
    return act(async () => {
      const startedAt = location.hash;
      // The server checks cycle version, consent and documents on every start.
      let current = state?.hasDocument && state.consent && !state.run ? state : await api("recommendation-state");
      if (location.hash !== startedAt) return;
      const displayedId = page === "home" ? state?.reportId : body?.id;
      if (current.run || (current.reportId && current.reportId !== displayedId)) {
        if (page === "home") {
          setState(current);
          window.location.hash = "report";
          return;
        }
        await refresh();
        return;
      }
      if (!current.hasDocument && (current.writtenRevision || current.hasResumePdf || current.portfolioRevision)) {
        const source = current.writtenRevision ? "written" : current.hasResumePdf ? "pdf" : "portfolio";
        const revision = source === "portfolio" ? current.portfolioRevision : current.writtenRevision;
        try {
          const selected = await selectMaterial(api, current, source, revision, { fromHome: true });
          if (!selected) return;
        } catch (e) {
          if (e.code === "NO_EXPERIENCE" && location.hash === startedAt) window.location.hash = "resume";
          throw e;
        }
        current = await api("recommendation-state");
        setState(current);
      }
      if (location.hash !== startedAt) return;
      if (!current.hasDocument || !current.consent) {
        window.location.hash = "profile";
        return;
      }
      setStarting(true);
      setHasMore(false);
      window.location.hash = "report";
      const until = Date.now() + AUTO_SEARCH_WINDOW_MS;
      try {
        const res = await startRun(
          { mode: current.reportId ? "next" : "first", expectedVersion: current.version },
          crypto.randomUUID(),
        );
        if (res.runId) setRequest({ runId: res.runId, outcome: res.outcome, fromReport: current.reportId, remaining: MAX_AUTO_CONTINUATIONS, until });
        else await refresh();
      } finally {
        setStarting(false);
      }
    });
  }
  const working = busy || !!run;
  const actions = (
    <>
      <button className="primary" disabled={working} onClick={next}>
        {hasMore ? "남은 공고 이어서 찾기" : "다른 공고 추천받기"}
      </button>
      <button
        disabled={busy || !!body?.savedId}
        onClick={() =>
          act(async () => {
            const res = await api("reports/" + body.id + "/bookmark", "PUT");
            setBody((b) => ({ ...b, savedId: res.savedId }));
          })
        }
      >
        {body?.savedId ? "저장됨" : "공고 저장"}
      </button>
    </>
  );
  return (
    <>
      {message && (
        <div className="notice" role="status">
          {message}
        </div>
      )}
      {user && page === "resume" ? (
        <WrittenResume user={user} consent={!!state?.consent} provider={state?.provider} providerLabel={state?.providerLabel} refresh={refresh} />
      ) : user && page === "profile" && state ? (
        <Profile state={state} refresh={refresh} />
      ) : user && page === "saved" ? (
        <Saved api={api} />
      ) : user && page === "report" && finding ? (
        <main className="page finding" aria-busy="true">
          <div className="finding-head">
            <span className="spinner" aria-hidden="true" />
            <div>
              <h1>{reportId ? "다른 공고를 찾고 있어요" : "추천 공고를 찾고 있어요"}</h1>
              <p role="status">{request?.remaining < MAX_AUTO_CONTINUATIONS
                ? "앞서 확인한 후보를 건너뛰고 다음 후보를 확인하고 있습니다."
                : "이미 본 공고를 제외하고 내 경험과 맞는 공고를 확인하고 있습니다."}</p>
              <small>보통 10초 안팎이 걸려요. 이 화면에서 기다려 주세요.</small>
            </div>
          </div>
          <ol className="finding-steps" aria-label="보고서에 담길 내용">
            {sections.map((x, i) => (
              <li key={x} style={{ "--i": i }}>
                <span>{String(i + 1).padStart(2, "0")}</span>
                <b>{x}</b>
                <i className="bar" aria-hidden="true" />
              </li>
            ))}
          </ol>
        </main>
      ) : user && page === "report" && body && body.id === state?.reportId ? (
        <main className="page">
          <JobReport
            key={body.id}
            body={body}
            api={api}
            onUpdate={setBody}
            actions={actions}
          />
        </main>
      ) : user && page === "report" ? (
        <main className="page">
          <h1>추천 공고</h1>
          {working ? <p role="status">추천 공고를 찾는 중…</p>
            : (!state || state.reportId) && !message ? <p role="status">공고를 불러오는 중…</p>
            : (!state || state.reportId) ? <button onClick={() => { setMessage(""); setLoadAttempt(n => n + 1); }}>다시 불러오기</button>
            : <button className="primary" onClick={next}>{hasMore ? "남은 공고 이어서 찾기" : "내 공고 추천받기"}</button>}
        </main>
      ) : (
        <Cover user={user} origin={account.origin} state={state} onStart={next} working={working} finding={!!run} />
      )}
      {user && page === "home" && state && (
        <div className="record-menu">
          <details>
            <summary>추천 기록 관리</summary>
            <p>처음부터 다시 추천받을 수 있습니다. 저장함은 유지됩니다.</p>
            <button
              onClick={() =>
                confirm(
                  "추천 기록을 초기화할까요? 저장한 공고는 유지됩니다.",
                ) &&
                act(async () => {
                  await api(
                    "recommendation-cycles/reset",
                    "POST",
                    { expectedVersion: state.version },
                    crypto.randomUUID(),
                  );
                  await refresh();
                })
              }
            >
              추천 기록 초기화
            </button>
          </details>
        </div>
      )}
    </>
  );
}
function App() {
  const account = useAccount();
  const current = () =>
    ["profile", "saved", "resume", "report"].includes(location.hash.slice(1))
      ? location.hash.slice(1)
      : "home";
  const [page, setPage] = useState(current);
  useEffect(() => {
    const change = () => {
      if (current() !== "resume" && !window.dispatchEvent(new Event("resume-leave", {cancelable:true}))) {
        history.replaceState(null, "", "#resume");
        return;
      }
      setPage(current());
      scrollTo(0, 0);
    };
    addEventListener("hashchange", change);
    return () => removeEventListener("hashchange", change);
  }, []);
  return (
    <>
      <header className="top" id="home">
        <div className="top-inner">
          <a className="brand" href="#home">
            <span aria-hidden="true">≋</span> 일자리 리포트
          </a>
          <nav aria-label="주요 메뉴">
            {account.user &&
              [
                ["home", "추천 홈"],
                ["saved", "저장함"],
                ["profile", "내 정보"],
              ].map(([p, l]) => (
                <a
                  key={p}
                  href={"#" + p}
                  aria-current={page === p ? "page" : undefined}
                >
                  {l}
                </a>
              ))}
            <AccountMenu />
          </nav>
        </div>
      </header>
      {account.ready ? (
        <Workspace key={account.user || "guest"} page={page} />
      ) : (
        <main className="page">계정 상태를 확인하고 있습니다…</main>
      )}
    </>
  );
}
createRoot(document.getElementById("root")).render(
  <AccountProvider>
    <App />
  </AccountProvider>,
);
