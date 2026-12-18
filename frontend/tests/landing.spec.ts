import { expect, test, type Page } from "@playwright/test";

declare global {
  interface Window {
    coreFrames: number;
    coreMorph: number[];
    coreDive: number[];
    corePassage: { stage: number; dive: number; dolly: number }[];
    coreArrival: number;
    coreTitle: number[];
    coreGravity: number;
    coreInkFrames: number;
  }
}

const stageSelector = "[data-core-stage]";
const chapters = ["core", "discover", "assess", "evolve", "explore"];
const record = process.env.QYPHRA_RECORD === "1";
test.use({ video: record ? "on" : "off" });

async function instrument(page: Page) {
  await page.addInitScript(() => {
    window.coreFrames = 0;
    window.coreMorph = [];
    window.coreDive = [];
    window.corePassage = [];
    window.coreArrival = 0;
    window.coreTitle = [];
    window.coreGravity = 0;
    window.coreInkFrames = 0;
    const names = new WeakMap<WebGLUniformLocation, string>();
    const gl = WebGL2RenderingContext.prototype;
    const { drawArrays, drawElements, uniform1f, uniformMatrix4fv, getUniformLocation } = gl;
    let dolly = 0;
    gl.getUniformLocation = function (program, name) {
      const location = getUniformLocation.call(this, program, name);
      if (location) names.set(location, name);
      return location;
    };
    gl.uniform1f = function (location, value) {
      if (location && names.get(location) === "uStage") {
        window.coreMorph.push(value);
        if (!window.coreArrival && Math.abs(value - 1) < .00002) window.coreArrival = performance.now();
      }
      if (location && names.get(location) === "uDive") window.coreDive.push(value);
      if (location && names.get(location) === "uTitleIntro") window.coreTitle.push(value);
      if (location && names.get(location) === "uForce") window.coreGravity = value;
      return uniform1f.call(this, location, value);
    };
    gl.uniformMatrix4fv = function (location, transpose, data, offset, length) {
      if (location && names.get(location) === "modelViewMatrix" && "length" in data) {
        dolly = -data[(offset ?? 0) + 14];
      }
      return uniformMatrix4fv.call(this, location, transpose, data, offset, length);
    };
    gl.drawElements = function (mode, count, type, offset) {
      if (mode === this.TRIANGLES && count === 6) window.coreInkFrames++;
      return drawElements.call(this, mode, count, type, offset);
    };
    gl.drawArrays = function (mode, first, count) {
      if (mode === this.POINTS) {
        window.coreFrames++;
        window.corePassage.push({
          stage: window.coreMorph.at(-1) ?? 0,
          dive: window.coreDive.at(-1) ?? 0,
          dolly,
        });
      }
      return drawArrays.call(this, mode, first, count);
    };
  });
}

async function sampleFrames(page: Page, ms: number) {
  return page.evaluate(async (duration) => {
    const before = window.coreFrames;
    await new Promise<void>((done) => setTimeout(done, duration));
    return window.coreFrames - before;
  }, ms);
}

async function waitForShot(page: Page, shot: number) {
  await expect(page.locator(stageSelector)).toHaveAttribute("data-beat", chapters[shot]);
  await expect.poll(() => page.evaluate(() => window.coreMorph.at(-1))).toBeCloseTo(shot, 3);
}

async function swipe(page: Page, direction: number) {
  const client = await page.context().newCDPSession(page);
  try {
    const height = page.viewportSize()!.height;
    const touchPoints = (index: number) => [{ x: 37, y: height * (.5 + direction * (.16 - .053 * index)) }];
    await client.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: touchPoints(0) });
    for (let i = 1; i <= 6; i++) {
      await client.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: touchPoints(i) });
    }
    await client.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  } finally {
    await client.detach();
  }
}

async function advance(page: Page, isMobile: boolean, direction = 1) {
  if (isMobile) await swipe(page, direction);
  else await page.mouse.wheel(0, direction * 115);
}

