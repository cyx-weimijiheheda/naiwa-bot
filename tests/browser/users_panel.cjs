const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const path = require('node:path');
const root = path.resolve(__dirname, '../..');
const base = `http://127.0.0.1:${process.env.USERS_TEST_PORT || '19090'}`;
const server = spawn(process.env.PYTHON || path.join(root, '.venv/bin/python'), [path.join(__dirname, 'users_panel_server.py')], {cwd:root, stdio:['ignore','ignore','pipe']});
let stderr = ''; server.stderr.on('data', chunk => stderr += chunk);
async function ready() {
  for (let i=0;i<100;i++) {
    if (server.exitCode !== null) throw new Error(stderr || 'Test server exited');
    try {if ((await fetch(base)).ok) return;} catch (_) {}
    await new Promise(resolve=>setTimeout(resolve,100));
  }
  throw new Error('User test server did not start');
}
let browser;
(async()=>{
  try {
    await ready();
    browser = await chromium.launch({executablePath:process.env.CHROMIUM || '/usr/bin/chromium-browser',headless:true,args:['--no-sandbox']});
    const page = await browser.newPage({viewport:{width:1280,height:900}});
    const errors=[]; page.on('pageerror',error=>errors.push(error.message));
    await page.goto(base);
    await page.click('[data-tab="users"]');
    await page.waitForSelector('.user-row[data-qq="20002"]');
    const row = qq=>page.locator(`.user-row[data-qq="${qq}"]`);
    assert.equal(await row('20002').locator('select').inputValue(),'unlisted');
    assert.match(await row('20002').innerText(),/未授权（静默）/);
    assert.match(await row('20002').innerText(),/文件夹：20002/);
    assert.equal(await page.evaluate(()=>Boolean(window.pwned)),false);
    await page.click('#userAdd summary');
    await page.fill('#userAddQQ','40004');
    await page.fill('#userAddNote','手动添加的用户');
    await page.selectOption('#userAddPermission','chat');
    await page.click('#userAddSave');
    await row('40004').waitFor();
    assert.match(await row('40004').innerText(),/当前：仅聊天/);
    await row('40004').locator('select').selectOption('sandbox');
    await row('40004').getByRole('button',{name:'保存权限'}).click();
    await page.waitForFunction(()=>state.users.entries.find(user=>user.qq==='40004')?.permission==='sandbox');
    assert((await (await fetch(base+'/test/users/state')).json()).sandbox.includes('40004'));

    // 两个用户的未保存编辑不因保存其中一位而丢失。
    await row('30003').locator('.user-note').fill('保留这个编辑');
    await row('20002').locator('select').selectOption('sandbox');
    await row('20002').getByRole('button',{name:'保存权限'}).click();
    await page.waitForFunction(()=>state.users.entries.find(user=>user.qq==='20002')?.permission==='sandbox');
    assert.equal(await row('30003').locator('.user-note').inputValue(),'保留这个编辑');

    await row('20002').getByRole('button',{name:'清空工作区'}).click();
    const confirmation = page.getByRole('textbox',{name:'确认 QQ 号'});
    await confirmation.fill('30003');
    assert(await page.getByRole('button',{name:'清空该工作区',exact:true}).isDisabled());
    await confirmation.fill('20002');
    await page.getByRole('button',{name:'清空该工作区',exact:true}).click();
    await page.waitForFunction(()=>state.users.entries.find(user=>user.qq==='20002')?.workspace.files===0);
    let snapshot = await (await fetch(base+'/test/users/state')).json();
    assert(snapshot.target_exists && snapshot.target_files===0 && snapshot.other_files===2);
    await row('20002').getByRole('button',{name:'删除用户',exact:true}).click();
    await confirmation.fill('20002');
    await page.getByRole('button',{name:'删除用户和工作区',exact:true}).click();
    await row('20002').waitFor({state:'detached'});
    snapshot = await (await fetch(base+'/test/users/state')).json();
    assert(!snapshot.target_exists && snapshot.other_files===2);
    await Promise.all([page.waitForResponse(response=>response.url().includes('/api/users') && response.ok()), page.click('#usersRefresh')]);
    assert.equal(await row('20002').count(),0);
    await page.fill('#userAddQQ','20002');
    await page.selectOption('#userAddPermission','chat');
    await page.click('#userAddSave');
    await row('20002').waitFor();
    assert.equal(await row('20002').locator('select').inputValue(),'chat');
    assert(!(await (await fetch(base+'/test/users/state')).json()).target_exists);

    await page.fill('#userSearch','手动添加');
    assert.equal(await page.locator('.user-row').count(),1);
    await page.fill('#userSearch','');
    await page.selectOption('#userFilter','unlisted');
    assert.equal(await page.locator('.user-row').count(),1);
    await page.selectOption('#userFilter','all');
    await page.fill('#userAddQQ','50005');
    await page.selectOption('#userAddPermission','inherit');
    await page.click('#userAddSave');
    await row('50005').waitFor();
    await page.selectOption('#usersDefault','chat');
    await page.click('#usersDefaultSave');
    await page.waitForFunction(()=>state.users.entries.find(user=>user.qq==='50005')?.permission==='chat');
    assert.match(await row('40004').innerText(),/当前：独立沙箱/);
    await page.screenshot({path:'/tmp/naiwa-users-desktop.png',fullPage:true});
    for (const width of [390,320]) {
      await page.setViewportSize({width,height:850});
      await page.waitForFunction(()=>{const box=document.querySelector('.tabs button.active').getBoundingClientRect();return box.left>=0 && box.right<=innerWidth;});
      await page.locator('#userAdd').evaluate(element=>element.open=false);
      assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),`no horizontal overflow ${width}`);
      const panel=page.locator('#panel-users');
      assert(await panel.isVisible());
      await page.screenshot({path:`/tmp/naiwa-users-mobile-${width}.png`,fullPage:true});
    }
    assert.deepEqual(errors,[]);
    console.log('User management browser checks passed: add, roles, drafts, targeted clear/delete, re-add, XSS, filters, default permission and 320/390px mobile.');
  } finally {
    if (browser) await browser.close();
    server.kill('SIGTERM');
  }
})().catch(error=>{console.error(error);if(stderr)console.error(stderr);process.exitCode=1;});
