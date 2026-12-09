// Scriptable の部品の偽物（テスト用）。ToDo.js をそのまま Node で動かすために、
// 使っている部品だけを作る。
//   FileManager … 指定したフォルダの中の本物のファイルに読み書きする（iCloud とローカルで別のフォルダ）
//   Request     … fetch で本当に通信する。fetch は 302 の転送を GET で読み直す（iOS の URLSession と同じ）
//   ListWidget など … 描いた中身を木の形で記録する（テストで文字を確かめるため）
//   WebView     … ページの script を vm で動かす。最小限の document を持つ
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

function makeFileManager(dir, isICloud) {
  fs.mkdirSync(dir, { recursive: true });
  return {
    documentsDirectory: () => dir,
    joinPath: (a, b) => path.join(a, b),
    fileExists: (p) => fs.existsSync(p),
    readString: (p) => fs.readFileSync(p, 'utf8'),
    writeString: (p, s) => fs.writeFileSync(p, s),
    isFileStoredIniCloud: () => false,
    downloadFileFromiCloud: async () => {},
    _isICloud: isICloud,
  };
}

class Node {
  constructor(kind, value) { this.kind = kind; this.value = value; this.children = []; }
  addStack() { const n = new Node('stack'); this.children.push(n); return n; }
  addText(s) { const n = new Node('text', s); this.children.push(n); return n; }
  addImage(img) { const n = new Node('image', img); this.children.push(n); return n; }
  addSpacer(v) { const n = new Node('spacer', v); this.children.push(n); return n; }
  setPadding() {}
  layoutHorizontally() {} layoutVertically() {} centerAlignContent() {} topAlignContent() {}
  centerAlignText() {} applyFittingContentMode() {} centerAlignImage() {}
  setAction(label, payload) { this.action = { label, payload }; }
  texts() {
    const out = [];
    const walk = (n) => { if (n.kind === 'text') out.push(n.value); n.children.forEach(walk); };
    walk(this);
    return out;
  }
  actions() {
    const out = [];
    const walk = (n) => { if (n.action) out.push(n.action); n.children.forEach(walk); };
    walk(this);
    return out;
  }
}
class ListWidget extends Node { constructor() { super('widget'); } }

// ---- WebView のための最小限の document ----
class El {
  constructor(tag, id) {
    this.tagName = tag; this.id = id || ''; this.children = []; this.listeners = {};
    this.className = ''; this.textContent = ''; this.value = ''; this.disabled = false; this.attrs = {};
    this._html = '';
  }
  set innerHTML(v) { this._html = v; this.children = []; }
  get innerHTML() { return this._html; }
  appendChild(c) { this.children.push(c); return c; }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  dispatch(type) { (this.listeners[type] || []).forEach((fn) => fn.call(this, { preventDefault() {} })); }
  blur() {}
}

class FakeWebView {
  constructor(registry) { this.registry = registry; registry.webviews.push(this); this._closed = null; }
  async loadHTML(html) {
    this.html = html;
    const m = html.match(/<script>([\s\S]*)<\/script><\/body>/);
    if (!m) throw new Error('ページに script がありません');
    const els = {};
    ['list', 'count', 'sync', 'title', 'due', 'add', 'form'].forEach((id) => { els[id] = new El(id === 'form' ? 'form' : 'div', id); });
    const document = {
      getElementById: (id) => els[id] || null,
      createElement: (tag) => new El(tag),
    };
    this.els = els;
    this.ctx = { document, JSON, Math, Date, String, Number, Array, Object };
    this.ctx.window = this.ctx;
    vm.createContext(this.ctx);
    vm.runInContext(m[1], this.ctx, { filename: 'page.js' });
  }
  async evaluateJavaScript(code) { return vm.runInContext(code, this.ctx); }
  present() { return new Promise((resolve) => { this._closed = resolve; }); }
  close() { if (this._closed) this._closed(); }
  // ---- テストからの操作 ----
  rows() {
    return this.els.list.children.filter((c) => c.className.indexOf('row') === 0).map((r) => ({
      title: r.children[1].children[0].textContent,
      done: r.className.indexOf('done') >= 0,
      due: r.children[1].children[1] ? r.children[1].children[1].textContent : '',
      check: () => r.children[0].dispatch('click'),
      remove: () => r.children[2].dispatch('click'),
    }));
  }
  type(title, due) {
    this.els.title.value = title;
    this.els.due.value = due || '';
    this.els.title.dispatch('input');
    this.els.form.dispatch('submit');
  }
  status() { return this.els.sync.textContent; }
}

// ToDo.js を読み込んで、関数（api）を返す
function loadTodo(opts) {
  const src = fs.readFileSync(opts.scriptPath, 'utf8');
  const registry = { widgets: [], webviews: [], alerts: [], logs: [], completed: false };
  const hooks = {};
  const g = {
    __TODO_TEST__: hooks,
    FileManager: {
      iCloud: () => opts.icloudDir ? makeFileManager(opts.icloudDir, true) : (() => { throw new Error('iCloud なし'); })(),
      local: () => makeFileManager(opts.localDir, false),
    },
    Request: class {
      constructor(url) { this.url = url; this.method = 'GET'; this.headers = {}; this.body = undefined; this.timeoutInterval = 60; }
      async loadString() {
        const init = { method: this.method, headers: this.headers, redirect: 'follow' };
        if (this.body != null) init.body = this.body;
        const res = await fetch(this.url, init);
        this.response = { statusCode: res.status };
        registry.logs.push('HTTP ' + this.method + ' → ' + res.status);
        return await res.text();
      }
      async loadJSON() { return JSON.parse(await this.loadString()); }
    },
    Timer: {
      schedule: (ms, repeats, fn) => { const t = setTimeout(fn, ms); return { invalidate: () => clearTimeout(t) }; },
    },
    ListWidget, Color: class { constructor(hex) { this.hex = hex; } },
    Font: new Proxy({}, { get: (_, k) => (size) => ({ name: k, size }) }),
    Size: class { constructor(w, h) { this.w = w; this.h = h; } },
    SFSymbol: { named: (n) => ({ name: n, image: { symbol: n }, applyFont() {} }) },
    WebView: class extends FakeWebView { constructor() { super(registry); } },
    Alert: class { addAction() {} async presentAlert() { registry.alerts.push(this.message); } },
    Script: {
      name: () => 'ToDo',
      setWidget: (w) => registry.widgets.push(w),
      complete: () => { registry.completed = true; },
    },
    config: opts.config || { runsInWidget: false },
    args: opts.args || {},
    console: {
      log: (s) => registry.logs.push(String(s)),
      error: (s) => registry.logs.push('ERROR ' + String(s)),
    },
  };
  const names = Object.keys(g);
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
  const fn = new AsyncFunction(...names, src);
  return fn(...names.map((k) => g[k])).then(() => {
    const api = hooks.api;
    if (opts.syncUrl != null) api.CONFIG.syncUrl = opts.syncUrl;
    Object.assign(api.CONFIG, opts.configOverrides || {});
    return { api, registry, globals: g };
  });
}

module.exports = { loadTodo, ListWidget };