test.describe("cinematic sequence", () => {
  test("crosses the Event Horizon in both directions and can reverse at the rim", async ({ page, isMobile }, testInfo) => {
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await instrument(page);
    await page.goto("/");
    const stage = page.locator(stageSelector);
    const canvas = stage.locator("canvas");
    await expect(stage).toHaveAttribute("data-scene", "webgl");
    const original = await canvas.elementHandle();

    await advance(page, isMobile);
    await waitForShot(page, 1);
    const forward = await page.evaluate(() => window.corePassage.slice());
    await page.evaluate(() => { window.corePassage = []; });
    await advance(page, isMobile, -1);
    await waitForShot(page, 0);
    const reverse = await page.evaluate(() => window.corePassage.slice());
    const sample = (frames: typeof forward, at: number) =>
      frames.reduce((closest, frame) => Math.abs(frame.stage - at) < Math.abs(closest.stage - at) ? frame : closest);
    const checkpoints = [.22, .32, .42, .55, .57, .8];
    await testInfo.attach("rim-samples", {
      body: JSON.stringify({
        forward: checkpoints.map((at) => sample(forward, at)),
        reverse: checkpoints.map((at) => sample(reverse, at)),
      }),
      contentType: "application/json",
    });
    for (const frames of [forward, reverse]) {
      expect(sample(frames, .22).dolly).toBeGreaterThan(sample(frames, .32).dolly);
      expect(sample(frames, .42).dive).toBeLessThan(.36);
      expect(sample(frames, .57).dive).toBeGreaterThan(.85);
      expect(sample(frames, .57).dolly).toBeLessThan(4.6);
      expect(sample(frames, .8).dive).toBeLessThan(.25);
    }

    await advance(page, isMobile);
    const interrupted = await page.evaluate(async () => new Promise<{ index: number; value: number }>((resolve, reject) => {
      const started = performance.now();
      function observe() {
        const value = window.coreMorph.at(-1) ?? 0;
        if (value >= .52 && value < .59) {
          const index = window.corePassage.length;
          document.dispatchEvent(new WheelEvent("wheel", { deltaY: -115, cancelable: true }));
          resolve({ index, value });
        } else if (performance.now() - started < 3000) requestAnimationFrame(observe);
        else reject(new Error("No rim frame before reversal"));
      }
      requestAnimationFrame(observe);
    }));
    await waitForShot(page, 0);
    const recovered = await page.evaluate((index) => window.corePassage.slice(index), interrupted.index);
    expect(Math.abs(recovered[0].stage - interrupted.value)).toBeLessThan(.12);
    expect(recovered.some(({ dive }) => dive > .55)).toBe(true);
    expect(recovered.at(-1)?.dive).toBeCloseTo(0, 3);
    expect(await canvas.evaluate((node, initial) => node === initial, original)).toBe(true);
  });

  test("reuses the continuous scene through interrupted transitions and the workspace handoff", async ({ page, isMobile }, testInfo) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await instrument(page);
    await page.goto("/");
    const stage = page.locator(stageSelector);
    const canvas = stage.locator("canvas");
    await expect(stage).toHaveAttribute("data-scene", "webgl");
    await expect(stage).toHaveAttribute("data-wordmark", "particles");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Qyphra");
    await expect.poll(() => page.evaluate(() => window.coreTitle.at(-1))).toBeCloseTo(1, 3);
    expect(await page.evaluate(() => window.coreTitle.some((value) => value > .12 && value < .8))).toBe(true);
    await expect.poll(() => page.evaluate(() => window.coreInkFrames)).toBeGreaterThan(2);
    await expect(page.getByRole("heading", { level: 1 })).toHaveCSS("opacity", "0");
    await expect(page.getByRole("button", { name: /previous scene|next scene/i })).toHaveCount(0);
    await expect(page.getByText("Discover. Assess. Evolve.", { exact: true }).first()).toBeVisible();
    const original = await canvas.elementHandle();
    const density = Number(await stage.getAttribute("data-particles"));
    const dpr = await canvas.evaluate((node: HTMLCanvasElement) => node.width / node.clientWidth);
    expect(density).toBeGreaterThanOrEqual(isMobile ? 3_300 : 8_400);
    expect(dpr).toBeLessThanOrEqual(isMobile ? 1.26 : 1.56);

    if (!isMobile) {
      await page.keyboard.press("Tab");
      const skip = page.getByRole("link", { name: "Skip to content" });
      await expect(skip).toBeFocused();
      await skip.blur();
      await page.mouse.move(330, 235);
      await expect.poll(() => page.locator("[data-glyph]").first().evaluate((node) => Number(getComputedStyle(node).opacity))).toBeGreaterThan(.18);
      await expect.poll(() => page.evaluate(() => window.coreGravity)).toBeGreaterThan(.7);
      await page.evaluate(() => document.documentElement.dispatchEvent(new PointerEvent("pointerleave")));
      await expect.poll(() => page.evaluate(() => window.coreGravity)).toBeLessThan(.03);
      await page.mouse.move(351, 242);
    } else {
      await advance(page, true);
      await waitForShot(page, 1);
      await advance(page, true, -1);
      await waitForShot(page, 0);
    }

    const activeFrames = await sampleFrames(page, 500);
    expect(activeFrames).toBeGreaterThan(0);
    expect(activeFrames).toBeLessThanOrEqual(isMobile ? 18 : 35);
    if (record) await page.screenshot({ path: testInfo.outputPath("hero.png") });

    const interruption = await page.evaluate(async () => {
      for (let i = 0; i < 14; i++) document.dispatchEvent(new WheelEvent("wheel", { deltaY: 12, cancelable: true }));
      return new Promise<{ index: number; value: number }>((resolve, reject) => {
        const started = performance.now();
        function observe() {
          const value = window.coreMorph.at(-1) ?? 0;
          if (value > .17 && value < .82) {
            const index = window.coreMorph.length;
            document.dispatchEvent(new WheelEvent("wheel", { deltaY: -95, cancelable: true }));
            resolve({ index, value });
          } else if (performance.now() - started < 2200) requestAnimationFrame(observe);
          else reject(new Error("No intermediate morph found"));
        }
        requestAnimationFrame(observe);
      });
    });
    await waitForShot(page, 0);
    await expect(stage).toHaveAttribute("data-wordmark", "particles");
    expect(await page.evaluate(() => window.coreTitle.at(-1))).toBeCloseTo(1, 3);
    const reversal = await page.evaluate((index) => window.coreMorph.slice(index), interruption.index);
    expect(reversal.length).toBeGreaterThan(3);
    expect(Math.abs(reversal[0] - interruption.value)).toBeLessThan(.23);
    if (!isMobile) {
      await expect.poll(() => page.locator("[data-glyph]").first().evaluate((node) => Number(getComputedStyle(node).opacity))).toBeGreaterThan(.18);
    }
    let firstTransitionMs = 0;
    for (let shot = 1; shot < chapters.length; shot++) {
      const started = shot === 1 ? await page.evaluate(() => {
        window.coreArrival = 0;
        return performance.now();
      }) : 0;
      if (shot === 1 && !isMobile) {
        await page.evaluate(async () => {
          for (let i = 0; i < 14; i++) document.dispatchEvent(new WheelEvent("wheel", { deltaY: 12, cancelable: true }));
          // Separate flicks during the active move must never queue a later scene.
          for (let i = 0; i < 3; i++) {
            await new Promise<void>((resolve) => setTimeout(resolve, 220));
            document.dispatchEvent(new WheelEvent("wheel", { deltaY: 126, cancelable: true }));
          }
        });
      } else await advance(page, isMobile);
      await waitForShot(page, shot);
      if (shot === 1) {
        await expect.poll(() => page.evaluate(() => window.coreArrival)).toBeGreaterThan(0);
        firstTransitionMs = await page.evaluate((time) => Math.round(window.coreArrival - time), started);
        expect(firstTransitionMs).toBeGreaterThanOrEqual(3000);
        expect(firstTransitionMs).toBeLessThan(4000);
      }
      await expect(page.locator(`[data-slide="${chapters[shot]}"]`)).toHaveCSS("opacity", "1");
      expect(await canvas.evaluate((node, old) => node === old, original)).toBe(true);
      if (record) await page.screenshot({ path: testInfo.outputPath(`${chapters[shot]}.png`) });
      await expect(page).toHaveURL(/\/$/);
    }
    const peakDive = await page.evaluate(() => Math.max(...window.coreDive));
    expect(peakDive).toBeGreaterThan(.85);
    await advance(page, isMobile);
    await waitForShot(page, 4);
    expect(await page.evaluate(() => {
      window.scrollTo(0, 400);
      const root = document.documentElement;
      return window.scrollY === 0 && root.scrollHeight <= innerHeight && root.scrollWidth <= innerWidth;
    })).toBe(true);

    await page.evaluate(() => {
      const spacer = document.createElement("div");
      spacer.id = "performance-spacer";
      spacer.style.height = "200vh";
      document.body.append(spacer);
      window.scrollTo(0, document.documentElement.scrollHeight);
    });
    await expect.poll(() => sampleFrames(page, 350)).toBe(0);
    await testInfo.attach("render-sample", {
      body: JSON.stringify({ density, dpr, activeDrawsOver500ms: activeFrames, offscreenDrawsOver350ms: 0, peakDive, firstTransitionMs }),
      contentType: "application/json",
    });
    await page.evaluate(() => document.querySelector("#performance-spacer")?.remove());
    const handoff = page.getByRole("link", { name: "Open workspace" });
    if (isMobile) await handoff.tap();
    else {
      await handoff.focus();
      await page.keyboard.press("Enter");
    }
    await expect(page).toHaveURL(/\/workspace$/);
    expect(errors).toEqual([]);
  });
});

