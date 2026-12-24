import {Board} from './tiles.js';
import {createIdentity,recall,remember,forget,markControl,canResumeControl} from './return.js';
import {Controls} from './control.js';

const $ = id => document.getElementById(id);
const board = new Board();
let invite = location.hash.slice(1);
history.replaceState(null, '', location.pathname);
const secret = /^[a-zA-Z0-9_-]{32}$/;
const stoppedByComputer = 'Sharing stopped on the computer.';
let grant, link, retryTimer, interval, identity, sessionLabel, reopening = false;
const controls = new Controls(board, data => {
  const current = link;
  if (!current?.live || !grant || document.hidden) return false;
  if (current.ch.readyState==='open' && current.ch.bufferedAmount<=16384) {
    try { current.ch.send(data); return true; } catch { /* Recover below. */ }
  }
  // A skipped sequence cannot be retried safely. Reauthenticate this tab.
  queueMicrotask(() => { if (current===link) reconnect(); });
  return false;
});
$('giveBack').addEventListener('click',()=>markControl(sessionLabel,false),{capture:true});
let finished = false, pauseUntil = 0, nextDelay = 300, codeUntil = 0;

function badge(text, on = false) {
  $('status').textContent = text;
  $('status').classList.toggle('on', on);
}

const video = $('awakeVideo');
const native = !!navigator.wakeLock && window.isSecureContext;
let lock, keeping = false, wakeGeneration = 0;

$('transport').textContent = location.protocol==='https:'
  ? 'HTTPS pairing · Confirm the code on your computer.'
  : 'Use a trusted Wi-Fi network. HTTP pairing is not encrypted.';
if (!native) {
  $('wakeHint').textContent = 'Optional · Up to 15 min. Uses silent video, may interrupt audio, and may not prevent locking.';
}
if (!/^[a-zA-Z0-9_-]{64}$/.test(invite) || !window.RTCPeerConnection) {
  $('join').disabled = true;
  $('welcomeText').textContent = window.RTCPeerConnection
    ? 'Scan a fresh QR code from SnipTiles on your computer.'
    : 'WebRTC is unavailable. Try a supported browser or trusted HTTPS.';
}

function busy() {
  $('welcome').hidden = true;
  $('occupied').hidden = false;
  $('join').disabled = true;
  $('recovery').hidden = true;
  $('power').hidden = $('leave').hidden = true;
  badge('In use');
  finished = true;
  clearInterval(interval);
  clearTimeout(retryTimer);
  dispose(null);
  release();
  invite = '';
  grant = null;
  board.clear();
}

async function checkReturn() {
  if (!window.RTCPeerConnection) return;
  const canJoin = !$('join').disabled;
  $('join').disabled=true;
  let state;
  try {
    const res = await fetch('/status',{cache:'no-store',redirect:'error'});
    if (!res.ok) throw Error();
    state = await res.json();
    sessionLabel=state.label;
  } catch {
    $('join').disabled=!canJoin;
    if (!canJoin) $('welcomeText').textContent='Unable to check your session. Reopen this link on the same network.';
    return;
  }
  if (!state.busy) {
    $('join').disabled=!canJoin;
    return;
  }
  identity=await recall(sessionLabel);
  if (!identity || identity.expires<=Date.now()) return busy();
  invite='';
  reopening=true;
  $('welcome').hidden=true;
  $('recovery').hidden=false;
  $('recoverTitle').textContent='Restoring this viewer…';
  $('recoverNote').textContent='Checking the previous browser on this Wi-Fi.';
  badge('Returning');
  pauseUntil=Date.now()+120000;
  interval=setInterval(check,1000);
  if (!document.hidden) connect(true);
}

