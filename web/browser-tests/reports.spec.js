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
  await page.getByRole("button", { name: "로그인하고 시작하기" }).click();
  await page.getByRole("button", { name: "회원가입", exact: true }).click();
  await page.getByLabel("아이디", { exact: true }).fill("browser_test");
  await page.getByLabel("비밀번호").fill("sample-password");
  await page.getByRole("button", { name: "가입하고 로그인" }).click();
  await page.getByRole("link", { name: "내 정보 설정하기" }).click();
  await page.getByRole("checkbox").check();
  await expect(page.getByRole("checkbox")).toBeChecked();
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
  await page.getByRole("link", { name: "추천 홈으로" }).click();
  await page.getByRole("button", { name: "내 공고 추천받기" }).click();
  await expect(page.getByRole("heading", { name: "A 채용" })).toBeVisible();
  await expect(page.getByText("백반 · 6,000원")).toBeVisible();
  await page.getByRole("button", { name: "공고 저장" }).click();
  await expect(page.getByRole("button", { name: "저장됨" })).toBeDisabled();
  await page.getByRole("button", { name: "다른 공고 보기" }).click();
  await expect(page.getByRole("heading", { name: "B 채용" })).toBeVisible();
  await page.getByRole("button", { name: "다른 공고 보기" }).click();
  await expect(page.getByRole("heading", { name: "C 채용" })).toBeVisible();
  await page.getByRole("button", { name: "공고 저장" }).click();
  await page.reload();
  await expect(page.getByRole("heading", { name: "C 채용" })).toBeVisible();
  await page.getByRole("link", { name: "저장함", exact: true }).click();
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
