import React, { useEffect, useState } from "react";

const unique = values => [...new Set(values.filter(Boolean))];
const present = value => typeof value === "string" && value.trim() && !/^(?:-|미확인|원문 확인 필요)$/.test(value.trim());

function Fact({ label, values, missing }) {
  const rows = unique(values.filter(present));
  if (!rows.length && !missing) return null;
  return <div><dt>{label}</dt><dd>{rows.length ? rows.map(value => <div key={value}>{value}</div>) : missing}</dd></div>;
}

export default function PostingBrief({ body, api, readonly }) {
  const path = readonly ? "saved/" + body.savedId : "reports/" + body.id;
  const [result, setResult] = useState(null);
  const [error, setError] = useState(body.summaryError || "");
  const [attempt, setAttempt] = useState(0);
  const stored = body.postingSummary;
  const hasStored = !!stored;
  useEffect(() => {
    if (hasStored || result || (body.summaryError && !attempt)) return;
    let active = true;
    api(path + "/posting-summary", "POST", {})
      .then(value => { if (active) setResult(value); })
      .catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [path, api, hasStored, result, attempt, body.summaryError]);
  const brief = stored || result?.summary;
  const facts = body.postingFacts || result?.facts;
  const waiting = !brief && !error;
  const experience = facts?.experience || "";
  const required = [...(brief?.required || [])];
  const preferred = [...(brief?.preferred || [])];
  if (experience.includes("우대")) preferred.unshift(experience);
  else if (experience.includes("필수")) required.unshift(experience);
  const documents = (body.documents || []).filter(present);
  const verifiedDocuments = unique([...documents, ...(brief?.documents || []).filter(x => !documents.some(d => d.includes(x)))]);
  const methods = unique([body.method, ...(brief?.methods || [])]).filter(present);
  const salary = facts ? facts.salary : body.conditions?.find(text => /^(시급|일급|주급|월급|연봉|건당)\s/.test(text));
  return <>
    <h2>{brief?.status === "ready" ? "AI 공고 요약" : "공고 주요 내용"}</h2>
    {waiting && <p role="status">공고 원문에서 핵심 내용을 정리하고 있습니다…</p>}
    {error && !brief && <p role="status">{error} <button className="link" onClick={() => {
      setError(""); setAttempt(n => n + 1);
    }}>요약 다시 받기</button></p>}
    {brief?.duties?.length > 0 && <div className="brief-duties">
      <h3>핵심 업무</h3><ul>{brief.duties.map(text => <li key={text}>{text}</li>)}</ul>
    </div>}
    {!brief?.duties?.length && !!body.duties?.length && <details className="brief-original">
      <summary>수집한 직무 내용 보기</summary><p>{body.duties.join(" ")}</p>
    </details>}
    <dl className="posting-facts">
      <Fact label="필수 자격" values={required} missing={waiting ? "확인 중" : "원문 확인 필요"} />
      <Fact label="우대 자격" values={preferred} missing={waiting ? "확인 중" : "원문 확인 필요"} />
      <Fact label="경력" values={required.includes(experience) || preferred.includes(experience) ? [] : [experience]} />
      <Fact label="학력" values={[facts?.education]} />
      {!facts && <Fact label="공고의 자격 기재" values={[...(body.requirements || []), ...(body.preferred || [])]} />}
      <Fact label="급여" values={[salary]} missing="원문 확인 필요" />
      <Fact label="근무지" values={[facts?.workplace ?? body.workplace ?? (body.remote ? "원격 근무" : body.regions?.join(" · "))]} missing="원문 확인 필요" />
      <Fact label="근무 조건" values={facts ? [facts.employmentType, facts.workPattern, facts.hours] : (body.conditions || []).filter(x => x !== salary)} />
      <Fact label="제출 서류" values={verifiedDocuments} />
      <Fact label="지원 방법" values={methods} />
    </dl>
    {!waiting && (!methods.length || !verifiedDocuments.length) && <small>
      {!methods.length ? (verifiedDocuments.length ? "지원 방법은" : "제출 서류와 지원 방법은") : "제출 서류는"} 공고 원문에서 확인해 주세요.
    </small>}
    {body.intro && <div className="brief-reason"><h3>내게 추천한 이유</h3><p>{body.intro}</p></div>}
  </>;
}
