// The native keyboard needs a focused editable element. A single zero-width
// marker lets mobile delete work even after the last commit has been cleared.
const marker = '\u200b';
const editing = {
  deleteContentBackward:'Backspace', deleteContentForward:'Delete',
  insertLineBreak:'Enter', insertParagraph:'Enter'
};
const blocked = /^(insertReplacementText|insertFrom|history|format|deleteBy|deleteWord)/;
const invalid = /(?![\u200c\u200d])[\p{C}\p{Zl}\p{Zp}]/u;

export class Keyboard {
  constructor(controls, field, button) {
    this.controls = controls;
    this.field = field;
    this.button = button;
    this.buffer = '';
    button.onpointerdown = e => e.preventDefault();
    button.onclick = () => {
      if (this.active) return this.close();
      if (!controls.token) return;
      controls.menu();
      controls.surface.cancel();
      this.empty();
      field.focus({preventScroll:true});
    };
    field.onfocus = () => {
      if (!controls.token) return field.blur();
      button.setAttribute('aria-pressed','true');
      button.querySelector('span').textContent = 'Done';
      controls.notice('Typing live · Unmapped text uses the clipboard');
    };
    field.onblur = () => {
      if (!document.hidden) this.flush();
      this.clear();
    };
    field.onkeydown = e => {
      if (e.isComposing || this.composing || e.keyCode===229) return;
      if (e.key==='Escape') {
        e.preventDefault();
        this.close();
      } else if (['Enter','Backspace','Delete'].includes(e.key)) {
        e.preventDefault();
        this.key(e.key);
      }
    };
    field.onbeforeinput = e => {
      if (this.composing || e.isComposing || !e.cancelable) return;
      const type = e.inputType;
      if (Object.hasOwn(editing,type)) {
        e.preventDefault();
        this.key(editing[type]);
      } else if (blocked.test(type)) e.preventDefault();
    };
    field.addEventListener('compositionstart', () => {
      this.finishComposition();
      this.composing = true;
    });
    field.addEventListener('compositionend', e => {
      if (!this.composing) return;
      this.composing = false;
      // WebKit and Chromium may deliver the final input on opposite sides
      // of compositionend. Commit once, never forward provisional characters.
      this.commit = e.data || '';
      this.settle = setTimeout(() => this.finishComposition(),0);
    });
    field.oninput = e => {
      if (e.isComposing || this.composing) return;
      const type = e.inputType || '';
      const value = field.value.replace(marker,'');
      this.empty();
      if (this.settle && (type.includes('Composition') || value===this.commit)) return;
      if (blocked.test(type) || type.includes('Composition')) return;
      if (Object.hasOwn(editing,type)) this.key(editing[type]);
      else if (type==='insertText' || !type) this.append(value);
    };
    field.onpaste = field.ondrop = e => e.preventDefault();
  }

  get active() { return document.activeElement===this.field; }

  empty() {
    this.field.value = marker;
    this.field.setSelectionRange(1,1);
  }

  finishComposition() {
    clearTimeout(this.settle);
    this.settle = null;
    if (this.commit && this.active) this.append(this.commit);
    this.commit = '';
    if (this.active) this.empty();
  }

  append(value) {
    if (!this.active || !this.controls.token || !value || invalid.test(value) || value.length>512) return;
    value = value.replace(/\p{Zs}/gu,' ');
    if (this.buffer.length+value.length>512) this.flush();
    this.buffer += value;
    // Bound the delay and coalesce bursts, including adjacent Unicode input.
    this.timer ??= setTimeout(() => this.flush(),55);
  }

  flush() {
    clearTimeout(this.timer);
    this.timer = null;
    const value = this.buffer;
    this.buffer = '';
    if (value && this.controls.token && !document.hidden) this.controls.command('text',value);
  }

  key(name) {
    if (!this.active || this.composing) return;
    this.finishComposition();
    this.flush();
    this.controls.command('key',name);
  }

  close() {
    if (this.active) {
      this.finishComposition();
      this.field.blur();
    }
  }

  clear() {
    clearTimeout(this.timer);
    clearTimeout(this.settle);
    this.timer = this.settle = null;
    this.buffer = this.commit = this.field.value = '';
    this.composing = false;
    this.button.setAttribute('aria-pressed','false');
    this.button.querySelector('span').textContent = 'Type';
  }
}
