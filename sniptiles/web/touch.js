// All distances are CSS pixels. Only the final point crosses the wire.
const clamp = (n, min, max) => Math.max(min, Math.min(n, max));
const distance = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
const center = (a, b) => ({x:(a.x+b.x)/2, y:(a.y+b.y)/2});
const at = e => ({x:e.clientX, y:e.clientY});
const slop = 7, dragDelay = 260, contextDelay = 500;

function picture(image, box) {
  if (!image.width || !image.height || !box.width || !box.height) return null;
  const scale = Math.min(box.width/image.width, box.height/image.height);
  const width = image.width*scale, height = image.height*scale;
  return {width, height, left:box.left+(box.width-width)/2, top:box.top+(box.height-height)/2};
}

export function project(image, x, y, clip=false) {
  // getBoundingClientRect already accounts for the local pinch transform.
  const r = picture(image, image.getBoundingClientRect());
  if (!r) return null;
  const u = (x-r.left)/r.width, v = (y-r.top)/r.height;
  if (!clip && (u<0 || u>1 || v<0 || v>1)) return null;
  return [u,v].map(n => clamp(Math.round(65535*n),0,65535));
}

export class TouchSurface {
  constructor(tile, controls) {
    this.tile = tile;
    this.controls = controls;
    this.v = tile.viewport;
    this.scale = 1;
    this.dx = this.dy = 0;
    this.points = new Map();
    this.events = new AbortController();
    const on = (el, name, fn) => el.addEventListener(name, fn, {signal:this.events.signal});
    this.dot = document.createElement('span');
    this.dot.className = 'cursor';
    this.dot.hidden = true;
    this.v.append(this.dot);
    on(this.v, 'contextmenu', e => e.preventDefault());
    on(this.v, 'pointerdown', e => this.begin(e));
    on(this.v, 'pointermove', e => this.move(e));
    on(this.v, 'pointerup', e => this.end(e));
    for (const name of ['pointercancel','lostpointercapture']) {
      on(this.v, name, e => { if (this.points.has(e.pointerId)) this.cancel(); });
    }
    for (const name of ['blur','orientationchange']) on(window,name,() => this.cancel());
    this.resize = new ResizeObserver(() => this.reflow());
    this.resize.observe(this.v);
    this.reflow();
  }

  destroy() {
    this.cancel();
    this.events.abort();
    this.resize.disconnect();
    this.dot.remove();
    this.tile.image.style.transform = '';
  }

  reflow() {
    this.cancel();
    const box = this.v.getBoundingClientRect();
    // Keep the same normalized center across rotation and keyboard changes.
    if (this.base) {
      const next = picture(this.tile.image,box);
      if (next) {
        this.dx *= next.width/this.base.width;
        this.dy *= next.height/this.base.height;
      }
    }
    this.base = picture(this.tile.image,box);
    this.render();
  }

  render() {
    const box = this.v.getBoundingClientRect();
    const base = this.base = picture(this.tile.image,box);
    if (!base) return;
    const mx = Math.max(0,(base.width*this.scale-box.width)/2);
    const my = Math.max(0,(base.height*this.scale-box.height)/2);
    this.dx = clamp(this.dx,-mx,mx);
    this.dy = clamp(this.dy,-my,my);
    this.tile.image.style.transform = 'translate('+this.dx+'px,'+this.dy+'px) scale('+this.scale+')';
    this.controls.zoomed(this.scale,base.height*this.scale,box.height);
    if (this.xy) this.cursor(this.xy);
  }

  zoom(scale, from, to=from, start=this) {
    const box = this.v.getBoundingClientRect();
    const x = box.left + box.width/2, y = box.top + box.height/2;
    const next = clamp(scale,1,5);
    const ratio = next/start.scale;
    this.dx = to ? to.x-x-(from.x-x-start.dx)*ratio : 0;
    this.dy = to ? to.y-y-(from.y-y-start.dy)*ratio : 0;
    this.scale = next;
    this.render();
  }

  cursor(xy) {
    this.xy = xy;
    this.dot.hidden = !xy;
    if (!xy) return;
    const {image} = this.tile;
    const r = picture(image,image.getBoundingClientRect());
    if (!r) return;
    const box = this.v.getBoundingClientRect();
    this.dot.style.left = (r.left-box.left+r.width*xy[0]/65535)+'px';
    this.dot.style.top = (r.top-box.top+r.height*xy[1]/65535)+'px';
  }

