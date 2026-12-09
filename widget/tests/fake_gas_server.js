// Apps Script のウェブアプリを真似た HTTP サーバー（テスト用）。
// 本物と同じく、/exec への GET・POST には 302 で
// /macros/echo?… へ転送し、転送先を GET すると JSON が返る。
// 転送先へ POST し直すと 405 を返す（本物で報告されている振る舞い）。
// 中身は widget/apps_script/ToDoSync.gs をそのまま動かす。
//
//   node fake_gas_server.js [port]   → 起動したら "listening <port>" と出す
//   /__fail?mode=down|nopost|ok      → 以後の /exec を 503 にする（通信できない）／POST だけ 405 にする
//                                      （POST が通らない環境の再現）／戻す
//   /__sheet                          → シートの中身（テストでの確認用）
//   /__edit  (POST JSON [[行の値…]…]) → シートの2行目以降を手で書き換えたことにする
'use strict';
const http = require('http');
const { FakeSpreadsheet, loadGs } = require('./gas_runtime');

const ss = new FakeSpreadsheet('Asia/Tokyo');
const gs = loadGs(ss);
const pending = new Map();
let seq = 0;
let mode = 'ok';
const log = [];

function send(res, code, body, headers) {
  res.writeHead(code, Object.assign({ 'Content-Type': 'application/json; charset=utf-8' }, headers || {}));
  res.end(body);
}

const server = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://x');
  let chunks = [];
  req.on('data', (c) => chunks.push(c));
  req.on('end', () => {
    const body = Buffer.concat(chunks).toString('utf8');
    log.push(req.method + ' ' + url.pathname);
    if (url.pathname === '/__fail') { mode = url.searchParams.get('mode') || 'ok'; return send(res, 200, '{}'); }
    if (url.pathname === '/__log') return send(res, 200, JSON.stringify(log));
    if (url.pathname === '/__sheet') {
      const sh = ss.getSheetByName('ToDo');
      const rows = sh ? sh.getRange(1, 1, Math.max(sh.getLastRow(), 1), 7).getValues() : [];
      return send(res, 200, JSON.stringify(rows));
    }
    if (url.pathname === '/__edit') {
      gs.get();
      const rows = JSON.parse(body);
      const sh = ss.getSheetByName('ToDo');
      const last = sh.getLastRow();
      if (last >= 2) sh.getRange(2, 1, last - 1, 7).clearContent();
      if (rows.length) sh.getRange(2, 1, rows.length, 7).setValues(rows);
      return send(res, 200, '{}');
    }
    if (url.pathname === '/macros/s/test/exec') {
      if (mode === 'down') return send(res, 503, '<html>Service Unavailable</html>', { 'Content-Type': 'text/html' });
      if (mode === 'nopost' && req.method === 'POST') return send(res, 405, '<html>Method Not Allowed</html>', { 'Content-Type': 'text/html' });
      const params = Object.fromEntries(url.searchParams.entries());
      let out;
      if (req.method === 'POST') out = gs.post(body, params);
      else out = gs.get(params);
      const key = String(++seq);
      pending.set(key, JSON.stringify(out));
      return send(res, 302, '', { Location: '/macros/echo?user_content_key=' + key });
    }
    if (url.pathname === '/macros/echo') {
      if (req.method !== 'GET') return send(res, 405, '<html>Method Not Allowed</html>', { 'Content-Type': 'text/html' });
      const out = pending.get(url.searchParams.get('user_content_key'));
      if (!out) return send(res, 404, '<html>Not Found</html>', { 'Content-Type': 'text/html' });
      return send(res, 200, out);
    }
    send(res, 404, '<html>Not Found</html>', { 'Content-Type': 'text/html' });
  });
});

server.listen(Number(process.argv[2] || 0), '127.0.0.1', () => {
  console.log('listening ' + server.address().port);
});
