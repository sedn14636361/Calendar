// ToDoSync.gs の単体テスト（node widget/tests/test_apps_script.js）
'use strict';
const assert = require('assert');
const { FakeSpreadsheet, loadGs, parseDate } = require('./gas_runtime');

let passed = 0;
function test(name, fn) {
  try { fn(); passed++; console.log('ok  ' + name); }
  catch (e) { console.log('NG  ' + name); throw e; }
}
function fresh() {
  const ss = new FakeSpreadsheet('Asia/Tokyo');
  return { ss, gs: loadGs(ss) };
}
const T0 = Date.UTC(2026, 11, 9, 3, 0, 0);   // 2026-12-09 12:00 JST

test('初回はシートを作り、空の一覧を返す', () => {
  const { ss, gs } = fresh();
  const r = gs.get();
  assert.strictEqual(r.ok, true);
  assert.deepStrictEqual(r.items, []);
  const sh = ss.getSheetByName('ToDo');
  assert.deepStrictEqual(sh.getRange(1, 1, 1, 7).getValues()[0], ['完了', '内容', '期日', 'id', '作成', '完了日時', '更新']);
  assert.ok(ss.getSheetByName('削除済み').hidden, '削除済みのシートは隠す');
});

test('追加・完了・書き換え・削除が当たる', () => {
  const { gs } = fresh();
  let r = gs.post({ ops: [
    { op: 'add', id: 'i-1', title: 'レポート提出', due: '2026-12-10', createdAt: T0 },
    { op: 'add', id: 'w-1', title: '洗剤を買う', due: '', createdAt: T0 + 1 },
  ] });
  assert.strictEqual(r.applied, 2);
  assert.deepStrictEqual(r.items.map((t) => [t.id, t.title, t.due, t.done]), [
    ['i-1', 'レポート提出', '2026-12-10', false], ['w-1', '洗剤を買う', '', false]]);
  assert.strictEqual(r.items[0].createdAt, T0);
  r = gs.post({ ops: [{ op: 'set', id: 'i-1', done: true, at: T0 + 5000 }] });
  assert.strictEqual(r.items[0].done, true);
  assert.strictEqual(r.items[0].doneAt, T0 + 5000);
  r = gs.post({ ops: [{ op: 'set', id: 'i-1', done: false, at: T0 + 6000 }] });
  assert.strictEqual(r.items[0].done, false);
  assert.strictEqual(r.items[0].doneAt, null);
  r = gs.post({ ops: [{ op: 'edit', id: 'w-1', title: '柔軟剤も買う', due: '12/24' }] });
  assert.deepStrictEqual([r.items[1].title, r.items[1].due], ['柔軟剤も買う', '2026-12-24']);
  r = gs.post({ ops: [{ op: 'remove', id: 'i-1' }] });
  assert.deepStrictEqual(r.items.map((t) => t.id), ['w-1']);
});

test('⑤ 同じ追加を送り直しても1行だけ', () => {
  const { ss, gs } = fresh();
  const add = { op: 'add', id: 'i-9', title: '本を返却', due: '', createdAt: T0 };
  gs.post({ ops: [add] });
  const r = gs.post({ ops: [add, add] });
  assert.strictEqual(r.applied, 0);
  assert.strictEqual(r.items.length, 1);
  assert.strictEqual(ss.getSheetByName('ToDo').getLastRow(), 2);
});

test('② 片方で完了、もう片方で削除 → 削除が勝つ（順番がどちらでも）', () => {
  for (const order of [['set', 'remove'], ['remove', 'set']]) {
    const { gs } = fresh();
    gs.post({ ops: [{ op: 'add', id: 'x', title: 'a', createdAt: T0 }] });
    const ops = { set: { op: 'set', id: 'x', done: true, at: T0 }, remove: { op: 'remove', id: 'x' } };
    gs.post({ ops: [ops[order[0]]] });
    const r = gs.post({ ops: [ops[order[1]]] });
    assert.deepStrictEqual(r.items, [], order.join('→'));
  }
});

