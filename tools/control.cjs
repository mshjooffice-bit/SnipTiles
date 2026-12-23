const {chromium}=require('playwright');
const {once}=require('node:events');
const assert=require('node:assert/strict');
async function sync(data){
  process.stdout.write(JSON.stringify(data)+'\n');
  return (await once(process.stdin,'data'))[0].toString().trim();
}
(async()=>{
  // Playwright's default focus override keeps background tabs visible. Attach
  // to a disposable local browser without that override for a real tab switch.
  const fs=require('node:fs');
  const {spawn}=require('node:child_process');
  const dir=fs.mkdtempSync(require('node:path').join(require('node:os').tmpdir(),'sniptiles-tabs-'));
  const proc=spawn(process.env.CHROME||chromium.executablePath(),[
    '--headless','--no-first-run','--disable-dev-shm-usage','--no-default-browser-check',
    '--disable-background-networking','--disable-sync','--disable-extensions','--disable-component-update',
    '--no-proxy-server','--user-data-dir='+dir,'--remote-debugging-address=127.0.0.1',
    '--remote-debugging-port=0',...(process.argv[2]?['--ignore-certificate-errors-spki-list='+process.argv[2]]:[]),
    'about:blank'
  ],{stdio:'ignore'});
  let browser;
  try {
    const portFile=dir+'/DevToolsActivePort';
    for (let i=0; i<800 && !fs.existsSync(portFile); i++) await new Promise(r=>setTimeout(r,100));
    const [port,file]=fs.readFileSync(portFile,'utf8').split('\n');
    browser=await chromium.connectOverCDP('ws://127.0.0.1:'+port+file,{noDefaults:true});
    const context=browser.contexts()[0], page=context.pages()[0];
    const away=await context.newPage();
    await page.bringToFront();
    const cdp=await context.newCDPSession(page);
    const mobile=(width,height)=>cdp.send('Emulation.setDeviceMetricsOverride',
      {width,height,mobile:true,deviceScaleFactor:1});
    await mobile(390,844);
    await cdp.send('Emulation.setTouchEmulationEnabled',{enabled:true,maxTouchPoints:5});
    page.setDefaultTimeout(15000);
    const errors=[];
    page.on('pageerror',e=>{errors.push(String(e));console.error(String(e));});
    process.stdout.write('ready\n');
    const url=(await once(process.stdin,'data'))[0].toString().trim();
    await page.goto(url);
    const http=!process.argv[2];
    if (http) {
      assert.equal(new URL(page.url()).protocol,'http:');
      assert.equal(await page.locator('#transport').innerText(),'Use a trusted Wi-Fi network. HTTP pairing is not encrypted.');
    }
    await page.locator('#join').click();
    await page.waitForFunction(()=>/^\d{6}$/.test(document.querySelector('#code').textContent));
    await sync({code:await page.locator('#code').textContent()});
    const ready=()=>page.waitForFunction(()=>document.querySelector('.crop canvas')?.width===1280);
    await ready();
    assert.ok(await page.locator('#remote').isHidden());
    console.error('Full screen decoded in view-only mode');
    await sync({view:true});
    async function enable(){
      const position=JSON.parse(await sync({enable:true}));
      await page.locator('#remote').waitFor({state:'visible'});
      return position;
    }
    const [x,y]=await enable();
    await page.waitForTimeout(120);
    if (http) {
      // A separate profile with the original link must not obtain authority.
      const other=await browser.newPage();
      try {
        await other.goto(url);
        await other.locator('#occupied').waitFor({state:'visible',timeout:9000});
        assert.ok(await other.locator('#remote').isHidden());
        assert.equal(await other.locator('.crop canvas').count(),0);
        const origin=new URL(url).origin;
        const headers={Origin:origin,Authorization:'Bearer '+new URL(url).hash.slice(1,33)};
        const reuse=await other.request.post(origin+'/offer',{headers,data:{}});
        assert.equal(reuse.status(),403);
        const resume=await other.request.post(origin+'/resume',{headers,data:{}});
        assert.equal(resume.status(),403);
        const direct=await other.request.post(origin+'/input',{headers,data:{}});
        assert.equal(direct.status(),404);
        console.error('Unpaired browser refused while control active. No HTTP input route.');
      } finally {await other.close();}
      await page.bringToFront();
      await page.locator('#remote').waitFor({state:'visible'});
    }
    async function point(x,y) {
      const r=await page.locator('.crop canvas').boundingBox();
      assert.ok(r,'Missing screen surface');
      const k=Math.min(r.width/1280,r.height/800);
      return [r.x+r.width/2+(x-640)*k,r.y+r.height/2+(y-400)*k];
    }
    const touch=(type,[x,y]=[])=>cdp.send('Input.dispatchTouchEvent',{type,touchPoints:type==='touchEnd'?[]:[{x,y,id:1}]});
    async function tapAt([x,y]) {
      await touch('touchStart',[x,y]);
      await touch('touchEnd');
    }
    const tap=async(x,y)=>tapAt(await point(x,y));
    async function slide(hold){
      await touch('touchStart',await point(x,y+250));
      await page.waitForTimeout(hold?510:70);
      for(let j=1;j<=4;j++){
        await touch('touchMove',await point(x+15*j,y+250-30*j));
        await page.waitForTimeout(48);
      }
      await touch('touchEnd');
    }
    const pair=(type,points=[])=>cdp.send('Input.dispatchTouchEvent',{
      type,touchPoints:points.map(([x,y],i)=>({x,y,id:i+1}))
    });
    const r=await point(x,y+140);
    if (process.env.SHOTS) await page.screenshot({path:process.env.SHOTS+'/input-touch.png'});
    await tapAt(r);
    await tapAt([r[0]+2,r[1]+2]);
    await touch('touchStart',r);
    await page.waitForTimeout(540);
    await touch('touchEnd');
    await slide(false);
    await slide(true);
    const a=await point(x,y+240);
    const scroll=dy=>[[a[0]-22,a[1]+dy],[a[0]+22,a[1]+dy]];
    await pair('touchStart',scroll(0));
    for(const dy of [-12,-25,-41]) {
      await pair('touchMove',scroll(dy));
      await page.waitForTimeout(39);
    }
    await pair('touchEnd');
    await sync({gestures:[x,y+140]});
    if(process.env.SNIPTILES_MEASURE) {
      const measured=sync({measure:true});
      const start=Date.now();
      while(Date.now()-start<10020)await slide(false);
      await measured;
    }
    const pinch=span=>[[r[0]-span,r[1]],[r[0]+span,r[1]]];
    await pair('touchStart',pinch(24));
    for(const width of [30,36,44,48]) await pair('touchMove',pinch(width));
    await pair('touchEnd');
    await page.locator('#scale').waitFor();
    await mobile(844,390);
    await page.waitForTimeout(160);
    await tap(x+36,y+185);
    await sync({position:[x+36,y+185]});
    if (process.env.SHOTS) await page.screenshot({path:process.env.SHOTS+'/input-zoom.png'});
    await page.locator('#scale').click();
    await tap(x,y);
    await page.locator('#keyboard').click();
    assert.equal(await page.evaluate(()=>document.activeElement.id),'typing');
    await page.keyboard.type('SnipTiles 123! ',{delay:18});
    await page.waitForTimeout(115);
    for (const char of 'مرحبا') {
      await page.keyboard.insertText(char);
      await page.waitForTimeout(86);
    }
    await page.waitForTimeout(80);
    await page.keyboard.type(' +X');
    await page.keyboard.press('Backspace');
    await page.keyboard.press('Enter');
    await sync({text:'SnipTiles 123! مرحبا +'});
    await page.locator('#keyboard').click();
    await page.locator('#keyList').click();
    await page.locator('button[aria-label="Ctrl+A"]').click();
    await page.locator('#keyList').click();
    await page.locator('button[aria-label="Backspace"]').click();
    await page.locator('#closeKeys').click();
    await sync({clear:true});
    async function switchTabs(paused, resumed, cancel=false) {
      await away.bringToFront();
      assert.ok(await page.evaluate(()=>document.hidden));
      await sync({paused,cancel});
      await page.bringToFront();
      await ready();
      await sync({resumed});
      await page.locator('#remote').waitFor({state:resumed?'visible':'hidden'});
    }
    await touch('touchStart',await point(x,y+130));
    await page.waitForTimeout(340);
    await touch('touchMove',await point(x+60,y+170));
    await sync({drag:true});
    await switchTabs(true,true);
    await touch('touchEnd');
    await page.locator('#giveBack').click();
    await sync({off:true});
    await switchTabs(false,false);
    await enable();
    await switchTabs(true,false,true);
    await enable();
    await sync({panic:true});
    await page.locator('#remote').waitFor({state:'hidden'});
    await page.locator('#leave').click();
    await page.locator('#finished').waitFor({state:'visible'});
    assert.deepEqual(errors,[]);
  } finally {
    await browser?.close();
    if (proc.exitCode===null && !proc.signalCode) {
      proc.kill();
      await once(proc,'exit');
    }
    fs.rmSync(dir,{recursive:true,force:true,maxRetries:3});
    process.stdin.unref();
  }
})().catch(e=>{console.error(e);process.exitCode=1});
