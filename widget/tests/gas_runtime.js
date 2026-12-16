// Apps Script（widget/apps_script/ToDoSync.gs）を Node で動かすための偽の実行環境。
// 使う部品（SpreadsheetApp・Utilities・LockService・ContentService）だけを、
// 本物の振る舞いに合わせて最小限に作る。
//   - getLastRow は「値が入っている最後の行」。チェックボックスの FALSE も値として数える（本物と同じ）
//   - insertCheckboxes は空のセルを FALSE（未チェック）にする
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const crypto = require('crypto');

const GS_PATH = path.join(__dirname, '..', 'apps_script', 'ToDoSync.gs');

function tzOffsetMs(tz, date) {
  // その時刻における tz の UTC からのずれ（ミリ秒）
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: tz, hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit',
  }).formatToParts(date);
  const g = (t) => Number(parts.find((p) => p.type === t).value);
  const asUtc = Date.UTC(g('year'), g('month') - 1, g('day'), g('hour'), g('minute'), g('second'));
  return asUtc - Math.floor(date.getTime() / 1000) * 1000;
}

function formatDate(date, tz, fmt) {
  const local = new Date(date.getTime() + tzOffsetMs(tz, date));
  const pad = (n) => (n < 10 ? '0' : '') + n;
  return fmt
    .replace('yyyy', String(local.getUTCFullYear()))
    .replace('MM', pad(local.getUTCMonth() + 1))
    .replace('dd', pad(local.getUTCDate()))
    .replace('HH', pad(local.getUTCHours()))
    .replace('mm', pad(local.getUTCMinutes()));
}

function parseDate(s, tz, fmt) {
  if (fmt !== 'yyyy-MM-dd') throw new Error('この偽物は yyyy-MM-dd だけ読めます');
  const m = s.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  const guess = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  return new Date(guess.getTime() - tzOffsetMs(tz, guess));
}

class FakeRange {
  constructor(sheet, r, c, nr, nc) {
    if (nr < 1 || nc < 1) throw new Error('行数・列数は1以上（本物も例外になる）: ' + nr + 'x' + nc);
    Object.assign(this, { sheet, r, c, nr, nc });
  }
  getValues() {
    const out = [];
    for (let i = 0; i < this.nr; i++) {
      const row = [];
      for (let j = 0; j < this.nc; j++) row.push(this.sheet.get(this.r + i, this.c + j));
      out.push(row);
    }
    return out;
  }
  setValues(values) {
    if (values.length !== this.nr || values.some((row) => row.length !== this.nc)) {
      throw new Error('setValues の大きさが範囲と合いません');
    }
    // 本物のスプレッドシートと同じく、先頭が ' の文字は ' を外して文字として入れ、
    // 先頭が = の文字は数式として扱う（ここでは計算せず、数式になったことが分かる印にする）
    const asCell = (v) => {
      if (typeof v !== 'string') return v;
      if (v.startsWith("'")) return v.slice(1);
      if (v.startsWith('=')) return '#数式:' + v;
      return v;
    };
    values.forEach((row, i) => row.forEach((v, j) => this.sheet.set(this.r + i, this.c + j, asCell(v))));
    return this;
  }
  clearContent() {
    for (let i = 0; i < this.nr; i++) for (let j = 0; j < this.nc; j++) this.sheet.set(this.r + i, this.c + j, '');
    return this;
  }
  insertCheckboxes() {
    for (let i = 0; i < this.nr; i++) for (let j = 0; j < this.nc; j++) {
      const v = this.sheet.get(this.r + i, this.c + j);
      if (v === '' || v == null) this.sheet.set(this.r + i, this.c + j, false);
      this.sheet.checkboxes.add((this.r + i) + ':' + (this.c + j));
    }
    return this;
  }
  setNumberFormat() { return this; }
  setFontWeight() { return this; }
}

class FakeSheet {
  constructor(name, cells) {
    this.name = name;
    this.cells = cells || [];   // cells[行-1][列-1]
    this.checkboxes = new Set();
    this.hidden = false;
    this.writes = 0;
  }
  getName() { return this.name; }
  get(r, c) {
    const row = this.cells[r - 1];
    const v = row ? row[c - 1] : undefined;
    return v === undefined || v === null ? '' : v;
  }
  set(r, c, v) {
    while (this.cells.length < r) this.cells.push([]);
    this.cells[r - 1][c - 1] = v;
    this.writes++;
  }
  getLastRow() {
    for (let r = this.cells.length; r >= 1; r--) {
      if ((this.cells[r - 1] || []).some((v) => v !== '' && v !== undefined && v !== null)) return r;
    }
    return 0;
  }
  getRange(r, c, nr, nc) { return new FakeRange(this, r, c, nr == null ? 1 : nr, nc == null ? 1 : nc); }
  setFrozenRows() {}
  setColumnWidth() {}
  hideColumns() {}
  hideSheet() { this.hidden = true; }
}

class FakeSpreadsheet {
  constructor(tz) { this.tz = tz || 'Asia/Tokyo'; this.sheets = []; }
  getSheetByName(name) { return this.sheets.find((s) => s.name === name) || null; }
  insertSheet(name) { const s = new FakeSheet(name); this.sheets.push(s); return s; }
  getSpreadsheetTimeZone() { return this.tz; }
}

// gs のコードを読み込み、doGet / doPost を呼べるようにする
function loadGs(ss) {
  const src = fs.readFileSync(GS_PATH, 'utf8');
  const lockState = { held: false };
  const ctx = {
    SpreadsheetApp: { getActiveSpreadsheet: () => ss },
    Utilities: { formatDate, parseDate, getUuid: () => crypto.randomUUID() },
    LockService: {
      getScriptLock: () => ({
        waitLock: () => { if (lockState.held) throw new Error('lock busy'); lockState.held = true; },
        releaseLock: () => { lockState.held = false; },
      }),
    },
    ContentService: {
      MimeType: { JSON: 'application/json' },
      createTextOutput: (s) => ({ content: s, setMimeType() { return this; }, getContent() { return this.content; } }),
    },
    Date, JSON, Math, String, Number, Object, Array, isFinite, isNaN,
  };
  vm.createContext(ctx);
  vm.runInContext(src + '\n;this.__api = { doGet, doPost };', ctx, { filename: 'ToDoSync.gs' });
  const api = ctx.__api;
  return {
    get(params) { return JSON.parse(api.doGet({ parameter: params || {} }).getContent()); },
    post(body, params) {
      return JSON.parse(api.doPost({ parameter: params || {}, postData: { contents: typeof body === 'string' ? body : JSON.stringify(body) } }).getContent());
    },
    lockState,
  };
}

module.exports = { FakeSpreadsheet, FakeSheet, loadGs, formatDate, parseDate };
