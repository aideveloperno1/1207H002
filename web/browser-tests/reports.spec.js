import { test, expect } from "@playwright/test";
import { execFileSync } from "node:child_process";

test("프로필 등록부터 추천, 저장, 재조회, 비교, 초기화까지", async ({
  page,
}) => {
  const pdf = execFileSync(
    process.platform === "win32"
      ? ".venv\\Scripts\\python.exe"
      : ".venv/bin/python",
    [
      "-c",
      'import sys;from scripts.check_live import sample_pdf;sys.stdout.buffer.write(sample_pdf("I designed SQL data reports."))',
    ],
  );
  await page.goto("/");
  const recommend = page.getByRole("button", { name: "내 공고 추천받기", exact: true });
  await recommend.click();
  await page.getByRole("button", { name: "회원가입", exact: true }).click();
  await page.getByLabel("아이디", { exact: true }).fill("browser_test");
  await page.getByLabel("비밀번호").fill("sample-password");
  await page.getByRole("button", { name: "가입하고 로그인" }).click();
  await expect(page.getByRole("link", { name: "저장함", exact: true })).toBeVisible();
  await expect(recommend).toHaveAccessibleDescription(/이력서나 포트폴리오/);
  await recommend.click();
  await expect(page.locator("input[type=file]").first()).toBeEnabled();
  await page
    .locator("input[type=file]")
    .first()
    .setInputFiles({
      name: "resume.pdf",
      mimeType: "application/pdf",
      buffer: pdf,
    });
  await expect(page.getByText("등록됨", { exact: true })).toBeVisible();
  const usePdf = page.getByRole("checkbox", { name: "이력서 PDF 추천에 사용", exact: true });
  await expect(usePdf).toBeEnabled();
  await expect(usePdf).not.toBeChecked();
  page.once("dialog", d => d.accept());
  await usePdf.click();
  await expect(usePdf).toBeChecked();
  await expect(page.locator("input[type=file]").first()).toBeEnabled();
  await page.getByRole("link", { name: "추천 홈으로" }).click();
  const facilityRequests = [];
  page.on("request", req => {
    if (req.url().endsWith("/api/care/nearby")) facilityRequests.push(req.postDataJSON());
  });
  await recommend.click();
  await expect(page.getByRole("heading", { name: "A 채용" })).toBeVisible();
  expect(facilityRequests).toHaveLength(0);
  await expect(page.getByText("백반 · 6,000원")).toBeVisible();
  const care = page.getByRole("region", { name: "근무지 주변 어린이집과 유치원" });
  await care.scrollIntoViewIfNeeded();
  await expect(care.locator("h3")).toHaveText([/어린이집/, /유치원/]);
  await expect(care.locator("details").first()).toBeVisible();
  await care.locator("summary").first().click();
  await expect(care.locator("details[open]")).toContainText("자료 기준일");
  const expanded = page.waitForResponse(r => r.url().endsWith("/api/care/nearby") && r.request().postDataJSON().radius === 3000);
  await care.getByRole("button", { name: "3km" }).click();
  expect((await expanded).ok()).toBe(true);
  await expect(care.locator("details")).toHaveCount(6);
  // A delayed 1km request must not replace the user's newer 3km result.
  let finishOld;
  const delayed = new Promise(resolve => { finishOld = resolve; });
  const holdOld = async route => {
    if (route.request().postDataJSON().radius === 1000) {
      await delayed;
      await route.fulfill({ status: 503, json: { message: "시험" } }).catch(() => {});
    } else await route.continue();
  };
  await page.route("**/api/care/nearby", holdOld);
  const oldRequest = page.waitForRequest(req => req.url().endsWith("/api/care/nearby") && req.postDataJSON().radius === 1000);
  await care.getByRole("button", { name: "1km" }).click();
  await oldRequest;
  await care.getByRole("button", { name: "3km" }).click();
  finishOld();
  await expect(care.locator("details")).toHaveCount(6);
  await expect(care.getByRole("alert")).toHaveCount(0);
  await page.unroute("**/api/care/nearby", holdOld);
  await page.getByRole("button", { name: "근무지 주변 지도 보기" }).click();
  await page.getByRole("button", { name: "유치원", exact: true }).click();
  await expect(page.getByRole("button", { name: "유치원", exact: true })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "지도 닫기" }).click();
  const types = page.getByRole("group", { name: "숙박업소 유형" });
  const hotels = types.getByRole("button", { name: "호텔 2곳", exact: true });
  await expect(hotels).toHaveAttribute("aria-pressed", "true");
  const stayNames = page.locator("section").filter({ has: types }).locator(".result-row b");
  await expect(stayNames).toHaveText(["가까운 호텔", "공원 호텔"]);
  await types.getByRole("button", { name: "게스트하우스·호스텔 1곳" }).click();
  await expect(stayNames).toHaveText(["거리 게스트하우스"]);
  await hotels.click();
  await expect(stayNames).toHaveText(["가까운 호텔", "공원 호텔"]);
  await expect(page).toHaveURL(/#report$/);
  const brand = page.getByRole("link", { name: "일자리 리포트 · 추천 테스트", exact: true });
  const recent = page.getByRole("link", { name: "최근 추천 공고 보기" });
  const starts = [];
  const trackStart = req => {
    if (req.method() === "POST" && req.url().endsWith("/api/recommendation-runs")) starts.push(req);
  };
  page.on("request", trackStart);
  await brand.click();
  await expect(page).toHaveURL(/#home$/);
  await expect(page.getByRole("heading", { name: /내 경험에 맞는 공고/ })).toBeVisible();
  await expect(page.locator(".report")).toHaveCount(0);
  await page.reload();
  await expect(recent).toBeVisible();
  await recent.click();
  await expect(page.getByRole("heading", { name: "A 채용" })).toBeVisible();
  await page.goBack();
  await expect(recent).toBeVisible();
  await page.goForward();
  await expect(page.getByRole("heading", { name: "A 채용" })).toBeVisible();
  expect(starts).toHaveLength(0);
  page.off("request", trackStart);
  await page.getByRole("button", { name: "공고 저장" }).click();
  await expect(page.getByRole("button", { name: "저장됨" })).toBeDisabled();
  await brand.click();
  await page.getByRole("button", { name: "다른 공고 추천받기" }).click();
  await expect(page.getByRole("heading", { name: "B 채용" })).toBeVisible();
  let releaseContinuation;
  const gate = new Promise(resolve => { releaseContinuation = resolve; });
  const continuation = req =>
    req.method() === "POST" && req.url().endsWith("/api/recommendation-runs") &&
    req.headers()["idempotency-key"]?.startsWith("continue-");
  await page.route("**/api/recommendation-runs", async route => {
    if (continuation(route.request())) await gate;
    await route.continue();
  });
  const resumed = page.waitForRequest(continuation);
  await page.getByRole("button", { name: "다른 공고 추천받기" }).click();
  try {
    await expect(page.getByRole("heading", { name: "다른 공고를 찾고 있어요" })).toBeVisible();
    await resumed;
    await expect(page.getByRole("heading", { name: "B 채용" })).toHaveCount(0);
  } finally {
    releaseContinuation();
  }
  await expect(page.getByRole("heading", { name: "C 채용" })).toBeVisible();
  await page.getByRole("button", { name: "공고 저장" }).click();
  await page.reload();
  await expect(page.getByRole("heading", { name: "C 채용" })).toBeVisible();
  await page.getByRole("link", { name: "저장함", exact: true }).click();
  await page.getByRole("button", { name: "A 채용", exact: true }).click();
  await care.scrollIntoViewIfNeeded();
  await expect(care.locator("details").first()).toBeVisible();
  await page.getByRole("button", { name: "저장 목록으로" }).click();
  await page.getByRole("checkbox", { name: "A 채용 비교 선택" }).check();
  await page.getByRole("checkbox", { name: "C 채용 비교 선택" }).check();
  await page.getByRole("button", { name: "선택한 공고 비교" }).click();
  await expect(
    page.getByRole("heading", { name: "저장한 공고 비교" }),
  ).toBeVisible();
  await expect(page.getByRole("table")).toContainText("백반 · 6,000원");
  await page.getByRole("link", { name: "추천 홈", exact: true }).click();
  await page.getByText("추천 기록 관리").click();
  page.once("dialog", (d) => d.accept());
  await page.getByRole("button", { name: "추천 기록 초기화" }).click();
  await page.getByRole("button", { name: "내 공고 추천받기" }).click();
  await expect(page.getByRole("heading", { name: "A 채용" })).toBeVisible();
  await expect(page.getByRole("button", { name: "저장됨" })).toBeDisabled();
});
