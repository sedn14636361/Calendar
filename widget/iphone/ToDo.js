// ToDo — Scriptable 用 ToDo アプリ ＋ ウィジェット
//
// ・アプリとして実行すると、ToDo の画面（追加・完了・削除・期日）が開きます。
// ・ホーム画面の小サイズに置くと「TODO」と未完了の ToDo を期日の近い順に表示します（タップでアプリ）。
// ・ロック画面ウィジェットに置くと、未完了の ToDo を期日の近い順に表示します。
// ・データはこのスクリプトと同じフォルダの "todo-data.json" に保存します。
//   ホーム画面用の HomeWidget もこのファイルを読みます。
// ・CONFIG.syncUrl に同期の窓口（Google Apps Script のウェブアプリの URL）を書くと、
//   スプレッドシートを通して Windows のウィジェットと同じ ToDo を読み書きします。
//   電波が無いときも今までどおり使え、つながったときにまとめて送ります。
//   空のままなら、今までどおりこの iPhone の中だけで動きます。

const CONFIG = {
  accent: '#FF5A1F',     // アクセント色（塗り）
  accentText: '#C2410C', // アクセント色（文字。白地で読める濃さ）
  dataFile: 'todo-data.json',
  // 同期の窓口（…/exec で終わる URL）。知っている人は誰でも ToDo を読み書きできるので、人に見せない
  syncUrl: '',
  syncTimeoutSeconds: 10, // 1回の通信を待つ秒数
  appSyncEverySeconds: 60, // アプリを開いているあいだ、ほかの端末の変更を取りに行く間隔
};

// ===== ホーム画面ウィジェット（小）の見た目の調整（単位は pt）=====
const LAYOUT = {
  padding: 14,     // 外側の余白（上・右・下）。NEXT ウィジェットと同じ値にしておくと上端がそろう
  paddingLeft: 16, // 左端の余白だけを変えたいときはここ（上・右・下は padding）
  headerGap: 6,    // 見出し「TODO」と1件目のあいだ
  itemGap: 6,      // ToDo と ToDo のあいだ
  ringGap: 7,      // 丸と題名のあいだ
  undoSeconds: 10, // 押してから消えるまでの秒数。そのあいだにもう一度押すと元に戻る
};

// ---------- 保存 ----------

// iCloud とローカルの両方（使えるほう全部）に同じ内容を保存し、読むときは新しいほうを使う。
// アプリとウィジェットで保存場所の判定が食い違っても、同じデータを見られるようにするため。
//
// 保存する形（version 2）:
//   items   … ToDo の一覧（まだ送れていない変更も当てた、この iPhone で見えている状態）
//   pending … まだ窓口に送れていない操作（送れたら消す）
//   syncedAt / syncError … 最後に同期できた時刻／できなかった理由

// 次に描き直しを頼む時刻：30分後か、次の0時（日付が変わる時）の早いほう
function nextRefresh(now, minutes) {
  const soon = new Date(now.getTime() + minutes * 60 * 1000);
  const midnight = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 0, 0, 5);
  return soon < midnight ? soon : midnight;
}

function allFileManagers() {
  const list = [];
  try { const ic = FileManager.iCloud(); ic.documentsDirectory(); list.push(ic); } catch (e) { /* iCloud が使えない */ }
  list.push(FileManager.local());
  return list;
}
const fms = allFileManagers();

async function readFrom(fm) {
  const p = fm.joinPath(fm.documentsDirectory(), CONFIG.dataFile);
  try {
    if (!fm.fileExists(p)) return null;
    if (fm.isFileStoredIniCloud(p)) await fm.downloadFileFromiCloud(p);
    const d = JSON.parse(fm.readString(p));
    return d && Array.isArray(d.items) ? d : null;
  } catch (e) {
    console.error('ToDo データの読み込みに失敗: ' + e);
    return null;
  }
}

// 端末どうしで重ならない ToDo の番号（i- は iPhone で作ったもの）
function newId() {
  return 'i-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 7);
}

