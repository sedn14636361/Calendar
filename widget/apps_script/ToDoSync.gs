// ToDo 同期の窓口（Google Apps Script）
//
// iPhone（Scriptable の ToDo.js）と Windows のウィジェット（widget/calendar_widget.py）が、
// このスクリプトを通して同じスプレッドシートの ToDo を読み書きする。
//
// 置き方（くわしくは README の「Windows ウィジェット」の章）:
//   1. ToDo 用のスプレッドシートを開き、拡張機能 → Apps Script を開く
//   2. このファイルの中身を丸ごと貼り付けて保存する
//   3. デプロイ → 新しいデプロイ → 種類「ウェブアプリ」
//        次のユーザーとして実行: 自分 ／ アクセスできるユーザー: 全員
//   4. 表示された「ウェブアプリの URL」（…/exec）を、iPhone と Windows の設定に書く
//
// 合言葉は付けていない（利用者の指定）。この URL を知っている人は誰でも ToDo を読み書きできるので、
// URL は公開の場所（GitHub など）に書かない。漏れたときは、デプロイを削除して作り直せば URL が変わる。
//
// やりとり:
//   GET  …/exec                 → 今の ToDo の一覧を返す
//   POST …/exec  {"ops":[…]}    → 操作を順に当ててから、一覧を返す
//   GET  …/exec?ops=[…]         → POST と同じ（POST が通らない環境のための予備の経路）
//   返す形: {"ok":true,"items":[…],"applied":数,"serverTime":ミリ秒} ／ {"ok":false,"error":"…"}
//
// 操作（ops）の形。同じ操作が二度届いても結果が変わらないようにしてある（送り直しに強い）:
//   {"op":"add",    "id":"…", "title":"…", "due":"2026-12-20"|"", "createdAt":ミリ秒, "done":真偽(省略可)}
//       同じ id がもうあれば何もしない。削除済みの id も足さない（消したものを送り直しで復活させない）
//   {"op":"set",    "id":"…", "done":真偽, "at":ミリ秒}   完了／未完了にする（切り替えではなく値で送る）
//   {"op":"edit",   "id":"…", "title":"…"(省略可), "due":"…"(省略可)}
//   {"op":"remove", "id":"…"}   行を消し、id を「削除済み」に記録する。無い id でも記録だけする
// 食い違ったときは、後から届いた操作が勝つ。ただし削除は最優先（消したものは完了や書き換えでは戻らない）。

const SHEET_NAME = 'ToDo';
const DELETED_SHEET = '削除済み';
const HEADERS = ['完了', '内容', '期日', 'id', '作成', '完了日時', '更新'];
const C_DONE = 0, C_TITLE = 1, C_DUE = 2, C_ID = 3, C_CREATED = 4, C_DONE_AT = 5, C_UPDATED = 6;
const NCOL = HEADERS.length;

const MAX_DELETED = 1000;     // 覚えておく削除済みの id の数
const MAX_TITLE = 500;        // 題名の長さの上限
const MAX_OPS = 500;          // 1回に受け付ける操作の数の上限

function doGet(e) {
  const p = (e && e.parameter) || {};
  let ops = [];
  if (p.ops) {
    try { ops = JSON.parse(p.ops); } catch (err) { return json_({ ok: false, error: '送られた内容を読めません' }); }
  }
  return handle_(ops);
}

function doPost(e) {
  let body;
  try { body = JSON.parse(e.postData.contents); } catch (err) { return json_({ ok: false, error: '送られた内容を読めません' }); }
  return handle_(body && body.ops);
}

