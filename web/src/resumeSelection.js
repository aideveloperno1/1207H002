// A saved draft and permission to send its excerpts to the model are separate choices.
export async function selectMaterial(api, state, source, revision, { fromHome = false } = {}) {
  const label = { written: "직접 작성한 이력서", pdf: "이력서 PDF", portfolio: "포트폴리오 PDF" }[source];
  const question = !state.consent
    ? `${label}를 추천에 사용하고, 연락처를 가린 경험 발췌를 ${state.providerLabel}에 보내는 데 동의하시겠어요?`
    : `${label}를 사용해 공고를 추천받으시겠어요?`;
  if ((!state.consent || fromHome) && !window.confirm(question)) return false;
  const permission = { consent: !state.consent, provider: state.provider };
  if (source === "portfolio") {
    await api("account/experience-documents/" + revision.id + "/recommendation-use", "PUT", {
      version: revision.version, enabled: true, ...permission,
    });
  } else {
    await api("account/resume-source", "PUT", { source, ...revision, ...permission });
  }
  return true;
}
