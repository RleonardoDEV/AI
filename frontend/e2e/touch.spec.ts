import type { CDPSession } from "@playwright/test";
import { DEMO, expect, open, test } from "./base";

test.use({ storageState: DEMO });

async function swipe(cdp: CDPSession, x: number, y: number, dx: number): Promise<void> {
  const send = (type: "touchStart" | "touchMove" | "touchEnd", at?: number) =>
    cdp.send("Input.dispatchTouchEvent", { type, touchPoints: at === undefined ? [] : [{ x: at, y }] });
  await send("touchStart", x);
  for (let step = 1; step <= 18; step++) await send("touchMove", x + (dx * step) / 18);
  await send("touchEnd");
}

test("un aviso se archiva deslizándolo, y se deshace", async ({ page, context }) => {
  await open(page, "/inbox");
  const rows = page.locator("main li:has(.row-link)");
  await expect(rows.first()).toBeVisible();
  const before = await rows.count();
  const box = await rows.nth(1).boundingBox();
  if (!box) throw new Error("el aviso no se ve");
  await swipe(await context.newCDPSession(page), box.x + 30, box.y + 40, 300);
  await expect(rows).toHaveCount(before - 1);
  await page.getByRole("button", { name: "Deshacer" }).last().click();
  await expect(rows).toHaveCount(before);
});

test("se llega a todo desde la barra de abajo", async ({ page }) => {
  await open(page, "/");
  const bar = page.getByRole("navigation", { name: "Principal" });
  await bar.getByRole("link", { name: "Mi trabajo" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Mi trabajo" })).toBeVisible();
  await bar.getByRole("button", { name: "Más" }).click();
  await page.getByRole("dialog").getByRole("link", { name: "Informes" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Informes" })).toBeVisible();
});