function release(note = '') {
  wakeGeneration++;
  keeping = false;
  video.pause();
  video.hidden = true;
  if (lock) lock.release().catch(() => {});
  lock = null;
  $('wakeToggle').textContent = native ? 'Keep awake' : 'Try wake video';
  $('wakeToggle').setAttribute('aria-pressed','false');
  $('wakeStatus').textContent = note;
  $('wakeStatus').hidden = !note;
}
async function keepAwake() {
  if (keeping) return release();
  const generation = ++wakeGeneration;
  keeping = true;
  $('wakeStatus').hidden = true;
  try {
    if (native) {
      const handle = await navigator.wakeLock.request('screen');
      if (generation !== wakeGeneration || document.hidden) {
        await handle.release();
        return;
      }
      lock = handle;
      handle.addEventListener('release', () => {
        if (lock === handle) release('Your device released the screen lock request.');
      }, {once:true});
    } else {
      video.hidden = false;
      video.currentTime = 0;
      await video.play();
    }
    if (generation !== wakeGeneration) return;
    $('wakeToggle').textContent = native ? 'Awake · turn off' : 'Stop wake video';
    $('wakeToggle').setAttribute('aria-pressed','true');
  } catch {
    if (generation === wakeGeneration) release('Keep awake was blocked. Your device may lock.');
  }
}
video.onended = () => release('Video finished. Your device may lock.');
video.onpause = () => {
  if (keeping && !native && video.paused) release('Video paused. Your device may lock.');
};
$('wakeToggle').onclick = keepAwake;
release();

function dispose(message) {
  controls.detach();
  const old = link;
  link = null;
  if (!old) return;
  clearTimeout(old.timeout);
  old.abort.abort();
  old.pc.onconnectionstatechange = old.ch.onmessage = old.ch.onclose = null;
  if (message && old.ch.readyState === 'open') {
    try { old.ch.send(message); } catch { /* The peer may already be gone. */ }
  }
  old.pc.close();
}

function endNote(text) {
  $('reason').textContent = text;
  $('reason').hidden = !text;
}

function end(reason = '', manual = false) {
  if (finished) return;
  finished = true;
  clearInterval(interval);
  clearTimeout(retryTimer);
  // This capability can only close a session. It cannot authorize a reconnect.
  // A closing WebRTC peer can lose its last 'bye'. Send both signals even
  // when the data channel still reports open. Whichever arrives first wins.
  if (manual && grant) {
    const interrupted = !navigator.onLine || link?.ch.readyState !== 'open';
    const warnIfPaused = () => {
      if (interrupted && !reason) endNote('If the computer still shows Paused, stop sharing there.');
    };
    fetch('/leave', {
      method:'POST', headers:{'Content-Type':'application/json', Authorization:'Bearer '+grant.revoke},
      body:'{}', keepalive:true, cache:'no-store', redirect:'error'
    }).then(response => {
      if (!response.ok) warnIfPaused();
    }).catch(warnIfPaused);
  }
  if (manual || reason === stoppedByComputer) forget(sessionLabel);
  dispose(manual ? 'bye' : null);
  reopening=false;
  identity=null;
  grant = null;
  invite = '';
  board.clear();
  $('code').textContent = '';
  release();
  for (const name of ['welcome','verify','leave','power','recovery']) $(name).hidden = true;
  $('returnHint').hidden = true;
  $('finished').hidden = false;
  endNote(reason === stoppedByComputer ? '' : reason);
  badge('Offline');
}

function schedule(delay) {
  clearTimeout(retryTimer);
  if ((!grant && !reopening) || finished || link || document.hidden) return;
  retryTimer = setTimeout(() => {
    if (Date.now() >= pauseUntil) return end();
    if (!finished && !link && (grant || reopening) && !document.hidden) connect(true);
  }, navigator.onLine ? delay : Math.max(5000,delay));
}

function reconnect(immediate = false) {
  if (finished) return;
  if (!grant && !reopening) return end('Pairing interrupted. Keep this screen open while pairing.');
  if (!pauseUntil) {
    pauseUntil = Date.now() + 120000;
    nextDelay = 300;
  }
  dispose('pause');
  board.clear();
  release();
  $('power').hidden = true;
  $('recovery').hidden = false;
  badge('Paused');
  $('recoverTitle').textContent = navigator.onLine ? 'Reconnecting…' : 'Waiting for Wi-Fi';
  $('recoverNote').textContent = 'Stay on the same Wi-Fi. This tab will reconnect automatically.';
  if (Date.now() >= pauseUntil) return end();
  schedule(immediate ? 0 : nextDelay);
  nextDelay = Math.min(nextDelay * 2, 5000);
}

