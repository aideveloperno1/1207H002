// A saved draft and permission to send its excerpts to the model are separate choices.
export async function selectResume(api, state, source, revision, { fromHome = false } = {}) {
  const label = source === "written" ? "직접 작성한 이력서" : "등록한 이력서 PDF";
  const question = !state.consent
    ? `${label}를 추천에 사용하고, 연락처를 가린 경험 발췌를 ${state.providerLabel}에 보내는 데 동의하시겠어요?`
    : `${label}를 사용해 공고를 추천받으시겠어요?`;
  if ((!state.consent || fromHome) && !window.confirm(question)) return false;
  await api("account/resume-source", "PUT", {
    source, ...revision, consent: !state.consent, provider: state.provider,
  });
  return true;
}