function handle_(ops) {
  if (ops == null) ops = [];
  if (!Array.isArray(ops)) return json_({ ok: false, error: '送られた内容を読めません' });
  if (ops.length > MAX_OPS) return json_({ ok: false, error: '一度に送れる操作は ' + MAX_OPS + ' 件までです' });
  const lock = LockService.getScriptLock();
  try {
    lock.waitLock(20000);
  } catch (err) {
    return json_({ ok: false, error: '混み合っています。少し待ってから同期してください' });
  }
  try {
    const store = openStore_();
    let applied = 0;
    ops.forEach(function (op) { if (applyOp_(store, op)) applied++; });
    store.save();
    return json_({ ok: true, items: store.list(), applied: applied, serverTime: Date.now() });
  } catch (err) {
    return json_({ ok: false, error: String((err && err.message) || err) });
  } finally {
    lock.releaseLock();
  }
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

// ---------- シートの読み書き ----------

function ensureSheet_(ss) {
  let sh = ss.getSheetByName(SHEET_NAME);
  if (sh) return sh;
  sh = ss.insertSheet(SHEET_NAME);
  sh.getRange(1, 1, 1, NCOL).setValues([HEADERS]).setFontWeight('bold');
  sh.setFrozenRows(1);
  sh.getRange(2, C_DUE + 1, 999, 1).setNumberFormat('yyyy-mm-dd');
  sh.getRange(2, C_CREATED + 1, 999, 3).setNumberFormat('yyyy-mm-dd hh:mm');
  sh.setColumnWidth(C_TITLE + 1, 260);
  sh.hideColumns(C_ID + 1, NCOL - C_ID);   // id・作成・完了日時・更新は隠す（スマホで編集しやすいように）
  return sh;
}

function ensureDeletedSheet_(ss) {
  let sh = ss.getSheetByName(DELETED_SHEET);
  if (sh) return sh;
  sh = ss.insertSheet(DELETED_SHEET);
  sh.getRange(1, 1, 1, 2).setValues([['id', '削除日時']]).setFontWeight('bold');
  sh.setFrozenRows(1);
  sh.hideSheet();
  return sh;
}

function openStore_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const tz = ss.getSpreadsheetTimeZone() || 'Asia/Tokyo';
  const sh = ensureSheet_(ss);
  const del = ensureDeletedSheet_(ss);
  const now = new Date();

  const lastRow = sh.getLastRow();
  const raw = lastRow >= 2 ? sh.getRange(2, 1, lastRow - 1, NCOL).getValues() : [];
  let changed = false;
  const rows = [];
  raw.forEach(function (r) {
    const row = r.slice(0, NCOL);
    while (row.length < NCOL) row.push('');
    const title = String(row[C_TITLE] == null ? '' : row[C_TITLE]).trim();
    const id = String(row[C_ID] == null ? '' : row[C_ID]).trim();
    if (!title && !id) {             // 題名も id も無い行（空の行・チェックボックスだけの行）は読み飛ばす。
      return;                        // 書き戻すときに詰められる
    }
    row[C_DONE] = isDone_(row[C_DONE]); // 手で書いた「済」なども真偽にそろえる（書き戻すときにチェックボックスにする）
    if (!id) {                       // スプレッドシートに手で足した行には id を付ける
      row[C_ID] = 's-' + Utilities.getUuid().replace(/-/g, '').slice(0, 12);
      if (!isDate_(row[C_CREATED])) row[C_CREATED] = now;
      row[C_UPDATED] = now;
      changed = true;
    }
    rows.push(row);
  });

  const delLast = del.getLastRow();
  const delRows = delLast >= 2 ? del.getRange(2, 1, delLast - 1, 2).getValues() : [];
  const deleted = {};
  delRows.forEach(function (r) { if (r[0]) deleted[String(r[0])] = true; });
  const newlyDeleted = [];

  function find(id) {
    for (let i = 0; i < rows.length; i++) if (String(rows[i][C_ID]) === id) return i;
    return -1;
  }

  return {
    tz: tz,
    rows: rows,
    find: find,
    isDeleted: function (id) { return !!deleted[id]; },
    markDeleted: function (id) {
      if (deleted[id]) return;
      deleted[id] = true;
      newlyDeleted.push([id, new Date()]);
    },
    touch: function () { changed = true; },
    list: function () {
      return rows.filter(function (r) { return String(r[C_ID]).trim(); }).map(function (r) { return rowToItem_(r, tz); });
    },
    save: function () {
      if (changed) {
        const oldCount = Math.max(lastRow - 1, 0);
        if (rows.length) {
          sh.getRange(2, 1, rows.length, NCOL).setValues(rows.map(asTextRow_));
          sh.getRange(2, 1, rows.length, 1).insertCheckboxes();
        }
        if (oldCount > rows.length) sh.getRange(2 + rows.length, 1, oldCount - rows.length, NCOL).clearContent();
      }
      if (newlyDeleted.length) {
        const all = delRows.concat(newlyDeleted);
        const keep = all.slice(Math.max(0, all.length - MAX_DELETED));
        if (keep.length < all.length) {
          del.getRange(2, 1, delRows.length, 2).clearContent();
          del.getRange(2, 1, keep.length, 2).setValues(keep.map(asTextRow_));
        } else {
          del.getRange(delLast + 1 < 2 ? 2 : delLast + 1, 1, newlyDeleted.length, 2).setValues(newlyDeleted.map(asTextRow_));
        }
      }
    },
  };
}

// = + - @ で始まる文字は、そのまま書くとスプレッドシートが数式として読む（=IMPORTDATA(…) などが動いてしまう）。
// 先頭に ' を付けて、文字として入れる。' はセルの中身には残らないので、読み戻したときは元の文字のまま
function asText_(v) {
  return (typeof v === 'string' && /^[=+\-@]/.test(v)) ? "'" + v : v;
}
function asTextRow_(row) {
  return row.map(asText_);
}

function isDate_(v) {
  return Object.prototype.toString.call(v) === '[object Date]' && !isNaN(v.getTime());
}

function toMillis_(v) {
  if (isDate_(v)) return v.getTime();
  if (typeof v === 'number' && isFinite(v)) return v;
  return null;
}