function check() {
  if (pauseUntil) {
    const left = Math.ceil((pauseUntil - Date.now()) / 1000);
    if (left <= 0) return reopening ? busy() : end();
    $('remaining').textContent = 'Automatic retry · ' + left + 's left';
  }
  if (codeUntil) {
    const left = Math.ceil((codeUntil - Date.now()) / 1000);
    if (left <= 0) return end('The code expired.');
    $('expiry').textContent = left + 's to confirm';
  }
  if (!link || document.hidden) return;
  if (link.live && Date.now() - link.updated > 4400) return reconnect();
  if (link.authenticated && link.ch.readyState === 'open') {
    try { link.ch.send('alive'); } catch { return reconnect(); }
  }
}

function receive(current, data) {
  if (finished || current !== link || document.hidden) return;
  const {ch} = current;
  if (typeof data !== 'string') {
    if (!current.live) throw Error();
    board.receive(data, token => {
      if (link !== current || ch.readyState !== 'open') return;
      if (controls.surface && !controls.surface.base) controls.surface.reflow();
      try { ch.send(token); } catch { reconnect(); }
    }, () => end('A tile could not be decoded.',true));
    return;
  }
  const msg = JSON.parse(data);
  if (msg.type === 'ended') return end(stoppedByComputer);
  if (msg.type === 'authenticate' && !current.authenticated) {
    // A lost phone-side stop must survive even if its final packet was dropped.
    const resume = grant && (controls.viewOnly ? 'view:' : '') + grant.proof;
    const reopen = canResumeControl(sessionLabel) ? 'reopen' : 'view:reopen';
    ch.send('auth:' + (reopening ? reopen : resume || invite.slice(32)));
    current.authenticated = true;
    invite = '';
    return;
  }
  if (!current.authenticated) throw Error();
  if (msg.type === 'verify' && !grant && !codeUntil && /^\d{6}$/.test(msg.code)) {
    clearTimeout(current.timeout);
    codeUntil = Date.now() + 60000;
    $('welcome').hidden = true;
    $('verify').hidden = false;
    $('code').textContent = msg.code;
    $('expiry').textContent = '60s to confirm';
    badge('Confirm code');
  } else if (msg.type === 'grant' && !grant && (codeUntil || reopening) &&
             [msg.ticket,msg.proof,msg.revoke].every(s => secret.test(s))) {
    codeUntil = 0;
    $('code').textContent = '';
    grant = msg;
    reopening=false;
    $('leave').hidden=false;
    if (identity) remember(sessionLabel,identity).then(saved=>{
      if (!saved && grant) $('returnHint').hidden=false;
    });
    else $('returnHint').hidden=false;
    current.timeout = setTimeout(() => reconnect(), 6000);
  } else if (msg.type === 'control' && grant && current.live) {
    if (typeof msg.token!=='string' || (msg.token && (!secret.test(msg.token) || board.kind!=='screen'))) throw Error();
    controls.enable(msg.token);
    markControl(sessionLabel,!!controls.token);
  } else if (msg.type === 'cursor' && current.live && grant) {
    controls.cursor(msg.xy);
  } else if (msg.type === 'board' && grant) {
    if (!current.live) {
      clearTimeout(current.timeout);
      pauseUntil = 0;
      current.live = true;
      for (const id of ['verify','welcome','recovery']) $(id).hidden = true;
      $('power').hidden = false;
    }
    current.updated = Date.now();
    board.show(msg.states,msg.kind);
    if (msg.states[0]!=='live') controls.reset();
    if (board.kind==='screen') controls.attach();
    const active = msg.states.filter(s => s === 'live').length;
    badge(!active ? 'Tiles paused' : active + ' live', active > 0);
  } else throw Error();
}

