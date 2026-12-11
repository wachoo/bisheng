// Run against a local frontend. Without BOARD_SESSION, the fixture supplies a board-only identity.
// From a directory with Playwright installed: node <path-to-this-script>
const assert = require('node:assert/strict');
const { chromium } = require(require.resolve('playwright', { paths: [process.cwd(), __dirname] }));

const base = process.env.BOARD_BASE_URL || 'http://127.0.0.1:3001';
const period = '2026-05', date = '2026-05-22', start = date+'T01:00:00+00:00', end=date+'T01:02:00+00:00';
const topic='e2e-topic', scene='e2e-scene', department=303;
const name='核对部门', runId='e2e00000000000000000000000000001', comment='核对汇总少了一列';
const worker=(i)=>'核对员工'+String(i+1).padStart(2,'0');
const staff=Array.from({length:15},(_,i)=>({id:'assistant:e2e'+String(i+1).padStart(2,'0'),name:worker(i),kind:'employee',
  department_id:department,scene_ids:[scene],monitored:true,success:25-i,failed:0,last:end}));
const named=staff[12];
const other={id:'tool:e2e',kind:'tool',name:'其他部门工具',department_id:null,scene_ids:[],monitored:false,success:0,failed:0,last:null};
const all=[...staff,other], ledger=[
  {id:topic,kind:'topic',year:2026,name:'核对专题',effective_date:'2026-01-01'},
  {id:scene,kind:'scene',year:2026,name:'核对场景',parent_id:topic,effective_date:'2026-01-02'}];
const receipt={id:runId,asset_id:named.id,started_at:start,ended_at:end,status:'success',source:'核对输入摘录',
  output:'核对输出摘录',own:true,issue:{comment},active_seconds:80,department_id:304};
const construction=Array.from({length:25},(_,i)=>({asset_key:staff[i%staff.length].id, name:worker(i), department_id:department, department_name:name, topic_names:["建设专题"], effective_date:i===24?"2025-11-15":i<10?"2026-11-10":"2026-12-01"}));
const trend=(a)=>({kind:'employee',asset_id:a.id,department_id:304,successful:a.successful||a.success,failed:0,
  cancelled:0,entered:0,timed:a.success,active_seconds:a.success*80,linked:a.success,negative:a===named?1:0,eligible_replies:a.success,rated_positive:0,rated_negative:a===named?1:0,tokens:1000,
  rounds:1,output_category:null});
const measures=staff.map(trend);
const point={month:5,rows:measures,files_known:true};
const series={months:Array.from({length:12},(_,i)=>({...point,month:i+1,rows:i===4?measures:[]})),year:point,last90:point};
const overview={year:2026,month:5,cutoff:date,catalog_as_of:'2026-06-01',departments:[{id:department,name},{id:304,name:'使用部门'}],assets:all,
  ledger,strategy:{employee_built:15,scene_launched:1,knowledge_verified:0,knowledge_planned:0},runtime:{
    detail_access:true,scope:'web',observed_runs:25,successful_tasks:25,failed_tasks:0,active_seconds:2000,timed_tasks:25,
    timing_coverage:1,observed_timing_coverage:1,usage:[],department_usage:[],recent_runs:[receipt],tool_success:0,
    tool_failure:0,skill_calls:null,knowledge_success:0,file_outputs:0,code_versions:0,deliverables:0,coverage_note:''},
  satisfaction:{successful:25,linked:25,negative:1,positive_rate:0.96}};

