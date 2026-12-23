import {TouchSurface} from './touch.js';
import {Keyboard} from './keyboard.js';

const $ = id => document.getElementById(id);
const quick = {Esc:'Esc',Tab:'Tab','⌫':'Backspace','↵':'Enter','←':'Left','↑':'Up','↓':'Down','→':'Right'};
const more = ['Ctrl+C','Ctrl+V','Ctrl+X','Ctrl+A','Ctrl+Z','Ctrl+Y','Ctrl+S','Ctrl+F','Ctrl+N',
  'Ctrl+W','Ctrl+P','Ctrl+T','Ctrl+L','Ctrl+R','Ctrl+B','Ctrl+U','Ctrl+I','Alt+Tab','Alt+F4',
  'Shift+Tab','Ctrl+Tab','Ctrl+Shift+V','Ctrl+Shift+Z','Ctrl+Left','Ctrl+Right','Shift+Left',
  'Shift+Right','Space','Delete','Home','End','PgUp','PgDn','F2','F5','F11'];

export class Controls {
  constructor(board, send) {
    this.board = board;
    this.send = send;
    this.viewOnly = false;
    this.keyboard = new Keyboard(this,$('typing'),$('keyboard'));
    $('giveBack').onclick = () => {
      this.viewOnly = true;
      this.command('release');
      this.reset();
      this.notice('Control stopped · View only');
    };
    $('keyList').onclick = () => this.menu($('keyMenu').hidden ? 'keys' : '');
    $('more').onclick = () => this.menu($('options').hidden ? 'options' : '');
    $('closeKeys').onclick = $('closeOptions').onclick = () => this.menu();
    $('scale').onclick = () => this.surface.zoom(1);
    $('fitScreen').onclick = () => {
      this.menu();
      this.surface.zoom(this.surface.scale>1 ? 1 : 2);
    };
    $('collapse').onclick = () => this.hide(true);
    $('reveal').onclick = () => this.hide(false);
    $('expand').onclick = () => this.expand();
    document.addEventListener('fullscreenchange', () => {
      if (!this.surface) return;
      $('expand').querySelector('span').textContent = document.fullscreenElement ? 'Exit' : 'Expand';
      if (!document.fullscreenElement) this.hide(false);
    });
    document.addEventListener('keydown', e => {
      if (this.surface && e.key==='Escape') {
        this.hide(false);
        this.menu();
      }
    });
    const resize = () => {
      if (!this.surface) return;
      const vv = window.visualViewport;
      const style = document.body.style;
      style.setProperty('--view-height',(vv?.height || innerHeight)+'px');
      style.setProperty('--view-top',(vv?.offsetTop || 0)+'px');
      this.surface.cancel();
    };
    window.addEventListener('resize',resize);
    window.visualViewport?.addEventListener('resize',resize);
    window.visualViewport?.addEventListener('scroll',resize);
    this.resize = resize;
  }

  keys() {
    if ($('keys').childElementCount) return;
    const add = (id,label,key) => {
      const button = document.createElement('button');
      button.textContent = label;
      button.setAttribute('aria-label',key);
      button.onclick = () => {
        if (this.command('key',key) && id==='shortcuts') this.menu();
      };
      $(id).append(button);
    };
    for (const [label,key] of Object.entries(quick)) add('keys',label,key);
    for (const key of more) add('shortcuts',key,key);
  }

  notice(text) {
    clearTimeout(this.timeout);
    $('notice').hidden = !text;
    $('notice').textContent = text;
    if (text) this.timeout = setTimeout(() => this.notice(''),2600);
  }

  menu(name='') {
    if (name) {
      this.keyboard.close();
      this.surface.cancel();
      this.notice('');
    }
    $('keyMenu').hidden = name!=='keys';
    $('options').hidden = name!=='options';
    $('keyList').setAttribute('aria-expanded',String(name==='keys'));
    $('more').setAttribute('aria-expanded',String(name==='options'));
    document.body.classList.toggle('options',name==='options');
    if (name==='keys') this.keys();
  }

  dismiss() {
    if (!$('keyMenu').hidden || !$('options').hidden) {
      this.menu();
      return true;
    }
    if (this.keyboard.active) {
      this.keyboard.close();
      return true;
    }
    return false;
  }

  hide(hidden) {
    this.menu();
    this.keyboard.close();
    document.body.classList.toggle('compact',hidden);
    this.surface?.cancel();
  }

  async expand() {
    if (document.fullscreenElement) {
      try { await document.exitFullscreen(); } catch { this.hide(false); }
      return;
    }
    // A browser without element fullscreen can still use the entire viewport.
    this.hide(true);
    if (document.fullscreenEnabled) {
      try { await document.documentElement.requestFullscreen(); } catch { /* Keep compact view. */ }
    }
  }

  zoomed(scale,height,room) {
    const badge = $('scale');
    badge.hidden = scale<=1;
    if (!badge.hidden) badge.textContent = scale.toFixed(1)+'× · Fit';
    $('fitScreen').textContent = scale>1 ? 'Fit to screen' : 'Zoom 2×';
    document.body.classList.toggle('roomy',room-height>174);
  }

  command(action,...args) {
    if (!this.token) return false;
    const ok = this.send('input:'+JSON.stringify([this.token,++this.seq,action,...args]));
    if (!ok) this.reset();
    return ok;
  }

  attach() {
    if (this.surface) return;
    $('leave').querySelector('span').textContent = 'Leave';
    this.surface = new TouchSurface(this.board.tiles[0],this);
    this.resize();
    this.state();
  }

  state() {
    const enabled = !!this.token;
    document.body.classList.toggle('controlling',enabled);
    $('remote').hidden = $('giveBack').hidden = !enabled;
    $('screenState').textContent = enabled ? 'Control on' : 'View only';
    $('touchTip').textContent = enabled
      ? 'Tap to click · Hold to right-click · Pinch to zoom'
      : 'Tap to zoom · Rotate for a wider view';
    $('gestures').hidden = !enabled;
  }

  detach() {
    this.reset();
    this.surface?.destroy();
    this.surface = null;
    $('leave').querySelector('span').textContent = 'Disconnect';
    this.notice('');
    document.body.classList.remove('compact','roomy');
    $('scale').hidden = true;
  }

  reset() {
    this.token = null;
    this.surface?.cancel();
    this.surface?.cursor(null);
    this.keyboard.clear();
    $('typing').blur();
    this.hide(false);
    this.state();
  }

  cursor(xy) {
    if (this.token && Array.isArray(xy) && xy.length===2) this.surface?.cursor(xy);
  }

  enable(token) {
    const previous = this.token;
    this.reset();
    if (!token || !this.surface) {
      if (previous) this.notice('Control stopped · View only');
      return;
    }
    this.viewOnly = false;
    this.token = token;
    this.seq = 0;
    this.surface.reflow();
    this.state();
    if (!document.body.classList.contains('roomy')) this.notice('Control on');
  }
}
