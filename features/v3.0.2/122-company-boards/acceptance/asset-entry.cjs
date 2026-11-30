// Exercise the local UI with isolated assets and intercept every write.
const assert = require("node:assert/strict");
const {chromium} = require(require.resolve("playwright", {paths:[process.cwd()]}));
const base = process.env.BOARD_BASE || "http://127.0.0.1:3001";
const year = new Date().getFullYear();
const defaultTopic = "00000000-0000-4000-a000-000000000001";
const topic = "00000000-0000-4000-a000-000000000002";
const category = "00000000-0000-4000-a000-000000000003";
const opts = {year, default_topic:defaultTopic, topics:[{id:defaultTopic,name:"AI先锋行动"},{id:topic,name:"验收采购专题"}],
  categories:[{id:category,name:"采购标准"}]};
async function inlineTopic(scope) {
  const picker = scope.getByRole("combobox",{name:"所属专题",exact:true});
  await picker.waitFor();
  return picker;
}
async function pick(page, control, label) {
  await control.click();
  await page.getByRole("option",{name:label,exact:true}).click();
}
async function verifyHostedApp(page) {
  const appId = "00000000-0000-4000-a000-000000000084";
  const appPath = "/api/v1/apps/" + appId;
  const expected = "/api/v1/company-boards/asset-context/app:" + appId;
  const calls = [];
  const unexpected = [];
  let stored = {revision:3, topic:defaultTopic, scenes:[], profile:{direction:"生产"}, case_name:"", case_fields:{}};
  const reply = (route, data) => route.fulfill({json:{status_code:200,status_message:"success",data}});
  await page.route("**" + appPath + "**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() !== "GET") { unexpected.push(path); return route.abort(); }
    if (path === appPath) return reply(route,{
      app_id:appId, slug:"board-hosted-fixture", name:"托管应用归属验收", description:"生产排程",
      state:"draft", owner_user_id:1, tenant_id:1, current_version_id:null, pending_version_id:null,
      logo:null, create_time:null, update_time:null, entry_url:"", allowed_actions:["edit"]
    });
    if (path.endsWith("/instance")) return reply(route,{observation_state:"no_execution",phase:"stopped"});
    if (path.endsWith("/versions")) return reply(route,{data:[],total:0});
    if (path.endsWith("/secrets")) return reply(route,{revision:0,items:[],updated_at:null,runtime:{
      comparison:"not_running",saved_revision:0,changed_names:[],rebuild_operation:null}});
    if (path.endsWith("/publish-status")) return reply(route,null);
    unexpected.push(path);return route.abort();
  });
  await page.route("**/asset-context/**", async route => {
    const path = decodeURIComponent(new URL(route.request().url()).pathname);
    const verb = route.request().method();
    calls.push([verb,path]);
    if (path !== expected) {unexpected.push(path);return route.abort();}
    if (verb === "GET") return reply(route,{...opts,...stored,categories:opts.categories});
    if (verb === "PUT") {
      const body = route.request().postDataJSON();
      stored = {...body,revision:body.revision+1};
      return reply(route,{revision:stored.revision});
    }
    unexpected.push(verb+" "+path);return route.abort();
  });
  await page.goto(base+"/build/apps/"+appId+"?tab=versions");
  await page.getByRole("tab",{name:"发布",exact:true}).click();
  const picker = await inlineTopic(page);
  await pick(page, picker, "AI先锋行动");
  assert.equal(await page.getByRole("button",{name:"保存",exact:true}).count(),0);
  await pick(page, picker, "验收采购专题");
  await page.getByRole("button",{name:"保存",exact:true}).click();
  await page.getByRole("button",{name:"保存",exact:true}).waitFor({state:"hidden"});
  assert.deepEqual(stored,{year,revision:4,topic});
  await page.reload();
  await picker.waitFor();
  assert.match(await picker.innerText(),/验收采购专题/);
  assert.deepEqual(calls,[["GET",expected],["PUT",expected],["GET",expected]]);
  assert.deepEqual(unexpected,[]);
}