async function verifyImpactLayout(page, setTopicCount) {
  const board = page.locator('.company-board-screen');
  const list = board.getByRole('region', { name: '业务专题列表' });
  const down = board.getByRole('button', { name: '向下查看专题' });
  const up = board.getByRole('button', { name: '向上查看专题' });
  const layout = () => board.evaluate(screen => {
    const business = screen.querySelector('#al-business');
    const bounds = screen.getBoundingClientRect();
    const cards = [...business.querySelectorAll('.al-stat, .al-panel')];
    const rects = cards.map(card => card.getBoundingClientRect().toJSON());
    const chartLabels = [...business.querySelectorAll('.al-production-charts .al-x-axis, .al-cloud-legend')];
    return {
      cards: rects.map(({ x, y, width, height }) => [x, y, width, height]),
      fits: screen.scrollHeight <= screen.clientHeight + 1 &&
        rects.every(rect => rect.top >= bounds.top - 1 && rect.bottom <= bounds.bottom + 1) &&
        chartLabels.every(label => label.getBoundingClientRect().bottom <= label.closest('.al-panel').getBoundingClientRect().bottom + 1),
      scrollTop: screen.scrollTop,
    };
  });

  const sizes = [
    { width: 2560, height: 1347 },
    { width: 1707, height: 898 },
    { width: 1440, height: 900 },
    { width: 1280, height: 720 },
  ];
  for (const viewport of sizes) {
    await page.setViewportSize(viewport);
    let reference;
    for (const count of [1, 6, 24]) {
      setTopicCount(count);
      await page.goto(base + '/leadboard?view=impact');
      await board.locator('.al-bubble').first().waitFor();
      assert.equal(await list.getByRole('button').count(), count);
      const current = await layout();
      assert.ok(current.fits, 'business dashboard must fit the viewport: ' + JSON.stringify({ viewport, count, ...current }));
      assert.equal(current.cards.length, 8);
      if (reference) assert.deepEqual(current.cards, reference, 'topic count must not resize dashboard cards');
      reference = current.cards;

      const overflows = await list.evaluate(el => el.scrollHeight > el.clientHeight + 1);
      if (count === 24) assert.ok(overflows, 'long topic list needs internal scrolling');
      if (overflows) {
        await page.waitForFunction(() => !document.querySelector('[data-topic-scroll="1"]').disabled);
        await down.click();
        await page.waitForFunction(() => !document.querySelector('[data-topic-scroll="-1"]').disabled);
        await up.click();
        await page.waitForFunction(() => document.querySelector('.al-topic-scroll').scrollTop < 1);
        await list.hover();
        await page.mouse.wheel(0, 80);
        await page.waitForFunction(() => document.querySelector('.al-topic-scroll').scrollTop > 1);
        assert.equal((await layout()).scrollTop, 0, 'mouse wheel stays inside the topic list');
        assert.deepEqual((await layout()).cards, reference, 'scrolling does not move dashboard cards');
      } else {
        assert.ok(await down.isDisabled() && await up.isDisabled(), 'no arrows are needed when the list fits');
      }
      if (count === 6 && viewport.width === 1707 && process.env.BOARD_IMPACT_SCREENSHOT) {
        await list.evaluate(el => { el.scrollTop = 0; });
        await page.mouse.move(0, 0);
        await page.screenshot({ path: process.env.BOARD_IMPACT_SCREENSHOT, animations: 'disabled' });
      }
    }
  }
}

