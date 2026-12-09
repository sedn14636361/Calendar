// iPhone の ToDo.js（widget/iphone/ToDo.js）のテスト。
// 偽の窓口サーバー（fake_gas_server.js。中身は本物の ToDoSync.gs）に、本当に HTTP でつなぐ。
//   node widget/tests/test_iphone_todo.js
'use strict';
const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');
const { loadTodo } = require('./scriptable_fakes');

const SCRIPT = path.join(__dirname, '..', 'iphone', 'ToDo.js');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function startServer() {
  return new Promise((resolve, reject) => {
    const p = spawn(process.execPath, [path.join(__dirname, 'fake_gas_server.js'), '0'], { stdio: ['ignore', 'pipe', 'inherit'] });
    p.stdout.on('data', (d) => {
      const m = String(d).match(/listening (\d+)/);
      if (m) resolve({ proc: p, base: 'http://127.0.0.1:' + m[1] });
    });
    p.on('error', reject);
  });
}

function tmpDirs() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'todo-test-'));
  return { icloudDir: path.join(root, 'icloud'), localDir: path.join(root, 'local') };
}

let passed = 0;
async function test(name, fn) {
  try { await fn(); passed++; console.log('ok  ' + name); }
  catch (e) { console.log('NG  ' + name); throw e; }
}

