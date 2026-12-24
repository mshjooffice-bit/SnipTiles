// Layout and input in a disposable mobile browser. No peer, camera or desktop required.
const assert = require('node:assert/strict');
const path = require('node:path');
const {chromium,webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const useWebKit = process.argv[2]==='webkit';
(async () => {
  const browser = await (useWebKit ? webkit : chromium).launch(useWebKit ? {} : {
    executablePath:process.env.CHROME, args:['--disable-dev-shm-usage','--disable-background-networking',
      ...(process.platform==='win32'?['--disable-gpu']:[])]
  });
  try {
    const page = await browser.newPage({isMobile:true,hasTouch:true,viewport:{width:390,height:844}});
    page.setDefaultTimeout(process.platform==='win32' ? 45000 : 5000);
    const errors = [];
    page.on('pageerror', e=>{ console.error(e); errors.push(e.message); });
    await page.route('**/*', route=>{
      const u = new URL(route.request().url());
      if (u.origin!=='http://localhost') return route.abort();
      if (u.pathname==='/viewer.js') return route.fulfill({contentType:'application/javascript',body:''});
      return route.fulfill({path:path.join(__dirname,'../sniptiles/web',u.pathname==='/'?'index.html':u.pathname)});
    });
    await page.goto('http://localhost/');
    await page.evaluate(async () => {
      const {Board} = await import('/tiles.js');
      const {Controls} = await import('/control.js');
      const $ = id=>document.getElementById(id);
      $('welcome').hidden = true;
      $('power').hidden = $('leave').hidden = false;
      $('awakeVideo').hidden = true;
      const board = window.board = new Board();
      window.log = [];
      const controls = window.controls = new Controls(board, msg=>{
        window.log.push(JSON.parse(msg.slice(6)).slice(2));
        return true;
      });
      board.show(['live'],'screen');
      const tile = board.tiles[0];
      const img = document.createElement('canvas');
      img.width=1280;
      img.height=720;
      tile.image.replaceWith(img);
      tile.image=img;
      tile.note.hidden=true;
      const ctx=img.getContext('2d');
      ctx.fillStyle='#243744';
      ctx.fillRect(0,0,1280,720);
      ctx.fillStyle='#71e6bd';
      ctx.fillRect(0,0,1280,3);
      ctx.fillRect(0,717,1280,3);
      ctx.fillRect(0,0,3,720);
      ctx.fillRect(1277,0,3,720);
      ctx.font='bold 42px system-ui';
      ctx.fillText('SnipTiles',50,80);
      ctx.fillStyle='white';
      ctx.fillText('Screen calibration',50,155);
      ctx.font='27px monospace';
      for(let j=0;j<3;j++)for(let i=0;i<5;i++){
        const x=110+i*260,y=250+j*180;
        ctx.strokeStyle='#7098a5';
        ctx.strokeRect(x-28,y-28,56,56);
        ctx.fillText((1+i+5*j).toString().padStart(2,'0'),x-16,y+10);
      }
      controls.attach();
      controls.enable('test');
      controls.notice('');
      controls.cursor([32768,32768]);
      // Exercise the actual handlers, replacing only the native capture step
      // for untrusted synthetic pointer events. The end-to-end check uses CDP.
      const v=tile.viewport;
      v.setPointerCapture=()=>{};
      window.point=(type,x,y,id=1)=>v.dispatchEvent(new PointerEvent('pointer'+type,{
        pointerId:id,isPrimary:id===1,button:0,pointerType:'touch',clientX:x,clientY:y,bubbles:true
      }));
      window.tap=(x,y)=>{ point('down',x,y); point('up',x,y); };
    });
    async function shot(name) {
      if(process.env.SHOTS) await page.screenshot({path:process.env.SHOTS+'/'+(useWebKit?'wk-':'cr-')+name+'.png'});
    }
    const resize = async (width,height)=>{
      await page.setViewportSize({width,height});
      await page.waitForFunction(()=>Math.abs(document.body.clientHeight-visualViewport.height)<2);
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true)))));
      const dimensions=await page.evaluate(()=>{
        const rect = document.querySelector('.crop').getBoundingClientRect();
        const tools = document.querySelector('#tray').getBoundingClientRect();
        const keys = document.querySelector('#keyList').getBoundingClientRect();
        const expand = document.querySelector('#expand').getBoundingClientRect();
        if (keys.bottom>expand.top && keys.right>expand.left) throw Error('Overlapping controls');
        return [innerWidth,innerHeight,rect.width,rect.bottom,tools.top,tools.right,tools.bottom,
          document.body.scrollWidth,document.body.scrollHeight,tools.left,rect.right];
      });
      const [w,h,vw,vb,top,right,bottom,sw,sh,left,edge]=dimensions;
      assert.ok(w===width && sw<=w+1 && sh<=h+1 && right<=w && bottom<=h,JSON.stringify(dimensions));
      if (width>=560 && height<=490 && width>height) {
        assert.ok(edge<=left && vb>=h-1 && vw>=w-75,JSON.stringify(dimensions));
        if (width>=800) assert.ok(vw>=h*16/9,JSON.stringify(dimensions));
      } else assert.ok(vw>=w-1 && vb<=top,JSON.stringify(dimensions));
    };
    for (const [w,h] of [[320,568],[390,844],[844,390],[812,295],[812,240],[568,320],[768,1024]]) {
      await resize(w,h);
      await shot(w);
      // Independent projection at 25%, 50% and 75% inside a 16:9 letterbox.
      const messages=await page.evaluate(()=>{
        const v=document.querySelector('.crop').getBoundingClientRect();
        const k=Math.min(v.width/1280,v.height/720);
        log.length=0;
        tap(v.width/2-320*k,v.height/2-180*k);
        tap(v.width/2,v.height/2);
        tap(v.width/2+320*k,v.height/2+180*k);
        tap(1,1);
        return log;
      });
      assert.equal(messages.length,3,JSON.stringify(messages));
      messages.forEach(([op,x,y],i)=>{
        assert.equal(op,'click');
        for (const n of [x,y]) assert.ok(Math.abs(n-(i+1)*65535/4)<4,n);
      });
    }
    await resize(390,844);
    const info = await page.evaluate(()=>{
      const v=document.querySelector('.crop').getBoundingClientRect();
      const x=v.width/2,y=v.height/2;
      log.length=0;
      point('down',x-35,y); point('down',x+35,y,2);
      point('move',x-70,y); point('move',x+70,y,2);
      point('up',x+70,y,2); point('up',x-70,y);
      point('down',x,y); point('move',x+45,y); point('up',x+45,y);
      const scale=controls.surface.scale;
      tap(x+45,y);
      return {scale,log};
    });
    assert.equal(info.scale,2);
    assert.equal(info.log.length,1);
    assert.equal(info.log[0][0],'click');
    assert.ok(info.log[0].slice(1).every(n=>Math.abs(n-32768)<3));
    await shot('pan');
    // A vertical two-finger scroll must not turn into a pinch just because
    // the browser delivered one pointer's movement before the other's.
    const follow = await page.evaluate(()=>{
      const y=document.querySelector('.crop').clientHeight/2;
      log.length=0;
      point('down',190,y-34); point('down',190,y+34,2);
      point('move',190,y-60); point('move',190,y+8,2);
      point('up',190,y-60); point('up',190,y+8,2);
      point('down',190,y); point('cancel',190,y); point('up',190,y);
      const result={log:log.slice(),scale:controls.surface.scale};
      log.length=0;
      return result;
    });
    assert.equal(follow.log.length,1);
    assert.equal(follow.log[0][0],'scroll');
    assert.equal(follow.scale,2);
    await page.evaluate(()=>point('down',220,375));
    await resize(844,390);
    const rotated=await page.evaluate(()=>{
      point('up',220,375);
      const cur=document.querySelector('.cursor').getBoundingClientRect();
      tap(cur.left+cur.width/2,cur.top+cur.height/2);
      return log;
    });
    assert.equal(rotated.length,1);
    assert.ok(rotated[0].slice(1).every(n=>Math.abs(n-32768)<6),JSON.stringify(rotated));
    await page.locator('#scale').tap();
    const compact = await page.evaluate(()=>{
      Object.defineProperty(document,'fullscreenEnabled',{value:false,configurable:true});
      const x=420, y=170;
      log.length=0;
      point('down',x-32,y);point('down',x+32,y,2);
      point('move',x-64,y);point('move',x+64,y,2);
      point('up',x-64,y);point('up',x+64,y,2);
      point('down',x-64,y);point('down',x+64,y,2);
      point('move',x-32,y);point('move',x+32,y,2);
      point('up',x-32,y);point('up',x+32,y,2);
      return [controls.surface.scale,log.length];
    });
    assert.deepEqual(compact,[1,0]);
    await page.locator('#expand').tap();
    assert.ok(await page.locator('#tray').isHidden());
    await shot('expanded');
    await page.locator('#reveal').tap();
    await page.locator('#collapse').tap();
    await page.locator('#reveal').tap();
    await page.locator('#keyList').tap();
    await shot('keys');
    await page.locator('#closeKeys').tap();
    await page.locator('#more').tap();
    await shot('options');
    await page.locator('#closeOptions').tap();
    // Windows Chrome holds the emulated viewport at the fullscreen size until exit.
    if (process.platform==='win32') {
      await page.evaluate(async()=>{ if(document.fullscreenElement) await document.exitFullscreen(); });
    }
    await resize(390,844);
    await page.locator('#keyboard').tap();
    assert.ok(await page.locator('#typing').evaluate(t=>document.activeElement===t));
    await page.evaluate(()=>{
      log.length=0;
      const t = document.querySelector('#typing');
      const input=(type,data,composing=false)=>{
        t.value='\u200b'+data;
        t.dispatchEvent(new InputEvent('input',{inputType:type,data,isComposing:composing}));
      };
      const composition=(kind,data)=>t.dispatchEvent(new CompositionEvent('composition'+kind,{data}));
      composition('start','');
      input('insertCompositionText','م',true);
      input('insertCompositionText','مر',true);
      composition('end','مرحبا');
      input('insertFromComposition','مرحبا');
    });
    await page.waitForFunction(()=>log.length===1);
    await page.evaluate(()=>{
      const t=document.querySelector('#typing');
      t.value='overwrite';
      t.dispatchEvent(new InputEvent('input',{inputType:'insertReplacementText',data:'overwrite'}));
      t.dispatchEvent(new InputEvent('beforeinput',{inputType:'insertLineBreak',cancelable:true}));
      t.dispatchEvent(new InputEvent('beforeinput',{inputType:'deleteContentBackward',cancelable:true}));
    });
    assert.deepEqual(await page.evaluate(()=>log),[['text','مرحبا'],['key','Enter'],['key','Backspace']]);
    await page.keyboard.insertText('Hello 123 !');
    await page.waitForFunction(()=>log.length===4);
    assert.deepEqual(await page.evaluate(()=>log[3]),['text','Hello 123 !']);
    await page.locator('#keyboard').tap();
    assert.ok(await page.locator('#typing').evaluate(t=>document.activeElement!==t));
    await page.evaluate(()=>{
      controls.detach();
      board.clear();
      board.show(['live','live','live'],'tiles');
      board.focus(board.tiles[1]);
      board.scale(false);
    });
    assert.ok(await page.locator('#tray #leave').isVisible());
    assert.ok(await page.locator('#more').isHidden());
    assert.ok(await page.locator('#fit').isVisible());
    assert.deepEqual(errors,[]);
    console.log('Passed',browser.version(),'mobile layouts, zoom, rotation, pan, controls, composition and keyboard.');
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
