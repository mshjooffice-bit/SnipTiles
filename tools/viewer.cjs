const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const {once} = require('node:events');
async function signal(data) {
  process.stdout.write(JSON.stringify(data)+'\n');
  await once(process.stdin,'data');
}
(async()=>{
  console.error('Starting Chromium');
  const browser=await chromium.launch({timeout:90000,executablePath:process.env.CHROME || undefined,
    args:['--disable-dev-shm-usage','--disable-background-networking','--no-proxy-server',
      ...(process.platform==='win32'?['--disable-gpu']:[])]});
  try {
    const context=await browser.newContext({viewport:{width:390,height:844}});
    let page=await context.newPage();
    page.setDefaultTimeout(14500);
    if(process.platform==='win32') page.setDefaultNavigationTimeout(45000);
    const errors=[];
    page.on('pageerror',e=>errors.push(String(e)));
    console.error('Browser ready');
    process.stdout.write('ready\n');
    const link=(await once(process.stdin,'data'))[0].toString().trim();
    const base=new URL(link).origin;
    page.on('request',req=>{if(req.url().startsWith('http') && new URL(req.url()).origin!==base)errors.push('non-local request')});
    const offers=[];
    page.on('request', req=>{
      if (req.method()==='POST') {
        offers.push(new URL(req.url()).pathname);
        if(JSON.stringify(req.headers()).includes(link.slice(-32)))errors.push('proof in HTTP');
      }
    });


    await page.goto(link,{timeout:process.platform==='win32'?45000:30000});
    assert.equal(page.url(),base+'/');
    async function snapshot(s){
      if (process.env.SHOTS)await page.screenshot({path:process.env.SHOTS+'/'+s+'.png'});
      assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth+1));
    }
    await snapshot('join');
    // Layout-only fixtures run in an unpaired page with no invitation or connection.
    const layout=await browser.newPage();
    await layout.goto(base);
    for(const [width,height] of [[320,568],[390,844],[844,390],[1024,768]]){
      await layout.setViewportSize({width,height});
      const ok=await layout.evaluate(async()=>{
        const {Board}=await import('/tiles.js');
        const view=new Board();
        document.querySelector('#welcome').hidden=true;
        document.querySelector('#leave').hidden=false;
        document.querySelector('#power').hidden=false;
        for(const ratios of [[7],[.55,1.33],[5.8,5,7],[.42,1,3.5]]) {
          view.show(ratios.map(()=>'live'));
          view.tiles.forEach((tile,i)=>{
            tile.ratio=ratios[i];
            tile.note.hidden=true;
            tile.image.style.aspectRatio=String(tile.ratio);
            tile.image.style.display='block';
          });
          view.layout();
          if(document.documentElement.scrollWidth>innerWidth+1)return false;
          if(view.tiles.some(t=>t.button.getBoundingClientRect().right>innerWidth+1))return false;
          view.clear();
        }
        return true;
      });
      assert.equal(ok,true);
    }
    // Loopback is a secure context in Chrome. Exercise the actual API
    // against the local UI without changing trust or browser permissions.
    const path=require('node:path');
    await layout.route('http://localhost/**',async route=>{
      const name=new URL(route.request().url()).pathname.slice(1)||'index.html';
      if(name==='status')return route.fulfill({json:{busy:false}});
      if(!['index.html','viewer.js','tiles.js','return.js','control.js','touch.js','keyboard.js','mark.svg','style.css'].includes(name))return route.abort();
      await route.fulfill({path:path.resolve('sniptiles/web',name)});
    });
    await layout.goto('http://localhost/');
    assert.ok(await layout.evaluate(()=>window.isSecureContext));
    if(await layout.evaluate(()=>!!navigator.wakeLock)){
      assert.ok(await layout.locator('#awake').isVisible());
      await layout.evaluate(()=>{document.querySelector('#power').hidden=false});
      await layout.locator('#wakeToggle').click();
      await layout.waitForFunction(()=>document.querySelector('#wakeToggle').getAttribute('aria-pressed')==='true' || !document.querySelector('#wakeStatus').hidden);
      if(await layout.locator('#wakeStatus').isVisible()){
        console.error('Browser rejected native lock, handled denial');
      }else{
        await layout.locator('#wakeToggle').click();
        assert.equal(await layout.locator('#wakeToggle').getAttribute('aria-pressed'),'false');
        console.error('Native wake lock acquired and released in a Chrome loopback context');
      }
    }else console.error('Native lock unavailable in this browser');
    await layout.close();
    console.error('Checked 16 viewer layouts');

    await page.locator('#awake').check();
    await page.locator('#join').click();
    await page.waitForFunction(()=>/^\d{6}$/.test(document.querySelector('#code').textContent)||!document.querySelector('#finished').hidden);
    assert.ok(await page.locator('#verify').isVisible(),await page.locator('#reason').textContent());
    assert.equal(await page.locator('#tiles img').count(),0);
    console.error('Waiting for desktop approval');
    await signal({code:await page.locator('#code').textContent()});
    await page.waitForFunction(()=>document.querySelectorAll('#tiles img[src]').length===3);
    await page.waitForFunction(()=>document.querySelector('#awakeVideo').currentTime>0 || !!navigator.wakeLock);
    await page.waitForFunction(()=>document.querySelector('#fresh').textContent.length>0);
    await snapshot('board');
    if(process.env.SNIPTILES_TEST_90S==='1'){
      await page.evaluate(()=>{
        window.imageLoads=0;
        document.addEventListener('load',e=>{if(e.target.matches?.('.crop img'))window.imageLoads++},true);
      });
      const stats=()=>page.evaluate(()=>({
        images:window.imageLoads,
        time:document.querySelector('#awakeVideo').currentTime,
        tiles:document.querySelectorAll('#tiles img[src]').length
      }));
      let last=await stats();
      const start=Date.now();
      for(let i=1;i<=9;i++){
        await page.waitForTimeout(Math.max(0,start+i*10000-Date.now()));
        const current=await stats();
        assert.equal(current.tiles,3);
        assert.ok(current.images>last.images);
        assert.ok(current.time>last.time);
        last=current;
      }
      console.error('90-second browser run',last);
    }
    for(const [width,height] of [[320,568],[844,390],[390,844]]) {
      await page.setViewportSize({width,height});
      assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth+1));
      await snapshot('board-'+width);
    }
    await page.locator('.tile').nth(1).click();
    await snapshot('zoomed');
    assert.ok(await page.locator('.crop:visible').evaluate(e=>e.scrollWidth>e.clientWidth));
    await page.locator('#fit').click();
    assert.ok(await page.locator('.crop:visible').evaluate(e=>e.scrollWidth<=e.clientWidth+1));
    assert.equal(await page.locator('.tile:visible').count(),1);
    await page.locator('.tile').nth(1).click();
    const ready=()=>page.waitForFunction(()=>document.querySelectorAll('#tiles img[src]').length===3);
    await page.evaluate(()=>{
      Object.defineProperty(document,'hidden',{configurable:true,value:true});
      document.dispatchEvent(new Event('visibilitychange'));
    });
    await page.waitForFunction(()=>!document.querySelector('#tiles img[src]'));
    assert.ok(await page.locator('#awakeVideo').evaluate(v=>v.paused));
    await signal({paused:true});
    await page.evaluate(()=>{
      delete document.hidden;
      document.dispatchEvent(new Event('visibilitychange'));
    });
    await ready();
    assert.ok(await page.locator('#awakeVideo').evaluate(v=>v.paused));
    await page.context().setOffline(true);
    await page.locator('#recovery').waitFor({state:'visible'});
    await snapshot('offline');
    await signal({paused:true});
    await page.context().setOffline(false);
    await ready();
    await signal({drop:true});
    await page.waitForFunction(()=>!document.querySelector('#tiles img[src]'));
    await ready();
    assert.equal(offers.filter(x=>x==='/offer').length,1);
    assert.ok(offers.filter(x=>x==='/resume').length>=3);
    console.error('Three same-tab resumptions, no new QR or fresh approval');
    const visitor=await browser.newPage();
    await visitor.goto(link);
    await visitor.waitForSelector('#occupied');
    assert.equal(await visitor.locator('#tiles img').count(),0);
    assert.ok(await visitor.locator('#join').isHidden());
    await visitor.close();
    assert.ok(await page.locator('#returnHint').isHidden());
    await page.close();
    page=await context.newPage();
    page.setDefaultTimeout(16000);
    page.on('pageerror',e=>errors.push(String(e)));
    await page.goto(base+'/');
    await ready();
    assert.ok(await page.locator('#verify').isHidden());
    console.error('Second profile blocked. Closed tab reopened without the QR or a PIN.');
    await signal({state:'minimized'});
    await page.waitForFunction(()=>document.querySelectorAll('#tiles img[src]').length===2);
    assert.match(await page.locator('#tiles').textContent(),/minimized/i);
    await signal({state:'live'});
    await page.waitForFunction(()=>document.querySelectorAll('#tiles img[src]').length===3);
    await signal({resize:true});
    await page.waitForFunction(()=>document.querySelectorAll('#tiles img[src]').length===1);
    await snapshot('paused');
    await signal({review:true});
    await ready();
    console.error('Resized source re-approved during live session');
    await signal({state:'closed'});
    await page.waitForFunction(()=>document.querySelectorAll('#tiles img[src]').length===2);
    assert.match(await page.locator('#tiles').textContent(),/closed/i);
    // Closing a peer can race its final SCTP packet. Deliberately drop
    // that packet here to exercise independent, revocation-only delivery.
    await page.evaluate(()=>{
      const send=RTCDataChannel.prototype.send;
      RTCDataChannel.prototype.send=function(data) {
        if (data!=='bye') return send.call(this,data);
      };
    });
    await Promise.all([
      page.waitForRequest(r=>new URL(r.url()).pathname==='/leave',{timeout:4000}),
      page.locator('#leave').click()
    ]);
    await page.waitForFunction(()=>!document.querySelector('#tiles img[src]'));
    assert.ok(await page.locator('#awakeVideo').evaluate(v=>v.paused));
    assert.deepEqual(errors,[]);
    await snapshot('stopped');
    console.error('Checked pairing, three tiles, focus, pause, resize, disconnect and revocation even with a dropped bye');
  } finally {await browser.close();process.stdin.unref()}
})().catch(e=>{console.error(e);process.exitCode=1})
