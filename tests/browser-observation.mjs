import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';import {once} from 'node:events';
import {resolve} from 'node:path';

const [, , single, multiple, obscured, side] = process.argv;
if (!single || !multiple) {
 throw new Error('Usage: node tests/browser-observation.mjs SINGLE_CAT_PHOTO MULTI_CAT_PHOTO [OBSCURED_CAT_PHOTO] [SIDE_CAT_PHOTO]');
}
const singlePhoto = resolve(single);
const multiPhoto = resolve(multiple);
const appUrl = process.env.PETMIND_TEST_URL || 'http://127.0.0.1:8771/';
const chromePath = process.env.PETMIND_CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
import {mkdtempSync,readFileSync,writeFileSync,rmSync} from 'node:fs';
const dir=mkdtempSync('/tmp/petmind-chrome-');
const chrome=spawn(chromePath,['--headless','--no-first-run','--disable-gpu','--remote-debugging-port=0','--user-data-dir='+dir,'about:blank'],{stdio:'ignore'});
const poll=async f=>{for(let i=0;i<120;i++){try{const v=await f();if(v)return v}catch{} await new Promise(r=>setTimeout(r,250));}throw Error('Timed out');};
let ws;
try{
 const port = await poll(() => Number(readFileSync(dir+'/DevToolsActivePort','utf8').split('\n')[0]));
 const tab=await poll(async()=> (await (await fetch('http://127.0.0.1:'+port+'/json/list')).json()).find(t=>t.type==='page'));
 ws=new WebSocket(tab.webSocketDebuggerUrl);
 await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject});
 let id=0;
 const pending=new Map();
 ws.onmessage=e=>{const m=JSON.parse(e.data);if(m.id)pending.get(m.id)?.(m);};
 const send=(method,params={})=>new Promise((resolve,reject)=>{const n=++id;pending.set(n,m=>{pending.delete(n);m.error?reject(Error(m.error.message)):resolve(m.result)});ws.send(JSON.stringify({id:n,method,params}));});
 const js=async expression=>{const r=await send('Runtime.evaluate',{expression,returnByValue:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description);return r.result.value;};
 const click=s=>js('document.querySelector('+JSON.stringify(s)+').click()');
 const upload=async (path,selector='#photo')=>{const {root}=await send('DOM.getDocument');const {nodeId}=await send('DOM.querySelector',{nodeId:root.nodeId,selector});await send('DOM.setFileInputFiles',{nodeId,files:[path]});};
 await send('Page.navigate',{url:appUrl});
 await poll(()=>js("!!document.querySelector('[data-go=scan]')"));
 assert.ok(await js("document.body.innerText.includes('尚未观察')"));
 assert.equal(await js("document.querySelectorAll('[data-record]').length"),0);
 await click('[data-go=scan]');
 await js("window.realFetch=fetch;window.fetch=(url,options)=>new Promise((resolve,reject)=>{options.signal.addEventListener('abort',()=>{window.requestAborted=true;reject(options.signal.reason)})})");
 await upload(singlePhoto);
 await poll(()=>js("document.body.innerText.includes('正在分析照片')"));
 await click('main [data-go=scan]');
 assert.ok(await js("window.requestAborted"));
 await js("window.fetch=window.realFetch");
 await js("window.fetch=()=>Promise.resolve(new Response('',{status:503}))");
 await upload(singlePhoto);
 await poll(()=>js("document.querySelector('#toast').textContent.includes('暂不可用')"));
 assert.ok(await js("!!document.querySelector('#photo')"));
 await js("window.fetch=window.realFetch");
 await js("window.fetch=()=>Promise.resolve(new Response('internal backend trace',{status:400}))");
 await upload(singlePhoto);
 await poll(()=>js("document.querySelector('#toast').textContent.includes('有效')"));
 assert.equal(await js("document.body.innerText.includes('internal backend trace')"),false);
 await js("window.fetch=()=>Promise.resolve(new Response('internal backend payload'))");
 await upload(singlePhoto);
 await poll(()=>js("document.querySelector('#toast').textContent.includes('暂时无法分析')"));
 assert.equal(await js("document.body.innerText.includes('internal backend payload')"),false);
 await js("window.fetch=()=>Promise.resolve(Response.json({status:'classified',faces:[{}]}))");
 await upload(singlePhoto);
 await poll(()=>js("!!document.querySelector('#photo') && document.querySelector('#toast').textContent.includes('暂时无法分析')"));
 assert.equal(await js("!!document.querySelector('#save')"),false);
 await js("window.fetch=()=>Promise.resolve(Response.json({status:'classified',faces:[{label:'no_pain'}]}))");
 await upload(singlePhoto);
 await poll(()=>js("document.querySelector('.result-top')?.innerText.includes('照片中未见明显疼痛迹象')"));
 assert.ok(await js("document.querySelector('.result-top').innerText.includes('当时的面部表现')"));
 await click('main .actions [data-go=scan]');
 const qualityMessages = {
  face_too_small: '猫脸太小', too_dark: '光线太暗', too_bright: '猫脸过亮',
  blurry: '猫脸有些模糊', low_detail: '猫脸细节不清楚',
  face_region_missing_detail: '部分猫脸细节看不清', face_turned: '猫脸角度偏侧',
 };
 for (const [issue, message] of Object.entries(qualityMessages)) {
  const payload = {status:'poor_quality',faces:[{issue}]};
  await js(`window.fetch=()=>Promise.resolve(Response.json(${JSON.stringify(payload)}))`);
  await upload(singlePhoto);
  await poll(()=>js(`document.querySelector('.result-top')?.innerText.includes(${JSON.stringify(message)})`));
  assert.ok(await js("document.querySelector('.result-top').innerText.includes('暂时无法判断')"));
  await click('main .actions [data-go=scan]');
 }
 await js("window.fetch=window.realFetch");
 console.log('PASS all photo quality messages and retry');
 if (obscured) {
  await upload(resolve(obscured));
  await poll(()=>js("document.querySelector('.result-top')?.innerText.includes('部分猫脸细节看不清')"));
  assert.equal(await js("document.body.innerText.includes('提示可能存在疼痛迹象')"),false);
  await click('main .actions [data-go=scan]');
  console.log('PASS obscured-photo upload requires a new photo');
 }
 writeFileSync(dir+'/invalid.jpg','invalid');
 await upload(dir+'/invalid.jpg');
 await poll(()=>js("document.querySelector('#toast').textContent.includes('有效')").catch(()=>false));
 if (side) {
  await upload(resolve(side));
  await poll(()=>js("document.querySelector('.result-top')?.innerText.includes('猫脸角度偏侧')"));
  assert.equal(await js("document.body.innerText.includes('提示可能存在疼痛迹象')"),false);
  await click('main .actions [data-go=scan]');
  console.log('PASS side-profile upload requires a front-facing photo');
 }
 await upload(singlePhoto);
 await poll(()=>js("!!document.querySelector('#save')"));
 console.log(await js("document.querySelector('.result-top').innerText"));
 assert.equal(await js("document.body.innerText.includes('multiscale_groupstats')"),false);
 await click('[data-feedback="基本符合"]');
 await js("window.originalSetItem=Storage.prototype.setItem;Storage.prototype.setItem=()=>{throw new Error('quota')}");
 await click('#save');
 assert.ok(await js("document.querySelector('#toast').textContent.includes('无法保存本地数据')"));
 assert.ok(await js("!!document.querySelector('#save')"));
 await js("Storage.prototype.setItem=window.originalSetItem");
 await click('#save');
 await poll(()=>js("!!document.querySelector('#filter')"));
 const record=await js("JSON.parse(localStorage.getItem('petmind-prototype-v1')).records[0]");
 assert.equal(record.feedback,'基本符合');
 assert.equal(record.sample,false);
 const browserInfo = await (await fetch('http://127.0.0.1:'+port+'/json/version')).json();
 const control = new WebSocket(browserInfo.webSocketDebuggerUrl);
 await new Promise((resolve,reject)=>{control.onopen=resolve;control.onerror=reject});
 let sequence=0;
 const command = (method,params={})=>new Promise((resolve,reject)=>{
  const id=++sequence;
  function onMessage(event) {
   const reply=JSON.parse(event.data);
   if(reply.id!==id)return;
   control.removeEventListener('message',onMessage);
   if(reply.error)reject(new Error(reply.error.message));
   else resolve(reply.result);
  }
  control.addEventListener('message',onMessage);
  control.send(JSON.stringify({id,method,params}));
 });
 const {browserContextId}=await command('Target.createBrowserContext');
 try {
  const {targetId}=await command('Target.createTarget',{url:appUrl,browserContextId});
  const other=await poll(async()=> (await (await fetch('http://127.0.0.1:'+port+'/json/list')).json()).find(t=>t.id===targetId));
  const peer=new WebSocket(other.webSocketDebuggerUrl);
  try {
   await new Promise((resolve,reject)=>{peer.onopen=resolve;peer.onerror=reject});
   const storage=await new Promise((resolve,reject)=>{
    peer.onmessage=event=>{
     const reply=JSON.parse(event.data);
     if(reply.id!==1)return;
     if(reply.error || reply.result.exceptionDetails)reject(new Error('Could not read isolated profile storage'));
     else resolve(reply.result.result.value);
    };
    peer.send(JSON.stringify({id:1,method:'Runtime.evaluate',params:{expression:"localStorage.getItem('petmind-prototype-v1')",returnByValue:true}}));
   });
   assert.equal(storage,null);
  } finally {peer.close();}
 } finally {
  await command('Target.disposeBrowserContext',{browserContextId});
  control.close();
 }
 console.log('PASS separate browser sessions isolate observation records');

 await js("document.querySelector('#filter').value='unable';document.querySelector('#filter').dispatchEvent(new Event('change'))");
 assert.equal(await js("[...document.querySelectorAll('[data-record]')].some(e=>e.dataset.record==="+JSON.stringify(record.id)+")"),false);
 await click('[data-go=trend]');
 await click('[data-range="30"]');
 assert.equal(await js("[...document.querySelectorAll('[data-range]')].find(e=>e.dataset.range===String(30)).getAttribute('aria-pressed')"),'true');
 assert.ok(await js("document.body.innerText.includes('1 次')"));
 assert.equal(await js("document.querySelector('.observation-timeline time').dateTime"),record.date);
 await click('.observation-timeline [data-record]');
 assert.ok(await js("!!document.querySelector('#delete-record')"));
 await send('Page.reload');
 await poll(()=>js("!!document.querySelector('[data-go=history]')"));
 await click('[data-go=history]');
 await click('[data-record="'+record.id+'"]');
 assert.equal(await js("document.querySelector('[data-feedback].selected').textContent"),'基本符合');
 await click('#delete-record');
 await click('#cancel-modal');
 assert.ok(await js("!!document.querySelector('#delete-record')"));
 await click('#delete-record');
 await click('#confirm-modal');
 assert.ok(await js("!!document.querySelector('#filter')"));
 assert.equal(await js("JSON.parse(localStorage.getItem('petmind-prototype-v1')).records.some(r=>r.id==="+JSON.stringify(record.id)+")"),false);
 await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:2,mobile:true});
 await send('Emulation.setTouchEmulationEnabled',{enabled:true});
 const fit=async()=>assert.ok(await js("document.documentElement.scrollWidth <= innerWidth"));
 await click('[data-go=profile]');
 await fit();
 await js("document.querySelector('#name').value='验收猫咪';document.querySelector('#profile-form').requestSubmit()");
 assert.ok(await js("document.body.innerText.includes('验收猫咪')"));
 await click('[data-go=scan]');
 await fit();
 const blank=await js("(()=>{const canvas=document.createElement('canvas');canvas.width=500;canvas.height=375;return canvas.toDataURL('image/png').split(',')[1]})()");
 writeFileSync(dir+'/blank.png',Buffer.from(blank,'base64'));
 assert.equal(await js("document.querySelector('#camera').getAttribute('capture')"),'environment');
 assert.equal(await js("getComputedStyle(document.querySelector('.camera-picker')).display"),'inline-flex');
 await upload(dir+'/blank.png','#camera');
 await poll(()=>js("document.body.innerText.includes('未检测到猫脸')"));
 await fit();
 await click('#save');
 assert.ok(await js("document.querySelector('.table').innerText.includes('未检测到猫脸')"));
 await click('[data-go=trend]');
 assert.ok(await js("document.querySelector('.observation-timeline').innerText.includes('未检测到猫脸')"));

 await click('[data-go=scan]');
 await upload(multiPhoto);
 await poll(()=>js("document.body.innerText.includes('照片里有多张猫脸')"));
 assert.equal(await js("!!document.querySelector('#save, [data-feedback]')"),false);
 assert.equal(await js("document.querySelector('main .actions [data-go=scan]').textContent"),'换一张照片');
 await poll(()=>js("document.querySelector('.face-preview img')?.naturalWidth > 0"));
 assert.ok(await js("document.querySelectorAll('.face-preview svg rect').length >= 2"));
 assert.ok(await js("document.querySelectorAll('.face-preview svg text').length >= 2"));
 console.log('PASS real multi-cat photo cannot be saved under current profile');
 await click('[data-go=settings]');
 await fit();
 await click('#training');
 assert.ok(await js("JSON.parse(localStorage.getItem('petmind-prototype-v1')).training"));
 await click('#login');
 await click('#guest');
 await click('[data-go=profile]');
 await click('#delete-cat');
 await click('#cancel-modal');
 assert.ok(await js("!!document.querySelector('#delete-cat')"));
 await click('#delete-cat');
 await click('#confirm-modal');
 assert.equal(await js("JSON.parse(localStorage.getItem('petmind-prototype-v1')).cat"),null);
 await click('[data-go=scan]');
 assert.ok(await js("document.body.innerText.includes('创建专属档案')"));
 await click('[data-go=settings]');
 await click('#clear');
 await click('#confirm-modal');
 assert.deepEqual(await js("JSON.parse(localStorage.getItem('petmind-prototype-v1'))"),{cat:null,records:[],training:false});
 console.log('PASS mobile viewport, profile, no face, guest and privacy');
 console.log('PASS service recovery, corrupt image, automatic inference, feedback, persistence, cancel and delete');
} finally {
 ws?.close();
 if (chrome.exitCode === null && chrome.signalCode === null) {
  const exited = once(chrome, 'exit');
  chrome.kill();
  await exited;
 }
 rmSync(dir,{recursive:true,force:true});
}