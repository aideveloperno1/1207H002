import { test, expect } from "@playwright/test";
import { execFileSync } from "node:child_process";

test("등록·저장 옆에서 이력서를 선택하고 포트폴리오를 별도로 켜고 끈다", async ({ page }) => {
  const user = "material_checkboxes";
  const headers = { "X-Service03": "1", "X-Account": user };
  const reg = await page.request.post("/api/account/register", {
    headers, data: { name: user, password: "sample-password" },
  });
  expect(reg.ok()).toBeTruthy();
  await page.setViewportSize({ width: 360, height: 800 });
  const use = (name, area = page) => area.getByRole("checkbox", { name: name + " 추천에 사용", exact: true });
  async function sameLine(button, checkbox) {
    const [a, b] = await Promise.all([button.boundingBox(), checkbox.boundingBox()]);
    expect(b.x).toBeGreaterThanOrEqual(a.x + a.width);
    expect(b.y + b.height / 2).toBeGreaterThan(a.y);
    expect(b.y + b.height / 2).toBeLessThan(a.y + a.height);
    expect(b.x + b.width).toBeLessThanOrEqual(360);
  }
  await page.goto("/#profile");
  const pdf = use("이력서 PDF"), portfolio = use("포트폴리오 PDF"), written = use("직접 작성한 이력서");
  await expect(pdf).toBeDisabled();
  await expect(portfolio).toBeDisabled();
  const sample = execFileSync(process.platform === "win32" ? ".venv\\Scripts\\python.exe" : ".venv/bin/python", [
    "-c", 'import sys;from scripts.check_live import sample_pdf;sys.stdout.buffer.write(sample_pdf("I designed SQL data reports."))',
  ]);
  for (const kind of ["포트폴리오 PDF", "이력서 PDF"]) {
    const upload = page.getByLabel(kind + " 등록", { exact: true });
    await upload.setInputFiles({ name: "experience.pdf", mimeType: "application/pdf", buffer: sample });
    await expect(use(kind)).toBeEnabled();
    await expect(use(kind)).not.toBeChecked();
    await sameLine(upload, use(kind));
  }
  page.once("dialog", d => d.dismiss());
  await portfolio.click();
  await expect(portfolio).toBeEnabled();
  await expect(portfolio).not.toBeChecked();
  page.once("dialog", d => d.accept());
  await portfolio.click();
  await expect(portfolio).toBeChecked();
  await expect(pdf).not.toBeChecked();
  await pdf.click();
  await expect(pdf).toBeChecked();
  await expect(portfolio).toBeChecked();
  await page.getByRole("link", { name: "직접 작성", exact: true }).click();
  await page.getByRole("button", { name: "경력·일경험 추가" }).click();
  await page.getByLabel("담당 업무", { exact: true }).fill("SQL 데이터 분석 및 보고서 작성");
  const footer = page.locator(".resume-save-footer");
  const footerUse = use("직접 작성한 이력서", footer);
  await expect(footerUse).toBeDisabled();
  const save = footer.getByRole("button", { name: "이력서 저장" });
  await save.click();
  await expect(footerUse).toBeEnabled();
  await sameLine(save, footerUse);
  await footerUse.click();
  await expect(footerUse).toBeChecked();
  await page.goto("/#profile");
  await expect(written).toBeChecked();
  await expect(pdf).not.toBeChecked();
  await expect(portfolio).toBeChecked();
  await portfolio.click();
  await expect(portfolio).not.toBeChecked();
  await written.click();
  await expect(written).not.toBeChecked();
  await page.reload();
  await expect(portfolio).toBeEnabled();
  await expect(portfolio).not.toBeChecked();
  const state = await (await page.request.get("/api/recommendation-state", { headers })).json();
  expect(state.hasDocument).toBe(false);
  expect(state.portfolioRevision).toBeTruthy();
  expect(state.hasResumePdf).toBe(true);
  expect(state.writtenRevision).toBeTruthy();
});

test("이력서 맨 아래에서 새 작성본과 수정 내용을 저장한다", async ({ page }) => {
  const headers = { "X-Service03": "1" };
  const result = await page.request.post("/api/account/register", {
    headers, data: { name: "resume_footer", password: "sample-password" },
  });
  expect(result.ok()).toBeTruthy();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#resume");
  const name = page.getByLabel("이름", { exact: true });
  const footer = page.locator(".resume-save-footer");
  const save = footer.getByRole("button", { name: "이력서 저장" });
  await name.fill("첫 작성");
  await save.click();
  await expect(footer.getByRole("status")).toHaveText("이력서를 저장했습니다.");
  await page.reload();
  await expect(name).toHaveValue("첫 작성");
  await page.setViewportSize({ width: 1280, height: 900 });
  await name.fill("수정한 이름");
  await save.click();
  await expect(footer.getByRole("status")).toHaveText("이력서를 저장했습니다.");
  await page.reload();
  await expect(name).toHaveValue("수정한 이름");
});

test("저장한 작성본은 홈에서 동의한 뒤 바로 추천받을 수 있다", async ({ page, context }) => {
  const user = "saved_resume_home";
  const headers = { "X-Service03": "1", "X-Account": user };
  const registered = await page.request.post("/api/account/register", {
    headers, data: { name: user, password: "sample-password" },
  });
  expect(registered.ok()).toBeTruthy();
  await page.goto("/#home");
  const start = page.getByRole("button", { name: "내 공고 추천받기", exact: true });
  await expect(start).toHaveAccessibleDescription(/먼저 등록/);
  const editor = await context.newPage();
  await editor.goto("/#resume");
  await editor.getByRole("button", { name: "경력·일경험 추가", exact: true }).click();
  await editor.getByLabel("담당 업무", { exact: true }).fill("SQL 데이터 분석 및 보고서 작성");
  await editor.getByRole("button", { name: "이력서 저장", exact: true }).click();
  await expect(editor.getByText("이력서를 저장했습니다.", { exact: true })).toBeVisible();
  const state = async () => (await page.request.get("/api/recommendation-state", { headers })).json();
  const saved = await state();
  expect(saved.writtenRevision.version).toBe(1);
  expect(saved.hasDocument).toBe(false);
  await Promise.all([
    page.waitForEvent("dialog").then(dialog => dialog.dismiss()),
    start.click(),
  ]);
  expect((await state()).consent).toBe(false);
  await expect(page).toHaveURL(/#home$/);
  page.once("dialog", d => d.accept());
  await start.click();
  await expect(page.getByRole("heading", { name: "A 채용" })).toBeVisible();
  expect((await state()).resumeSource).toBe("written");
});

test("추천에 쓸 경험이 없는 작성본은 필요한 입력 칸을 안내한다", async ({ page }) => {
  const user = "resume_needs_experience";
  const headers = { "X-Service03": "1", "X-Account": user };
  await page.request.post("/api/account/register", { headers, data: { name: user, password: "sample-password" } });
  await page.goto("/#resume");
  await page.getByLabel("이름", { exact: true }).fill("시험 지원자");
  await page.getByRole("button", { name: "이력서 저장", exact: true }).click();
  await expect(page.getByText("이력서를 저장했습니다.", { exact: true })).toBeVisible();
  await page.locator("nav").getByRole("link", { name: "추천 홈", exact: true }).click();
  page.once("dialog", d => d.accept());
  await page.getByRole("button", { name: "내 공고 추천받기", exact: true }).click();
  await expect(page).toHaveURL(/#resume$/);
  await expect(page.getByText(/추천에 쓸 경험이 아직 없습니다/)).toBeVisible();
  await expect(page.getByLabel("이름", { exact: true })).toHaveValue("시험 지원자");
});
