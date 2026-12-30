import { chromium } from "playwright";
import assert from "node:assert/strict";
const browser = await chromium.launch({
  executablePath: process.env.CHROME || undefined,
});
try {
  const p = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  p.on("pageerror", (e) => console.log("ERROR", e));
  p.on("console", (m) => {
    if (m.type() === "error" || m.type() === "warning") console.log(m.text());
  });
  p.setDefaultTimeout(12000);
  const loc = (s) => p.locator(s),
    click = (s) => loc(s).first().click(),
    button = (t) =>
      p.getByRole("button", { name: t, exact: true }).first().click();
  const snap = async (name) => {
    await p.waitForTimeout(350);
    await p.screenshot({ path: "/tmp/cog-" + name + ".png" });
  };
  await p.goto("http://127.0.0.1:5173/");
  await loc(".sourceRow").first().waitFor();
  await p.evaluate(() => document.fonts.ready);
  await snap("home");
  assert.equal(await loc(".sourceRow input:checked").count(), 3);
  await click(".suggestions button");
  await loc(".steps .gap").first().waitFor();
  await loc(".report .note").waitFor();
  await snap("qa");
  await loc(".report > .actions").last().waitFor();
  await click(".cite");

  await loc(".sheet mark").first().waitFor();
  await snap("reader");
  const before = await loc(".sheet mark").first().boundingBox();
  const split = await loc(".split").boundingBox();
  await p.mouse.move(split.x + 3, split.y + 20);
  await p.mouse.down();
  await p.mouse.move(split.x - 50, split.y + 20);
  await p.mouse.up();
  await p.waitForFunction(
    (w) =>
      document.querySelector(".sheet mark")?.getBoundingClientRect().width > w,
    before.width,
  );

  await click('[title="Next evidence"]');
  await click('[title="Zoom in"]');
  await click('[title="Close viewer"]');
  await button("New research");
  await button("Compare");
  await click(".suggestions button");
  await loc(".conflict").last().waitFor();
  await loc(".report > .actions").last().waitFor();
  await snap("compare");
  await button("Evidence B");
  await loc(".sheet mark").first().waitFor();
  await click('[title="Close viewer"]');
  await button("Investigate");
  await loc(".report").nth(1).locator(".note").waitFor();

  await button("New research");
  await button("Socratic");
  await button("Clear selection");
  await click(".suggestions button");
  await loc(".experiment").first().waitFor();
  await loc(".report > .actions").last().waitFor();
  await click(".experiment input");
  await p.waitForTimeout(300);
  await p.reload();
  await loc(".experiment input:checked").first().waitFor();
  await snap("socratic");
  await button("Claim support");
  await loc(".report").nth(1).locator(".experiment").first().waitFor();
  await button("History");
  await snap("history");
  await button("Library");
  await snap("library");
  await button("Workspace");
  await button("New research");
  await p.setViewportSize({ width: 390, height: 844 });
  await snap("mobile");
  await p.setViewportSize({ width: 1280, height: 800 });
  await button("History");
  // Remove geometry in a replay response only, forcing the browser to use PDF text ranges.
  await p.route("**/messages", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    for (const m of data.items)
      for (const c of m.run?.citations || []) c.bboxes = [];
    await route.fulfill({ response, json: data });
  });
  await p
    .getByText("Evidence reliability in RAG", { exact: true })
    .first()
    .click();
  await click(".cite");
  await loc(".textLayer span").first().waitFor();
  await loc(".sheet mark").first().waitFor();
  await snap("fallback");
  await click('[title="Close viewer"]');
  await button("New research");
  await click(".suggestions button");
  await click('[title="Stop generation"]');
  await p.getByText("Generation stopped.").waitFor();
  await button("Library");
  const bytes = await (
    await p.request.get("http://127.0.0.1:5173/api/v1/documents/rag/file")
  ).body();
  const unique = Buffer.concat([bytes, Buffer.from("\n% " + Date.now())]);
  const name = "Upload " + Date.now();
  await loc("input[type=file]").setInputFiles([
    { name: name + ".pdf", mimeType: "application/pdf", buffer: unique },
    {
      name: "bad.pdf",
      mimeType: "application/pdf",
      buffer: Buffer.from("invalid"),
    },
  ]);
  const row = loc(".record").filter({ hasText: name });
  await row.locator(".ready").waitFor();
  await row.locator(".paper").click();
  await loc(".textLayer span").first().waitFor();
  await click('[title="Close viewer"]');
  await row.locator("input").check();
  await button("Start research (1)");
  assert.equal(await loc(".sourceRow input:checked").count(), 1);
  await button("Library");
  p.once("dialog", (d) => d.accept());
  await row.locator('[title="Delete paper"]').click();
  await row.waitFor({ state: "hidden" });
  console.log("smoke OK");
} finally {
  await browser.close();
}