test('消したものは、追加の送り直しが後から届いても復活しない', () => {
  const { gs } = fresh();
  const add = { op: 'add', id: 'i-3', title: '定期券を更新', createdAt: T0 };
  gs.post({ ops: [add] });                       // iPhone の追加（返事は失われたとする）
  gs.post({ ops: [{ op: 'remove', id: 'i-3' }] }); // Windows で削除
  const r = gs.post({ ops: [add] });             // iPhone が送り直す
  assert.deepStrictEqual(r.items, []);
});

test('③ シートに手で足した行（内容だけ）に id が付き、次からも同じ id', () => {
  const { ss, gs } = fresh();
  gs.get();
  const sh = ss.getSheetByName('ToDo');
  sh.getRange(2, 1, 1, 7).setValues([['', '牛乳を買う', '', '', '', '', '']]);
  const r1 = gs.get();
  assert.strictEqual(r1.items.length, 1);
  assert.match(r1.items[0].id, /^s-[0-9a-f]{12}$/);
  assert.strictEqual(r1.items[0].title, '牛乳を買う');
  assert.strictEqual(sh.get(2, 4), r1.items[0].id, 'id をシートに書き戻す');
  assert.strictEqual(sh.get(2, 1), false, '完了の列はチェックボックス（未チェック）になる');
  const r2 = gs.get();
  assert.strictEqual(r2.items[0].id, r1.items[0].id);
});

test('④ 期日のいろいろな書き方', () => {
  const { ss, gs } = fresh();
  gs.get();
  const sh = ss.getSheetByName('ToDo');
  const asDate = parseDate('2026-12-20', 'Asia/Tokyo', 'yyyy-MM-dd');   // シートで日付として入っているもの
  const rows = [
    [false, 'A', asDate, 'a', '', '', ''],
    [false, 'B', '2026-12-20', 'b', '', '', ''],
    [false, 'C', '12/20', 'c', '', '', ''],
    [false, 'D', '２０２６／１２／２０', 'd', '', '', ''],
    [false, 'E', 'あした', 'e', '', '', ''],
    [false, 'F', '2026-02-30', 'f', '', '', ''],
  ];
  sh.getRange(2, 1, rows.length, 7).setValues(rows);
  const r = gs.get();
  const due = {};
  r.items.forEach((t) => { due[t.id] = t.due; });
  // 「12/20」の年は今年（テストを実行した年）として読む
  const y = new Date().toLocaleString('en-US', { timeZone: 'Asia/Tokyo', year: 'numeric' });
  assert.deepStrictEqual(due, { a: '2026-12-20', b: '2026-12-20', c: y + '-12-20', d: '2026-12-20', e: '', f: '' });
  assert.strictEqual(r.items.find((t) => t.id === 'e').dueRaw, 'あした');
  assert.strictEqual(sh.get(6, 3), 'あした', '読めない期日もシートの値は書き換えない');
});

test('完了の列に手で書いた「済」も完了とみなす', () => {
  const { ss, gs } = fresh();
  gs.get();
  ss.getSheetByName('ToDo').getRange(2, 1, 2, 7).setValues([
    ['済', '済の行', '', 'p', '', '', ''], [true, 'チェックの行', '', 'q', '', '', '']]);
  const r = gs.get();
  assert.deepStrictEqual(r.items.map((t) => t.done), [true, true]);
});

test('チェックボックスだけの行・途中の空行は読み飛ばし、書き戻すときに詰める', () => {
  const { ss, gs } = fresh();
  gs.get();
  const sh = ss.getSheetByName('ToDo');
  sh.getRange(2, 1, 4, 7).setValues([
    [false, 'A', '', 'a', '', '', ''],
    [false, '', '', '', '', '', ''],
    ['', '', '', '', '', '', ''],
    [false, 'B', '', 'b', '', '', ''],
  ]);
  sh.getRange(6, 1, 5, 1).insertCheckboxes();   // 下にチェックボックスだけの行が続く
  let r = gs.get();
  assert.deepStrictEqual(r.items.map((t) => t.id), ['a', 'b']);
  r = gs.post({ ops: [{ op: 'set', id: 'b', done: true, at: T0 }] });
  assert.deepStrictEqual(r.items.map((t) => [t.id, t.done]), [['a', false], ['b', true]]);
  assert.strictEqual(sh.get(3, 2), 'B', '空行を詰めて書き戻す');
  assert.strictEqual(sh.getLastRow(), 3);
});

