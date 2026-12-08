const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const path = require('node:path');
const root = path.resolve(__dirname, '../..');
const port = process.env.TRACE_TEST_PORT || '19089';
const base = `http://127.0.0.1:${port}`;
const server = spawn(process.env.PYTHON || path.join(root, '.venv/bin/python'), [path.join(__dirname, 'trace_panel_server.py')], {cwd:root, stdio:['ignore','ignore','pipe']});
let stderr = ''; server.stderr.on('data',chunk => stderr += chunk);
async function ready() {
 for (let i=0;i<100;i++) {
  if (server.exitCode !== null) throw new Error(stderr || 'Test server exited');
  try { const response=await fetch(base); if (response.ok) return; } catch (_) {}
  await new Promise(resolve=>setTimeout(resolve,100));
 }
 throw new Error('Test server did not become ready');
}
let browser;
(async()=>{
 await ready();
 try {
 browser=await chromium.launch({executablePath:process.env.CHROMIUM || '/usr/bin/chromium-browser',headless:true,args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1280,height:900}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(base);
 await page.waitForSelector('.trace-turn');
 await page.click('#logFollow');
 assert.equal(await page.locator('.trace-turn').count(),40);
 assert.equal(await page.locator('.trace-message[open]').count(),0);
 assert.equal(await page.getByText('这个候选不能出现在对话页',{exact:true}).count(),0);
 const last=page.locator('.trace-turn').last();
 await last.locator('.trace-message > summary').last().click();
 await last.locator('.trace-text').waitFor();
 assert.match(await last.locator('.trace-text').innerText(),/最终发送正文 43/);
 await page.click('#logRefresh');
 await page.waitForTimeout(250);
 assert.equal(await last.locator('.trace-message[open]').count(),1);
 await page.click('#logTraceOnly');
 assert.equal(await page.locator('.trace-tool[open]').count(),0);
 await last.locator('.trace-tool > summary').click();
 await last.locator('.trace-method').waitFor();
 assert.equal(await last.locator('.trace-method').innerText(),'knowledge.KnowledgeTools.search_knowledge');
 const args=last.locator('.trace-tool .trace-disclosure').first();
 await args.locator('summary').click();
 await args.locator('pre').waitFor();
 assert.match(await args.locator('pre').innerText(),/希腊奶/);
 await page.request.post(base+'/test/update');
 await page.evaluate(()=>loadLogs(false));
 assert.equal(await last.locator('.trace-tool').count(),2);
 assert.equal(await last.locator('.trace-tool[open]').count(),1);
 assert.equal(await last.locator('.trace-tool .trace-disclosure[open]').count(),1);
 await page.request.post(base+'/test/finish');
 await page.evaluate(()=>loadLogs(false));
 assert.equal(await last.locator('.trace-tool').count(),2);
 assert.match(await last.locator('.trace-tool').last().innerText(),/完成/);
 await page.locator('#traceView').evaluate(el=>el.scrollTop=0);
 const before=await page.locator('#traceView').evaluate(el=>el.scrollTop);
 await page.evaluate(()=>loadLogs(false));
 assert.equal(await page.locator('#traceView').evaluate(el=>el.scrollTop),before);
 await page.click('#traceOlder');
 await page.waitForTimeout(150);
 assert.equal(await page.locator('.trace-turn').count(),44);
 await page.screenshot({path:'/tmp/naiwa-trace-desktop.png',fullPage:true});
 for (const width of [390,320]) {
   await page.setViewportSize({width,height:800});
   await page.locator('#traceView').evaluate(el=>el.scrollTop=el.scrollHeight);
   await page.waitForTimeout(100);
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`overflow ${width}`);
   assert(await page.locator('#traceView').evaluate(el=>el.clientHeight>140),`height ${width}`);
   await page.screenshot({path:`/tmp/naiwa-trace-mobile-${width}.png`,fullPage:true});
 }
 await page.click('#logCompact');
 await last.locator('.trace-message > summary').first().click();
 await last.locator('.trace-input pre').waitFor();
 assert.match(await last.locator('.trace-input pre').innerText(),/<script>bad\(\)<\/script>/);
 await page.click('#logTraceOnly');
 await page.locator('#rawLogPanel > summary').click();
 await page.waitForSelector('#logView .body-toggle');
 assert.equal(await page.locator('#logView .body-text').isVisible(),false);
 await page.locator('#logView .body-toggle').click();
 assert.equal(await page.locator('#logView .body-text').innerText(),'原始日志正文');
 await page.request.post(base+'/api/logs/clear');
 await page.evaluate(()=>loadLogs(false));
 assert.equal(await page.locator('.trace-turn').count(),0);
 assert.equal(await page.locator('.trace-empty').count(),1);
 assert.deepEqual(errors,[]);
 console.log('PASS: folded bodies, candidates hidden, full methods/args, live updates, expansion preservation, scroll anchor, pagination, safe text, 1280/390/320 layouts');
 } finally { await browser?.close(); }
})().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>server.kill('SIGTERM'));