// 以前の形（番号が 1, 2, 3…）のデータを、同期できる形にする。
// 番号を重ならない文字列に付け替え、今ある ToDo を窓口に送る操作として一度だけ積む
function migrate(d) {
  if (d.version === 2 && Array.isArray(d.pending)) return false;
  const stamp = Date.now().toString(36);
  d.items = d.items.filter((t) => t && String(t.title || '').trim()).map((t) => ({
    id: 'i-old' + t.id + '-' + stamp,
    title: String(t.title).trim(),
    due: t.due || '',
    done: !!t.done,
    createdAt: typeof t.createdAt === 'number' ? t.createdAt : Date.now(),
    doneAt: t.done ? (typeof t.doneAt === 'number' ? t.doneAt : Date.now()) : null,
  }));
  d.pending = d.items.map((t) => ({
    op: 'add', id: t.id, title: t.title, due: t.due, createdAt: t.createdAt, done: t.done, doneAt: t.doneAt,
  }));
  d.version = 2;
  d.syncedAt = null;
  d.syncError = null;
  return true;
}

async function loadData() {
  let best = null;
  for (const fm of fms) {
    const d = await readFrom(fm);
    if (d && (!best || (d.updatedAt || 0) > (best.updatedAt || 0))) best = d;
  }
  const data = best || { version: 2, items: [], pending: [], syncedAt: null, syncError: null };
  if (migrate(data)) saveData(data);   // 付け替えた番号がぶれないよう、すぐ保存する
  return data;
}

function saveData(data) {
  data.updatedAt = Date.now();
  const text = JSON.stringify(data);
  let ok = 0;
  for (const fm of fms) {
    try { fm.writeString(fm.joinPath(fm.documentsDirectory(), CONFIG.dataFile), text); ok++; }
    catch (e) { console.error('保存に失敗（' + (fm === fms[0] && fms.length > 1 ? 'iCloud' : 'ローカル') + '）: ' + e); }
  }
  if (ok === 0) throw new Error('どこにも保存できませんでした');
}

// ---------- 操作（同期の単位） ----------

// 操作を一覧に当てる。窓口（ToDoSync.gs の applyOp_）と同じ決まりにしてある:
//   add は同じ id があれば何もしない／set は完了・未完了を値で決める／remove は消す
// アプリ画面（WebView）の中でも同じ関数を使う（文字列にして埋め込む）
function applyOp(items, op) {
  if (!op || !op.id) return items;
  let i = -1;
  for (let k = 0; k < items.length; k++) if (items[k].id === op.id) { i = k; break; }
  if (op.op === 'add') {
    if (i < 0 && String(op.title || '').trim()) {
      items.push({
        id: op.id, title: String(op.title).trim(), due: op.due || '', done: op.done === true,
        createdAt: typeof op.createdAt === 'number' ? op.createdAt : Date.now(),
        doneAt: op.done === true ? (op.doneAt || op.at || Date.now()) : null,
      });
    }
  } else if (op.op === 'set') {
    if (i >= 0) { items[i].done = op.done === true; items[i].doneAt = op.done === true ? (op.at || Date.now()) : null; }
  } else if (op.op === 'edit') {
    if (i >= 0) {
      if (op.title != null && String(op.title).trim()) items[i].title = String(op.title).trim();
      if (op.due != null) { items[i].due = op.due; delete items[i].dueRaw; }
    }
  } else if (op.op === 'remove') {
    if (i >= 0) items.splice(i, 1);
  }
  return items;
}

// 操作をこの iPhone の一覧に当て、送る列に積む
function queueOp(data, op) {
  applyOp(data.items, op);
  data.pending.push(op);
}

// ---------- 同期 ----------

function withTimeout(promise, ms) {
  return new Promise((resolve, reject) => {
    const t = Timer.schedule(ms, false, () => reject(new Error('timeout')));
    promise.then((v) => { t.invalidate(); resolve(v); }, (e) => { t.invalidate(); reject(e); });
  });
}

function parseReply(text) {
  try {
    const j = JSON.parse(text);
    return j && typeof j.ok === 'boolean' ? j : null;
  } catch (e) {
    return null;
  }
}

async function requestText(url, method, body) {
  const req = new Request(url);
  req.method = method;
  req.timeoutInterval = CONFIG.syncTimeoutSeconds;
  if (body != null) {
    req.headers = { 'Content-Type': 'text/plain;charset=utf-8' };
    req.body = body;
  }
  return await withTimeout(req.loadString(), (CONFIG.syncTimeoutSeconds + 2) * 1000);
}

