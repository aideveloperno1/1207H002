import React, { useEffect, useRef, useState } from "react";
import { accountApi } from "./Account.jsx";
import MaterialUse from "./MaterialUse.jsx";
import { selectMaterial } from "./resumeSelection.js";
import "./resume.css";

const basicFields = [
  ["name", "이름"],
  ["role", "희망 직무"],
  ["phone", "휴대전화", "tel"],
  ["email", "이메일", "email"],
  ["intro", "한 줄 소개", "long"],
];
const options = {
  school: "학교명",
  phone: "휴대전화",
  email: "이메일",
  links: "링크",
};
const base = "account/written-resume";
const empty = () => ({
  id: crypto.randomUUID(),
  version: 0,
  body: { basic: {}, sections: {} },
});

function Field({ field, value, set }) {
  const props = {
    value: value || "",
    onChange: (e) => set(e.target.value),
    maxLength: 3000,
  };
  return (
    <label className={field.type === "long" ? "wide-field" : ""}>
      <span>{field.label}</span>
      {field.type === "long" ? (
        <textarea rows={2} {...props} />
      ) : field.type === "select" ? (
        <select {...props}>
          <option value="">선택</option>
          {field.options.map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
      ) : (
        <input type={field.type || "text"} {...props} />
      )}
    </label>
  );
}

function Paper({ view }) {
  const b = view.basic;
  return (
    <article className="resume-paper output-paper">
      <h1>이력서</h1>
      {b.name && <h2 className="person-name">{b.name}</h2>}
      {b.role && <p>{b.role}</p>}
      {(b.email || b.phone) && (
        <p>{[b.phone, b.email].filter(Boolean).join(" · ")}</p>
      )}
      {b.intro && <p>{b.intro}</p>}
      {view.sections.map((s) => {
        const columns = [
          ["date", "기간 / 일자"],
          ["title", "내용"],
          ["state", "상태 / 등급"],
        ].filter(([k]) => s.rows.some((r) => r[k]));
        const table = s.rows.every((r) => !r.notes.length && !r.url);
        return (
          <section key={s.key}>
            <h2>{s.label}</h2>
            {table ? (
              <table>
                <thead>
                  <tr>
                    {columns.map(([k, label]) => (
                      <th key={k}>{label}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {s.rows.map((r, i) => (
                    <tr key={i}>
                      {columns.map(([k]) => (
                        <td key={k}>{r[k]}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              s.rows.map((r, i) => (
                <div key={i} className="output-entry">
                  {(r.title || r.date || r.state) && (
                    <h3>
                      {r.title}{" "}
                      <small>
                        {[r.date, r.state].filter(Boolean).join(" · ")}
                      </small>
                    </h3>
                  )}
                  {r.notes.map((n) => (
                    <p key={n.label}>
                      <strong>{n.label}</strong> {n.text}
                    </p>
                  ))}
                  {r.url && (
                    <a href={r.url} target="_blank" rel="noreferrer">
                      {r.url}
                    </a>
                  )}
                </div>
              ))
            )}
          </section>
        );
      })}
    </article>
  );
}

export default function WrittenResume({ user, consent, provider, providerLabel, refresh }) {
  const [draft, setDraft] = useState(empty),
    [schema, setSchema] = useState(null);
  const [saved, setSaved] = useState(null),
    [source, setSource] = useState("none");
  const [extra, setExtra] = useState([]),
    [addKey, setAddKey] = useState("");
  const [mode, setMode] = useState("edit"),
    [view, setView] = useState(null);
  const [visible, setVisible] = useState({
    school: true,
    phone: true,
    email: true,
    links: true,
  });
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [message, setMessage] = useState("");
  const [conflict, setConflict] = useState(false);
  const [footerFeedback, setFooterFeedback] = useState(false);
  const api = (path, method, body) => accountApi(path, method, body, user);
  const dirty =
    JSON.stringify(draft.body) !==
    JSON.stringify(saved?.body || { basic: {}, sections: {} });
  const lock = useRef(false);
  function accept(r) {
    setDraft(r || empty());
    setSaved(r);
    setConflict(false);
  }
  async function reload() {
    const data = await api(base);
    setSchema(data.schema);
    accept(data.resume);
    setSource(data.source);
  }
  useEffect(() => {
    let active = true;
    api(base)
      .then((data) => {
        if (active) {
          setSchema(data.schema);
          accept(data.resume);
          setSource(data.source);
        }
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [user]);
  useEffect(() => {
    if (!dirty) return;
    const leave = (e) => {
      if (!confirm("저장하지 않은 변경 내용이 있습니다. 나가시겠어요?"))
        e.preventDefault();
    };
    const close = (e) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("resume-leave", leave);
    window.addEventListener("beforeunload", close);
    return () => {
      window.removeEventListener("resume-leave", leave);
      window.removeEventListener("beforeunload", close);
    };
  }, [dirty]);
  async function act(fn, fromFooter = false) {
    if (lock.current) return;
    lock.current = true;
    setFooterFeedback(fromFooter);
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await fn();
    } catch (e) {
      setError(e.message);
      if (e.code === "RESUME_CHANGED") setConflict(true);
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  function setRows(key, rows, reorder = false) {
    setDraft((d) => ({
      ...d,
      body: {
        ...d.body,
        ...(reorder
          ? { manualOrder: [...new Set([...(d.body.manualOrder || []), key])] }
          : {}),
        sections: { ...d.body.sections, [key]: rows },
      },
    }));
  }
  async function save() {
    if (!dirty && draft.version) {
      setMessage("변경 내용이 모두 저장되어 있습니다.");
      return draft;
    }
    const next = await api(base, "PUT", {
      id: draft.id,
      version: draft.version,
      body: draft.body,
    });
    accept(next);
    const current = await refresh();
    setSource(current.resumeSource);
    setMessage("이력서를 저장했습니다.");
    return next;
  }
  function payload(r, visibility = visible) {
    return { id: r.id, version: r.version, visibility };
  }
  async function preview() {
    if (dirty && !confirm("변경 내용을 저장하고 미리보기를 여시겠어요?"))
      return;
    const next = await save();
    const data = await api(base + "/preview", "POST", payload(next));
    setView(data);
    setMode("preview");
    window.scrollTo(0, 0);
  }
  async function download() {
    const blob = await accountApi(
      base + "/docx",
      "POST",
      payload(draft),
      user,
      undefined,
      undefined,
      true,
    );
    const url = URL.createObjectURL(blob),
      a = document.createElement("a");
    a.href = url;
    a.download = "이력서.docx";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
  async function useForRecommendation(enable) {
    if (enable) {
      const selected = await selectMaterial(api, { consent, provider, providerLabel }, "written",
        { id: draft.id, version: draft.version });
      if (!selected) return;
    } else {
      await api("account/resume-source", "PUT", { source: "none" });
    }
    setSource(enable ? "written" : "none");
    await refresh();
    setMessage(
      enable
        ? "작성한 이력서를 추천에 사용합니다."
        : "작성본의 추천 사용을 해제했습니다.",
    );
  }
  async function remove() {
    if (!confirm("직접 작성한 이력서와 이 자료의 추천 근거를 삭제할까요?"))
      return;
    await api(base + "?id=" + draft.id + "&version=" + draft.version, "DELETE");
    accept(null);
    setExtra([]);
    setSource((await refresh()).resumeSource);
    setMessage("작성한 이력서를 삭제했습니다.");
  }
  const active =
    schema?.filter(
      (s, i) =>
        i < 4 || extra.includes(s.key) || draft.body.sections[s.key]?.length,
    ) || [];
  const remaining = schema?.filter((s) => !active.includes(s)) || [];
  function useCheckbox(footer = false) {
    return <MaterialUse name="직접 작성한 이력서" disabled={busy || !provider || !saved || dirty}
      checked={source === "written" && consent} onChange={enabled => act(() => useForRecommendation(enabled), footer)} />;
  }
  const feedback = (
    <>
      {error && <p role="alert">{error}</p>}
      {message && !dirty && <p role="status">{message}</p>}
      {(conflict || (!schema && error)) && (
        <button onClick={() => act(reload, footerFeedback)}>최신 내용 다시 불러오기</button>
      )}
    </>
  );
  return (
    <main className="page resume-workspace">
      <div className="resume-controls">
        <a href="#profile" className="back">
          ← 내 정보
        </a>
        {!footerFeedback && feedback}
        {schema && (
          <div className="resume-toolbar">
            <div>
              <h1>{mode === "edit" ? "이력서 작성" : "출력 미리보기"}</h1>
              <small>
                {dirty
                  ? "저장하지 않은 변경 내용"
                  : saved
                    ? "마지막 저장 " +
                      new Date(saved.updatedAt).toLocaleString("ko-KR")
                    : "새 이력서"}
              </small>
            </div>
            <div className="resume-actions">
              {mode === "edit" ? (
                <>
                  <button disabled={busy} onClick={() => act(preview)}>
                    미리보기
                  </button>
                  <div className="material-actions">
                    <button className="primary" disabled={busy} onClick={() => act(save)}>저장</button>
                    {useCheckbox()}
                  </div>
                </>
              ) : (
                <>
                  <button disabled={busy} onClick={() => setMode("edit")}>
                    작성으로
                  </button>
                  <button disabled={busy} onClick={() => window.print()}>
                    인쇄
                  </button>
                  <button
                    className="primary"
                    disabled={busy}
                    onClick={() => act(download)}
                  >
                    Word 파일 저장
                  </button>
                </>
              )}
            </div>
          </div>
        )}
      </div>
      {!schema && !error && <p>이력서를 불러오는 중입니다…</p>}
      {mode === "preview" && view ? (
        <>
          {!view.basic.email && !view.basic.phone && (
            <p className="resume-controls">
              출력본에 표시되는 연락처가 없습니다.
            </p>
          )}
          <fieldset className="visibility resume-controls" disabled={busy}>
            <legend>출력에 표시</legend>
            {Object.entries(options).map(([k, label]) => (
              <label key={k}>
                <input
                  type="checkbox"
                  checked={visible[k]}
                  onChange={(e) => {
                    const previous = visible,
                      v = { ...visible, [k]: e.target.checked };
                    act(async () => {
                      setVisible(v);
                      try {
                        setView(
                          await api(
                            base + "/preview",
                            "POST",
                            payload(draft, v),
                          ),
                        );
                      } catch (e) {
                        setVisible(previous);
                        throw e;
                      }
                    });
                  }}
                />
                {label}
              </label>
            ))}
          </fieldset>
          <Paper view={view} />
        </>
      ) : (
        schema && (
          <fieldset className="resume-form" disabled={busy}>
            <div className="resume-paper">
              <h2>이력서</h2>
              <section>
                <h3>기본정보</h3>
                <div className="resume-grid">
                  {basicFields.map(([key, label, type]) => (
                    <Field
                      key={key}
                      field={{ label, type }}
                      value={draft.body.basic[key]}
                      set={(v) =>
                        setDraft((d) => ({
                          ...d,
                          body: {
                            ...d.body,
                            basic: { ...d.body.basic, [key]: v },
                          },
                        }))
                      }
                    />
                  ))}
                </div>
              </section>
              {active.map((s) => {
                const rows = draft.body.sections[s.key] || [];
                return (
                  <section key={s.key}>
                    <div className="section-top">
                      <h3>{s.label}</h3>
                      <button
                        type="button"
                        onClick={() =>
                          setRows(s.key, [...rows, { id: crypto.randomUUID() }])
                        }
                      >
                        {s.label} 추가
                      </button>
                    </div>
                    {rows.map((row, i) => (
                      <div className="resume-entry" key={row.id}>
                        <div className="entry-actions">
                          <b>
                            {s.label} {i + 1}
                          </b>
                          {["위로", "아래로"].map((name, j) => {
                            const target = i + (j ? 1 : -1);
                            return (
                              <button
                                key={name}
                                disabled={target < 0 || target >= rows.length}
                                onClick={() => {
                                  const n = [...rows];
                                  [n[i], n[target]] = [n[target], n[i]];
                                  setRows(s.key, n, true);
                                }}
                              >
                                {name}
                              </button>
                            );
                          })}
                          <button
                            onClick={() =>
                              setRows(
                                s.key,
                                rows.filter((r) => r.id !== row.id),
                              )
                            }
                          >
                            행 삭제
                          </button>
                        </div>
                        <div className="resume-grid">
                          {s.fields.map((f) => (
                            <Field
                              field={f}
                              key={f.key}
                              value={row[f.key]}
                              set={(v) =>
                                setRows(
                                  s.key,
                                  rows.map((r) =>
                                    r.id === row.id ? { ...r, [f.key]: v } : r,
                                  ),
                                )
                              }
                            />
                          ))}
                        </div>
                      </div>
                    ))}
                  </section>
                );
              })}
              {remaining.length > 0 && (
                <div className="section-picker">
                  <select
                    aria-label="추가할 항목"
                    value={addKey}
                    onChange={(e) => setAddKey(e.target.value)}
                  >
                    <option value="">추가할 항목 선택</option>
                    {remaining.map((s) => (
                      <option key={s.key} value={s.key}>
                        {s.label}
                      </option>
                    ))}
                  </select>
                  <button
                    disabled={!addKey}
                    onClick={() => {
                      setExtra([...extra, addKey]);
                      setRows(addKey, [{ id: crypto.randomUUID() }]);
                      setAddKey("");
                    }}
                  >
                    항목 추가
                  </button>
                </div>
              )}
            </div>
            {saved && (
              <div className="resume-bottom">
                <button className="link" onClick={() => act(remove)}>
                  작성본 삭제
                </button>
              </div>
            )}
            <div className="resume-save-footer">
              <div>{footerFeedback && feedback}</div>
              <div className="material-actions">
                <button type="button" className="primary" disabled={busy} onClick={() => act(save, true)}>
                  이력서 저장
                </button>
                {useCheckbox(true)}
              </div>
            </div>
          </fieldset>
        )
      )}
    </main>
  );
}
