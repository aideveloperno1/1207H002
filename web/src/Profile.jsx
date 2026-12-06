import React, { useEffect, useState } from "react";
import { accountApi, useAccount } from "./Account.jsx";
import OriginMapEditor from "./OriginMapEditor.jsx";
import { selectResume } from "./resumeSelection.js";

export default function Profile({ state, refresh }) {
  const account = useAccount();
  const [docs, setDocs] = useState([]),
    [busy, setBusy] = useState(false),
    [message, setMessage] = useState("");
  const [consent, setConsent] = useState(!!state.consent);
  useEffect(() => setConsent(!!state.consent), [state.consent]);
  const api = (path, method, body) =>
    accountApi(path, method, body, account.user);
  const base = "account/experience-documents";
  async function load() {
    setDocs((await api(base)).documents);
  }
  useEffect(() => {
    load().catch((e) => setMessage(e.message));
  }, [account.user]);
  async function act(action) {
    if (busy) return;
    setBusy(true);
    setMessage("");
    try {
      await action();
      await Promise.all([load(), refresh(), account.refresh()]);
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy(false);
    }
  }
  async function upload(kind, file) {
    if (!file) return;
    await act(async () => {
      const form = new FormData();
      form.append("kind", kind);
      form.append("file", file);
      let d = await api(base, "POST", form);
      if (d.status !== "active") {
        d = await api(base + "/" + d.id + "/organize", "POST", {
          version: d.version,
          useAI: !!state.consent,
        });
        if (!d.chunks.some((c) => c.enabled))
          throw new Error(
            "추천에 쓸 개인 경험을 찾지 못했습니다. 수행 업무가 적힌 텍스트 PDF를 선택해 주세요.",
          );
        await api(base + "/" + d.id, "PUT", {
          version: d.version,
          chunks: d.chunks.map(({ id, text, kind, enabled }) => ({
            id,
            text,
            kind,
            enabled: !!enabled,
          })),
        });
      }
      setMessage("문서를 등록했습니다.");
    });
  }
  return (
    <main className="page narrow">
      <a href="#home" className="back">
        ← 추천 홈
      </a>
      <h1>내 정보</h1>
      <section className="panel">
        <h2>이력서와 포트폴리오</h2>
        <div className="file-row">
          <div><b>직접 작성한 이력서</b><small>{state.writtenUpdated
            ? new Date(state.writtenUpdated).toLocaleDateString("ko-KR") + " 저장 · " +
              (state.resumeSource === "written" && state.consent ? "추천에 사용 중" : "추천 사용 전")
            : "작성 · 인쇄 · Word 저장"}</small>
            {state.writtenRevision && (state.resumeSource !== "written" || !state.consent) && (
              <button className="link" disabled={busy} onClick={() => act(() =>
                selectResume(api, state, "written", state.writtenRevision)
              )}>작성한 이력서를 추천에 사용</button>
            )}
          </div>
          <a className="button" href="#resume">{state.writtenUpdated ? "이력서 열기" : "직접 작성"}</a>
        </div>
        <p>텍스트 PDF · 파일당 5 MiB, 30쪽까지</p>
        <label className="check">
          <input
            type="checkbox"
            checked={consent}
            disabled={busy}
            onChange={(e) => {
              const enabled = e.target.checked;
              setConsent(enabled);
              act(async () => {
                try {
                  await api("account/consent", "PUT", { enabled, provider: state.provider });
                } catch (err) {
                  setConsent(!enabled);
                  throw err;
                }
              });
            }}
          />
          연락처를 가린 경험 발췌를 {state.providerLabel}에 보내 문서를 정리하고 공고를 추천받습니다.
        </label>
        {["resume", "portfolio"].map((kind) => {
          const current = docs.find(
            (d) => d.kind === kind && d.status === "active",
          );
          const label = kind === "resume" ? "이력서" : "포트폴리오";
          return (
            <div key={kind} className="file-row">
              <div>
                <b>{label} PDF</b>
                <small>{current ? "등록됨" : "등록 전"}</small>
                {kind === "resume" && current && state.resumeSource !== "pdf" &&
                  <button className="link" disabled={busy} onClick={() => act(() => selectResume(api, state, "pdf"))}>이 PDF를 추천에 사용</button>}
              </div>
              <label className="upload">
                {current ? "PDF 교체" : "PDF 등록"}
                <input
                  type="file"
                  accept=".pdf,application/pdf"
                  disabled={busy}
                  onChange={(e) => {
                    upload(kind, e.target.files[0]);
                    e.target.value = "";
                  }}
                />
              </label>
              {current && (
                <button
                  className="link"
                  disabled={busy}
                  onClick={() =>
                    confirm(label + "를 삭제할까요?") &&
                    act(() =>
                      api(
                        base + "/" + current.id + "?version=" + current.version,
                        "DELETE",
                      ),
                    )
                  }
                >
                  삭제
                </button>
              )}
            </div>
          );
        })}
      </section>
      <section className="panel">
        <h2>기본 출발지</h2>
        {account.origin && <p>저장된 출발지 · {account.origin}</p>}
        <OriginMapEditor
          key={JSON.stringify([account.user, account.origin, state.originPoint])}
          seed={state.originPoint}
          confirmLabel="출발지 저장"
          saving={busy}
          onConfirm={(p) =>
            act(() => api("account/origin", "PUT", {
              origin: p.address,
              lat: p.lat,
              lng: p.lng,
            }))
          }
        />
        {account.origin && (
          <button
            className="link"
            disabled={busy}
            onClick={() => act(() => api("account/origin", "DELETE"))}
          >
            출발지 삭제
          </button>
        )}
      </section>
      <section className="panel">
        <h2>Google 캘린더</h2>
        <p>
          {account.calendarConnected
            ? "연결됨 · 바쁜 시간만 전형 일정과 비교합니다."
            : "면접·시험 시간이 개인 일정과 겹치는지 확인합니다."}
        </p>
        <button
          disabled={busy}
          onClick={() =>
            act(async () => {
              if (account.calendarConnected) {
                await api("calendar/connection", "DELETE");
              } else {
                const win = window.open("about:blank", "_blank");
                try {
                  const { url } = await api("calendar/connect", "POST");
                  if (win) {
                    win.opener = null;
                    win.location = url;
                  } else window.location.assign(url);
                } catch (e) {
                  win?.close();
                  throw e;
                }
              }
            })
          }
        >
          {account.calendarConnected ? "연결 해제" : "Google 캘린더 연결"}
        </button>
      </section>
      {busy && <p role="status">저장하고 있습니다…</p>}
      {message && <p role="status">{message}</p>}
      <a className="primary button" href="#home">
        추천 홈으로
      </a>
      <details className="account-delete">
        <summary>계정 관리</summary>
        <button
          onClick={() =>
            confirm("계정과 저장한 보고서를 모두 삭제할까요?") &&
            act(async () => {
              await api("account", "DELETE");
              await account.refresh();
              location.hash = "home";
            })
          }
        >
          계정 삭제
        </button>
      </details>
    </main>
  );
}