// 窓口に操作を送り、返ってきた一覧を返す。
// 窓口は POST の返事を別のアドレスへの転送（302）で返す。iOS は転送先を GET で読み直すので、
// ふつうはそのまま返事が届く。届かなかったとき（返事が JSON でない）は、操作を URL に入れた GET で送り直す。
// 同じ操作が二度届いても窓口の結果は変わらないので、送り直しても二重にならない
async function callSync(ops) {
  const url = CONFIG.syncUrl;
  const getUrl = (withOps) => url + (url.indexOf('?') >= 0 ? '&' : '?') +
    (withOps ? 'ops=' + encodeURIComponent(JSON.stringify(ops)) : 't=' + Date.now());
  let reply = null;
  if (ops.length === 0) {
    reply = parseReply(await requestText(getUrl(false), 'GET'));
  } else {
    try {
      reply = parseReply(await requestText(url, 'POST', JSON.stringify({ ops: ops })));
    } catch (e) {
      console.log('POST で送れませんでした（GET で送り直します）: ' + e);
    }
    const fallback = getUrl(true);
    if (!reply && fallback.length <= 6000) reply = parseReply(await requestText(fallback, 'GET'));
  }
  if (!reply) throw new Error('窓口から読める返事がありません（URL を確かめてください）');
  if (!reply.ok) throw new Error(reply.error || '窓口がエラーを返しました');
  if (!Array.isArray(reply.items)) throw new Error('窓口の返事の形が違います');
  return reply.items;
}

// まだ送れていない操作を送り、窓口の一覧に置き換える。
// 送っているあいだに積まれた操作は消さずに残し、返ってきた一覧に当て直す
async function syncNow(data) {
  if (!CONFIG.syncUrl) return false;
  const sent = data.pending.length;
  try {
    const items = await callSync(data.pending.slice(0, sent));
    data.pending = data.pending.slice(sent);
    data.items = items.map((t) => Object.assign({}, t));
    data.pending.forEach((op) => applyOp(data.items, op));
    data.syncedAt = Date.now();
    data.syncError = null;
    return true;
  } catch (e) {
    data.syncError = String((e && e.message) || e);
    console.log('同期できませんでした: ' + data.syncError);
    return false;
  }
}

function hm(ms) {
  const d = new Date(ms);
  return d.getHours() + ':' + (d.getMinutes() < 10 ? '0' : '') + d.getMinutes();
}

// アプリ画面の下に出す同期の様子（同期を使っていなければ空）
function syncStatus(data) {
  if (!CONFIG.syncUrl) return '';
  const n = data.pending.length;
  if (data.syncError) return '同期できません' + (n ? ' · 未送信 ' + n + '件' : '') + (data.syncedAt ? ' · 前回 ' + hm(data.syncedAt) : '');
  if (n) return '未送信 ' + n + '件';
  return data.syncedAt ? '同期 ' + hm(data.syncedAt) : '';
}

// ---------- 日付の表示 ----------

function ymd(d) {
  const m = d.getMonth() + 1;
  const day = d.getDate();
  return d.getFullYear() + '-' + (m < 10 ? '0' : '') + m + '-' + (day < 10 ? '0' : '') + day;
}

function dueInfo(due, now) {
  if (!due) return { text: '', urgent: false };
  const today = ymd(now);
  const t = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  const tomorrow = ymd(t);
  const p = due.split('-');
  const md = Number(p[1]) + '/' + Number(p[2]);
  if (due < today) return { text: '期限切れ', urgent: true };
  if (due === today) return { text: '今日', urgent: true };
  if (due === tomorrow) return { text: '明日', urgent: false };
  return { text: md, urgent: false };
}

// 未完了を期日の近い順（期日なしは最後、同じなら追加順）
function openItemsSorted(items) {
  return items
    .filter((t) => !t.done)
    .slice()
    .sort((a, b) => {
      const da = a.due || '9999-99-99';
      const db = b.due || '9999-99-99';
      if (da !== db) return da < db ? -1 : 1;
      return (a.createdAt || 0) - (b.createdAt || 0);
    });
}

// ---------- ロック画面ウィジェット ----------

function runUrl() {
  // 公式の形式: scriptable:///run?scriptName=<名前>
  return 'scriptable:///run?scriptName=' + encodeURIComponent(Script.name());
}