test('操作が無ければ ToDo のシートは書き換えない', () => {
  const { ss, gs } = fresh();
  gs.post({ ops: [{ op: 'add', id: 'a', title: 'A', createdAt: T0 }] });
  const sh = ss.getSheetByName('ToDo');
  const before = sh.writes;
  gs.get();
  gs.post({ ops: [] });
  assert.strictEqual(sh.writes, before);
});

test('おかしな操作は無視する（題名が空・id が無い・知らない種類・無い id の完了）', () => {
  const { gs } = fresh();
  const r = gs.post({ ops: [
    { op: 'add', id: 'a', title: '   ' }, { op: 'add', title: 'id なし' }, { op: 'fly', id: 'a' },
    { op: 'set', id: 'nope', done: true }, null, 'x',
  ] });
  assert.strictEqual(r.ok, true);
  assert.strictEqual(r.applied, 0);
  assert.deepStrictEqual(r.items, []);
});

test('GET の予備の経路（?ops=…）でも同じに当たる', () => {
  const { gs } = fresh();
  const r = gs.get({ ops: JSON.stringify([{ op: 'add', id: 'g', title: 'GET で追加', createdAt: T0 }]) });
  assert.deepStrictEqual(r.items.map((t) => t.title), ['GET で追加']);
});

test('読めない本文・配列でない ops はエラーを返す', () => {
  const { gs } = fresh();
  assert.strictEqual(gs.post('{壊れた').ok, false);
  assert.strictEqual(gs.post({ ops: 'x' }).ok, false);
  assert.strictEqual(gs.get({ ops: '{' }).ok, false);
});

test('削除済みの記録は上限（1000件）を超えたら古いものから捨てる', () => {
  const { ss, gs } = fresh();
  for (let k = 0; k < 3; k++) {
    const ops = [];
    for (let i = 0; i < 400; i++) ops.push({ op: 'remove', id: 'd-' + k + '-' + i });
    assert.strictEqual(gs.post({ ops }).ok, true);
  }
  const del = ss.getSheetByName('削除済み');
  assert.strictEqual(del.getLastRow(), 1 + 1000);
  assert.strictEqual(del.get(2, 1), 'd-0-200');
  assert.strictEqual(del.get(1001, 1), 'd-2-399');
});

test('混み合っているとき（ロックが取れない）はエラーで返す', () => {
  const { gs } = fresh();
  gs.lockState.held = true;
  const r = gs.get();
  assert.strictEqual(r.ok, false);
  assert.match(r.error, /混み合って/);
});

test('= + - @ で始まる題名・id は数式にせず、文字のまま入れる', () => {
  const { ss, gs } = fresh();
  const titles = ['=SUM(1,2)', '=IMPORTDATA("https://example.com")', '+81 に電話', '-買い物', '@田中さんに連絡'];
  const ops = titles.map((t, i) => ({ op: 'add', id: 'i-' + i, title: t, due: '', createdAt: T0 + i }));
  ops.push({ op: 'add', id: '=id', title: 'id が = で始まる', due: '', createdAt: T0 + 9 });
  let r = gs.post({ ops });
  assert.deepStrictEqual(r.items.map((t) => t.title), titles.concat(['id が = で始まる']));
  const cells = ss.getSheetByName('ToDo').getRange(2, 1, 6, 7).getValues();
  assert.deepStrictEqual(cells.map((row) => row[1]), titles.concat(['id が = で始まる']), 'シートにも文字のまま入る');
  assert.strictEqual(cells[5][3], '=id');
  // 読み戻して書き直しても変わらない（次の操作でシート全体を書き直すため）
  r = gs.post({ ops: [{ op: 'set', id: 'i-0', done: true, at: T0 + 100 }] });
  assert.strictEqual(r.items[0].title, '=SUM(1,2)');
  // 削除済みのシートにも文字のまま入る
  r = gs.post({ ops: [{ op: 'remove', id: '=id' }] });
  assert.strictEqual(ss.getSheetByName('削除済み').getRange(2, 1, 1, 2).getValues()[0][0], '=id');
});

console.log('\n' + passed + ' 件すべて通過');