(async () => {
  const srv = await startServer();
  const URL = srv.base + '/macros/s/test/exec';
  const ctl = async (p, body) => (await fetch(srv.base + p, body ? { method: 'POST', body: JSON.stringify(body) } : undefined)).json();
  const reset = async () => { await ctl('/__fail?mode=ok'); await ctl('/__edit', []); };
  const serverItems = async () => (await (await fetch(URL)).json()).items;

  try {
    await test('⑦ 以前の形（番号 1〜5）のデータを一度だけ送り、二重にならない', async () => {
      await reset();
      const dirs = tmpDirs();
      const old = { version: 1, updatedAt: 1, items: [
        { id: 1, title: 'レポート提出', due: '2026-12-06', done: false, createdAt: 1, doneAt: null },
        { id: 2, title: 'シフト希望を出す', due: '2026-12-10', done: false, createdAt: 2, doneAt: null },
        { id: 3, title: '定期券を更新', due: '2026-12-07', done: false, createdAt: 3, doneAt: null },
        { id: 4, title: '洗剤を買う', due: '', done: false, createdAt: 4, doneAt: null },
        { id: 5, title: '本を返却', due: '2026-12-05', done: true, createdAt: 5, doneAt: 6 },
      ] };
      fs.mkdirSync(dirs.icloudDir, { recursive: true });
      fs.writeFileSync(path.join(dirs.icloudDir, 'todo-data.json'), JSON.stringify(old));
      const { api } = await loadTodo(Object.assign({ scriptPath: SCRIPT, syncUrl: URL }, dirs));
      const data = await api.loadData();
      assert.strictEqual(data.version, 2);
      assert.strictEqual(data.pending.length, 5);
      assert.ok(data.items.every((t) => /^i-old\d-/.test(t.id)));
      // 付け替えはすぐ保存される（両方の保存先）
      const saved = JSON.parse(fs.readFileSync(path.join(dirs.localDir, 'todo-data.json'), 'utf8'));
      assert.deepStrictEqual(saved.items.map((t) => t.id), data.items.map((t) => t.id));
      assert.strictEqual(await api.syncNow(data), true);
      assert.strictEqual(data.pending.length, 0);
      api.saveData(data);
      // もう一度読み込んでも付け替えない・送り直しても増えない
      const again = await api.loadData();
      assert.strictEqual(again.pending.length, 0);
      await api.syncNow(again);
      const items = await serverItems();
      assert.strictEqual(items.length, 5);
      assert.deepStrictEqual(items.map((t) => [t.title, t.due, t.done]), [
        ['レポート提出', '2026-12-06', false], ['シフト希望を出す', '2026-12-10', false],
        ['定期券を更新', '2026-12-07', false], ['洗剤を買う', '', false], ['本を返却', '2026-12-05', true]]);
    });

    await test('電波なしでも追加でき、つながったら送られる（同期の表示も変わる）', async () => {
      await reset();
      const { api } = await loadTodo(Object.assign({ scriptPath: SCRIPT, syncUrl: URL }, tmpDirs()));
      const data = await api.loadData();
      await ctl('/__fail?mode=down');
      api.queueOp(data, { op: 'add', id: 'i-a', title: '電波なしで追加', due: '', createdAt: Date.now() });
      assert.strictEqual(await api.syncNow(data), false);
      assert.strictEqual(data.pending.length, 1);
      assert.deepStrictEqual(data.items.map((t) => t.title), ['電波なしで追加'], '手元には見えている');
      assert.match(api.syncStatus(data), /^同期できません · 未送信 1件/);
      await ctl('/__fail?mode=ok');
      assert.strictEqual(await api.syncNow(data), true);
      assert.strictEqual(data.pending.length, 0);
      assert.match(api.syncStatus(data), /^同期 \d+:\d\d$/);
      assert.deepStrictEqual((await serverItems()).map((t) => t.title), ['電波なしで追加']);
    });

    await test('POST が通らない環境では、GET の予備の経路で送れる', async () => {
      await reset();
      const { api, registry } = await loadTodo(Object.assign({ scriptPath: SCRIPT, syncUrl: URL }, tmpDirs()));
      const data = await api.loadData();
      await ctl('/__fail?mode=nopost');
      api.queueOp(data, { op: 'add', id: 'i-b', title: 'GET で届く', due: '2026-12-31', createdAt: Date.now() });
      assert.strictEqual(await api.syncNow(data), true);
      assert.ok(registry.logs.some((l) => l === 'HTTP POST → 405'));
      assert.deepStrictEqual((await serverItems()).map((t) => [t.title, t.due]), [['GET で届く', '2026-12-31']]);
    });

    await test('URL が違う（窓口でない）ときは「同期できません」で、操作は残る', async () => {
      await reset();
      const { api } = await loadTodo(Object.assign({ scriptPath: SCRIPT, syncUrl: srv.base + '/wrong' }, tmpDirs()));
      const data = await api.loadData();
      api.queueOp(data, { op: 'add', id: 'i-c', title: 'x', createdAt: 1 });
      assert.strictEqual(await api.syncNow(data), false);
      assert.match(data.syncError, /読める返事がありません/);
      assert.strictEqual(data.pending.length, 1);
    });

    await test('syncUrl が空なら通信せず、今までどおり手元だけで動く', async () => {
      const { api, registry } = await loadTodo(Object.assign({ scriptPath: SCRIPT, syncUrl: '' }, tmpDirs()));
      const data = await api.loadData();
      api.queueOp(data, { op: 'add', id: 'i-d', title: '手元だけ', createdAt: 1 });
      assert.strictEqual(await api.syncNow(data), false);
      assert.strictEqual(api.syncStatus(data), '');
      assert.ok(!registry.logs.some((l) => l.indexOf('HTTP') === 0));
    });

    await test('ウィジェットで完了を押す → 窓口に届く。10秒以内にもう一度押すと元に戻る', async () => {
      await reset();
      const dirs = tmpDirs();
      // 先にアプリで1件足して同期しておく
      const first = await loadTodo(Object.assign({ scriptPath: SCRIPT, syncUrl: URL }, dirs));
      const d0 = await first.api.loadData();
      first.api.queueOp(d0, { op: 'add', id: 'i-w', title: 'シフト希望を出す', due: '2026-12-10', createdAt: 1 });
      await first.api.syncNow(d0);
      first.api.saveData(d0);

      const press = async () => {
        const t = await loadTodo(Object.assign({ scriptPath: SCRIPT, syncUrl: URL, config: { runsInWidget: true, widgetFamily: 'small' },
          args: { widgetAction: { id: 'done:i-w' } } }, dirs));
        await t.api.main();
        return t.registry.widgets[0];
      };
      let w = await press();
      assert.deepStrictEqual((await serverItems()).map((t) => t.done), [true]);
      assert.ok(w.texts().includes('シフト希望を出す'), '押した直後は取り消せるように表示に残る');
      assert.ok(w.actions().some((a) => a.label === 'シフト希望を出すを元に戻す'));
      w = await press();
      assert.deepStrictEqual((await serverItems()).map((t) => t.done), [false]);
      assert.ok(w.actions().some((a) => a.label === 'シフト希望を出すを完了'));
    });

    await test('ウィジェットは通信できなくても手元の一覧で描く', async () => {
      await reset();
      const dirs = tmpDirs();
      const first = await loadTodo(Object.assign({ scriptPath: SCRIPT, syncUrl: URL }, dirs));
      const d0 = await first.api.loadData();
      first.api.queueOp(d0, { op: 'add', id: 'i-x', title: '牛乳を買う', due: '', createdAt: 1 });
      await first.api.syncNow(d0);
      first.api.saveData(d0);
      await ctl('/__fail?mode=down');
      const t = await loadTodo(Object.assign({ scriptPath: SCRIPT, syncUrl: URL, config: { runsInWidget: true, widgetFamily: 'small' } }, dirs));
      await t.api.main();
      assert.deepStrictEqual(t.registry.widgets[0].texts(), ['TODO', '牛乳を買う']);
    });

    await test('アプリ画面：追加・完了・削除が窓口に届き、ほかの端末の変更が画面に出る', async () => {
      await reset();
      const dirs = tmpDirs();
      const t = await loadTodo(Object.assign({ scriptPath: SCRIPT, syncUrl: URL, configOverrides: { appSyncEverySeconds: 3 } }, dirs));
      const running = t.api.main();
      await sleep(300);
      const wv = t.registry.webviews[0];
      assert.ok(wv, '画面が開く');
      wv.type('レポート提出', '2026-12-06');
      wv.type('洗剤を買う');
      await sleep(2600);                                    // 手が止まって 1.5 秒たったら送る
      assert.deepStrictEqual((await serverItems()).map((x) => [x.title, x.due]), [['レポート提出', '2026-12-06'], ['洗剤を買う', '']]);
      assert.match(wv.status(), /^同期 \d+:\d\d$/);
      // Windows 側で1件足し、1件を完了にしたことにする
      const items = await serverItems();
      await fetch(URL, { method: 'POST', body: JSON.stringify({ ops: [
        { op: 'add', id: 'w-1', title: 'Windows で追加', due: '', createdAt: Date.now() },
        { op: 'set', id: items[1].id, done: true, at: Date.now() }] }) });
      await sleep(3800);                                    // 3 秒ごとに取りに行く
      const rows = wv.rows();
      assert.deepStrictEqual(rows.map((r) => [r.title, r.done]), [['レポート提出', false], ['Windows で追加', false], ['洗剤を買う', true]]);
      // 画面で完了・削除して閉じる → 閉じるときに送る
      rows[0].check();
      wv.rows().find((r) => r.title === 'Windows で追加').remove();
      wv.close();
      await running;
      assert.deepStrictEqual((await serverItems()).map((x) => [x.title, x.done]), [['レポート提出', true], ['洗剤を買う', true]]);
      const saved = JSON.parse(fs.readFileSync(path.join(dirs.localDir, 'todo-data.json'), 'utf8'));
      assert.strictEqual(saved.pending.length, 0);
    });

    await test('アプリ画面：同期の最中に押した変更も失われない', async () => {
      await reset();
      const dirs = tmpDirs();
      const t = await loadTodo(Object.assign({ scriptPath: SCRIPT, syncUrl: URL, configOverrides: { appSyncEverySeconds: 1 } }, dirs));
      const running = t.api.main();
      await sleep(200);
      const wv = t.registry.webviews[0];
      for (let i = 0; i < 8; i++) { wv.type('連打 ' + i); await sleep(170); }
      wv.close();
      await running;
      const titles = (await serverItems()).map((x) => x.title).sort();
      assert.deepStrictEqual(titles, ['連打 0', '連打 1', '連打 2', '連打 3', '連打 4', '連打 5', '連打 6', '連打 7']);
    });

    await test('期日が読めない行（シートに「あした」）は、画面で「期日: あした」と出す', async () => {
      await reset();
      await ctl('/__edit', [[false, '買い物', 'あした', 's-1', '', '', '']]);
      const t = await loadTodo(Object.assign({ scriptPath: SCRIPT, syncUrl: URL }, tmpDirs()));
      const running = t.api.main();
      await sleep(600);
      const wv = t.registry.webviews[0];
      assert.deepStrictEqual(wv.rows().map((r) => [r.title, r.due]), [['買い物', '期日: あした']]);
      wv.close();
      await running;
    });
  } finally {
    srv.proc.kill();
  }
  console.log('\n' + passed + ' 件すべて通過');
})().catch((e) => { console.error(e); process.exit(1); });
