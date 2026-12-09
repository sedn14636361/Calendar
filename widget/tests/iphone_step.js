// Python のテストから iPhone の ToDo.js を1手だけ動かすための小さな入口（テスト用）。
//   node iphone_step.js <保存先のフォルダ> '<命令の JSON>'
//   命令: {"url": "...", "ops": [...], "sync": true}
//   → 操作を積み、sync なら同期し、保存して、データを JSON で出す
'use strict';
const path = require('path');
const { loadTodo } = require('./scriptable_fakes');

(async () => {
  const dir = process.argv[2];
  const cmd = JSON.parse(process.argv[3]);
  const { api } = await loadTodo({
    scriptPath: path.join(__dirname, '..', 'iphone', 'ToDo.js'),
    icloudDir: path.join(dir, 'icloud'), localDir: path.join(dir, 'local'), syncUrl: cmd.url || '',
  });
  const data = await api.loadData();
  (cmd.ops || []).forEach((op) => api.queueOp(data, op));
  if (cmd.sync) await api.syncNow(data);
  api.saveData(data);
  process.stdout.write(JSON.stringify({ data, status: api.syncStatus(data) }));
})().catch((e) => { console.error(e); process.exit(1); });