function buildAccessoryWidget(data, family, now) {
  const w = new ListWidget();
  w.url = runUrl();
  w.refreshAfterDate = nextRefresh(now, 30);
  const open = openItemsSorted(data.items);

  if (family === 'accessoryInline') {
    const text = open.length === 0 ? 'ToDo なし' : 'ToDo ' + open.length + '件 · ' + open[0].title;
    const t = w.addText(text);
    t.lineLimit = 1;
    return w;
  }

  if (family === 'accessoryCircular') {
    w.addAccessoryWidgetBackground = true;
    const n = w.addText(String(open.length));
    n.font = Font.boldSystemFont(22);
    n.centerAlignText();
    const l = w.addText('ToDo');
    l.font = Font.systemFont(10);
    l.centerAlignText();
    return w;
  }

  // accessoryRectangular（それ以外のサイズに置いた場合もこの形）
  if (open.length === 0) {
    const h = w.addText('ToDo');
    h.font = Font.semiboldSystemFont(12);
    const t = w.addText('ToDo はありません');
    t.font = Font.systemFont(13);
    t.lineLimit = 1;
    return w;
  }
  const maxRows = open.length > 3 ? 2 : 3;
  for (let i = 0; i < Math.min(open.length, maxRows); i++) {
    const item = open[i];
    const row = w.addStack();
    row.centerAlignContent();
    const mark = row.addText('○ ');
    mark.font = Font.systemFont(12);
    const title = row.addText(item.title);
    title.font = Font.mediumSystemFont(13);
    title.lineLimit = 1;
    const info = dueInfo(item.due, now);
    if (info.text) {
      row.addSpacer(4);
      const d = row.addText(info.text);
      d.font = info.urgent ? Font.boldSystemFont(11) : Font.systemFont(11);
    }
  }
  if (open.length > 3) {
    const more = w.addText('ほか ' + (open.length - 2) + '件');
    more.font = Font.systemFont(11);
  }
  return w;
}

// ---------- ウィジェットのボタンが押されたとき ----------

// 「done:<ToDoの番号>」が届いたら、その ToDo を完了にして保存する。
// 知らない id や、もう無い・完了済みの ToDo のときは何もしない
// 押した直後は「完了（取り消せる）」として表示に残し、undoSeconds 秒たったら次の描き直しで消える。
// そのあいだにもう一度押すと未完了に戻る（誤タップ対策）
function justDone(item, now) {
  return !!(item.done && item.doneAt && now.getTime() - item.doneAt < LAYOUT.undoSeconds * 1000);
}

function applyWidgetAction(data, now) {
  const action = (typeof args !== 'undefined' && args && args.widgetAction) ? args.widgetAction : null;
  const id = action && typeof action.id === 'string' ? action.id : '';
  if (id.indexOf('done:') !== 0) return false;
  const target = String(id.slice(5));
  const item = data.items.find((t) => String(t.id) === target);
  if (!item) return false;
  if (!item.done) {
    queueOp(data, { op: 'set', id: item.id, done: true, at: now.getTime() });
    console.log('ウィジェットから完了: ' + item.title);
  } else if (justDone(item, now)) {
    queueOp(data, { op: 'set', id: item.id, done: false, at: now.getTime() });
    console.log('ウィジェットで元に戻す: ' + item.title);
  } else {
    return false; // ずっと前に完了したもの（表示されていない）は触らない
  }
  saveData(data);
  return true;
}

// ---------- ホーム画面ウィジェット（小） ----------

