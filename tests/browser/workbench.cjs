const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const path=require('node:path');
const root=path.resolve(__dirname,'../..');
const base=`http://127.0.0.1:${process.env.WORKBENCH_TEST_PORT||'19091'}`;
const server=spawn(process.env.PYTHON||path.join(root,'.venv/bin/python'),[path.join(__dirname,'workbench_server.py')],{cwd:root,stdio:['ignore','ignore','pipe']});
let stderr='';server.stderr.on('data',chunk=>stderr+=chunk);
async function ready(){for(let i=0;i<100;i++){if(server.exitCode!==null)throw Error(stderr);try{if((await fetch(base)).ok)return;}catch(_){}await new Promise(resolve=>setTimeout(resolve,100));}throw Error('No test server');}
let browser;
(async()=>{try{
 await ready();browser=await chromium.launch({executablePath:process.env.CHROMIUM||'/usr/bin/chromium-browser',headless:true,args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1280,height:900}});const errors=[];page.on('pageerror',error=>errors.push(error.message));
 await page.goto(base);await page.waitForFunction(()=>state.scope==='10001');
 await page.click('[data-tab="contexts"]');await page.waitForSelector('#ctxRows .row');
 assert.match(await page.locator('#ctxRows').innerText(),/甲的私聊/);assert.match(await page.locator('#ctxRows').innerText(),/乙的私聊/);
 assert.match(await page.locator('#ctxRows').innerText(),/奶蛙测试群/);assert.equal(await page.evaluate(()=>Boolean(window.pwned)),false);
 await page.fill('#ctxSearch','奶蛙测试群');assert.equal(await page.locator('#ctxRows .row').count(),1);
 await page.fill('#ctxSearch','');await page.selectOption('#ctxKind','private');assert.equal(await page.locator('#ctxRows .row').count(),2);await page.selectOption('#ctxKind','all');
 let held=null;
 function holdNext(){let seen,release;const started=new Promise(resolve=>seen=resolve);const gate=new Promise(resolve=>release=resolve);held={seen,gate};return {started,release};}
 await page.route('**/api/contexts/messages?**',async route=>{const key=new URL(route.request().url()).searchParams.get('key');if(key==='10001'&&held){const hold=held;held=null;hold.seen();await hold.gate;}await route.continue();});
 let hold=holdNext();await page.locator('[data-key="10001"] [data-act="ctx-view"]').click();await hold.started;
 await page.locator('[data-key="20002"] [data-act="ctx-view"]').click();await page.waitForFunction(()=>document.querySelector('#ctxMessages').textContent.includes('B_PRIVATE'));
 let aResponse=page.waitForResponse(response=>response.url().includes('/api/contexts/messages?key=10001'));hold.release();await aResponse;await page.waitForTimeout(50);
 assert.match(await page.locator('#ctxTitle').innerText(),/乙的私聊/);assert(!(await page.locator('#ctxMessages').innerText()).includes('A_PRIVATE'));
 hold=holdNext();await page.locator('[data-key="10001"] [data-act="ctx-view"]').click();await hold.started;await page.click('#ctxClose');aResponse=page.waitForResponse(response=>response.url().includes('/api/contexts/messages?key=10001'));hold.release();await aResponse;await page.waitForTimeout(50);assert(await page.locator('#ctxView').isHidden());

 // 旧账号的待办响应不能覆盖切换后账号的列表。
 let releaseTodo,seenTodo;const todoStarted=new Promise(resolve=>seenTodo=resolve);const todoGate=new Promise(resolve=>releaseTodo=resolve);let holdTodo=true;
 await page.route('**/api/todos?**',async route=>{if(new URL(route.request().url()).searchParams.get('scope')==='10001'&&holdTodo){holdTodo=false;seenTodo();await todoGate;}await route.continue();});
 await page.click('[data-tab="todos"]');await todoStarted;await page.selectOption('#scope','20002');await page.waitForFunction(()=>document.querySelector('#todoRows').textContent.includes('B_PRIVATE'));
 aResponse=page.waitForResponse(response=>response.url().includes('/api/todos?scope=10001'));releaseTodo();await aResponse;await page.waitForTimeout(50);assert(!(await page.locator('#todoRows').innerText()).includes('A_PRIVATE'));

 // 网页聊天的草稿、消息和迟到回复均按账号分开保存。
 await page.selectOption('#scope','10001');await page.click('[data-tab="chat"]');await page.fill('#chatInput','A_DRAFT');await page.selectOption('#scope','20002');assert.equal(await page.locator('#chatInput').inputValue(),'');await page.fill('#chatInput','B_DRAFT');await page.selectOption('#scope','10001');assert.equal(await page.locator('#chatInput').inputValue(),'A_DRAFT');
 let releaseChat,seenChat;const chatStarted=new Promise(resolve=>seenChat=resolve);const chatGate=new Promise(resolve=>releaseChat=resolve);
 await page.route('**/api/chat',async route=>{const data=route.request().postDataJSON();if(data.session_id==='10001'){seenChat();await chatGate;}await route.fulfill({json:{replies:[data.session_id==='10001'?'A_REPLY':'B_REPLY']}});});
 await page.click('#chatSend');await chatStarted;await page.selectOption('#scope','20002');await page.click('#chatSend');await page.waitForFunction(()=>document.querySelector('#chatLog').textContent.includes('B_REPLY'));assert(!(await page.locator('#chatLog').innerText()).includes('A_DRAFT'));
 releaseChat();await page.waitForFunction(()=>!state.chat.pending.has('10001'));assert(!(await page.locator('#chatLog').innerText()).includes('A_REPLY'));await page.selectOption('#scope','10001');assert.match(await page.locator('#chatLog').innerText(),/A_REPLY/);assert(!(await page.locator('#chatLog').innerText()).includes('B_REPLY'));

 const tabs=['logs','reminders','todos','tasks','knowledge','contexts','users','chat','settings'];
 for(const width of [1280,390,320]){
  await page.setViewportSize({width,height:900});
  for(const tab of tabs){
   await page.click(`[data-tab="${tab}"]`);await page.waitForTimeout(120);
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`overflow ${tab} at ${width}`);
   if(tab==='contexts'){await page.waitForSelector('#ctxRows .row');assert.match(await page.locator('#ctxRows').innerText(),/甲的私聊/);}
   if(tab==='tasks'){await page.waitForSelector('#taskRows .row');assert(await page.locator('#taskRows [data-act="task-delete"]').isDisabled());}
   if(tab==='todos'){await page.waitForSelector('#todoRows .is-done');const opacity=await page.locator('#todoRows .is-done').evaluate(element=>getComputedStyle(element).opacity);assert.equal(opacity,'1','completed cards must not dim available actions');}
   if(['contexts','users','knowledge','settings'].includes(tab))await page.screenshot({path:`/tmp/naiwa-unified-${tab}-${width}.png`,fullPage:true});
  }
 }
 assert.deepEqual(errors,[]);console.log('PASS: all 9 tabs at 1280/390/320, names, XSS, context/list response races, per-account chat/drafts/replies and disabled actions.');
}finally{if(browser)await browser.close();server.kill('SIGTERM');}})().catch(error=>{console.error(error);if(stderr)console.error(stderr);process.exitCode=1;});