async function connect(retry) {
  let current;
  try {
    const config={iceServers:[]};
    if (identity && (reopening || !retry)) config.certificates=[identity];
    let pc;
    try { pc=new RTCPeerConnection(config); }
    catch {
      if (reopening) return busy();
      identity=null;
      pc=new RTCPeerConnection({iceServers:[]});
    }
    const ch = pc.createDataChannel('sniptiles', {ordered:true});
    link = current = {pc, ch, abort:new AbortController()};
    const lost = () => { if (current === link) reconnect(); };
    current.timeout = setTimeout(lost, 14500);
    ch.binaryType = 'arraybuffer';
    ch.onclose = lost;
    ch.onmessage = event => {
      try { receive(current,event.data); }
      catch { end('Unexpected viewer data. Sharing stopped.',true); }
    };
    pc.onconnectionstatechange = () => {
      if (['disconnected','failed','closed'].includes(pc.connectionState)) lost();
    };
    await pc.setLocalDescription(await pc.createOffer());
    if (pc.iceGatheringState !== 'complete') {
      await new Promise(resolve => {
        const done = () => {
          clearTimeout(timer);
          pc.onicegatheringstatechange = null;
          resolve();
        };
        const timer = setTimeout(done,1600);
        pc.onicegatheringstatechange = () => {
          if (pc.iceGatheringState === 'complete') done();
        };
      });
    }
    if (current !== link || finished) return;
    const response = await fetch(reopening ? '/return' : retry ? '/resume' : '/offer', {
      method:'POST', cache:'no-store', redirect:'error', signal:current.abort.signal,
      headers:{'Content-Type':'application/json', Authorization:'Bearer '+(reopening ? sessionLabel : retry ? grant.ticket : invite.slice(0,32))},
      body:JSON.stringify({sdp:pc.localDescription.sdp})
    });
    if (current !== link) return;
    if (retry && (response.status === 409 || response.status >= 500)) return reconnect();
    if (!response.ok && ((!retry && [403,409].includes(response.status)) || reopening)) return busy();
    if (!response.ok) return end(retry ? '' : 'The invitation expired or was already used.');
    const answer = await response.json();
    if (current === link) await pc.setRemoteDescription(answer);
  } catch {
    if (current && current !== link) return;
    if (retry) reconnect();
    else end('Cannot connect. Check the Wi-Fi network on both devices.');
  }
}

$('join').onclick = async () => {
  if (finished || link || !invite) return;
  $('join').disabled = true;
  $('join').textContent = 'Connecting…';
  $('leave').hidden = false;
  $('power').hidden = false;
  if ($('awake').checked) keepAwake();
  interval = setInterval(check,1000);
  identity=await createIdentity();
  if (!finished && !document.hidden) connect(false);
  else if (!finished) end('Pairing interrupted. Keep the tab open.');
};
$('leave').onclick = () => end('',true);
$('full').onclick = async () => {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await document.documentElement.requestFullscreen();
  } catch { $('full').hidden = true; }
};
document.onfullscreenchange = () => {
  $('full').textContent = document.fullscreenElement ? 'Exit full screen' : 'Full screen';
  board.layout();
};
document.addEventListener('visibilitychange', () => {
  if (document.hidden && link) reconnect();
  else if (!document.hidden && pauseUntil) reconnect(true);
});
window.addEventListener('offline', () => { if (link) reconnect(); });
window.addEventListener('online', () => { if (pauseUntil && !document.hidden) reconnect(true); });
window.addEventListener('pagehide', e => {
  if (link) reconnect();
  if (!e.persisted) {
    finished=true;
    clearInterval(interval);
    clearTimeout(retryTimer);
    dispose('pause');
    release();
    board.clear();
    grant=null;
  }
});
checkReturn();
window.addEventListener('pageshow', () => {
  if (pauseUntil && !document.hidden) reconnect(true);
});