function buildHomeWidget(data, now) {
  const C = {
    bg: new Color('#FFFFFF'),
    text: new Color('#111111'),
    sub: new Color('#6B6B6B'),
    accentText: new Color(CONFIG.accentText),
  };
  const font = (size, weight) => weight === 'semibold' ? Font.semiboldSystemFont(size) : Font.systemFont(size);
  const w = new ListWidget();
  w.backgroundColor = C.bg;
  w.setPadding(LAYOUT.padding, LAYOUT.paddingLeft, LAYOUT.padding, LAYOUT.padding);
  w.url = runUrl();
  w.refreshAfterDate = nextRefresh(now, 30);

  // 未完了と、押した直後（取り消せるあいだ）の ToDo を期日順に並べる
  const open = data.items
    .filter((t) => !t.done || justDone(t, now))
    .sort((a, b) => {
      const da = a.due || '9999-99-99';
      const db = b.due || '9999-99-99';
      if (da !== db) return da < db ? -1 : 1;
      return (a.createdAt || 0) - (b.createdAt || 0);
    });
  // 押した直後のものがあれば、消える時刻に描き直しを頼む（iOS がその通りにするとは限らない）
  const pending = open.filter((t) => t.done).map((t) => t.doneAt + LAYOUT.undoSeconds * 1000 + 1000);
  if (pending.length) {
    const at = new Date(Math.min.apply(null, pending));
    if (at < w.refreshAfterDate) w.refreshAfterDate = at;
  }
  // 見出しの行：左に TODO、4件以上あるときは右に残りの数
  const headRow = w.addStack();
  const head = headRow.addText('TODO');
  head.font = font(10, 'semibold');
  head.textColor = C.sub;
  headRow.addSpacer();
  if (open.length > 3) {
    const m = headRow.addText('+' + (open.length - 3));
    m.font = font(10);
    m.textColor = C.sub;
  }
  w.addSpacer(LAYOUT.headerGap);

  if (open.length === 0) {
    const t = w.addText('ToDo はありません');
    t.font = font(13);
    t.textColor = C.sub;
    w.addSpacer();
    return w;
  }
  // 題名を幅いっぱいに使えるよう、期日は題名の下に出す（3件まで）
  // 1件分（題名の行＋期日の行）を1つの枠にまとめ、押すとその ToDo を完了にする（iOS 17 以降）
  open.slice(0, 3).forEach((item, i) => {
    if (i > 0) w.addSpacer(LAYOUT.itemGap);
    const box = w.addStack();
    box.layoutVertically();
    const checked = item.done; // ここに出ている完了は「押した直後」のものだけ
    box.setAction(item.title + (checked ? 'を元に戻す' : 'を完了'), { id: 'done:' + item.id });
    const row = box.addStack();
    row.layoutHorizontally();
    row.centerAlignContent();
    const ring = row.addStack();
    ring.size = new Size(11, 11);
    ring.cornerRadius = 5.5;
    if (checked) {
      ring.backgroundColor = C.sub;
      ring.centerAlignContent();
      const mark = SFSymbol.named('checkmark');
      mark.applyFont(Font.boldSystemFont(6));
      const mi = ring.addImage(mark.image);
      mi.imageSize = new Size(6, 6);
      mi.tintColor = C.bg;
    } else {
      ring.borderWidth = 1.5;
      ring.borderColor = C.text;
    }
    row.addSpacer(LAYOUT.ringGap);
    const title = row.addText(item.title);
    title.font = font(13);
    title.textColor = checked ? C.sub : C.text;
    title.lineLimit = 1;
    row.addSpacer();
    const info = dueInfo(item.due, now);
    if (info.text) {
      const dueRow = box.addStack();
      dueRow.addSpacer(11 + LAYOUT.ringGap);
      const d = dueRow.addText(info.text);
      d.font = font(10, info.urgent ? 'semibold' : 'regular');
      d.textColor = info.urgent ? C.accentText : C.sub;
    }
  });
  w.addSpacer();
  return w;
}

// ---------- アプリ画面（WebView） ----------

function buildHtml(data) {
  const initial = JSON.stringify({ items: data.items, status: syncStatus(data) }).replace(/</g, '\\u003c');
  return '<!doctype html><html lang="ja"><head><meta charset="utf-8">' +
'<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, viewport-fit=cover">' +
'<style>' +
':root{--accent:' + CONFIG.accent + ';--accent-text:' + CONFIG.accentText + ';}' +
'*{box-sizing:border-box}' +
'html,body{margin:0;height:100%;background:#fff;color:#111;font-family:-apple-system,"Hiragino Sans",sans-serif;-webkit-text-size-adjust:100%}' +
'body{display:flex;flex-direction:column;padding:calc(env(safe-area-inset-top) + 20px) 20px calc(env(safe-area-inset-bottom) + 16px)}' +
'header{display:flex;justify-content:space-between;align-items:flex-end;margin-bottom:12px}' +
'h1{margin:0;font-size:30px;font-weight:700;letter-spacing:-.5px}' +
'.count{font-size:12px;font-weight:600;letter-spacing:1px;color:#6B6B6B;padding-bottom:6px;text-align:right}' +
'.sync{font-size:11px;font-weight:400;letter-spacing:0;color:#6B6B6B;margin-top:2px}' +
'.sync.bad{color:var(--accent-text)}' +
'main{flex:1;min-height:0;overflow-y:auto;-webkit-overflow-scrolling:touch}' +
'.row{display:flex;align-items:center;gap:4px;border-bottom:1px solid #EBEBEB;min-height:56px}' +
'.row.done{min-height:48px}' +
'.icon-btn{width:44px;height:44px;border:0;background:transparent;display:flex;align-items:center;justify-content:center;flex:none;padding:0}' +
'.check{margin-left:-12px}.del{margin-right:-12px}' +
'.ring{width:16px;height:16px;border-radius:9px;border:1.5px solid #111;display:block}' +
'.filled{width:19px;height:19px;border-radius:10px;background:#6B6B6B;display:flex;align-items:center;justify-content:center}' +
'.body{flex:1;min-width:0;display:flex;flex-direction:column;gap:2px;padding:8px 0}' +
'.title{font-size:15px;font-weight:500;overflow-wrap:anywhere}' +
'.done .title{color:#6B6B6B;text-decoration:line-through;font-weight:400}' +
'.due{font-size:12px;color:#6B6B6B}.due.urgent{color:var(--accent-text);font-weight:600}' +
'.section{font-size:11px;font-weight:600;letter-spacing:1px;color:#6B6B6B;padding:24px 0 4px}' +
'.empty{font-size:14px;color:#6B6B6B;padding:28px 0}' +
'form{display:flex;flex-direction:column;gap:10px;padding-top:14px;border-top:1px solid #111;margin-top:8px}' +
'label.cap{font-size:11px;font-weight:600;letter-spacing:1px;color:#6B6B6B}' +
'#title{height:44px;border:0;border-bottom:1px solid #D4D4D4;font-size:16px;font-family:inherit;color:#111;padding:0;outline:none;background:transparent;border-radius:0}' +
'.line{display:flex;align-items:center;gap:10px}' +
'.line label{font-size:13px;color:#6B6B6B}' +
'#due{flex:1;min-width:0;height:44px;border:1px solid #D4D4D4;border-radius:10px;padding:0 12px;font-size:16px;font-family:inherit;color:#111;background:#fff}' +
'#add{height:44px;padding:0 22px;border:0;border-radius:22px;background:var(--accent);color:#111;font-size:15px;font-weight:700;font-family:inherit}' +
'#add:disabled{opacity:.4}' +
'</style></head><body>' +
'<header><h1>ToDo</h1><div class="count"><div id="count"></div><div class="sync" id="sync"></div></div></header>' +
'<main id="list"></main>' +
'<form id="form" autocomplete="off">' +
'<label class="cap" for="title">新しいToDo</label>' +
'<input id="title" type="text" placeholder="やることを入力" enterkeyhint="done">' +
'<div class="line"><label for="due">期日</label><input id="due" type="date"><button id="add" type="submit">追加</button></div>' +
'</form>' +
'<script>' +
'window.__store=' + initial + ';' + 'var applyOp=' + applyOp.toString() + ';' + PAGE_SCRIPT +
'</script></body></html>';
}

