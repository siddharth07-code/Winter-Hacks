import { expect, test, type Locator } from "@playwright/test";

function speed(gradient: Locator) {
  return gradient.evaluate(async (node) => {
    const turn = 24 * Math.PI;
    const length = 292 + 2 * turn;
    const distance = () => {
      const x = Number(node.getAttribute("x2"));
      const y = Number(node.getAttribute("y2"));
      if (x >= 25 && x <= 171) return y < 25 ? x - 25 : 146 + turn + 171 - x;
      if (x > 171) return 146 + (Math.atan2(y - 25, x - 171) + Math.PI / 2) * 24;
      const angle = Math.atan2(y - 25, x - 25);
      return 292 + turn + (angle + (y < 25 ? 2 * Math.PI : 0) - Math.PI / 2) * 24;
    };
    const start = distance();
    const time = performance.now();
    await new Promise<void>((resolve) => setTimeout(resolve, 240));
    const travel = (distance() - start + length) % length;
    return travel / (performance.now() - time);
  });
}

test("orbital CTA responds to input and keeps both workspace destinations", async ({ page, isMobile }, testInfo) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/");
  const action = page.getByRole("link", { name: "Start a scan" });
  const surface = action.locator(":scope > span");
  const gradient = action.locator("linearGradient");
  await expect(action).toBeVisible();
  await expect(page.locator("canvas")).toHaveCount(1);
  await expect(action.locator("[data-orbital-trail]")).toHaveCount(1);
  await expect(action.locator("[stroke-dasharray]")).toHaveCount(0);
  await expect.poll(() => speed(gradient)).toBeGreaterThan(.04);
  await expect(page.locator("[data-core-stage]")).toHaveAttribute("data-wordmark", "particles");
  const bounds = (await action.boundingBox())!;
  const clip = { x: bounds.x - 14, y: bounds.y - 12, width: bounds.width + 28, height: bounds.height + 28 };

  if (!isMobile) {
    const restingSpeed = await speed(gradient);
    await action.hover({ position: { x: 157, y: 25 } });
    await expect.poll(() => speed(gradient)).toBeGreaterThan(restingSpeed * 1.16);
    await expect(action).toHaveCSS("transform", "none");
    await expect(surface).toHaveCSS("transform", "none");
    expect(await action.boundingBox()).toEqual(bounds);
    const reflection = () => action.evaluate((node) => Number.parseFloat(getComputedStyle(node).getPropertyValue("--metal-light-x")));
    await expect.poll(reflection).toBeGreaterThan(67);
    await action.hover({ position: { x: 39, y: 18 } });
    await expect.poll(reflection).toBeLessThan(36);
    const lap = await gradient.evaluate(async (node) => {
      const point = () => [Number(node.getAttribute("x2")), Number(node.getAttribute("y2"))];
      const start = performance.now();
      let [x, y] = point();
      let crossedSeam = false;
      let largestStep = 0;
      while (performance.now() - start < 4600) {
        await new Promise<number>((resolve) => requestAnimationFrame(resolve));
        const [nextX, nextY] = point();
        crossedSeam ||= y === 1 && nextY === 1 && x < 136 && nextX >= 136;
        largestStep = Math.max(largestStep, Math.hypot(nextX - x, nextY - y));
        [x, y] = [nextX, nextY];
      }
      return { crossedSeam, largestStep };
    });
    expect(lap.crossedSeam).toBe(true);
    expect(lap.largestStep).toBeLessThan(35);
    await page.mouse.move(bounds.x + bounds.width * .5, bounds.y + bounds.height * .5);
    await page.mouse.down();
    expect(await surface.boundingBox()).toEqual(bounds);
    await expect(surface).toHaveCSS("transform", "none");
    await page.mouse.move(0, 0);
    await page.mouse.up();
    await action.blur();
    await expect.poll(reflection).toBeCloseTo(31, 1);
  }

  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(gradient).toHaveAttribute("x2", "136");
  await expect(action).toHaveCSS("--metal-light-x", "31%");
  expect(await speed(gradient)).toBe(0);
  if (process.env.QYPHRA_RECORD === "1") await page.screenshot({ clip, path: testInfo.outputPath("polished-cta.png") });
  if (isMobile) await action.tap();
  else {
    await page.keyboard.press("Tab");
    await page.getByRole("link", { name: "Workspace", exact: true }).focus();
    await page.keyboard.press("Tab");
    await expect(action).toBeFocused();
    await expect(action).toHaveCSS("outline-style", "solid");
    await page.keyboard.press("Enter");
  }
  await expect(page).toHaveURL(/\/workspace\/new$/);

  await page.goto("/");
  const stage = page.locator("[data-core-stage]");
  await expect(stage).not.toHaveAttribute("data-wordmark", "pending");
  for (const beat of ["discover", "assess", "evolve", "explore"]) {
    await page.keyboard.press("ArrowDown");
    await expect(stage).toHaveAttribute("data-beat", beat);
  }
  const handoff = page.getByRole("link", { name: "Open workspace" });
  await expect(handoff).toBeVisible();
  await expect(handoff.locator("linearGradient")).toHaveAttribute("x2", "136");
  if (isMobile) await handoff.tap();
  else await handoff.click();
  await expect(page).toHaveURL(/\/workspace$/);
});
