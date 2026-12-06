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
import { selectResume } from "./resumeSelection.js";
import "./style.css";

const sections = [
  "공고 주요 내용",
  "교통편",
  "가성비 식당",
  "주변 숙소",
  "주변 부동산",
];
function Cover({ state, user, onStart, working, finding }) {
  const hint = !user
    ? "로그인하면 내 경험으로 공고를 추천받을 수 있어요."
    : state && !state.hasDocument
      ? state.writtenRevision
        ? "저장한 작성 이력서로 추천받을 수 있어요."
        : state.hasResumePdf
          ? "등록한 이력서 PDF로 추천받을 수 있어요."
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
          이력서와 포트폴리오, 출발지와 일정을 바탕으로
          <br className="desktop" /> 나에게 맞는 일자리 한 곳을 소개합니다.
        </p>
        <button className="primary hero-btn" onClick={onStart} disabled={working}
          aria-describedby={hint ? "recommendation-hint" : undefined}>
          {finding ? "추천 공고를 찾는 중…" : "내 공고 추천받기"} <span aria-hidden="true">→</span>
        </button>
        {hint && <small id="recommendation-hint">{hint}</small>}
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
    [run, setRun] = useState(null);
  const [busy, setBusy] = useState(false),
    [message, setMessage] = useState("");
  const epoch = useRef(0),
    lock = useRef(false);
  const refresh = useCallback(async () => {
    const token = ++epoch.current;
    const s = await api("recommendation-state");
    const b = s.reportId ? await api("reports/" + s.reportId) : null;
    if (epoch.current === token) {
      setState(s);
      setBody(b);
      setRun(s.run?.runId || null);
    }
    return s;
  }, [api]);
  useEffect(() => {
    if (user) refresh().catch((e) => setMessage(e.message));
    return () => {
      epoch.current++;
    };
  }, [refresh, user, page]);
  useEffect(() => {
    if (!run) return;
    let active = true,
      timer;
    async function poll() {
      try {
        const v = await api("recommendation-runs/" + run);
        if (!active) return;
        if (v.status === "running") {
          timer = setTimeout(poll, 1100);
          return;
        }
        setMessage(v.message || "");
        await refresh();
      } catch (e) {
        if (active) {
          setMessage(e.message);
          timer = setTimeout(poll, 3500);
        }
      }
    }
    timer = setTimeout(poll, 350);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [api, run, refresh]);
  useEffect(() => {
    if (
      page !== "home" ||
      !body ||
      !Object.values(body.sections).some((s) => s.status === "loading")
    )
      return;
    let active = true;
    const generation = epoch.current;
    const timer = setTimeout(
      () =>
        api("reports/" + body.id)
          .then((v) => {
            if (active && epoch.current === generation) setBody(v);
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
  }, [body, api, page]);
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
      let current = await api("recommendation-state");
      if (current.run || (current.reportId && current.reportId !== body?.id)) {
        await refresh();
        return;
      }
      if (!current.hasDocument && (current.writtenRevision || current.hasResumePdf)) {
        const source = current.writtenRevision ? "written" : "pdf";
        try {
          const selected = await selectResume(api, current, source, current.writtenRevision, { fromHome: true });
          if (!selected) return;
        } catch (e) {
          if (e.code === "NO_EXPERIENCE") window.location.hash = "resume";
          throw e;
        }
        current = await api("recommendation-state");
        setState(current);
      }
      if (!current.hasDocument || !current.consent) {
        window.location.hash = "profile";
        return;
      }
      const res = await api(
        "recommendation-runs",
        "POST",
        { mode: current.reportId ? "next" : "first", expectedVersion: current.version },
        crypto.randomUUID(),
      );
      if (res.runId) setRun(res.runId);
      else await refresh();
    });
  }
  const working = busy || !!run;
  const actions = (
    <>
      <button className="primary" disabled={working} onClick={next}>
        {run ? "다음 공고를 찾는 중…" : "다른 공고 추천받기"}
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
      ) : body ? (
        <main className="page">
          <JobReport
            key={body.id}
            body={body}
            api={api}
            onUpdate={setBody}
            actions={actions}
          />
        </main>
      ) : (
        <Cover user={user} state={state} onStart={next} working={working} finding={!!run} />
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
    ["profile", "saved", "resume"].includes(location.hash.slice(1))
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
      <header className="top">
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