async function verify(page) {
  const issue={run_id:runId,asset_id:named.id.slice(10),opened_at:end,resolved_at:null,comment,measure:null};
  const requests=[],unexpected=[],errors=[];
  let canResolve=true, impactTopics=1;
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/api/v1/company-boards/**',async route=>{
    const url=new URL(route.request().url()), p=url.searchParams, endpoint=url.pathname.split('/company-boards/')[1];
    requests.push({endpoint,params:Object.fromEntries(p)});
    const reply=(data)=>route.fulfill({json:{status_code:200,status_message:'SUCCESS',data}});
    switch(endpoint){
      case 'access':return reply({lead:true,monitor:true,resolve:canResolve,manage:canResolve});
      case 'overview':return reply({...overview,
        ledger:[...ledger, ...Array.from({length:impactTopics-1},(_,i)=>({
          ...ledger[0],id:'e2e-topic-'+i,name:'业务专题测试样本 '+(i+1),
        }))],
        detail_range:p.get('detail_range'),strategy:{...overview.strategy,knowledge_categories:[]},
        month:Number(p.get('month'))||5, cutoff:p.get('detail_range')==='month:2025-11'?'2025-11-30':date});
      case 'employee-construction':{
        const r=p.get('detail_range'), dept=p.get('department'), search=p.get('search')||'';
        const rows=construction.filter(a=>(r==='all'||(r==='year'?a.effective_date.startsWith('2026'):a.effective_date.startsWith(r.slice(6))))
          &&(!dept||String(a.department_id)===dept)&&[a.name,a.department_name,...a.topic_names].some(v=>v.includes(search)));
        const size=Number(p.get('page_size')),offset=(Number(p.get('page'))-1)*size;
        return reply({total:rows.length,data:rows.slice(offset,offset+size),departments:overview.departments});
      }
      case 'work-hours':return reply({active_seconds:3600,timed_runs:1,deliverables:1,total:1,data:[]});
      case 'deliverables':return reply({deliverables:1,files_known:true,categories:[{category:'word',count:1}],total:1,data:[]});
      case 'employee-usage':return reply(measures.slice(0,3));
      case 'registers':return reply(staff.map((a,i)=>({id:'reuse'+i,revision:1,year:2026,kind:'scene-asset',name:a.name,
        parent_id:scene,date:'2026-01-01',fields:{asset:a.id}})));
      case 'trends':return reply(p.has('detail_range')?{total:point,buckets:[{...point,key:'2026-05',start_date:'2026-05-01'}],undated_deliverables:0}:series);
      case 'monitoring':{
        const assets=all.filter(a=>(!p.get('kind')||a.kind===p.get('kind'))&&(!p.get('topic')||a.scene_ids.includes(scene))
          &&(!p.get('scene')||a.scene_ids.includes(p.get('scene')))&&(!p.get('department')||String(a.department_id)===p.get('department')));
        return reply({assets,days:[{day:p.get('detail_range')?'2026-05':22,success:assets.reduce((n,a)=>n+a.success,0),failed:0}],
          filters:{topics:[{id:topic,name:'核对专题'}],scenes:[{id:scene,name:'核对场景',topic_id:topic}]}});
      }
      case 'monitoring/feedback':{
        const closed=!!issue.resolved_at, allowed=(!p.get('run_id')||p.get('run_id')===runId)
          &&(!p.get('search')||comment.includes(p.get('search'))||named.name.includes(p.get('search')));
        const stage=p.get('stage')===(closed?'closed':'pending');
        return reply({pending:allowed&&!closed?1:0,closed:allowed&&closed?1:0,rows:canResolve&&allowed&&stage?[issue]:[],details:canResolve});
      }
      case 'monitoring/runs/'+runId:return reply(receipt);
      case 'asset-activity':{
        const run={id:runId,start,end,status:'success'};
        return reply({known:true,last:end,total:1,series:[{date,success:1,failed:0,entered:0}],rows:[run],latest:run});
      }
      case 'feedback/'+runId+'/resolution':
        assert.equal(route.request().method(),'PUT');issue.measure=route.request().postDataJSON().measure;issue.resolved_at=end;
        return reply({});
      default:unexpected.push(endpoint);return route.fulfill({status:404,body:'unexpected test endpoint'});
    }
  });
  await verifyImpactLayout(page, count => { impactTopics = count; });
  impactTopics = 1;
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(base+'/monitorboard?view=monitor&period='+period);
  const home=page.locator('#al-home'), detail=()=>page.locator('#al-detail > div:visible').last();
  const backward=async()=>{await detail().locator('[data-back]').first().click();};
  await home.getByRole('heading',{name:'每日运行趋势'}).waitFor();
  for(const [key,value] of [['topic',topic],['scene',scene],['department',String(department)],['type','employee']]){
    await home.locator('[data-op-field="'+key+'"]').selectOption(value);
  }
  await home.locator('[data-op-drill="all"]').first().click();
  assert.equal(await detail().locator('tbody tr').first().getByRole('button').first().innerText(),staff[0].name+' ↗');
  await detail().getByRole('button',{name:'下一页'}).click();
  const employeeLink=detail().getByRole('button',{name:named.name+' ↗',exact:true});
  await employeeLink.click();
  let workerView=detail();
  // Some viewport sizes display the history behind its own tab.
  let runLink=workerView.getByRole('button',{name:new RegExp(runId)});
  if(!await runLink.count()){
    const recordTab=workerView.getByRole('button',{name:/执行记录|执行日志|最近执行/}).first();
    if(await recordTab.count())await recordTab.click();
  }
  await page.setViewportSize({width:1280,height:600});
  const logLink=workerView.locator(".wm-log").getByRole("button",{name:new RegExp(runId)}).first();
  await logLink.scrollIntoViewIfNeeded();
  const workerY=await page.locator(".company-board-screen").evaluate(el=>el.scrollTop);
  assert(workerY>0,"a real scrolled worker list is required");
  await logLink.click();
  await detail().getByRole('heading',{name:'执行日志'}).waitFor();
  assert.equal(await detail().locator('.fb-excerpt').first().innerText(),receipt.source);
  assert.match(await detail().locator('.wm-steps').innerText(),/开始执行[\s\S]*09:00[\s\S]*执行结束[\s\S]*09:02/);
  await backward();
  await detail().locator(".wm-log").waitFor();
  const restored=await page.locator(".company-board-screen").evaluate(el=>el.scrollTop);
  assert(Math.abs(restored-workerY)<3,"worker scroll "+workerY+" became "+restored);
  await backward();
  await detail().getByRole('button',{name:named.name+' ↗',exact:true}).waitFor();
  assert.match(await detail().locator('.al-paging').innerText(),/2\s*\/\s*2/);
  await backward();
  assert.equal(await home.locator('[data-op-field="department"]').inputValue(),String(department));
  assert.equal(await home.locator('[data-op-field="scene"]').inputValue(),scene);
  assert.ok(requests.some(x=>x.endpoint==='monitoring'&&x.params.topic===topic&&x.params.scene===scene&&x.params.kind==='employee'
    &&x.params.department===String(department)),'scoped monitoring request');
  assert.ok(requests.some(x=>x.endpoint==='asset-activity'&&x.params.asset===named.id&&!x.params.department),'asset owner does not restrict use by other departments');

  await home.locator('[data-feedback-open]').click();
  await detail().locator('[data-search]').fill('少了一列');
  await detail().getByRole('button',{name:comment+' ↗',exact:true}).click();
  const draft='已复核验收样本，仅在当前浏览器测试中保存。';
  await detail().locator('textarea').fill(draft);
  await detail().getByRole('button',{name:new RegExp(runId)}).click();
  await detail().getByRole('heading',{name:'单次执行'}).waitFor();
  await backward();assert.equal(await detail().locator('textarea').inputValue(),draft);
  await detail().locator('[data-feedback-close]').click();
  await detail().getByText(draft,{exact:true}).waitFor();
  await backward();
  await detail().getByRole('button',{name:'已处理',exact:true}).click();
  await detail().getByRole('button',{name:comment+' ↗',exact:true}).waitFor();
  assert.equal(issue.measure,draft);
  await page.goto(base+'/leadboard?view=strategy');
  const beforeConstruction=requests.length;
  await home.getByRole('button',{name:'查看年度数字员工建设台账'}).click();
  const ranges=()=>new URL(page.url()).searchParams.getAll('detailRange');
  const picker=()=>detail().locator('[data-range-picker]');
  const selectRange=async label=>{
    await picker().click();
    await page.getByRole('radio',{name:label,exact:true}).click();
  };
  assert.deepEqual(ranges(),['all']);
  await detail().getByRole('button',{name:'下一页'}).click();
  await detail().getByRole('cell',{name:'2025-11-15'}).waitFor();
  assert.equal(requests.slice(beforeConstruction).filter(q=>['overview','registers','trends'].includes(q.endpoint)&&q.params.detail_range).length,0);
  await detail().getByRole('button',{name:worker(24),exact:true}).click();
  await detail().locator('.wm-log').waitFor();
  assert.deepEqual(ranges(),['all','all']);
  await selectRange('本年');
  assert.deepEqual(ranges(),['all','year']);
  await backward();
  await detail().getByRole('cell',{name:'2025-11-15'}).waitFor();
  assert.match(await detail().locator('.al-paging').innerText(),/2\s*\/\s*2/);
  await detail().getByRole('combobox').selectOption(String(department));
  await detail().getByRole('textbox').fill('建设专题');
  await selectRange('本年');
  await detail().getByText(/共\s*24\s*条/).waitFor();
  assert.equal(await detail().getByRole('textbox').inputValue(),'建设专题');
  assert.equal(await detail().getByRole('combobox').inputValue(),String(department));
  await selectRange('按月');
  await page.locator('input[type=month]:visible').fill('2025-11');
  await page.getByRole('button',{name:'应用',exact:true}).click();
  await detail().getByRole('cell',{name:'2025-11-15'}).waitFor();
  assert.deepEqual(ranges(),['month:2025-11']);
  const employeeRequest=requests.filter(x=>x.endpoint==='employee-construction').at(-1).params;
  assert.equal(employeeRequest.page,'1');
  assert.equal(employeeRequest.department,String(department));
  assert.equal(employeeRequest.search,'建设专题');
  await page.reload();
  await detail().getByRole('cell',{name:'2025-11-15'}).waitFor();
  assert.deepEqual(ranges(),['month:2025-11']);
  await backward();
  await home.getByRole('button',{name:'查看年度数字员工建设台账'}).waitFor();
  const homeRequests=requests.filter(x=>x.endpoint==='overview'&&!x.params.detail_range);
  assert.equal(Number(homeRequests.at(-1).params.month),12);
  await home.getByRole('button',{name:'查看11月新增的数字员工',exact:true}).click();
  await detail().getByText(/共\s*10\s*条/).waitFor();
  assert.deepEqual(ranges(),['month:2026-11']);

  await page.goto(base+'/leadboard?view=impact&detail=labor:11&period=2025-11');
  await detail().getByText('2025-11',{exact:false}).first().waitFor();
  await selectRange('自选日期');
  const dates=page.locator('input[type=date]:visible');
  await dates.nth(0).fill('2026-11-29');await dates.nth(1).fill('2026-12-02');
  await page.getByRole('button',{name:'应用',exact:true}).click();
  await detail().locator('[data-detail="deliveries:all"]').click();
  const custom='dates:2026-11-29..2026-12-02';
  assert.deepEqual(ranges(),[custom,custom]);
  await detail().getByText('交付物产出与 Token 消耗').waitFor();
  for(const endpoint of ['work-hours','deliverables']){
    const req=requests.filter(x=>x.endpoint===endpoint).at(-1).params;
    assert.equal(req.start_date,'2026-11-29');assert.equal(req.end_date,'2026-12-02');
  }
  assert.ok(requests.some(x=>x.endpoint==='trends'&&x.params.detail_range===custom));
  await page.goBack();
  await detail().locator('[data-detail="deliveries:all"]').waitFor();
  assert.deepEqual(ranges(),[custom]);
  await page.goForward();
  await detail().getByText('交付物产出与 Token 消耗').waitFor();
  assert.deepEqual(ranges(),[custom,custom]);
  await page.goto(base+'/monitorboard?detail=monitor:feedback:pending&detail=monitor:issue:'+runId+'&detailRange=all&detailRange=all');
  await detail().getByRole('heading',{name:'反馈内容'}).first().waitFor();
  await selectRange('本年');
  await detail().getByText('反馈问题清单').waitFor();
  assert.deepEqual(ranges(),['year']);
  assert.ok(requests.some(x=>x.endpoint==='monitoring/feedback'&&x.params.detail_range==='year'&&!x.params.run_id));
  const direct=async (board,target,range='year')=>{
    const before=requests.length;
    const query=new URLSearchParams({detail:target,title:target,detailRange:range});
    await page.goto(base+'/'+board+'board?'+query);
    const layer=detail();
    await layer.locator('[data-range-picker]').waitFor();
    return {layer,before};
  };
  for(const [target,endpoint] of [
    ['activity-catalog','trends'],['activity-catalog:employee','trends'],['activity-catalog:knowledge','trends'],
    ['activity-catalog:skill','trends'],['activity-catalog:tool','trends'],['departments','trends'],
    ['department:'+department+'?view=usage','trends'],['strategy:active','overview'],['strategy:knowledge','overview'],
    ['strategy:construction','overview'],['applications:year','trends'],['ratings','trends'],['topic-operations:'+topic,'monitoring'],
  ]){
    const {layer,before}=await direct('lead',target);
    await layer.locator('table').first().waitFor();
    await page.waitForFunction(()=>document.readyState==='complete');
    assert.ok(requests.slice(before).some(q=>q.endpoint===endpoint&&q.params.detail_range==='year'),target+' scoped '+endpoint);
    assert.equal(requests.slice(before).filter(q=>['overview','registers','trends','monitoring'].includes(q.endpoint)&&!q.params.detail_range).length,0,
      'hidden home sent a request for '+target);
  }
  await direct('lead','asset:'+named.id+'?window=month&month=11','month:2027-99');
  await detail().locator('.wm-log').waitFor();
  assert.deepEqual(ranges(),['all']);
  await page.goto(base+'/leadboard?period=2025-11&detail='+encodeURIComponent('asset:'+named.id+'?window=month&month=11'));
  await detail().locator('.wm-log').waitFor();
  assert.deepEqual(ranges(),['month:2025-11']);
  assert.ok(requests.some(q=>q.endpoint==='asset-activity'&&q.params.detail_range==='month:2025-11'));
  await direct('lead','activity-catalog','month:2025-11');
  await detail().getByText('历史目录展示当前仍在目录内的资产，缺少首发日期时按创建日期筛选。').waitFor();
  await page.goto(base+'/leadboard?view=impact');
  await home.locator('[data-detail="topic-operations:'+topic+'"]').click();
  await detail().getByRole('button',{name:'下一页'}).click();
  assert.match(await detail().locator('.al-paging').innerText(),/2\s*\/\s*2/);
  await selectRange('本年');
  await page.waitForURL(url=>url.searchParams.get('detailRange')==='year'&&!url.searchParams.has('om-page'));
  await detail().getByRole('button',{name:staff[0].name+' ↗',exact:true}).waitFor();
  assert.match(await detail().locator('.al-paging').innerText(),/1\s*\/\s*2/);
  canResolve=false;
  await page.goto(base+'/monitorboard');
  await home.locator('[data-feedback-open]').waitFor();
  assert.equal(await home.locator('[data-feedback-open]').isDisabled(),true);
  const beforeRestricted=requests.length;
  await direct('monitor','monitor:feedback:pending');
  await detail().getByText('反馈处置明细仅对具有处置权限的账号开放。').waitFor();
  assert.equal(requests.slice(beforeRestricted).filter(q=>q.endpoint==='monitoring/feedback').length,0);
  canResolve=true;
  // Exercise the optional Japanese configuration inside this fixture only.
  await page.route('**/assets/bisheng/config.js*',async route=>{
    const response=await route.fetch();
    await route.fulfill({response,body:(await response.text())+'\nwindow.APP_CONFIG.disableJa=false;'});
  });
  for(const [language,label,yearLabel] of [['en-US','Reporting range','This year'],['ja','集計期間','今年']]){
    await page.evaluate(locale=>sessionStorage.setItem('fixtureLanguage',locale),language);
    await direct('lead','strategy:annual','all');
    const trigger=detail().getByRole('button',{name:new RegExp(label)});
    await trigger.click();
    await page.getByRole('radio',{name:yearLabel,exact:true}).click();
    assert.deepEqual(ranges(),['year']);
    assert.match(await trigger.innerText(),new RegExp(yearLabel));
  }
  assert.deepEqual(unexpected,[]);assert.deepEqual(errors,[]);
}
async function main(){
  const state=process.env.BOARD_SESSION;
  const browser=await chromium.launch({channel:process.env.BOARD_BROWSER||'chrome',headless:true});
  try{const context=await browser.newContext({storageState:state,serviceWorkers:'block',locale:'zh-CN',viewport:{width:1440,height:1000}});
    const page=await context.newPage();page.setDefaultTimeout(30000);
    await page.clock.setFixedTime(new Date('2026-12-08T04:00:00Z'));
    await page.addInitScript(()=>localStorage.setItem('i18nextLng',sessionStorage.getItem('fixtureLanguage')||'zh-Hans'));
    if(!state) await page.route('**/api/**',route=>{
      const path=new URL(route.request().url()).pathname;
      const identity={user_id:7,user_name:'看板验收',role:'user',tenant_id:1,leaf_tenant_id:1,has_admin_console:true,
        web_menu:['company_monitorboard','company_leadboard']};
      if(path.includes('/company-boards/'))return route.fallback();
      const data=path==='/api/v1/user/info'?identity:{};
      return route.fulfill({json:{status_code:200,status_message:'SUCCESS',data}});
    });
    await verify(page);
    console.log('PASS: fixed impact layout, topic scrolling, monitor filters, ledger pagination, employee execution, private excerpts, feedback drafts, date ranges, refresh and browser history');
  }finally{await browser.close();}
}
if(require.main===module)main().catch(e=>{console.error(e);process.exitCode=1;});
module.exports={verify};