async function main() {
  const browser = await chromium.launch({channel:"chrome"});
  try {
    const page = await browser.newPage({storageState:process.env.BOARD_SESSION, viewport:{width:1440,height:1000}, serviceWorkers:"block"});
    page.setDefaultTimeout(8000);
    await page.addInitScript(() => localStorage.setItem("i18nextLng", "zh-Hans"));
    let creates = 0, writes = 0, data;
    const unsafe = [];
    const savedLibraries = [];
    const skill = {id:27,name:"procurement",display_name:"验收采购技能",description:"采购规则",enabled:true,
      default_checked:false,source:"builtin",preview:"### 采购规则",source_text:"### 采购规则",files:[]};
    const existingAssets = new Map(["knowledge:23", "knowledge:24", "skill:27"].map(key => [key, {revision:4, topic:defaultTopic}]));
    const reply = (route, payload) => route.fulfill({json:{status_code:200,data:payload,status_message:"success"}});
    await page.route("**/api/**", async route => {
      const {pathname,searchParams} = new URL(route.request().url());
      const verb = route.request().method();
      if (!process.env.BOARD_SESSION && pathname === "/api/v1/user/info")
        return reply(route,{user_id:1,user_name:"资产验收",role:"admin",tenant_id:1,leaf_tenant_id:1,
          has_admin_console:true,web_menu:["admin","build","knowledge","create_knowledge"]});
      if (pathname.endsWith("/asset-context/options")) return reply(route,opts);
      const key = decodeURIComponent(pathname).split("/asset-context/")[1];
      if (existingAssets.has(key)) {
        const previous = existingAssets.get(key);
        if (verb === "GET") return reply(route,{...opts,...previous});
        if (verb === "PUT") {
          const next = route.request().postDataJSON();
          assert.equal(next.revision,previous.revision);
          existingAssets.set(key,{...next,revision:next.revision+1});
          return reply(route,{revision:next.revision+1});
        }
      }
      if (pathname === "/api/v1/knowledge" && verb === "GET") {
        const type = Number(searchParams.get("type"));
        return reply(route,{data:[{id:23+type,name:"验收资料库",type,state:1,description:"",
          model:987654,user_name:"资产验收",update_time:"2026-11-30T00:00:00",actions:["visible"]}],
          page_size:20,has_more:false,next_cursor:null});
      }
      if (pathname.endsWith("/my-permissions") && verb === "GET") return reply(route,{actions:["edit","visible"]});
      if (pathname === "/api/v1/linsight/skill" && verb === "GET") return reply(route,{data:[skill],total:1});
      if (pathname === "/api/v1/linsight/skill/procurement" && verb === "GET") return reply(route,skill);
      if (pathname === "/api/v1/llm/knowledge" && verb === "GET") return reply(route,{embedding_model_id:99});
      if (pathname === "/api/v1/knowledge/create" && verb === "POST")
        return reply(route,{id:900000000 + route.request().postDataJSON().type});
      if (decodeURIComponent(pathname).match(/\/asset-context\/knowledge:90000000[01]$/) && verb === "PUT") {
        savedLibraries.push(route.request().postDataJSON());
        return reply(route,{revision:1});
      }
      if (pathname.endsWith("/api/v1/assistant") && verb === "POST") { creates++;return reply(route,{id:"asset-entry-test"}); }
      if (pathname.endsWith("/asset-context/assistant:asset-entry-test") || pathname.endsWith("/asset-context/assistant%3Aasset-entry-test")) {
        if (verb === "PUT") {
          writes++;
          if (writes === 1) return route.fulfill({status:503,json:{detail:"Temporary isolated fixture failure"}});
          data = route.request().postDataJSON();
          return reply(route,{revision:1});
        }
        return reply(route,{...opts,...data,categories:opts.categories,revision:1});
      }
      // Allow the product's read-only POST lookup endpoints while explicitly blocking resource mutations.
      if (["DELETE","PUT","PATCH"].includes(verb) || verb === "POST" && /\/(?:create|save|update|import|copy|action|publish|upload)(?:\/|$)/.test(pathname)) {
        unsafe.push(verb+" "+pathname);return route.abort();
      }
      if (verb === "GET" && /\/assistant\/asset-entry-test$/.test(pathname))
        return reply(route,{id:"asset-entry-test", name:"资产归属验收助手", status:1, prompt:"", desc:"", assistant_name:"资产归属验收助手", tool_list:[], knowledge_list:[]});
      if (!process.env.BOARD_SESSION || verb !== "GET") return reply(route,[]);
      return route.continue();
    });
    await page.goto(base+"/build/apps");
    await page.getByText("新建应用",{exact:true}).first().click();
    const templates=page.getByRole("dialog");
    await templates.getByText("助手",{exact:true}).first().click();
    await templates.getByText("自定义助手",{exact:true}).click();
    const form=page.getByRole("dialog").filter({has:page.locator("#name")});
    await form.locator("#name").fill("资产归属验收助手");
    const picker=await inlineTopic(form);
    assert.match(await picker.innerText(),/AI先锋行动/);
    await pick(page, picker, "验收采购专题");
    for (const label of ["业务方向","代表案例名称","关联计划场景"])
      assert.equal(await form.getByText(label,{exact:true}).count(),0);
    await form.getByRole("button",{name:"创建",exact:true}).click();
    await form.getByRole("alert").filter({hasText:"业务资料未保存"}).waitFor();
    assert.equal(creates,1);
    await form.getByRole("button",{name:"创建",exact:true}).click();
    await page.waitForURL("**/assistant/asset-entry-test");
    assert.equal(creates,1);assert.equal(writes,2);
    assert.deepEqual(data,{year,revision:0,topic});
    await page.goto(base+"/build/apps");
    await page.getByText("新建应用",{exact:true}).first().click();
    await page.getByRole("dialog").getByText("自定义工作流",{exact:true}).click();
    assert.match(await (await inlineTopic(page)).innerText(),/AI先锋行动/);
    for (const [index,kb] of ["文档知识库","QA知识库"].entries()) {
      await page.goto(base+"/filelib");
      await page.getByRole("tab",{name:kb}).first().click();
      const settings = async () => {
        await page.getByRole("row",{name:/验收资料库/}).getByRole("button",{name:"更多",exact:true}).click();
        await page.getByRole("menuitem",{name:"设置",exact:true}).click();
      };
      await settings();
      const edit = page.getByRole("dialog");
      await pick(page, await inlineTopic(edit), "验收采购专题");
      await pick(page, edit.getByRole("combobox",{name:"业务分类",exact:true}), "采购标准");
      await edit.getByRole("button",{name:"确认",exact:true}).click();
      await edit.waitFor({state:"hidden"});
      assert.deepEqual(existingAssets.get("knowledge:"+(23+index)),{year,revision:5,topic,knowledge_category_id:category});
      await settings();
      assert.match(await (await inlineTopic(edit)).innerText(),/验收采购专题/);
      await edit.getByText("采购标准",{exact:true}).waitFor();
      await edit.getByRole("button",{name:"取消",exact:true}).click();
      await page.getByRole("button",{name:"创建",exact:true}).click();
      await inlineTopic(page);
      const choice = page.getByLabel("业务分类",{exact:true});
      await choice.click();
      await page.getByRole("option",{name:"采购标准"}).click();
      for (const label of ["业务方向","看板业务说明","代表案例名称"]) assert.equal(await page.getByLabel(label,{exact:true}).count(),0);
      await page.getByRole("dialog").locator('input[name="name"]').fill("隔离业务分类验收");
      const saved = page.waitForResponse(r=>r.request().method()==="PUT" && decodeURIComponent(r.url()).includes("/asset-context/knowledge:"));
      await Promise.all([saved, page.getByRole("dialog").getByRole("button",{name:"完成创建",exact:true}).click()]);
      assert.deepEqual(savedLibraries.at(-1),{year,revision:0,topic:defaultTopic,knowledge_category_id:category});
    }
    for (const [tab,action] of [["API工具","创建API工具"],["MCP工具","添加MCP服务器"],["技能","新建技能"],["技能","导入技能"]]) {
      await page.goto(base+"/build/tools");
      await page.getByText(tab,{exact:true}).first().click();
      await page.getByText(action,{exact:true}).first().click();
      assert.match(await (await inlineTopic(page)).innerText(),/AI先锋行动/);
    }
    await page.goto(base+"/build/tools");
    await page.getByText("技能",{exact:true}).first().click();
    const firstSkill = page.locator("tbody tr").filter({has:page.getByRole("switch")}).first();
    await firstSkill.locator("td").first().click();
    await page.getByRole("button",{name:/编辑/}).first().click();
    const skillEditor = page.getByRole("dialog").filter({has:page.getByText("编辑技能",{exact:true})});
    await pick(page, await inlineTopic(skillEditor), "验收采购专题");
    assert.equal(await page.getByLabel("Skill 规则摘要",{exact:true}).count(),0);
    await skillEditor.getByRole("button",{name:"保存",exact:true}).click();
    await skillEditor.waitFor({state:"hidden"});
    assert.deepEqual(existingAssets.get("skill:27"),{year,revision:5,topic});
    await firstSkill.locator("td").first().click();
    await page.getByRole("button",{name:/编辑/}).first().click();
    assert.match(await (await inlineTopic(skillEditor)).innerText(),/验收采购专题/);
    await verifyHostedApp(page);
    assert.deepEqual(unsafe,[]);
    console.log("Verified asset creation retries and editing of a hosted app, Skill, document library and QA library.");
  } finally {await browser.close();}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
