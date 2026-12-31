const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const script = require('node:fs').readFileSync(__dirname + '/../site/web-downloader.js', 'utf8');
const file = 'https://example.org/video.mp4?token=1';
const page = 'https://example.org/watch';
async function run({local=false, mode='auto', urls=file, quality='best_mp4', status=200}={}) {
  const elements = {}, requests = [], clicks = [];
  function element() {
    return { style:{}, addEventListener(k,f){this[k]=f}, appendChild(){}, replaceChildren(){},
      click(){clicks.push(this.href)} };
  }
  const document = {getElementById(id){return elements[id] ||= element()}, createElement:element};
  async function fetch(url, options) {
    requests.push(url);
    if (!local && url.includes('127.0.0.1')) throw Error('offline');
    const code = url.endsWith('/download') ? status : 200;
    return {ok:code===200,status:code,json:async()=>({ok:true,task_id:'a',tasks:[{task_id:'a',status:'done'}]})};
  }
  vm.runInNewContext(script, {document,fetch,URL,URLSearchParams,AbortController,AbortSignal,
    setTimeout,clearTimeout,window:{location:{search:''}},
    localStorage:{getItem:k=>k.endsWith('url')?'https://vps.test':''}});
  elements.webMode.value=mode;
  elements.webQuality.value=quality;
  elements.webUrlInput.value=urls;
  await elements.webDownloadBtn.click();
  return {requests,clicks,left:elements.webUrlInput.value};
}
test('Desktop first',async()=>{
  const r=await run({local:true});
  assert.ok(r.requests.some(u=>u.endsWith('/download')));
  assert.ok(r.requests.every(u=>u.includes('127.0.0.1')));
  assert.deepEqual(r.clicks,[]);
});
test('direct without VPS',async()=>{
  const r=await run();
  assert.deepEqual(r.clicks,[file]);
  assert.equal(r.requests.length,1);
});
test('browser only',async()=>{
  const r=await run({mode:'browser',urls:page});
  assert.equal(r.left,page);
  assert.deepEqual(r.requests,[]);
});
test('conversion needs VPS when desktop offline',async()=>{
  const r=await run({quality:'mp3'});
  assert.ok(r.requests.includes('https://vps.test/api/download'));
  assert.deepEqual(r.clicks,[]);
});
test('busy VPS keeps only pending URLs',async()=>{
  const r=await run({urls:page+'\n'+file,status:429});
  assert.deepEqual(r.clicks,[file]);
  assert.equal(r.left,page);
  assert.equal(r.requests.filter(u=>u.endsWith('/download')).length,1);
});
test('manual Desktop stays local when offline',async()=>{
  const r=await run({mode:'local'});
  assert.equal(r.left,file);
  assert.equal(r.requests.length,1);
  assert.deepEqual(r.clicks,[]);
});
test('manual VPS skips desktop and direct routes',async()=>{
  const r=await run({mode:'server',local:true});
  assert.ok(r.requests.includes('https://vps.test/api/download'));
  assert.ok(r.requests.every(u=>u.startsWith('https://vps.test/')));
  assert.deepEqual(r.clicks,[]);
});