  begin(e) {
    if (e.button!==0 || this.tile.state!=='live' || !this.tile.image.width) return;
    e.preventDefault();
    if (!this.points.size && this.controls.dismiss()) return;
    // A finger left down after cancellation cannot start another gesture.
    if (!this.points.size && !e.isPrimary) return;
    try { this.v.setPointerCapture(e.pointerId); } catch { return this.cancel(); }
    const p = at(e);
    this.points.set(e.pointerId,p);
    if (this.points.size>2) return this.cancel();
    const point = project(this.tile.image,p.x,p.y);
    if (this.points.size===2) {
      this.finishDrag();
      this.tap = null;
      const [a,b] = this.points.values();
      const mid = center(a,b);
      this.g = {mode:'pair',a,b,mid,span:Math.max(1,distance(a,b)),row:mid.y,
        point:project(this.tile.image,mid.x,mid.y),scale:this.scale,dx:this.dx,dy:this.dy};
      return;
    }
    this.g = {mode:'tap',p,point,start:performance.now(),dx:this.dx,dy:this.dy};
    if (point && this.controls.token) {
      this.g.timer = setTimeout(() => {
        const box = this.v.getBoundingClientRect();
        this.v.style.setProperty('--hold-x',(p.x-box.left)+'px');
        this.v.style.setProperty('--hold-y',(p.y-box.top)+'px');
        this.v.classList.add('held');
      },dragDelay);
    }
  }

  pair(g) {
    const [a,b] = this.points.values();
    const mid = center(a,b), span = distance(a,b);
    const spread = Math.abs(span-g.span);
    const vertical = Math.abs(mid.y-g.mid.y);
    if (g.mode==='pair') {
      // Events for the two fingers arrive separately. Require agreement before
      // scrolling and a clear distance change before committing to a pinch.
      const parallel = (a.y-g.a.y)*(b.y-g.b.y)>0;
      if (parallel && vertical>=9 && spread<vertical && g.point && this.controls.token) {
        g.mode = 'scroll';
      } else if (spread>=Math.max(9,g.span*0.055) && spread>vertical*1.45) {
        g.mode = 'pinch';
      } else if (!this.controls.token && distance(mid,g.mid)>10) {
        g.mode = 'pinch';
      } else return;
    }
    if (g.mode==='pinch') {
      this.zoom(g.scale*span/g.span,g.mid,mid,g);
    } else {
      const steps = clamp(Math.trunc((g.row-mid.y)/18),-4,4);
      if (steps && this.throttle(g)) {
        g.row -= steps*18;
        this.controls.command('scroll',...g.point,steps);
      }
    }
  }

  throttle(g) {
    const now = performance.now();
    if (g.sent && now-g.sent<28) return false;
    g.sent = now;
    return true;
  }

  move(e) {
    if (!this.points.has(e.pointerId)) return;
    const p = at(e), g = this.g;
    this.points.set(e.pointerId,p);
    if (!g) return;
    if (this.points.size===2) {
      // Measure both fingers together. Pointer events for one frame arrive
      // separately, especially when two vertically spaced fingers scroll.
      g.frame ??= requestAnimationFrame(() => {
        g.frame = null;
        if (this.g===g) this.pair(g);
      });
      return;
    }
    if (g.mode==='tap') {
      if (distance(p,g.p)<slop) return;
      this.tap = null;
      clearTimeout(g.timer);
      this.v.classList.remove('held');
      if (this.controls.token && g.point && performance.now()-g.start>=dragDelay) {
        if (!this.controls.command('down',...g.point)) return;
        g.mode = 'drag';
        g.hold = setInterval(() => this.controls.command('move',...g.point),750);
      } else if (this.scale>1 || !this.controls.token) {
        g.mode = 'pan';
      } else g.mode = g.point ? 'move' : 'ignore';
    }
    if (g.mode==='pan') {
      this.dx = g.dx+p.x-g.p.x;
      this.dy = g.dy+p.y-g.p.y;
      this.render();
    } else if ((g.mode==='move' || g.mode==='drag') && this.throttle(g)) {
      this.movePointer(g,p);
    }
  }

  movePointer(g,p) {
    const point = project(this.tile.image,p.x,p.y,true);
    if (!point) return;
    g.point = point;
    if (this.controls.command('move',...point)) this.cursor(point);
  }

  end(e) {
    if (!this.points.has(e.pointerId)) return;
    const g = this.g, p = at(e);
    if (g?.frame != null) {
      cancelAnimationFrame(g.frame);
      this.pair(g);
    }
    this.points.delete(e.pointerId);
    if (!g) return;
    if (g.mode==='tap' && g.point && distance(p,g.p)<slop) {
      if (!this.controls.token) {
        this.zoom(this.scale>1 ? 1 : 2,p);
      } else {
        const now = performance.now();
        const right = now-g.start>=contextDelay;
        // Two immediate native clicks, pinned to the first pixel despite
        // fingertip jitter. No extra synthetic double-click or tap delay.
        const same = !right && this.tap && now-this.tap.time<300 && distance(p,this.tap.p)<13;
        const point = same ? this.tap.point : g.point;
        this.tap = same || right ? null : {p,time:now,point};
        if (this.controls.command(right?'right':'click',...point)) this.cursor(point);
      }
    } else if (g.mode==='move' || g.mode==='drag') this.movePointer(g,p);
    this.finishDrag();
  }

  finishDrag() {
    const g = this.g;
    this.g = null;
    if (!g) return;
    clearTimeout(g.timer);
    if (g.frame != null) cancelAnimationFrame(g.frame);
    clearInterval(g.hold);
    this.v.classList.remove('held');
    if (g.mode==='drag') this.controls.command('up');
  }

  cancel() {
    this.tap = null;
    this.points.clear();
    this.finishDrag();
  }
}
