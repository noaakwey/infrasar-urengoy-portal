const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const http = require("node:http");
const { chromium } = require("playwright-core");

const root = path.resolve(__dirname, "..");
const screenshots = process.env.PORTAL_SCREENSHOTS;
const contentType = {
  ".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript; charset=utf-8",
  ".json": "application/json", ".geojson": "application/geo+json", ".md": "text/plain; charset=utf-8", ".png": "image/png",
};

async function exercise(browser, origin, name, width, height) {
  const context = await browser.newContext({ viewport: { width, height }, reducedMotion: "reduce" });
  const realTiles = process.env.PORTAL_REAL_TILES === "1";
  if (!realTiles) await context.route("https://tile.openstreetmap.org/**", async (route) => {
    // The portal's real vector data and UI run unchanged. Avoid relying on a tile CDN to verify them.
    const png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=";
    await route.fulfill({ contentType: "image/png", body: Buffer.from(png, "base64") });
  });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("response", (r) => {
    if (r.url().startsWith(origin) && r.status() >= 400 && !r.url().endsWith("/favicon.ico")) {
      errors.push("static HTTP " + r.status() + " " + r.url());
    }
  });
  await page.goto(origin + "/", { waitUntil: "domcontentloaded", timeout: 30000 });
  await page.waitForFunction(() => document.getElementById("load-status").textContent === "", { timeout: 25000 });
  await page.getByRole("heading", { name: "ИнфраСАР — Новый Уренгой" }).waitFor();
  if (realTiles) await page.locator("#map img.leaflet-tile-loaded").first().waitFor({timeout: 20000});
  assert.match(await page.locator("#ps-count").textContent(), /24\s*285/);
  assert.equal(await page.locator("#date-count").textContent(), "45");
  assert.match(await page.locator("#legend-title").textContent(), /Приоритет обследования/);
  assert.match(await page.locator("#legend-classes").textContent(), /Недостаточно данных/);
  assert.match(await page.locator("#priority-counts").textContent(), /1\s*704/);
  await page.locator("#layer").selectOption("observation");
  assert.match(await page.locator("#legend-title").textContent(), /Надёжность/);
  assert.match(await page.locator("#legend-classes").textContent(), /Знак или класс меняются/);
  await page.locator("#priorities summary").click();
  await page.getByRole("button",{name:/Наблюдение · C\+21\/\+60/}).click();
  assert.match(await page.locator("#area-detail").textContent(), /Наблюдение/);
  await page.locator("#layer").selectOption("gamma");
  assert.match(await page.locator("#legend-title").textContent(), /γ/);
  await page.locator("#near-nurg").click();
  assert.match(await page.locator("#point-title").textContent(), /93472/);
  assert.equal(await page.locator("#plot svg circle").count(),45);
  assert.match(await page.locator("#point-status").textContent(), /подтверждение/);
  assert.match(await page.locator("#area-detail").textContent(), /Низкий приоритет/);
  await page.locator("#compare-mask").check();
  assert.equal(await page.locator("#plot svg circle").count(),90);
  assert.match(await page.locator("#series-caption").textContent(), /одинаковых PS/);
  for (const [name, title] of [["velocity",/мм\/год/],["last",/последней/],["sensitivity",/Чувствительность/],["mask",/Участие/]]) {
    await page.locator("#layer").selectOption(name);
    assert.match(await page.locator("#legend-title").textContent(), title);
  }
  assert.match(await page.locator("#legend-classes").textContent(), /Вне маски/);
  const noMask = await page.evaluate(() => window.STAMPS_PORTAL_DATA.points.find((row) => row[8] === null)[0]);
  await page.locator("#ps-id").fill(String(noMask));
  await page.locator("#find-button").click();
  assert.ok(await page.locator("#compare-mask").isDisabled());
  assert.match(await page.locator("#point-stats").textContent(), /Нет данных/);
  assert.equal(await page.locator("#plot svg circle").count(),45);
  await page.locator("#ps-id").fill("0");
  await page.locator("#find-button").click();
  assert.match(await page.locator("#search-status").textContent(), /отсутствует/);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
  assert.equal(overflow, false);
  const mapBounds = await page.locator("#map").boundingBox();
  assert.ok(mapBounds.width > 270 && mapBounds.height >= 445);
  // Downloads are the actual deliverables, not preview placeholders.
  for (const asset of ["velocity_points.geojson","priority_areas.geojson","portal_metadata.json","executive_summary.json","executive_brief.md"]) {
    const r = await context.request.get(origin + "/" + asset);
    assert.equal(r.status(), 200);
    assert.ok((await r.body()).length > 400);
  }
  assert.deepEqual(errors, []);
  await page.locator("#near-nurg").click();
  await page.locator("#layer").selectOption("priority");
  await page.locator("#fit-scene").click();
  await page.locator("#compare-mask").check();
  await page.evaluate(() => scrollTo(0,0));
  if (screenshots) await page.screenshot({ path: path.join(screenshots, name + ".png"), fullPage: true, animations:"disabled" });
  await context.close();
  console.log(name + " passed");
}

async function main() {
  const server = http.createServer(async (request, response) => {
    try {
      const url = new URL(request.url, "http://localhost");
      const target = path.resolve(root, "." + (url.pathname === "/" ? "/index.html" : url.pathname));
      if (!target.startsWith(root + path.sep)) return response.writeHead(403).end();
      const body = await fs.readFile(target);
      response.writeHead(200, {"content-type":contentType[path.extname(target)] || "application/octet-stream"}).end(body);
    } catch {
      response.writeHead(404).end();
    }
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  let browser;
  try {
    browser = await chromium.launch({ executablePath: process.env.EDGE_EXE, headless: true });
    const origin = "http://127.0.0.1:" + server.address().port;
    await exercise(browser, origin, "desktop", 1440, 1000);
    await exercise(browser, origin, "mobile", 390, 844);
  } finally {
    if (browser) await browser.close();
    server.close();
  }
}
main().catch((e) => { console.error(e); process.exitCode=1; });
