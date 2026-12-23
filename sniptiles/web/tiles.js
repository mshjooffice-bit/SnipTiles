// Presentation owns image lifetimes. No credentials or peer state live here.
const $ = id => document.getElementById(id);
const messages = {
  live: 'Receiving…',
  minimized: 'Window minimized · Restore it to resume',
  missing: 'Choose a window on your computer',
  closed: 'Window closed · Choose another on your computer',
  review: 'Source changed · Review it on your computer'
};

function blank(tile) {
  if (tile.pending) {
    tile.pending.onload = tile.pending.onerror = null;
    URL.revokeObjectURL(tile.pending.src);
    tile.pending.removeAttribute('src');
    tile.pending = null;
  }
  tile.parts = null;
  tile.image.removeAttribute('src');
  if (tile.image.tagName==='CANVAS') {
    tile.image.width=tile.image.height=0;
    tile.image.hidden=true;
  }
  tile.note.hidden = false;
}

export class Board {
  constructor() {
    this.tiles = [];
    this.focused = null;
    this.frames = 0;
    $('back').onclick = () => this.focus(null);
    $('fit').onclick = () => this.scale(false);
    $('magnify').onclick = () => this.scale(true);
    window.addEventListener('resize', () => this.layout());
    window.visualViewport?.addEventListener('resize', () => this.layout());
  }

  clear() {
    for (const tile of this.tiles) blank(tile);
    this.tiles = [];
    $('tiles').replaceChildren();
    this.focus(null);
    $('board').hidden = true;
    document.body.classList.remove('screen');
  }

  add(index) {
    const button = document.createElement('button');
    button.className = 'tile';
    const title = document.createElement('strong');
    title.textContent = this.kind==='screen'?'Entire screen':this.kind==='window'?'Entire window':'Tile 0' + (index + 1);
    const action = document.createElement('span');
    action.textContent = 'Zoom  ⤢';
    title.append(action);
    const image = new Image();
    const viewport = document.createElement('span');
    viewport.className = 'crop';
    viewport.append(image);
    const note = document.createElement('span');
    note.className = 'empty';
    note.setAttribute('role', 'status');
    button.append(title, viewport, note);
    const tile = {button, viewport, image, note, action, ratio: 4};
    button.onclick = event => {
      if (this.kind === 'screen') return;
      this.focus(this.focused === tile ? null : tile);
    };
    $('tiles').append(button);
    this.tiles.push(tile);
  }

  focus(target) {
    this.focused = target;
    for (const tile of this.tiles) {
      tile.button.hidden = !!target && tile !== target;
      tile.action.textContent = tile === target ? 'Back  ↙' : 'Zoom  ⤢';
    }
    $('zoom').hidden = !target;
    $('fresh').hidden = !!target;
    this.scale(!!target);
    this.layout();
  }

  scale(big) {
    if (this.focused) {
      this.focused.viewport.scrollLeft = this.focused.viewport.scrollTop = 0;
    }
    $('tiles').classList.toggle('magnified', big);
    $('fit').setAttribute('aria-pressed', String(!big));
    $('magnify').setAttribute('aria-pressed', String(big));
  }

  layout() {
    if (!this.tiles.length || $('board').hidden || this.kind === 'screen') return;
    const grid = $('tiles');
    const width = grid.clientWidth;
    const landscape = innerHeight <= 490 && innerWidth >= 560;
    const height = Math.max(145,innerHeight - grid.getBoundingClientRect().top - scrollY - (landscape ? 54 : 112));
    const visible = this.tiles.filter(t => !t.button.hidden);
    // Of the possible row breaks, choose the one that keeps text
    // legible. Compute this on shape changes, never per frame.
    const choices = visible.length === 3 ? [[1,1,1],[1,2],[2,1],[3]] :
      visible.length === 2 ? [[1,1],[2]] : [[1]];
    let best = -1, plan;
    for (const rows of choices) {
      let start = 0;
      const groups = rows.map(n => {
        const group = visible.slice(start,start + n);
        start += n;
        const col = (width - (n - 1) * 10) / n;
        return {col, h:Math.max(...group.map(t => col / t.ratio)), group};
      });
      if (groups.some(g => g.col < 175) && rows.some(n => n > 1)) continue;
      const room = Math.max(80, height - rows.length * 50);
      const fit = Math.min(1, room / groups.reduce((sum,g) => sum + g.h, 0));
      let score = 0;
      for (const {group,col,h} of groups) {
        for (const t of group) score += Math.min(col, h * fit * t.ratio) / Math.sqrt(t.ratio);
      }
      if (score > best) { best = score; plan = {groups, fit}; }
    }
    const unused = height - plan.groups.reduce((h,g) => h + g.h + 55, 0);
    const pad = Math.max(0,Math.min(16,unused / (plan.groups.length * 5)));
    grid.style.setProperty('--space',Math.floor(pad)+'px');
    const columns = Math.max(...plan.groups.map(g => g.group.length));
    grid.style.gridTemplateColumns = 'repeat(' + columns + ',minmax(0,1fr))';
    for (const g of plan.groups) {
      for (const tile of g.group) {
        tile.button.style.gridColumn = g.group.length === 1 ? '1 / -1' : 'auto';
        tile.viewport.style.maxHeight = Math.max(55, Math.floor(g.h * plan.fit)) + 'px';
        tile.button.style.setProperty('--fit', Math.max(55, Math.floor(g.h * plan.fit)) + 'px');
      }
    }
    if (this.focused) {
      this.focused.viewport.style.maxHeight = Math.max(150,height - 48) + 'px';
    }
  }