// WebView 内で動く画面の処理（文字列として埋め込む）。applyOp は上の関数をそのまま埋め込んで使う
const PAGE_SCRIPT = String.raw`
(function(){
  var store = window.__store;
  if (!store || !Array.isArray(store.items)) store = window.__store = { items: [], status: '' };
  // 画面での変更は「操作」として番号を付けてためる。Scriptable 側は「最後に受け取った番号」より
  // 新しい操作だけを受け取る。返事が途中で失われても、次の確認でまた同じ操作を受け取れるので、変更が抜け落ちない
  var ops = [];
  var seq = 0;
  function push(op){
    seq++;
    ops.push({ seq: seq, op: op });
    applyOp(store.items, op);
    render();
  }
  window.__takeChanges = function(since){
    var list = ops.filter(function(o){ return o.seq > since; }).map(function(o){ return o.op; });
    if (!list.length) return null;
    return JSON.stringify({ v: seq, ops: list });
  };
  // 同期のあと、Scriptable 側から一覧を差し替える。upTo までの操作は一覧に入っているので、
  // それより新しい操作（差し替えのあいだに押したもの）だけを当て直す
  window.__replace = function(json){
    var m = JSON.parse(json);
    store.items = m.items;
    store.status = m.status || '';
    ops = ops.filter(function(o){ return o.seq > m.upTo; });
    ops.forEach(function(o){ applyOp(store.items, o.op); });
    render();
    return true;
  };

  function newId(){ return 'i-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 7); }
  function pad(n){ return (n < 10 ? '0' : '') + n; }
  function ymd(d){ return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()); }
  function dueInfo(item){
    var due = item.due;
    if (!due) return { text: item.dueRaw ? '期日: ' + item.dueRaw : '期日なし', urgent: false };
    var now = new Date();
    var today = ymd(now);
    var tomorrow = ymd(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1));
    var p = due.split('-');
    var md = Number(p[1]) + '/' + Number(p[2]);
    if (due < today) return { text: '期限切れ · ' + md, urgent: true };
    if (due === today) return { text: '今日', urgent: true };
    if (due === tomorrow) return { text: '明日', urgent: false };
    return { text: md, urgent: false };
  }
  function sorted(items){
    return items.slice().sort(function(a, b){
      var da = a.due || '9999-99-99', db = b.due || '9999-99-99';
      if (da !== db) return da < db ? -1 : 1;
      return (a.createdAt || 0) - (b.createdAt || 0);
    });
  }
  function find(id){
    for (var i = 0; i < store.items.length; i++) if (store.items[i].id === id) return store.items[i];
    return null;
  }
  function svgX(){
    return '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#6B6B6B" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"></path></svg>';
  }
  function svgCheck(){
    return '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12l5 5L19 7"></path></svg>';
  }
  function row(item){
    var el = document.createElement('div');
    el.className = 'row' + (item.done ? ' done' : '');
    var check = document.createElement('button');
    check.type = 'button';
    check.className = 'icon-btn check';
    check.setAttribute('aria-label', item.done ? '未完了に戻す' : '完了にする');
    check.innerHTML = item.done ? '<span class="filled">' + svgCheck() + '</span>' : '<span class="ring"></span>';
    check.addEventListener('click', function(){ toggle(item.id); });
    var body = document.createElement('div');
    body.className = 'body';
    var title = document.createElement('div');
    title.className = 'title';
    title.textContent = item.title;
    body.appendChild(title);
    if (!item.done) {
      var info = dueInfo(item);
      var due = document.createElement('div');
      due.className = 'due' + (info.urgent ? ' urgent' : '');
      due.textContent = info.text;
      body.appendChild(due);
    }
    var del = document.createElement('button');
    del.type = 'button';
    del.className = 'icon-btn del';
    del.setAttribute('aria-label', '削除');
    del.innerHTML = svgX();
    del.addEventListener('click', function(){ remove(item.id); });
    el.appendChild(check); el.appendChild(body); el.appendChild(del);
    return el;
  }
  function render(){
    var list = document.getElementById('list');
    list.innerHTML = '';
    var all = sorted(store.items);
    var open = all.filter(function(t){ return !t.done; });
    var done = all.filter(function(t){ return t.done; });
    document.getElementById('count').textContent = '未完了 ' + open.length + '件';
    var sync = document.getElementById('sync');
    sync.textContent = store.status || '';
    sync.className = 'sync' + (store.status && store.status.indexOf('できません') >= 0 ? ' bad' : '');
    if (open.length === 0) {
      var e = document.createElement('div');
      e.className = 'empty';
      e.textContent = 'ToDo はありません';
      list.appendChild(e);
    }
    open.forEach(function(t){ list.appendChild(row(t)); });
    if (done.length) {
      var s = document.createElement('div');
      s.className = 'section';
      s.textContent = '完了 ' + done.length + '件';
      list.appendChild(s);
      done.forEach(function(t){ list.appendChild(row(t)); });
    }
    document.getElementById('add').disabled = !document.getElementById('title').value.trim();
  }
  function toggle(id){
    var t = find(id);
    if (!t) return;
    push({ op: 'set', id: id, done: !t.done, at: Date.now() });
  }
  function remove(id){
    push({ op: 'remove', id: id });
  }
  document.getElementById('title').addEventListener('input', function(){
    document.getElementById('add').disabled = !this.value.trim();
  });
  document.getElementById('form').addEventListener('submit', function(ev){
    ev.preventDefault();
    var titleEl = document.getElementById('title');
    var dueEl = document.getElementById('due');
    var title = titleEl.value.trim();
    var due = dueEl.value || '';
    if (!title) return;
    titleEl.value = ''; dueEl.value = '';
    titleEl.blur();
    push({ op: 'add', id: newId(), title: title, due: due, createdAt: Date.now() });
  });
  render();
})();
`;

