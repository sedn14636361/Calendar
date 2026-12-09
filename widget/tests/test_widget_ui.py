"""ウィジェットの画面の操作のテスト（仮想画面で動かす）

    xvfb-run -a python3 -m unittest widget/tests/test_widget_ui.py

ToDo は偽の窓口（fake_gas_server.js。中身は本物の ToDoSync.gs）に本当につなぐ。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import unittest
import urllib.request
from datetime import date, datetime

os.environ["TZ"] = "Asia/Tokyo"
if hasattr(time, "tzset"):
    time.tzset()

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import calendar_widget as cw  # noqa: E402
import widget_core as core  # noqa: E402
from test_widget_core import CAL_A, CAL_B, FakeService  # noqa: E402


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class UITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proc = subprocess.Popen(["node", os.path.join(HERE, "fake_gas_server.js"), "0"],
                                    stdout=subprocess.PIPE, text=True)
        cls.base = "http://127.0.0.1:" + cls.proc.stdout.readline().split()[1]
        cls.url = cls.base + "/macros/s/test/exec"

    @classmethod
    def tearDownClass(cls):
        cls.proc.kill()
        cls.proc.wait()

    def setUp(self):
        urllib.request.urlopen(urllib.request.Request(self.base + "/__edit", data=b"[]")).read()
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.clock = Clock(datetime(2026, 12, 9, 14, 39))
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        cfg = dict(core.DEFAULTS, calendar_ids=["a", "b"])
        src = core.CalendarSource("x.json", ["a", "b"], service=FakeService({"a": CAL_A, "b": CAL_B}))
        self.todo = core.TodoStore(os.path.join(self.dir, "todo.json"), self.url)
        self.w = cw.CalendarWidget(self.root, cfg, src, None, self.todo, core.load_holidays(), now_fn=self.clock,
                                   state_path=os.path.join(self.dir, "state.json"),
                                   cache_path=os.path.join(self.dir, "cache.json"), background=False)
        self.w.refresh_calendar()
        self.root.update()

    def server(self):
        with urllib.request.urlopen(self.url) as r:
            return json.loads(r.read())["items"]

    def labels(self, widget):
        return [c.cget("text") for c in self.w._all_children(widget) if isinstance(c, tk.Label)]

    def type_todo(self, title, due=""):
        for e, v in ((self.w.e_title, title), (self.w.e_due, due)):
            e.event_generate("<FocusIn>")
            e.delete(0, "end")
            e.insert(0, v)
        self.w.add_todo()

    def test_add_toggle_remove_reaches_server(self):
        self.type_todo("レポート提出", "明日")
        self.type_todo("洗剤を買う")
        self.assertIn("未送信 2件", self.w.todo_status.cget("text"))
        self.w.sync_todo()
        self.assertEqual([(t["title"], t["due"]) for t in self.server()],
                         [("レポート提出", "2026-12-10"), ("洗剤を買う", "")])
        self.assertRegex(self.w.todo_status.cget("text"), r"^同期 \d+:\d\d$")
        items = {t["title"]: t for t in self.todo.snapshot()["items"]}
        self.w.toggle_todo(items["洗剤を買う"])
        self.w.remove_todo(items["レポート提出"])
        self.w.sync_todo()
        self.assertEqual([(t["title"], t["done"]) for t in self.server()], [("洗剤を買う", True)])
        texts = self.labels(self.w.todo_inner)
        self.assertIn("完了 1件", texts)
        self.assertEqual(self.w.todo_count.cget("text"), "未完了 0件")
        # 入力欄は空に戻る（文字が入ったまま残らない）
        self.assertEqual(self.w._entry_value(self.w.e_title), "")

    def test_bad_due_is_rejected(self):
        self.type_todo("予定を決める", "来週")
        self.assertEqual(self.todo.snapshot()["items"], [])
        self.assertIn("12/20", self.w.todo_status.cget("text"))
        self.assertEqual(self.w._entry_value(self.w.e_title), "予定を決める")   # 書いた題名は消さない

    def test_changes_from_other_device_appear(self):
        body = json.dumps({"ops": [{"op": "add", "id": "i-1", "title": "iPhone で追加", "due": "2026-12-08",
                                    "createdAt": 1}]}).encode()
        urllib.request.urlopen(urllib.request.Request(self.url, data=body)).read()
        self.w.sync_todo()
        texts = self.labels(self.w.todo_inner)
        self.assertIn("iPhone で追加", texts)
        self.assertIn("期限切れ · 12/8", texts)

    def test_today_section(self):
        texts = self.labels(self.w.today_box)
        self.assertEqual(texts[:2], ["TODAY", "3件"])
        self.assertIn("進行中 〜17:00", texts)          # 14:39 はバイト（13:00–17:00）の最中

    def test_select_day_and_month_move(self):
        self.w.select(date(2026, 12, 22))
        self.assertIn("冬至", self.labels(self.w.detail_box))
        self.w.select(date(2026, 12, 22))             # もう一度押すと閉じる
        self.assertIn("UPCOMING", self.labels(self.w.detail_box))
        self.w.move_month(1)
        self.assertEqual(self.w.shown, date(2027, 1, 1))
        self.assertIn((2027, 1), self.w.months)        # 表示した月を読みに行く
        self.w.select(date(2027, 1, 11))
        self.assertIn(" · 成人の日", self.labels(self.w.detail_box))
        self.w.move_month(-14)
        self.assertEqual(self.w.shown, date(2025, 11, 1))
        self.w.go_today()
        self.assertEqual(self.w.shown, date(2026, 12, 1))

    def test_day_rollover(self):
        self.clock.t = datetime(2026, 12, 10, 0, 0, 3)
        self.w._tick()
        self.assertEqual(self.w.today, date(2026, 12, 10))
        texts = self.labels(self.w.tiles)
        self.assertIn("10", texts)
        self.assertIn("木曜日", texts)
        # 年をまたぐ
        self.clock.t = datetime(2027, 1, 1, 0, 0, 3)
        self.w._tick()
        self.assertEqual(self.w.shown, date(2027, 1, 1))
        self.assertIn("元日", self.labels(self.w.tiles))

    def test_cache_used_on_next_start(self):
        # 2回目の起動で通信できなくても、前回の予定が出る
        root2 = tk.Tk()
        self.addCleanup(root2.destroy)
        src = core.CalendarSource("x.json", ["a"], service=FakeService({"a": RuntimeError("offline")}))
        w2 = cw.CalendarWidget(root2, dict(core.DEFAULTS, calendar_ids=["a"]), src, None, self.todo, {},
                               now_fn=self.clock, state_path=None, cache_path=os.path.join(self.dir, "cache.json"),
                               background=False)
        w2.refresh_calendar()
        texts = self.labels(w2.today_box)
        self.assertIn("ゼミ", texts)
        self.assertIn("更新できませんでした", w2.foot_left.cget("text"))

    def test_window_position_saved(self):
        self.w._drag = (10, 10)
        self.w._drag_end(None)
        with open(os.path.join(self.dir, "state.json"), encoding="utf-8") as f:
            state = json.load(f)
        self.assertEqual(set(state), {"x", "y", "topmost"})


if __name__ == "__main__":
    unittest.main()
