// Point this at a disposable instance with a fresh mock database.
import { chromium } from "playwright";
import assert from "node:assert/strict";
const url = process.env.COGNIRAG_TEST_URL;
assert(url, "Supply a disposable workspace URL using COGNIRAG_TEST_URL");
const browser = await chromium.launch({
  executablePath: process.env.CHROME || undefined,
});
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 },
  });
  const errors = [],
    runs = [];
  page.on("pageerror", (err) => errors.push(err.message));
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url().endsWith("/runs"))
      runs.push(r.postDataJSON());
  });
  page.setDefaultTimeout(8000);
  const loc = (s) => page.locator(s);
  const click = (s) => loc(s).first().click();
  const button = (name) =>
    page.getByRole("button", { name, exact: true }).first().click();
  const text = async (s) => page.getByText(s).first().waitFor();
  const ready = () =>
    loc(".report").last().locator(":scope > .actions").waitFor();
  const snap = async (name) => {
    if (process.env.COGNIRAG_SCREENSHOTS)
      await page.screenshot({
        path: process.env.COGNIRAG_SCREENSHOTS + "/" + name + ".png",
      });
  };
  await page.goto(url);
  await loc(".sourceRow").first().waitFor();
  assert.equal(await loc("html").getAttribute("lang"), "en");
  await loc("textarea").fill("Unsent draft");
  await button("中文");
  assert.equal(await loc("textarea").inputValue(), "Unsent draft");
  assert.equal(
    await page.evaluate(() => localStorage.getItem("cognirag.language")),
    "zh-CN",
  );
  await page.reload();
  await text("你想探究什么问题？");
  await loc(".sourceRow").first().waitFor();
  assert.equal(await loc("html").getAttribute("lang"), "zh-CN");
  await page.evaluate(() => document.fonts.ready);
  await snap("zh-home");
  for (const lang of ["EN", "中文"]) {
    await button(lang);
    for (const width of [320, 360, 390, 681, 768, 851, 941]) {
      await page.setViewportSize({ width, height: 840 });
      assert(
        await loc("header").evaluate((el) => el.scrollWidth <= el.clientWidth),
        lang + " overflow at " + width,
      );
      if (width === 390) await snap(lang === "EN" ? "en-mobile" : "zh-mobile");
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await click(".help");
  await text("使用 CogniRAG");
  await button("返回工作台");
  await loc("textarea").fill("正在选词");
  await loc("textarea").dispatchEvent("keydown", {
    key: "Enter",
    isComposing: true,
  });
  assert.equal(runs.length, 0);
  await loc("textarea").fill("");
  await click(".suggestions button");
  await loc(".steps").waitFor();
  await button("EN");
  await text("Reasoning process");
  await button("中文");
  await ready();
  await text("三种方法介入的时机不同");
  await click(".timeline > button");
  await text("证据不足");
  await text("第 2 轮");
  await click(".timeline > button");
  await click(".prose .cite");
  await loc(".sheet mark").first().waitFor();
  await page.waitForTimeout(350);
  await snap("zh-reader");
  const quote = await loc(".quote p").innerText();
  assert.match(quote, /RAG retrieves/);
  const mark = await loc(".sheet mark").first().getAttribute("style");
  await button("EN");
  await text("Evidence 1 of");
  assert.equal(await loc(".sheet mark").first().getAttribute("style"), mark);
  assert.equal(await loc(".quote p").innerText(), quote);
  await click('[title="Close viewer"]');
  await button("Regenerate");
  await loc(".report").nth(1).locator(".note").waitFor();
  await ready();
  await text("The three approaches intervene");
  await button("中文");
  // Remove geometry in the browser response only. Test the English text-layer
  // fallback in the saved Chinese answer without changing its stored citations.
  await page.route(
    "**/messages",
    async (route) => {
      const response = await route.fetch();
      const data = await response.json();
      for (const m of data.items)
        for (const c of m.run?.citations || []) c.bboxes = [];
      await route.fulfill({ response, json: data });
    },
    { times: 1 },
  );
  await page.reload();
  await click(".prose .cite");
  await loc(".sheet mark").first().waitFor();
  assert.equal(await loc(".quote p").innerText(), quote);
  assert.match(await loc(".sheet mark").first().getAttribute("style"), /px/);
  await click('[title="关闭阅读器"]');
  await button("新建研究");
  await button("文献对比");
  await click(".suggestions button");
  await ready();
  await text("原文未提及");
  await text("方法假设冲突");
  await text("一次检索是否足够");
  await button("新建研究");
  await button("苏格拉底式探究");
  await button("取消全选");
  await text("无需选择文献");
  await click(".suggestions button");
  await ready();
  await text("实验清单");
  await click(".experiment input");
  await loc(".experiment input:checked").waitFor();
  await button("提高检索覆盖率");
  await loc(".report").nth(1).locator(".experiment").first().waitFor();
  await ready();
  await button("历史会话");
  await click(".record .paper");
  await loc(".experiment input:checked").waitFor();
  await button("文献库");
  assert.equal(await loc("option").first().textContent(), "全部状态");
  await loc("input[type=file]").setInputFiles({
    name: "test.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("invalid"),
  });
  await text("请选择有效的 PDF");
  await button("EN");
  await text("Select a valid PDF");
  assert.deepEqual(
    runs.map((r) => r.options.language),
    ["zh-CN", "en", "zh-CN", "zh-CN", "zh-CN"],
  );
  assert.deepEqual(errors, []);
  console.log(
    "Bilingual UI, requests, PDF highlight, history and upload errors OK",
  );
} finally {
  await browser.close();
}