function sleep(ms) {
  return new Promise((resolve) => Timer.schedule(ms, false, resolve));
}

// 画面の変更（操作）を取りに行き、あれば一覧に当てて保存し、送る列に積む。待ちっぱなしの呼び出しは作らない。
let savedVersion = 0;   // 最後に受け取った操作の番号
let checking = false;   // 確認中は次の確認を始めない（重ねて呼ぶと詰まるため）

async function saveChanges(wv, data) {
  if (checking) return false;
  checking = true;
  try {
    const r = await withTimeout(wv.evaluateJavaScript('window.__takeChanges ? window.__takeChanges(' + savedVersion + ') : null'), 3000);
    if (typeof r !== 'string') return false;
    const msg = JSON.parse(r);
    if (!msg || !Array.isArray(msg.ops) || msg.v <= savedVersion) return false;
    msg.ops.forEach((op) => queueOp(data, op));
    saveData(data);
    savedVersion = msg.v;
    console.log('保存: 操作 ' + msg.ops.length + '件（変更 ' + msg.v + '）');
    return true;
  } finally {
    checking = false;
  }
}

// 同期して、画面の一覧を差し替える。同期は同時に1つだけ
let syncing = null;
function syncAndShow(wv, data) {
  if (!CONFIG.syncUrl) return Promise.resolve(false);
  if (syncing) return syncing;
  syncing = (async () => {
    try {
      // 同期を始める前に、画面にたまっている操作を受け取っておく
      try { await saveChanges(wv, data); } catch (e) { /* 次の確認で取り直す */ }
      const ok = await syncNow(data);
      saveData(data);
      const upTo = savedVersion;
      const payload = JSON.stringify(JSON.stringify({ items: data.items, upTo: upTo, status: syncStatus(data) }));
      try { await withTimeout(wv.evaluateJavaScript('window.__replace && window.__replace(' + payload + ')'), 3000); }
      catch (e) { console.log('画面の差し替えに失敗（次の同期で直ります）: ' + e); }
      return ok;
    } finally {
      syncing = null;
    }
  })();
  return syncing;
}

