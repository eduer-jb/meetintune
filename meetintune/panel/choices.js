// A dropdown with the look of the panel: the one of the system cannot be styled once open. It follows the
// "select-only combobox" pattern of WAI-ARIA: the focus stays on the button and the active option is announced from it.
class ChoiceList {
  constructor(button, list, onChange) {
    this.button = button;
    this.list = list;
    this.onChange = onChange;
    this.options = [];
    this.value = '';
    this.active = -1;
    this.typed = '';
    this.typedAt = 0;
    button.addEventListener('click', () => (this.open ? this.close() : this.show()));
    button.addEventListener('keydown', (event) => this.key(event));
    // Firefox still turns the release of the space bar into a click, which would close the list just opened.
    button.addEventListener('keyup', (event) => { if (event.key === ' ') event.preventDefault(); });
    button.addEventListener('blur', () => this.close());
    // Safari keeps the focus on the button after a click on an empty part of the page.
    document.addEventListener('pointerdown', (event) => {
      if (this.open && !button.contains(event.target) && !list.contains(event.target)) this.close();
    });
    // The ring on the active option is only for the keyboard; browsers do not agree on when `:focus-visible` starts.
    button.addEventListener('pointerdown', () => list.classList.remove('keys'));
    // The focus stays on the button: without this, pressing an option would close the list before choosing it.
    list.addEventListener('mousedown', (event) => event.preventDefault());
    list.addEventListener('mousemove', (event) => {
      const index = this.indexOf(event.target);
      if (index < 0 || index === this.active) return;
      list.classList.remove('keys');
      this.move(index, false);
    });
    list.addEventListener('click', (event) => {
      const index = this.indexOf(event.target);
      if (index >= 0) this.choose(index);
    });
  }

  get open() {
    return !this.list.hidden;
  }

  get items() {
    return Array.from(this.list.querySelectorAll('[role="option"]'));
  }

  indexOf(target) {
    return this.items.indexOf(target.closest('[role="option"]'));
  }

  // `options` is a list of { value, text, group }: those with the same group go together under its name.
  update(options, value) {
    const key = JSON.stringify(options);
    if (key !== this.key_) {
      const active = this.options[this.active]?.value;
      this.key_ = key;
      this.options = options;
      const groups = new Map();
      this.list.replaceChildren();
      options.forEach(({ text, group }, index) => {
        const item = Object.assign(document.createElement('div'), { id: `${this.list.id}-${index}`, textContent: text });
        item.setAttribute('role', 'option');
        if (group && !groups.has(group)) {
          const section = document.createElement('div');
          const title = Object.assign(document.createElement('div'), { id: `${this.list.id}-group-${groups.size}`, className: 'choices-group', textContent: group });
          section.setAttribute('role', 'group');
          section.setAttribute('aria-labelledby', title.id);
          title.setAttribute('role', 'presentation');
          section.append(title);
          this.list.append(section);
          groups.set(group, section);
        }
        (groups.get(group) || this.list).append(item);
      });
      // A list that arrives while it is open does not move the person to another option.
      if (this.open) this.move(Math.max(0, options.findIndex((option) => option.value === active)), false);
    }
    this.value = value;
    const chosen = options.findIndex((option) => option.value === value);
    this.items.forEach((item, index) => item.setAttribute('aria-selected', String(index === chosen)));
    const text = options[chosen]?.text || '';
    if (this.button.textContent !== text) this.button.textContent = text;
    if (this.button.disabled) this.close();
  }

  show(index = this.options.findIndex((option) => option.value === this.value)) {
    if (this.button.disabled || !this.options.length) return;
    // Safari does not focus a button on a click: without the focus, neither the keys nor a click outside would close it.
    this.button.focus({ preventScroll: true });
    this.list.hidden = false;
    this.button.setAttribute('aria-expanded', 'true');
    // It opens to the side with room, and never taller than that room.
    const { top, bottom } = this.button.getBoundingClientRect();
    const below = window.innerHeight - bottom - 12;
    const up = below < Math.min(this.list.scrollHeight, 220) && top - 12 > below;
    this.list.classList.toggle('up', up);
    this.list.style.maxHeight = `${Math.max(120, Math.min(320, up ? top - 12 : below))}px`;
    this.move(Math.max(0, index));
  }

  close() {
    this.list.hidden = true;
    this.active = -1;
    this.typed = '';
    this.button.setAttribute('aria-expanded', 'false');
    this.button.removeAttribute('aria-activedescendant');
  }

  move(index, scroll = true) {
    this.active = Math.max(0, Math.min(index, this.options.length - 1));
    this.items.forEach((item, position) => item.classList.toggle('active', position === this.active));
    const item = this.items[this.active];
    if (!item) return;
    this.button.setAttribute('aria-activedescendant', item.id);
    if (scroll) item.scrollIntoView({ block: 'nearest' });
  }

  choose(index) {
    const { value } = this.options[index];
    this.close();
    if (value !== this.value) this.onChange(value);
  }

  key(event) {
    if (event.ctrlKey || event.metaKey || (event.altKey && !['ArrowDown', 'ArrowUp'].includes(event.key))) return;
    const { key } = event;
    this.list.classList.add('keys');
    const last = this.options.length - 1;
    const typing = this.typed && performance.now() - this.typedAt < 700;
    if (key === 'Escape' && this.open) this.close();
    else if ((key === 'Enter' || (key === ' ' && !typing)) && this.open) this.choose(this.active);
    else if (['Enter', ' ', 'ArrowDown', 'ArrowUp'].includes(key) && !this.open) this.show();
    else if (key === 'ArrowDown') this.move(this.active + 1);
    else if (key === 'ArrowUp') this.move(this.active - 1);
    else if (key === 'Home' || key === 'End') this.open ? this.move(key === 'Home' ? 0 : last) : this.show(key === 'Home' ? 0 : last);
    else if (key === 'PageDown' && this.open) this.move(this.active + 6);
    else if (key === 'PageUp' && this.open) this.move(this.active - 6);
    else if (key.length === 1) this.find(key, typing);
    else return;
    event.preventDefault();
  }

  // Typing the start of a name, or of what follows its provider (`provider/model`), goes to it; the same letter again goes to the next one that starts with it.
  find(letter, typing) {
    if (!this.open) this.show();
    this.typed = typing && this.typed !== letter ? this.typed + letter : letter;
    this.typedAt = performance.now();
    const wanted = this.typed.toLowerCase();
    const from = this.typed.length === 1 ? this.active + 1 : this.active;
    const order = this.options.map((_, index) => (from + index) % this.options.length);
    const found = order.find((index) => {
      const text = this.options[index].text.toLowerCase();
      return text.startsWith(wanted) || text.slice(text.lastIndexOf('/') + 1).startsWith(wanted);
    });
    if (found !== undefined) this.move(found);
  }
}
