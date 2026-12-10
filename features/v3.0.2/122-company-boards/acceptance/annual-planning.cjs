// Run from the project workspace. All writes go exclusively to the disposable fixture.
const assert = require("node:assert/strict");
const path = require("node:path");
const evidence = name => path.join(process.env.BOARD_EVIDENCE_DIR || path.join(__dirname, "../screenshots/parity"), name);
const { chromium } = require(require.resolve("playwright", {paths:[process.cwd()]}));
const base = "http://127.0.0.1:3001";
const fixture = "http://127.0.0.1:17862";
const route = "/api/v1/company-boards/";
const year = 2026;

async function main() {
  const browser = await chromium.launch({channel:"chrome"});
  try {
    const context = await browser.newContext({storageState:process.env.BOARD_SESSION, serviceWorkers:"block",
                                              viewport:{width:1440,height:960}});
    await context.route("**/api/v1/company-boards/**", async r => {
      const req = r.request(), u = new URL(req.url());
      const opts = {method:req.method(), ...(req.postData() ? {data:req.postData(), headers:{"Content-Type":"application/json"}} : {})};
      const response = await context.request.fetch(fixture + u.pathname + u.search,opts);
      await r.fulfill({response});
    });
    async function read(path) {
      const response=await context.request.get(fixture + route + path);
      const body=await response.json();
      assert.equal(body.status_code,200);
      return body.data;
    }
    const data=await read("planning/" + year);
    assert.equal(fixture, "http://127.0.0.1:17862");
    const [owner,...support]=data.departments;
    assert.deepEqual(data.departments.map(d=>d.name),["验证部门","支持单位甲","支持单位乙"]);
    // The persisted May run belongs to subgroup 82 under the lead unit.
    const may = await read("overview?board=lead&year="+year+"&month=5");
    assert.deepEqual(may.runtime.department_usage,[{department_id:owner.id,count:1}]);
    const mayTrends = await read("trends?board=lead&year="+year+"&month=5");
    assert(mayTrends.year.rows.some(row=>row.kind==="employee" && row.department_id===owner.id));
    const assetQuery = "asset-activity?asset=assistant%3A1&board=lead&year="+year+"&month=5&department=";
    const detail = await read(assetQuery+owner.id);
    assert.equal(detail.total,1);
    assert.equal(detail.rows[0].id,"sample");
    assert(support.length>=2,"Fixture needs one lead and two supporting departments");
    const page=await context.newPage();
    page.setDefaultTimeout(9000);
    const repeat=data.items.some(item => item.name === "智慧供应链");
    const suffix=repeat ? "（" + Date.now().toString(36) + "）" : "";
    const names={topic:"智慧供应链"+suffix, scene:"采购报价比对"+suffix, kb:"工程技术"+suffix};
    const dialog=page.getByRole("dialog",{name:/^(新增|编辑)/});
    const button=name=>page.getByRole("button",{name,exact:true});
    async function pick(id,name) {
      await page.locator(id).click();
      await page.locator(id+"-listbox").getByRole("option",{name,exact:true}).click();
    }
    async function save() {
      await dialog.getByRole("button",{name:"保存",exact:true}).click();
      await dialog.waitFor({state:"hidden"});
    }
    await page.goto(base+"/board-ledger/annual?year="+year);
    const oldScene = data.items.find(item=>item.id==="88c0e5dd-a52d-446d-bf4f-6109971f938e");
    assert.equal(oldScene.department_id,null);
    await button("编辑"+oldScene.name).click();
    const revisedName = oldScene.name === "历史合同审核" ? "历史合同要点复核" : "历史合同审核";
    await page.locator("#plan-name").fill(revisedName);
    const savedLegacy = page.waitForRequest(req=>req.method()==="PUT" && req.url().endsWith("/planning/"+year));
    await save();
    assert.equal((await savedLegacy).postDataJSON().department_id,null);
    const savedSceneWithoutUnit = (await read("planning/"+year)).items.find(item=>item.id===oldScene.id);
    assert.equal(savedSceneWithoutUnit.name,revisedName);
    assert.equal(savedSceneWithoutUnit.department_id,null);
    await button("编辑年度目标").click();
    await page.locator("#plan-employees").fill("15");
    await page.locator("#plan-scenes").fill("7");
    await save();
    await button("新增专题").click();
    await page.locator("#plan-name").fill(names.topic);
    await save();
    await page.locator(".plan-topic").filter({has:page.getByRole("heading",{name:names.topic,exact:true})})
      .getByRole("button",{name:"新增场景计划"}).click();
    await page.locator("#plan-name").fill(names.scene);
    for (const field of ["#plan-owner", "#plan-supports"]) {
      await page.locator(field).click();
      const options = page.locator(field + "-listbox").getByRole("option");
      await options.first().waitFor();
      assert.deepEqual(await options.allTextContents(), data.departments.map(d=>d.name));
      await page.locator(field).press("Escape");
    }
    await pick("#plan-owner",owner.name);
    await page.locator("#plan-date").fill("2026-05-31");
    await page.locator("#plan-actual").fill("2026-06-10");
    async function toggleOptions(id, names) {
      const picker = dialog.locator(id);
      await picker.click();
      const list = page.locator(id+"-listbox");
      for (const name of names) await list.getByRole("option",{name,exact:true}).click();
      await picker.press("Escape");
    }
    assert.equal(await dialog.getByText("高价值场景认定",{exact:true}).count(),0);
    assert.equal(await dialog.locator('input[type="date"]').count(),2);
    await toggleOptions("#plan-supports", support.slice(0,2).map(unit => unit.name));
    await save();
    const row=page.getByRole("row").filter({hasText:names.scene});
    await row.getByRole("button",{name:"编辑"+names.scene}).click();
    const linked = [data.assets.find(a => a.id==="assistant:1"),data.assets.find(a => a.id==="knowledge:1")];
    assert(linked.every(Boolean),"Fixture needs a published employee and knowledge library");
    const choices = [linked[0].name+" · 助手",linked[1].name+" · 知识库"];
    await toggleOptions("#plan-assets",choices);
    await save();
    await page.reload();
    await row.waitFor();
    for (const entry of [owner,...support.slice(0,2),...linked]) assert((await row.innerText()).includes(entry.name));
    await page.screenshot({path:evidence("annual-plan-sample.png"), animations:"disabled"});
    await row.getByRole("button",{name:"编辑"+names.scene}).click();
    await toggleOptions("#plan-assets",[choices[1]]);
    await save();
    const afterEdit=await read("planning/"+year);
    const edited=afterEdit.items.find(item => item.name===names.scene);
    assert.equal(Object.hasOwn(edited,"recognition"),false);
    assert.deepEqual(edited.asset_keys,[linked[0].id]);
    assert.deepEqual([...edited.support_department_ids].sort(),support.slice(0,2).map(d=>d.id).sort());
    const before=await read("overview?board=lead&year=2026&month=5");
    const later=await read("overview?board=lead&year=2026&month=6");
    assert.equal(later.strategy.scene_target,7);
    assert.equal(later.strategy.employee_target,15);
    assert(later.strategy.scene_launched > before.strategy.scene_launched);
    const savedScene=later.ledger.find(s=>s.kind==="scene" && s.name===names.scene);
    assert.equal(savedScene.department_id,owner.id);
    const regs=await read("registers?board=lead&year=2026&month=6");
    assert.equal(regs.filter(r=>r.kind==="scene-team" && r.parent_id===savedScene.id).length,2);
    assert.equal(regs.filter(r=>r.kind==="recognition" && r.parent_id===savedScene.id).length,0);

    for (const [target,title] of [["uses","本年使用次数"],["users","服务用户数"]]) {
      await page.goto(base+"/leadboard");
      const metric = page.locator('[data-capacity="'+target+'"]');
      await metric.waitFor();
      assert((await metric.innerText()).includes(title));
      assert.equal(await metric.locator("b").innerText(),"1");
      await metric.click();
      const detail = page.locator("#al-detail:visible");
      await detail.getByText("场景关联数字员工服务明细",{exact:true}).first().waitFor();
      const entry = detail.getByRole("row").filter({hasText:linked[0].name}).filter({hasText:names.scene});
      await entry.waitFor();
      assert.deepEqual((await entry.locator("td").allTextContents()).slice(-2),["1","1"]);
    }

    await page.goto(base+"/board-ledger/knowledge?year="+year);
    await button("新增分类计划").click();
    await page.locator("#plan-name").fill(names.kb);
    await page.locator("#plan-quantity").fill("5");
    await page.locator("#plan-date").fill("2026-12-31");
    await save();
    const plans = await read("planning/" + year);
    const category = plans.items.find(item => item.kind === "collection" && item.name === names.kb);
    assert.equal(category.target, 5);
    const asset = await read("asset-context/knowledge:1");
    const result = await context.request.put(fixture + route + "asset-context/knowledge:1", {data:{
      year, topic: asset.topic, revision:asset.revision || 0, knowledge_category_id:category.id
    }});
    assert.equal((await result.json()).status_code, 200);
    await page.reload();
    await page.getByText(names.kb,{exact:true}).first().waitFor();
    await page.screenshot({path:evidence("knowledge-plan-sample.png"), animations:"disabled"});
    const report = await read("overview?board=lead&year=" + year);
    const group = report.strategy.knowledge_categories.find(row => row.id === category.id);
    assert.equal(group.completed, 1);
    assert.equal(group.target, 5);
    const monitor = await read("overview?board=monitor&year=" + year);
    assert.equal(monitor.strategy, null);
    for (const board of [report, monitor]) {
      assert.equal(board.assets.find(asset => asset.id === "knowledge:1").knowledge_category_name, names.kb);
    }
    assert.equal((await read("planning/" + year)).knowledge_progress.find(row=>row.id===category.id).completed,1);
    await page.goto(base+"/leadboard?detail=strategy:knowledge&title=知识接入清单");
    await page.getByText(names.kb,{exact:true}).first().waitFor();
    for (const employee of ["验证员工","验证备选员工",null]) {
      await page.goto(base+"/board-ledger/annual?year="+year);
      const topicPanel = page.locator(".plan-topic").filter({has:page.getByRole("heading",{name:"AI先锋行动",exact:true})});
      const star = topicPanel.getByRole("button", {name:/AI先锋行动.*重点/});
      if (await star.getAttribute("aria-pressed") !== "true") {
        await star.click();
        await topicPanel.locator('button[aria-pressed="true"]').waitFor();
      }
      const selector = topicPanel.getByRole("combobox",{name:"代表案例数字员工"});
      if (employee) {
        await selector.click();
        await page.getByRole("option",{name:employee,exact:true}).click();
      } else {
        await selector.hover();
        await topicPanel.getByLabel("清除",{exact:true}).click();
      }
      const saved = page.waitForResponse(r => r.request().method()==="PUT" && r.url().includes("/representatives/"));
      await topicPanel.getByRole("button",{name:"保存",exact:true}).click();
      assert.equal((await (await saved).json()).status_code,200);
      await page.goto(base+"/leadboard");
      assert.equal(await page.locator(".focus-topic-name").innerText(), "AI先锋行动");
      const summary = page.locator("#strategy-cockpit .brief");
      if (employee) {
        await summary.getByRole("heading",{name:employee,exact:true}).waitFor();
        if (employee === "验证员工") {
          await page.screenshot({path:evidence("topic-representative-sample.png"), animations:"disabled"});
        }
        await summary.getByRole("button",{name:/查看数字员工/}).click();
        await page.locator("#al-detail:visible").getByText(employee,{exact:true}).first().waitFor();
      } else {
        await summary.getByText("此专题尚未选择代表案例数字员工。",{exact:true}).waitFor();
      }
    }
    await page.goto(base+"/board-ledger/annual?year="+year);
    const archivedName = "阶段性采购专项" + suffix;
    await button("新增专题").click();
    await page.locator("#plan-name").fill(archivedName);
    await save();
    const archivedPanel = page.locator(".plan-topic").filter({has:page.getByRole("heading",{name:archivedName,exact:true})});
    const mark = archivedPanel.locator("button[aria-pressed]");
    for (const state of ["true","false"]) {
      await mark.click();
      await archivedPanel.locator('button[aria-pressed="'+state+'"]').waitFor();
      const item = (await read("planning/"+year)).items.find(row=>row.name===archivedName);
      assert.equal(item.is_featured,state==="true");
    }
    await archivedPanel.getByRole("button",{name:"删除「"+archivedName+"」",exact:true}).click();
    await page.getByRole("dialog").getByRole("button",{name:"删除专题",exact:true}).click();
    await archivedPanel.waitFor({state:"detached"});
    assert(!(await read("planning/"+year)).items.some(row=>row.name===archivedName));
    // A saved work estimate link opens the runtime hours ledger.
    await page.goto(base + "/leadboard?" + new URLSearchParams({
      period: year + "-05", detail: "labor:year", laborMode: "equiv", title: "等效人工工作量",
    }));
    await page.getByRole("heading", {name:"数字员工总工时", exact:true}).waitFor();
    await page.getByRole("heading", {name:"执行记录", exact:true}).waitFor();
    console.log("Annual plans, departments, classified knowledge, and both board projections reconciled. Representative selected, replaced, opened and cleared. Topic starred, unstarred and archived. The saved hours link opens the runtime ledger.");
  } finally { await browser.close(); }
}
main().catch(e=>{console.error(e);process.exitCode=1;});
