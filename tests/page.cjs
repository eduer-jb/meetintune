// The panel in a page made of plain objects, enough to test panel.js without a browser. It has no layout; what it
// copies from browsers is the focus: which clicks move it, and that removing an element takes it away.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const PANEL = path.join(__dirname, '../meetintune/panel');
const read = (name) => fs.readFileSync(path.join(PANEL, name), 'utf8');
const EMPTY = new Set(['meta', 'link', 'input', 'img', 'source', 'br']);
const camel = (name) => name.replace(/-(\w)/g, (_, letter) => letter.toUpperCase());
const dashed = (name) => name.replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`);

class Element {
  constructor(page, tag) {
    Object.assign(this, { page, tag, tagName: tag.toUpperCase(), nodes: [], parent: null, attributes: new Map(), listeners: {}, style: {}, scrollTop: 0 });
    this.dataset = new Proxy({}, {
      get: (_, name) => this.attributes.get(`data-${dashed(String(name))}`),
      set: (_, name, value) => this.attributes.set(`data-${dashed(name)}`, String(value)),
      has: (_, name) => this.attributes.has(`data-${dashed(name)}`)
    });
    const words = () => new Set((this.attributes.get('class') || '').split(' ').filter(Boolean));
    const toggle = (name, on = !words().has(name)) => {
      const next = words();
      if (on) next.add(name); else next.delete(name);
      this.attributes.set('class', [...next].join(' '));
    };
    this.classList = { toggle, add: (name) => toggle(name, true), remove: (name) => toggle(name, false), contains: (name) => words().has(name) };
    if (tag === 'template') this.content = new Element(page, 'fragment');
  }

  getAttribute(name) { return this.attributes.get(name) ?? null; }
  hasAttribute(name) { return this.attributes.has(name); }
  setAttribute(name, value) { this.attributes.set(name, String(value)); }
  removeAttribute(name) { this.attributes.delete(name); }
  toggleAttribute(name, on = !this.hasAttribute(name)) { if (on) this.setAttribute(name, ''); else this.removeAttribute(name); }

  get children() { return this.nodes.filter((node) => node instanceof Element); }
  get firstElementChild() { return this.children[0] || null; }
  get parentElement() { return this.parent; }
  get isConnected() { return this === this.page.root || Boolean(this.parent?.isConnected); }
  get textContent() { return this.nodes.map((node) => (node instanceof Element ? node.textContent : node)).join(''); }
  set textContent(text) { this.replaceChildren(...(text === '' ? [] : [String(text)])); }
  get checked() { return Boolean(this.checked_); }
  set checked(on) {
    if (on && this.type === 'radio') this.page.root.querySelectorAll(`input[name="${this.name}"]`).forEach((other) => { other.checked_ = false; });
    this.checked_ = Boolean(on);
  }
  get options() { return this.children; }
  get selectedIndex() { return this.options.findIndex((option) => option.value === this.value); }
  set selectedIndex(index) { this.value = this.options[index]?.value ?? ''; }

  contains(other) { return Boolean(other) && (other === this || this.contains(other.parent)); }
  insertBefore(node, before) {
    if (node instanceof Element) node.remove();
    const nodes = node.tag === 'fragment' ? node.nodes.splice(0) : [node];
    nodes.forEach((one) => { if (one instanceof Element) one.parent = this; });
    this.nodes.splice(before ? this.nodes.indexOf(before) : this.nodes.length, 0, ...nodes);
  }
  append(...nodes) { nodes.forEach((node) => this.insertBefore(node, null)); }
  replaceChildren(...nodes) {
    this.children.forEach((child) => child.remove());
    this.nodes = [];
    this.append(...nodes);
  }
  remove() {
    if (this.contains(this.page.active)) this.page.moveFocus(null);
    if (this.parent) this.parent.nodes.splice(this.parent.nodes.indexOf(this), 1);
    this.parent = null;
  }
  cloneNode() {
    const copy = new Element(this.page, this.tag);
    this.attributes.forEach((value, name) => setUp(copy, name, value));
    copy.append(...this.nodes.map((node) => (node instanceof Element ? node.cloneNode() : node)));
    return copy;
  }

  matches(selector) { return split(selector, ',').some((one) => matches(this, split(one.trim(), ' '))); }
  closest(selector) { return this.matches(selector) ? this : this.parent?.closest(selector) || null; }
  querySelectorAll(selector) {
    return this.children.flatMap((child) => [...(child.matches(selector) ? [child] : []), ...child.querySelectorAll(selector)]);
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }

  addEventListener(type, listener, options) { (this.listeners[type] ||= []).push({ listener, once: options?.once }); }
  dispatch(type, values = {}) {
    const event = { type, target: this, relatedTarget: null, preventDefault() { this.defaultPrevented = true; }, ...values };
    const way = [];
    for (let element = this; element; element = element.parent) way.push(element);
    for (const element of [...way, this.page.document]) {
      const heard = element.listeners[type] || [];
      element.listeners[type] = heard.filter(({ once }) => !once);
      heard.forEach(({ listener }) => listener.call(element, event));
    }
    return event;
  }
  get shown() { return this.isConnected && !this.closest('[hidden]'); }
  focus() { if (this.shown && !this.disabled) this.page.moveFocus(this); }
  select() {}
  showModal() { this.open = true; }
  close() { this.open = false; }
  getBoundingClientRect() { return { top: 0, bottom: 0, left: 0, right: 0 }; }
  scrollIntoView() { this.page.scrolls++; }
  getContext() { return new Proxy({}, { get: () => () => ({ addColorStop() {} }), set: () => true }); }
}
for (const name of ['hidden', 'disabled', 'open']) {
  Object.defineProperty(Element.prototype, name, {
    get() { return this.hasAttribute(name); }, set(on) { this.toggleAttribute(name, Boolean(on)); }
  });
}
for (const name of ['id', 'name', 'type', 'title', 'placeholder', 'lang']) {
  Object.defineProperty(Element.prototype, name, {
    get() { return this.getAttribute(name) || ''; }, set(value) { this.setAttribute(name, value); }
  });
}
Object.defineProperty(Element.prototype, 'className', { get() { return this.getAttribute('class') || ''; }, set(value) { this.setAttribute('class', value); } });

function setUp(element, name, value) {
  element.setAttribute(name, value);
  if (name === 'value') element.value = value;
  if (name === 'checked') element.checked_ = true;
}

function split(text, separator) {
  const parts = [''];
  let depth = 0;
  for (const letter of text) {
    if ('(['.includes(letter)) depth++;
    if (')]'.includes(letter)) depth--;
    if (letter === separator && !depth) parts.push('');
    else parts[parts.length - 1] += letter;
  }
  return parts;
}

function matches(element, steps) {
  const last = steps[steps.length - 1];
  const tests = last.match(/:not\((?:[^()]|\([^)]*\))*\)|:[\w-]+|\[[^\]]+\]|[#.]?[\w-]+/g);
  const own = tests.every((test) => {
    if (test.startsWith(':not(')) return !element.matches(test.slice(5, -1));
    if (test === ':checked') return element.checked;
    if (test === ':disabled') return element.disabled;
    if (test.startsWith('#')) return element.id === test.slice(1);
    if (test.startsWith('.')) return element.classList.contains(test.slice(1));
    if (test.startsWith('[')) {
      const [, name, value] = test.match(/^\[([\w-]+)(?:="?([^"\]]*)"?)?\]$/);
      return element.hasAttribute(name) && (value === undefined || element.getAttribute(name) === value);
    }
    return element.tag === test;
  });
  if (!own || steps.length === 1) return own;
  for (let above = element.parent; above; above = above.parent) if (matches(above, steps.slice(0, -1))) return true;
  return false;
}

function parse(page, html) {
  const root = new Element(page, 'root');
  let open = root;
  for (const [, comment, closing, tag, attributes, alone, text] of html.matchAll(/<(!)[^>]*>|<(\/)?([\w-]+)((?:\s+[\w-]+(?:="[^"]*")?)*)\s*(\/)?>|([^<]+)/g)) {
    if (comment) continue;
    if (text) open.nodes.push(text.replace(/&lt;/g, '<').replace(/&amp;/g, '&'));
    else if (closing) open = open.above;
    else {
      const element = new Element(page, tag);
      for (const [, name, value = ''] of attributes.matchAll(/([\w-]+)(?:="([^"]*)")?/g)) setUp(element, name, value);
      open.append(element);
      element.above = open;
      if (!alone && !EMPTY.has(tag)) open = element.content || element;
      if (element.content) element.content.above = element.above;
    }
  }
  return root;
}

// `answer(path, body)` is the server: it returns the reply, or throws { status, error }; anything else is a lost connection.
async function open(answer, { language = 'en', stored = {}, media } = {}) {
  const page = { scrolls: 0, active: null, safari: false };
  page.document = { listeners: {}, addEventListener: Element.prototype.addEventListener };
  page.moveFocus = (next) => {
    const before = page.active;
    if (before === next) return;
    page.active = null;
    before?.dispatch('focusout', { relatedTarget: next });
    page.active = next;
  };
  page.root = parse(page, read('index.html'));
  const storage = (kept) => ({ getItem: (name) => kept[name] ?? null, setItem: (name, value) => { kept[name] = String(value); } });
  Object.assign(page.document, {
    documentElement: page.root.querySelector('html'), body: page.root.querySelector('body'), title: '',
    getElementById: (id) => page.root.querySelector(`#${id}`),
    querySelector: (selector) => page.root.querySelector(selector), querySelectorAll: (selector) => page.root.querySelectorAll(selector),
    createElement: (tag) => new Element(page, tag), createElementNS: (_, tag) => new Element(page, tag),
    createTextNode: (text) => text, createDocumentFragment: () => new Element(page, 'fragment')
  });
  Object.defineProperty(page.document, 'activeElement', { get: () => page.active || page.document.body });
  page.root.querySelectorAll('input').forEach((input) => { input.value ??= ''; });
  page.stored = stored;
  const scope = vm.createContext({
    document: page.document, console, performance, URLSearchParams, AbortController, setTimeout, clearTimeout, clearInterval,
    setInterval: () => 0, addEventListener() {}, scrollBy() {}, innerHeight: 900, devicePixelRatio: 1,
    ResizeObserver: class { observe() {} }, CSS: { supports: () => true }, history: { replaceState() {} },
    navigator: { language, mediaDevices: media }, localStorage: storage({ 'meetintune-key': 'k' }), sessionStorage: storage(stored),
    location: { protocol: 'http:', hash: '', pathname: '/', reload() {}, assign() {} },
    Option: function (text, value) {
      const option = Object.assign(page.document.createElement('option'), { textContent: text });
      setUp(option, 'value', value);
      return option;
    },
    fetch: async (target, options = {}) => {
      if (target.startsWith('locales/')) return { ok: true, json: async () => JSON.parse(read(target)) };
      try {
        const reply = await answer(target, options.body && JSON.parse(options.body));
        return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(reply)) };
      } catch (error) {
        if (!error.status) throw new TypeError('Failed to fetch');
        return { ok: false, status: error.status, json: async () => ({ error: error.error }) };
      }
    }
  });
  scope.window = scope;
  for (const name of ['i18n.js', 'microphone.js', 'history.js', 'choices.js', 'panel.js']) vm.runInContext(read(name), scope, { filename: name });
  page.run = (code) => vm.runInContext(code, scope);
  page.$ = (selector) => page.root.querySelector(selector);
  page.shown = (selector) => page.root.querySelectorAll(selector).filter((element) => element.shown);
  page.settle = () => new Promise((resolve) => setTimeout(resolve, 15));
  page.refresh = async () => { await page.run('refresh()'); await page.settle(); };
  page.type = (element, value) => { element.focus(); element.value = value; element.dispatch('input'); };
  page.choose = async (selector) => { const option = page.$(selector); option.checked = true; option.dispatch('change'); await page.settle(); };
  // A press of the mouse. Safari only gives the focus to the fields; every browser takes it away from where it was.
  page.click = async (element) => {
    element.dispatch('pointerdown');
    if (!element.dispatch('mousedown').defaultPrevented) {
      page.moveFocus(element.closest(page.safari ? 'input' : 'button, input, summary'));
    }
    element.dispatch('pointerup');
    // Without the element under the pointer there is no click.
    if (element.shown && !element.disabled) {
      element.dispatch('click');
      if (element.type === 'submit') element.closest('form').dispatch('submit');
    }
    await page.settle();
  };
  await page.settle();
  await page.settle();
  return page;
}

module.exports = { open, read };
