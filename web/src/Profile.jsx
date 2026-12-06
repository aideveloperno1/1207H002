import React, { useEffect, useState } from "react";
import { accountApi, useAccount } from "./Account.jsx";
import OriginMapEditor from "./OriginMapEditor.jsx";
import MaterialUse from "./MaterialUse.jsx";
import { selectMaterial } from "./resumeSelection.js";

export default function Profile({ state, refresh }) {
  const account = useAccount();
  const [docs, setDocs] = useState([]),
    [busy, setBusy] = useState(false),
    [materialFeedback, setMaterialFeedback] = useState(true),
    [message, setMessage] = useState("");
  const api = (path, method, body) =>
    accountApi(path, method, body, account.user);
  const base = "account/experience-documents";
  async function load() {
    setDocs((await api(base)).documents);
  }
  useEffect(() => {
    load().catch((e) => setMessage(e.message));
  }, [account.user]);
  async function act(action, material = false) {
    if (busy) return;
    setBusy(true);
    setMaterialFeedback(material);
    setMessage("");
    try {
      await action();
      await Promise.all([load(), refresh(), account.refresh()]);
    } catch (e) {
      setMessage(e.message);
      if (["DOCUMENT_CHANGED", "RESUME_CHANGED", "NO_DOCUMENT"].includes(e.code))
        await Promise.allSettled([load(), refresh()]);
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
      if (d.status === "draft") {
        const replacingSelected = kind === "resume" ? state.hasResumePdf && state.resumeSource === "pdf"
          : docs.some(doc => doc.kind === "portfolio" && doc.status === "active");
        d = await api(base + "/" + d.id + "/organize", "POST", {
          version: d.version,
          useAI: !!state.consent && replacingSelected,
        });
        if (!d.chunks.some((c) => c.enabled))
          throw new Error(
            "추천에 쓸 개인 경험을 찾지 못했습니다. 수행 업무가 적힌 텍스트 PDF를 선택해 주세요.",
          );
        await api(base + "/" + d.id, "PUT", {
          version: d.version,
          registerOnly: true,
          chunks: d.chunks.map(({ id, text, kind, enabled }) => ({
            id,
            text,
            kind,
            enabled: !!enabled,
          })),
        });
      }
      setMessage("문서를 등록했습니다.");
    }, true);
  }
  function toggleUse(source, revision, enabled) {
    return act(async () => {
      if (enabled) {
        await selectMaterial(api, state, source, revision);
      } else if (source === "portfolio") {
        await api(base + "/" + revision.id + "/recommendation-use", "PUT", {
          enabled: false, version: revision.version,
        });
      } else {
        await api("account/resume-source", "PUT", { source: "none" });
      }
    }, true);
  }
  return (
    <main className="page narrow">
      <a href="#home" className="back">
        ← 추천 홈
      </a>
      <h1>내 정보</h1>
      <section className="panel">
        <h2>이력서와 포트폴리오</h2>
        <p>추천에 쓸 이력서 한 가지를 선택하세요. 포트폴리오는 함께 사용하거나 단독으로 사용할 수 있어요.</p>
        <div className="file-row">
          <div><b>직접 작성한 이력서</b><small>{state.writtenUpdated
            ? new Date(state.writtenUpdated).toLocaleDateString("ko-KR") + " 저장"
            : "작성 · 인쇄 · Word 저장"}</small></div>
          <div className="material-actions">
            <a className="button" href="#resume">{state.writtenUpdated ? "이력서 열기" : "직접 작성"}</a>
            <MaterialUse name="직접 작성한 이력서" disabled={busy || !state.writtenRevision}
              checked={!!state.writtenRevision && state.resumeSource === "written" && state.consent}
              onChange={enabled => toggleUse("written", state.writtenRevision, enabled)} />
          </div>
        </div>
        {["resume", "portfolio"].map((kind) => {
          const current = docs.find(
            (d) => d.kind === kind && d.status !== "draft",
          );
          const label = kind === "resume" ? "이력서" : "포트폴리오";
          return (
            <div key={kind} className="file-row">
              <div>
                <b>{label} PDF</b>
                <div className="file-status">
                  <small>{current ? "등록됨" : "등록 전"}</small>
                  {current && <button className="link" disabled={busy} aria-label={label + " PDF 삭제"}
                    onClick={() => confirm(label + " PDF를 삭제할까요?") && act(
                      () => api(base + "/" + current.id + "?version=" + current.version, "DELETE"), true
                    )}>삭제</button>}
                </div>
              </div>
              <div className="material-actions">
                <label className="upload">
                  {current ? "PDF 교체" : "PDF 등록"}
                  <input type="file" aria-label={label + " PDF 등록"} accept=".pdf,application/pdf" disabled={busy}
                    onChange={e => { upload(kind, e.target.files[0]); e.target.value = ""; }} />
                </label>
                <MaterialUse name={label + " PDF"} disabled={busy || !current}
                  checked={!!current && state.consent && (kind === "resume" ? state.resumeSource === "pdf" : current.status === "active")}
                  onChange={enabled => toggleUse(kind === "resume" ? "pdf" : "portfolio", kind === "portfolio" ? current : undefined, enabled)} />
              </div>
            </div>
          );
        })}
        <small>텍스트 PDF · 파일당 5 MiB, 30쪽까지</small>
        {state.consent && <button className="link" disabled={busy} onClick={() => act(
          () => api("account/consent", "PUT", { enabled: false, provider: state.provider }), true
        )}>{state.providerLabel} 추천 활용 동의 철회</button>}
        {materialFeedback && message && <p role="status">{message}</p>}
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
      {!materialFeedback && message && <p role="status">{message}</p>}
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
