import { test, expect } from "@playwright/test";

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
