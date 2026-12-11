const assert = require("node:assert/strict");
const { chromium } = require(require.resolve("playwright", { paths: [process.cwd()] }));

const base = process.env.BOARD_BASE || "http://127.0.0.1:3001";
const types = [
  ["employee", "数字员工", "数字员工使用详榜"],
  ["knowledge", "知识库", "知识库 · 使用排行"],
  ["skill", "Skill", "Skill · 使用排行"],
  ["tool", "工具/MCP", "工具/MCP · 使用排行"],
];

async function verify(page) {
  const period = process.env.BOARD_PERIOD || new Date().toISOString().slice(0, 7);
  const [year, month] = period.split("-").map(Number);
  await page.goto("about:blank");
  const [trends] = await Promise.all([
    page.waitForResponse((response) => {
      const url = new URL(response.url());
      return url.pathname === "/api/v1/company-boards/trends" &&
        Number(url.searchParams.get("year")) === year && Number(url.searchParams.get("month")) === month;
    }).then((response) => response.json()),
    page.goto(base + "/leadboard?view=activity&period=" + period),
  ]);
  assert.equal(trends.status_code, 200);
  const facts = trends.data.months.find((point) => point.month === month).rows;
  const choices = page.getByRole("group", { name: "排行资产类型" });
  const details = page.locator("#al-detail:visible");
  assert.equal(await choices.getByRole("button", { name: /数字员工/ }).getAttribute("aria-pressed"), "true");

  for (const [kind, label, title] of types) {
    const selection = choices.getByRole("button", { name: new RegExp(label) });
    await selection.press("Enter");
    assert.equal(await selection.getAttribute("aria-pressed"), "true");
    assert.equal(new URL(page.url()).searchParams.has("detail"), false);

    const ranking = page.getByRole("region", { name: title, exact: true });
    const expanded = page.getByRole("button", { name: /展开详榜/ });
    assert.equal(await ranking.getByRole("columnheader", { name: /好评率/ }).count(), 1);
    assert.equal(await ranking.getByRole("columnheader", { name: /健康程度/ }).count(), Number(kind === "employee"));
    assert.equal(await expanded.getAttribute("data-detail"), "activity-catalog:" + kind);
    const rendered = await ranking.locator("tbody tr").evaluateAll((rows) => rows.flatMap((row) => {
      const asset = row.querySelector('[data-detail^="asset:"]');
      return asset ? [{ id: asset.dataset.detail.slice(6), values: [...row.querySelectorAll("td.wr-num")].map((cell) => cell.textContent.trim()) }] : [];
    }));
    for (const { id, values: [, uses, approval] } of rendered) {
      const usage = facts.filter((row) => row.kind === kind && row.asset_id === id);
      const total = usage.reduce((sum, row) => sum + (kind === "skill" ? row.entered : row.successful), 0);
      const comparable = usage.length && (kind !== "skill" || total);
      assert.equal(uses.replaceAll(",", ""), comparable ? String(total) : "—", id);
      const eligible = usage.reduce((sum, row) => sum + row.eligible_replies, 0);
      const negative = usage.reduce((sum, row) => sum + row.rated_negative, 0);
      if (eligible) {
        assert.ok(Math.abs(parseFloat(approval) - 100 * (eligible - negative) / eligible) < 0.051, id);
      } else {
        assert.equal(approval, "—", id);
      }
    }

    await expanded.click();
    await details.getByRole("heading", { name: label, exact: true }).waitFor();
    assert.equal(new URL(page.url()).searchParams.get("detail"), "activity-catalog:" + kind);
    await details.getByRole("columnheader", { name: "使用次数", exact: true }).waitFor();
    assert.equal(await details.getByRole("columnheader", { name: "好评率", exact: true }).count(), 1);

    await details.locator("[data-back]").click();
    await ranking.waitFor();
    assert.equal(await selection.getAttribute("aria-pressed"), "true");
  }

  if (period === "2000-01") return;
  const skill = choices.getByRole("button", { name: /Skill/ });
  await skill.click();
  await page.getByRole("button", { name: /展开详榜/ }).click();
  const date = new Date(period + "-01T00:00:00Z");
  date.setUTCMonth(date.getUTCMonth() - 1);
  const previous = date.toISOString().slice(0, 7);
  await details.locator("[data-range-picker]").click();
  await page.getByRole("radio", { name: "按月", exact: true }).click();
  await page.getByLabel("按月", { exact: true }).fill(previous);
  await page.getByRole("button", { name: "应用", exact: true }).click();
  await page.waitForURL(url => url.searchParams.get("detailRange") === "month:" + previous);
  await details.locator("[data-back]").click();
  await page.getByRole("region", { name: "Skill · 使用排行", exact: true }).waitFor();
  assert.equal(await skill.getAttribute("aria-pressed"), "true");
}

async function main() {
  assert.ok(process.env.BOARD_SESSION, "Set BOARD_SESSION to an authenticated local Playwright storage state.");
  const browser = await chromium.launch({ channel: "chrome" });
  try {
    const page = await browser.newPage({ storageState: process.env.BOARD_SESSION, viewport: { width: 1600, height: 1000 } });
    page.setDefaultTimeout(12000);
    await verify(page);
    console.log("PASS: four asset rankings, scoped details and restored selection");
  } finally {
    await browser.close();
  }
}

if (require.main === module) main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
module.exports = { verify };
