import { test, expect } from "@playwright/test";

test("내 정보 지도에서 검색·선택한 출발지를 저장하고 다시 연다", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/api/map/config", route => route.fulfill({ json: { javascriptKey: "" } }));
  // Map interactions should work even if a deployment has no approved Kakao web domain.
  await page.route("https://tile.openstreetmap.org/**", route => route.fulfill({
    contentType: "image/png",
    body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a9uQAAAAASUVORK5CYII=", "base64"),
  }));
  const hall = { name: "서울시청", address: "서울 중구 세종대로 110", lat: 37.5663, lng: 126.9779 };
  const plaza = { name: "서울광장", address: "서울 중구 을지로 12", lat: 37.5656, lng: 126.978 };
  await page.route("**/api/map/places", route => route.fulfill({ json: {
    places: [hall, { ...hall, name: "시청 안내소" }, plaza],
  } }));
  await page.route("**/api/map/address", route => route.fulfill({ json: {
    ...route.request().postDataJSON(), name: "광화문광장", address: "서울 종로구 세종대로 172",
  }}));
  const user = "map_" + Date.now();
  const signup = await page.request.post("/api/account/register", {
    headers: { "X-Service03": "1" }, data: { name: user, password: "map-test-password" },
  });
  expect(signup.ok()).toBe(true);
  await page.goto("/#profile");
  const map = page.getByRole("region", { name: "출발지 선택 지도" });
  await expect(map.locator(".leaflet-tile-loaded").first()).toBeVisible();
  const search = page.getByRole("searchbox");
  const mapBox = await map.boundingBox();
  expect((await search.boundingBox()).y).toBeGreaterThanOrEqual(mapBox.y + mapBox.height);
  await search.fill("서울시청");
  await page.getByRole("button", { name: "주소 검색", exact: true }).click();
  const list = page.getByRole("list", { name: "주소 검색 결과" });
  await expect(list.getByRole("listitem")).toHaveCount(2);
  await expect(list.getByRole("button")).toHaveCount(0);
  const rows = list.getByRole("listitem");
  const first = await rows.first().boundingBox();
  expect((await rows.nth(1).boundingBox()).y).toBeGreaterThanOrEqual(first.y + first.height);
  await list.getByText(hall.address, {exact: false}).click();
  await expect(list.getByRole("radio", {name: new RegExp(hall.address)})).toBeChecked();
  await expect(map.locator(".picker-pin.is-selected")).toBeVisible();
  const save = page.getByRole("button", { name: "출발지 저장" });
  await save.click();
  await expect(page.getByText("저장된 출발지 · " + hall.address)).toBeVisible();
  await page.reload();
  await expect(map.locator(".picker-pin.is-selected")).toBeVisible();
  await map.click({ position: { x: 130, y: 75 } });
  await expect(page.getByText("광화문광장", { exact: true })).toBeVisible();
  const persist = page.waitForRequest(req => req.url().endsWith("/api/account/origin") && req.method() === "PUT");
  await save.click();
  const saved = (await persist).postDataJSON();
  expect(saved.origin).toBe("서울 종로구 세종대로 172");
  expect(Number.isFinite(saved.lat) && Number.isFinite(saved.lng)).toBe(true);
  await expect(page.getByText("저장된 출발지 · " + saved.origin)).toBeVisible();
  await page.getByRole("button", { name: "출발지 삭제" }).click();
  await expect(page.getByText(/저장된 출발지 ·/)).toHaveCount(0);
  await expect(map.locator(".leaflet-tile-loaded").first()).toBeVisible();
  await expect(map.locator(".picker-pin.is-selected")).toHaveCount(0);
});
