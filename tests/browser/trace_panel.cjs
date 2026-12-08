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
 await page.waitForFunction(()=>traces.positioned);
 assert(await page.locator('#traceView').evaluate(el=>el.scrollHeight-el.scrollTop-el.clientHeight<=1),'initial view should start at the bottom');
 await page.click('#logFollow');
 assert.equal(await page.locator('.trace-turn').count(),40);
 assert.equal(await page.locator('.trace-message[open]').count(),0);
 assert.equal(await page.locator('.trace-turn-head, .trace-scope').count(),0);
 assert.equal(await page.locator('#logMode').inputValue(),'conversation');
 assert.equal(await page.getByText('这个候选不能出现在对话页',{exact:true}).count(),0);
 const last=page.locator('.trace-turn').last();
 await last.locator('.trace-message > summary').last().click();
 await last.locator('.trace-text').waitFor();
 assert.match(await last.locator('.trace-text').innerText(),/最终发送正文 43/);
 await page.click('#logRefresh');
 await page.waitForTimeout(250);
 assert.equal(await last.locator('.trace-message[open]').count(),1);
 await page.selectOption('#logMode','full');
 await page.evaluate(()=>new Promise(requestAnimationFrame));
 assert(await page.locator('#traceView').evaluate(el=>el.scrollHeight-el.scrollTop-el.clientHeight<=1),'opening full trace should scroll to the bottom, including when follow is paused');
 assert.equal(await page.locator('.trace-tool[open]').count(),0);
 await last.locator('.trace-tool > summary').first().click();
 await last.locator('.trace-method').waitFor();
 assert.equal(await last.locator('.trace-method').innerText(),'knowledge.KnowledgeTools.search_knowledge');
 const args=last.locator('.trace-tool .trace-disclosure').first();
 await args.locator('summary').click();
 await args.locator('pre').waitFor();
 assert.match(await args.locator('pre').innerText(),/希腊奶/);
 const result=last.locator('.trace-tool').first().locator('.trace-disclosure').nth(1);
 await result.locator('summary').click();
 await result.locator('pre').waitFor();
 assert.match(await result.locator('pre').innerText(),/完整结果/,'empty error must not replace the successful result');
 for (const [index, expected] of [[1,'（空字符串）'],[2,'false'],[3,'0'],[4,'部分输出']]) {
   const tool=last.locator('.trace-tool').nth(index);
   await tool.locator(':scope > summary').click();
   const output=tool.locator('.trace-disclosure').nth(1);
   await output.locator('summary').click();
   await output.locator('pre').waitFor();
   assert.equal(await output.locator('pre').innerText(),expected);
   if (index===4) {
     const error=tool.locator('.trace-disclosure').nth(2);
     await error.locator('summary').click();
     await error.locator('pre').waitFor();
     assert.equal(await error.locator('pre').innerText(),'执行失败');
   }
   await tool.locator(':scope > summary').click();
 }
 await page.request.post(base+'/test/update');
 await page.evaluate(()=>loadLogs(false));
 assert.equal(await last.locator('.trace-tool').count(),6);
 assert.equal(await last.locator('.trace-tool[open]').count(),1);
 assert.equal(await last.locator('.trace-tool').first().locator('.trace-disclosure[open]').count(),2);
 await page.request.post(base+'/test/finish');
 await page.evaluate(()=>loadLogs(false));
 assert.equal(await last.locator('.trace-tool').count(),6);
 assert.match(await last.locator('.trace-tool').last().innerText(),/完成/);
 await page.locator('#traceView').evaluate(el=>el.scrollTop=0);
 const before=await page.locator('#traceView').evaluate(el=>el.scrollTop);
 await page.evaluate(()=>loadLogs(false));
 assert.equal(await page.locator('#traceView').evaluate(el=>el.scrollTop),before);
 await page.click('#traceOlder');
 await page.waitForTimeout(150);
 assert.equal(await page.locator('.trace-turn').count(),44);
 assert.equal(await page.locator('#traceHistory').isVisible(),false);
 await page.screenshot({path:'/tmp/naiwa-trace-desktop.png',fullPage:true});
 for (const width of [390,320]) {
   const mobile=await browser.newPage({viewport:{width,height:800}});
   await mobile.goto(base);
   await mobile.waitForFunction(()=>traces.positioned);
   assert(await mobile.locator('#traceView').evaluate(el=>el.scrollHeight-el.scrollTop-el.clientHeight<=1),`initial mobile bottom ${width}`);
   await mobile.locator('#traceView').evaluate(el=>el.scrollTop=0);
   await mobile.selectOption('#logMode','full');
   await mobile.evaluate(()=>new Promise(requestAnimationFrame));
   assert(await mobile.locator('#traceView').evaluate(el=>el.scrollHeight-el.scrollTop-el.clientHeight<=1),`opening full trace mobile bottom ${width}`);
   await mobile.locator('#traceView').evaluate(el=>el.scrollTop=0);
   await mobile.evaluate(()=>loadLogs(false));
   assert.equal(await mobile.locator('#traceView').evaluate(el=>el.scrollTop),0,`polling should preserve reading position ${width}`);
   await mobile.close();
   await page.setViewportSize({width,height:800});
   await page.locator('#traceView').evaluate(el=>el.scrollTop=el.scrollHeight);
   await page.waitForTimeout(100);
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`overflow ${width}`);
   assert(await page.locator('#traceView').evaluate(el=>el.clientHeight>140),`height ${width}`);
   await page.screenshot({path:`/tmp/naiwa-trace-mobile-${width}.png`,fullPage:true});
 }
 await page.selectOption('#logMode','conversation');
 await last.locator('.trace-message > summary').first().click();
 await last.locator('.trace-input pre').waitFor();
 assert.match(await last.locator('.trace-input pre').innerText(),/<script>bad\(\)<\/script>/);
 await page.selectOption('#logMode','full');
 await page.locator('#rawLogPanel > summary').click();
 await page.waitForSelector('#logView .body-toggle');
 assert.equal(await page.locator('#logView .body-text').isVisible(),false);
 await page.locator('#logView .body-toggle').click();
 assert.equal(await page.locator('#logView .body-text').innerText(),'原始日志正文');
 await page.selectOption('#logMode','conversation');
 await page.request.post(base+'/test/failure');
 await page.evaluate(()=>loadLogs(false));
 const failed=page.locator('.trace-turn').last().locator('.trace-outcome');
 assert.match(await failed.locator('summary').innerText(),/后台模型调用 · 失败/);
 assert.equal(await failed.getAttribute('open'),null,'error body stays folded');
 await failed.locator('summary').click();
 await failed.locator('pre').nth(1).waitFor();
 assert.match(await failed.locator('pre').nth(1).innerText(),/chat_failed/);
 await page.request.post(base+'/api/logs/clear');
 await page.evaluate(()=>loadLogs(false));
 assert.equal(await page.locator('.trace-turn').count(),0);
 assert.equal(await page.locator('.trace-empty').count(),1);
 assert.deepEqual(errors,[]);
 console.log('PASS: initial bottom positioning, folded bodies, candidates hidden, full methods/args, live updates, expansion preservation, scroll anchor, pagination, safe text, 1280/390/320 layouts');
 } finally { await browser?.close(); }
})().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>server.kill('SIGTERM'));