async function runApp() {
  console.log('1/4 データを読み込み');
  const data = await loadData();
  const wv = new WebView();
  console.log('2/4 画面を読み込み');
  await wv.loadHTML(buildHtml(data));
  console.log('3/4 画面を表示');
  let open = true;
  const closed = wv.present(true).then(() => { open = false; });
  syncAndShow(wv, data);                 // 開いたらすぐ、ほかの端末の変更を取りに行く
  let lastChange = 0;
  let lastSync = Date.now();
  // 表示中は 0.5 秒ごとに変更を確認して保存する。変更があれば、手が止まって 1.5 秒たってから送る
  while (open) {
    await sleep(500);
    if (!open) break;
    try { if (await saveChanges(wv, data)) lastChange = Date.now(); }
    catch (e) { console.log('変更の確認で返事なし（次の確認で取り直します）: ' + e); }
    const now = Date.now();
    const dirty = data.pending.length > 0 && lastChange && now - lastChange > 1500;
    if (CONFIG.syncUrl && !syncing && (dirty || now - lastSync > CONFIG.appSyncEverySeconds * 1000)) {
      lastSync = now;
      lastChange = 0;
      syncAndShow(wv, data);
    }
  }
  await closed;
  // 閉じる直前の変更を取りこぼさないよう、もう一度確認して送る
  try { await saveChanges(wv, data); } catch (e) { console.log('閉じた後の確認はできませんでした: ' + e); }
  if (syncing) { try { await syncing; } catch (e) { /* 下でもう一度送る */ } }
  if (CONFIG.syncUrl && data.pending.length) {
    await syncNow(data);
    saveData(data);
  }
  console.log('4/4 終了');
}

// ---------- 実行 ----------

async function main() {
  const now = new Date();
  try {
    if (config.runsInWidget) {
      const data = await loadData();
      applyWidgetAction(data, now);
      if (CONFIG.syncUrl) {
        await syncNow(data);   // 通信できなくても、手元の一覧でそのまま描く
        saveData(data);
      }
      // ロック画面（accessory〜）はロック画面用、ホーム画面（small など）は TODO 一覧
      const w = String(config.widgetFamily || '').indexOf('accessory') === 0
        ? buildAccessoryWidget(data, config.widgetFamily, now)
        : buildHomeWidget(data, now);
      Script.setWidget(w);
    } else {
      await runApp();
    }
  } catch (e) {
    // 開けなかったときに原因が分かるよう、エラー内容をそのまま表示する
    console.error('ToDo エラー: ' + e);
    if (config.runsInWidget) {
      const w = new ListWidget();
      w.addText('ToDo エラー: ' + e).lineLimit = 3;
      Script.setWidget(w);
    } else {
      const a = new Alert();
      a.title = 'ToDo を開けませんでした';
      a.message = String(e) + '\n\nこの画面のスクリーンショットを送ってください。';
      a.addAction('OK');
      await a.presentAlert();
    }
  }
  Script.complete();
}

// テストのときは（__TODO_TEST__ があるときだけ）実行せず、関数を渡す。Scriptable ではふつうに実行する
if (typeof __TODO_TEST__ !== 'undefined') {
  __TODO_TEST__.api = { CONFIG, LAYOUT, loadData, saveData, migrate, applyOp, queueOp, syncNow, callSync, syncStatus,
    applyWidgetAction, buildHomeWidget, buildAccessoryWidget, buildHtml, PAGE_SCRIPT, justDone, main };
} else {
  await main();
}