test("visits all five scenes in sequence", async ({ page, isMobile }, testInfo) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await instrument(page);
  await page.goto("/");
  const stage = page.locator(stageSelector);
  await expect(stage).toHaveAttribute("data-wordmark", "particles");
  await expect.poll(() => page.evaluate(() => window.coreTitle.at(-1))).toBeGreaterThan(.53);
  if (record) await page.screenshot({ path: testInfo.outputPath("assembly.png") });
  await expect.poll(() => page.evaluate(() => window.coreTitle.at(-1))).toBeCloseTo(1, 3);
  for (let shot = 0; shot < chapters.length; shot++) {
    if (shot) {
      await advance(page, isMobile);
      if (shot === 1) {
        await expect.poll(() => page.evaluate(() => window.coreMorph.at(-1))).toBeGreaterThan(.24);
        if (record) await page.screenshot({ path: testInfo.outputPath("infall.png") });
      }
    }
    await waitForShot(page, shot);
    await sampleFrames(page, 430);
    if (record) await page.screenshot({ path: testInfo.outputPath(`${chapters[shot]}.png`) });
  }
  await expect(page.getByRole("link", { name: "Open workspace" })).toBeVisible();
});

test("steady 30 Hz keeps the idle hero quality after reload and a sample audit", async ({ page, isMobile }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.addInitScript(() => {
    window.requestAnimationFrame = (callback) => window.setTimeout(() => callback(performance.now()), 34);
    window.cancelAnimationFrame = (handle) => window.clearTimeout(handle);
  });
  await instrument(page);
  await page.goto("/");
  await page.reload();
  const stage = page.locator(stageSelector);
  const canvas = stage.locator("canvas");
  const count = isMobile ? "8800" : "24800";
  const readSize = (node: HTMLCanvasElement) => [node.width, node.height];
  async function checkIdleQuality() {
    await expect(stage).toHaveAttribute("data-scene", "webgl");
    await expect(stage).toHaveAttribute("data-particles", count);
    const backingSize = await canvas.evaluate(readSize);
    const initialDraws = await page.evaluate(() => window.coreFrames);
    await expect.poll(() => page.evaluate((start) => window.coreFrames - start, initialDraws))
      .toBeGreaterThan(26);
    await expect(stage).toHaveAttribute("data-particles", count);
    expect(await canvas.evaluate(readSize)).toEqual(backingSize);
    await expect(canvas).toHaveCSS("opacity", "1");
  }
  await checkIdleQuality();
  await page.getByRole("link", { name: "Explore sample" }).press("Enter");
  await expect(page).toHaveURL(/\/workspace\/sample$/);
  await page.goBack();
  await expect(page).toHaveURL(/\/$/);
  await checkIdleQuality();
});