  show(states,kind='tiles') {
    this.kind=kind;
    if (!Array.isArray(states) || states.length < 1 || states.length > 3) throw Error();
    const initial = !this.tiles.length;
    if (initial) {
      document.body.classList.toggle('screen',kind==='screen');
      $('board').hidden = false;
      $('full').hidden = !document.fullscreenEnabled;
      states.forEach((_, i) => this.add(i));
    }
    if (states.length !== this.tiles.length) throw Error();
    states.forEach((state,i) => {
      if (!Object.hasOwn(messages, state)) throw Error();
      const tile = this.tiles[i];
      if (tile.state === state) return;
      blank(tile);
      tile.state = state;
      tile.note.textContent = state==='review' && kind==='screen'
        ? 'Display changed · Pair again on the computer'
        : state==='review' && kind==='window'
        ? 'Window changing · Waiting for a fresh image'
        : messages[state];
      tile.button.disabled = state !== 'live';
      if (tile === this.focused && tile.button.disabled) this.focus(null);
    });
    if (initial) this.layout();
  }

  receive(buffer, ack, failed) {
    if (buffer.byteLength < 10 || buffer.byteLength > 12297) throw Error();
    const header = new DataView(buffer);
    const slot = header.getUint8(4), tile = this.tiles[slot];
    const seq = header.getUint32(0), index = header.getUint16(5), count = header.getUint16(7);
    if (!tile || tile.state !== 'live' || tile.pending || !count || count > 96 || index >= count) throw Error();
    if (index === 0) {
      tile.parts = [];
      tile.seq = seq;
      tile.count = count;
    }
    if (tile.seq !== seq || tile.parts?.length !== index || tile.count !== count) throw Error();
    tile.parts.push(buffer.slice(9));
    if (index + 1 !== count) return;
    const jpeg=this.kind!=='tiles';
    let patch=null;
    const start=new DataView(tile.parts[0]);
    if (jpeg && start.getUint16(0)===0x5354) {
      patch={width:start.getUint16(2),height:start.getUint16(4),y:start.getUint16(6)};
      if (tile.image.tagName!=='CANVAS' || tile.image.width!==patch.width || tile.image.height!==patch.height) throw Error();
      tile.parts[0]=tile.parts[0].slice(8);
    }
    const url = URL.createObjectURL(new Blob(tile.parts, {type:jpeg?'image/jpeg':'image/png'}));
    tile.parts = null;
    const img = tile.pending = new Image();
    img.alt = 'Shared region ' + (slot + 1);
    img.draggable = false;
    const receipt = buffer.slice(0,5);
    img.onload = () => {
      URL.revokeObjectURL(url);
      img.onload = img.onerror = null;
      if (tile.pending !== img) return;
      tile.pending = null;
      let next=img.naturalWidth / img.naturalHeight;
      if (jpeg) {
        if (img.naturalWidth>1280 || img.naturalHeight>800 ||
            (patch && (img.naturalWidth!==patch.width || img.naturalHeight+patch.y>patch.height))) return failed();
        if (tile.image.tagName!=='CANVAS') {
          const canvas=document.createElement('canvas');
          canvas.setAttribute('aria-label',this.kind==='screen'?'Entire screen':'Entire window');
          tile.image.replaceWith(canvas);
          tile.image=canvas;
        }
        if (!patch) {
          tile.image.width=img.naturalWidth;
          tile.image.height=img.naturalHeight;
        }
        tile.image.getContext('2d',{alpha:false}).drawImage(img,0,patch?.y || 0);
        tile.image.hidden=false;
        next=tile.image.width/tile.image.height;
      } else {
        tile.image.replaceWith(img);
        tile.image = img;
      }
      tile.note.hidden = true;
      if (next !== tile.ratio) {
        tile.ratio = next;
        this.layout();
      }
      this.frames++;
      ack(receipt);
    };
    img.onerror = () => {
      if (tile.pending !== img) return;
      blank(tile);
      failed();
    };
    img.src = url;
  }
}