// 完了の列：チェックボックス（真偽）のほか、手で書いた「済」「✓」なども完了とみなす
function isDone_(v) {
  if (v === true) return true;
  if (typeof v !== 'string') return false;
  return ['true', '1', '済', '完了', '✓', '✔', 'x', '○', '◯', 'done'].indexOf(v.trim().toLowerCase()) >= 0;
}

// 全角の数字・記号を半角にする（「１２／２０」などを読めるように）
function halfWidth_(s) {
  return s.replace(/[０-９／－．]/g, function (c) { return String.fromCharCode(c.charCodeAt(0) - 0xFEE0); });
}

function validYmd_(y, m, d) {
  if (m < 1 || m > 12 || d < 1 || d > 31) return '';
  const t = new Date(Date.UTC(y, m - 1, d));
  if (t.getUTCMonth() !== m - 1 || t.getUTCDate() !== d) return '';
  return y + '-' + (m < 10 ? '0' : '') + m + '-' + (d < 10 ? '0' : '') + d;
}

// 期日の列を「2026-12-20」の形にする。読めないもの（「あした」など）は空（期日なし）として返す。
// シートの値そのものは書き換えない
function normDue_(v, tz) {
  if (isDate_(v)) return Utilities.formatDate(v, tz, 'yyyy-MM-dd');
  if (typeof v !== 'string') return '';
  const s = halfWidth_(v.trim());
  let m = s.match(/^(\d{4})[-\/.](\d{1,2})[-\/.](\d{1,2})$/);
  if (m) return validYmd_(Number(m[1]), Number(m[2]), Number(m[3]));
  m = s.match(/^(\d{1,2})[-\/.](\d{1,2})$/);
  if (m) {
    const y = Number(Utilities.formatDate(new Date(), tz, 'yyyy'));
    return validYmd_(y, Number(m[1]), Number(m[2]));
  }
  return '';
}

function rowToItem_(r, tz) {
  const item = {
    id: String(r[C_ID]).trim(),
    title: String(r[C_TITLE] == null ? '' : r[C_TITLE]).trim(),
    due: normDue_(r[C_DUE], tz),
    done: isDone_(r[C_DONE]),
    createdAt: toMillis_(r[C_CREATED]),
    doneAt: toMillis_(r[C_DONE_AT]),
    updatedAt: toMillis_(r[C_UPDATED]),
  };
  if (!item.due && r[C_DUE] !== '' && r[C_DUE] != null) item.dueRaw = String(r[C_DUE]);
  return item;
}

// 期日を書き込む値にする（日付として入れ、シートでも日付として扱えるように）
function dueCell_(due, tz) {
  const s = normDue_(String(due == null ? '' : due), tz);
  return s ? Utilities.parseDate(s, tz, 'yyyy-MM-dd') : '';
}

// ---------- 操作を当てる ----------

function cleanId_(v) {
  const s = String(v == null ? '' : v).trim();
  return s && s.length <= 100 ? s : '';
}

function cleanTitle_(v) {
  return String(v == null ? '' : v).replace(/[\r\n]+/g, ' ').trim().slice(0, MAX_TITLE);
}

function applyOp_(store, op) {
  if (!op || typeof op !== 'object') return false;
  const id = cleanId_(op.id);
  if (!id) return false;
  const now = new Date();
  const i = store.find(id);

  if (op.op === 'add') {
    if (i >= 0 || store.isDeleted(id)) return false;
    const title = cleanTitle_(op.title);
    if (!title) return false;
    const created = typeof op.createdAt === 'number' && isFinite(op.createdAt) ? new Date(op.createdAt) : now;
    const done = op.done === true;
    const row = [];
    row[C_DONE] = done;
    row[C_TITLE] = title;
    row[C_DUE] = dueCell_(op.due, store.tz);
    row[C_ID] = id;
    row[C_CREATED] = created;
    row[C_DONE_AT] = done ? (typeof op.doneAt === 'number' ? new Date(op.doneAt) : now) : '';
    row[C_UPDATED] = now;
    store.rows.push(row);
    store.touch();
    return true;
  }

  if (op.op === 'remove') {
    store.markDeleted(id);
    if (i < 0) return false;
    store.rows.splice(i, 1);
    store.touch();
    return true;
  }

  if (i < 0) return false;            // 無い（消された）ものの完了や書き換えは無視する
  const row = store.rows[i];

  if (op.op === 'set') {
    const done = op.done === true;
    row[C_DONE] = done;
    row[C_DONE_AT] = done ? (typeof op.at === 'number' && isFinite(op.at) ? new Date(op.at) : now) : '';
    row[C_UPDATED] = now;
    store.touch();
    return true;
  }

  if (op.op === 'edit') {
    let any = false;
    if (op.title != null) {
      const title = cleanTitle_(op.title);
      if (title) { row[C_TITLE] = title; any = true; }
    }
    if (op.due != null) { row[C_DUE] = dueCell_(op.due, store.tz); any = true; }
    if (!any) return false;
    row[C_UPDATED] = now;
    store.touch();
    return true;
  }
  return false;
}