test("a slow frame schedule reduces particle density and backing resolution", async ({ page, isMobile }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.addInitScript(() => {
    window.requestAnimationFrame = (callback) => window.setTimeout(() => callback(performance.now()), 41);
    window.cancelAnimationFrame = (handle) => window.clearTimeout(handle);
  });
  await page.goto("/");
  const stage = page.locator(stageSelector);
  await expect(stage).toHaveAttribute("data-scene", "webgl");
  await expect(stage).toHaveAttribute("data-particles", isMobile ? "3300" : "8400");
  expect(await stage.locator("canvas").evaluate((canvas: HTMLCanvasElement) => canvas.width / canvas.clientWidth)).toBe(1);
});

test("reduced motion uses static artwork and retains the selected scene when toggled", async ({ page }, testInfo) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  const stage = page.locator(stageSelector);
  await expect(stage.locator("canvas")).toBeHidden();
  await expect(stage).not.toHaveAttribute("data-wordmark", "particles");
  await expect(page.getByRole("heading", { level: 1 })).toHaveCSS("opacity", "1");
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("heading", { name: "Map your cryptography." })).toBeVisible();
  await expect(page.locator("[data-poster='discover']")).toBeVisible();
  if (record) await page.screenshot({ path: testInfo.outputPath("static-discover.png") });
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await expect(stage).toHaveAttribute("data-scene", "webgl");
  await expect(stage).toHaveAttribute("data-beat", "discover");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(stage.locator("canvas")).toBeHidden();
  await page.keyboard.press("ArrowDown");
  await expect(stage).toHaveAttribute("data-beat", "assess");
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await expect(stage).toHaveAttribute("data-scene", "webgl");
  await expect(stage).toHaveAttribute("data-beat", "assess");
});

test("missing WebGL keeps scene navigation and the scan entry point functional", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.addInitScript(() => {
    const getContext = HTMLCanvasElement.prototype.getContext;
    Object.defineProperty(HTMLCanvasElement.prototype, "getContext", {
      value(this: HTMLCanvasElement, kind: string, options?: unknown) {
        return kind === "webgl2" ? null : Reflect.apply(getContext, this, [kind, options]);
      },
    });
  });
  await page.goto("/");
  await expect(page.locator("[data-poster='core']")).toBeVisible();
  await expect(page.locator(stageSelector).locator("canvas")).toBeHidden();
  await expect(page.locator(stageSelector)).not.toHaveAttribute("data-wordmark", "pending");
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("heading", { name: "Map your cryptography." })).toBeVisible();
  await page.keyboard.press("ArrowUp");
  await page.getByRole("link", { name: "Start a scan" }).click();
  await expect(page).toHaveURL(/\/login\?next=%2Fworkspace%2Fnew$/);
});
