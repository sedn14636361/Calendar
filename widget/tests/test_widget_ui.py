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
        out = []
        for c in self.w._all_children(widget):
            if isinstance(c, tk.Label):
                out.append(c.cget("text"))
            elif isinstance(c, tk.Canvas):              # 日付・天気の帯は Canvas に字を描く
                out += [c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text"]
        return out

    def type_todo(self, title, due=None):
        e = self.w.e_title
        e.event_generate("<FocusIn>")
        e.delete(0, "end")
        e.insert(0, title)
        if due:
            self.w.set_due(due)
        self.w.add_todo()

    def test_add_toggle_remove_reaches_server(self):
        self.type_todo("レポート提出", date(2026, 12, 10))
        self.type_todo("洗剤を買う")
        self.assertIn("未送信 2件", self.w.todo_status.cget("text"))
        self.w.sync_todo()
        self.assertEqual([(t["title"], t["due"]) for t in self.server()],
                         [("レポート提出", "2026-12-10"), ("洗剤を買う", "")])
        self.assertEqual(self.w.todo_status.cget("text"), "")       # うまくいっているときは何も出さない
        items = {t["title"]: t for t in self.todo.snapshot()["items"]}
        self.w.toggle_todo(items["洗剤を買う"])
        self.w.remove_todo(items["レポート提出"])
        self.w.sync_todo()
        self.assertEqual([(t["title"], t["done"]) for t in self.server()], [("洗剤を買う", True)])
        texts = self.labels(self.w.todo_inner)
        self.assertIn("完了 1件", texts)
        self.assertEqual(self.w.todo_count.cget("text"), "未完了 0件")
        # 入力欄は空に戻る（文字が入ったまま残らない）。期日も空に戻る
        self.assertEqual(self.w._entry_value(self.w.e_title), "")
        self.assertEqual(self.w.due, "")

    def test_due_picker(self):
        # 期日の欄を押すと小さなカレンダーが開き、日を選ぶと欄に入って閉じる
        self.w.open_picker()
        self.root.update()
        self.assertIsNotNone(self.w.picker)
        cv = self.w.pick_cv
        self.assertEqual(cv.find_withtag("p2026-12-08"), ())          # 過ぎた日は選べない
        self.assertNotEqual(cv.find_withtag("p2026-12-20"), ())
        self.w.set_due(date(2026, 12, 20), close=True)
        self.root.update()
        self.assertIsNone(self.w.picker)
        self.assertEqual(self.w.due, "2026-12-20")
        self.assertEqual(self.w.due_cv.itemcget("due_t", "text"), "12/20（日）")
        self.type_todo("予定を決める")
        self.assertEqual([(t["title"], t["due"]) for t in self.todo.snapshot()["items"]],
                         [("予定を決める", "2026-12-20")])
        # 月を戻すのは今月まで
        self.w.open_picker()
        self.w._pick_move(-1)
        self.assertEqual(self.w.pick_month, date(2026, 12, 1))
        self.w._pick_move(1)
        self.assertEqual(self.w.pick_month, date(2027, 1, 1))
        self.w.set_due(None, close=True)
        self.assertEqual(self.w.due_cv.itemcget("due_t", "text"), "期日")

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
        self.assertEqual(texts[:2], ["TODAY", "+2"])                 # 出ていない予定の数
        self.assertIn("Now – 17:00", texts)             # 14:39 はバイト（13:00–17:00）の最中

    def test_minimal_texts(self):
        # 時計は数字だけ。更新の時刻・天気の出典は出さない
        cv = self.w.clock_cv
        texts = [cv.itemcget(i, "text") for i in cv.find_withtag("clk_h") + cv.find_withtag("clk_c") + cv.find_withtag("clk_m")]
        self.assertEqual("".join(texts), "14:39")                  # 時計の欄は数字だけ（ピンと歯車は窓の右上）
        self.assertEqual(cv.itemcget("clk_s", "text"), "00")       # 横に秒
        self.assertEqual(len([i for i in cv.find_all() if cv.type(i) == "text"]), 4)
        self.assertEqual(self.w.foot_left.cget("text"), "")
        # カレンダーに天気は描かない（天気があっても）
        self.w.weather = {"temp": 8, "code": 0, "daily": {"2026-12-10": {"code": 61, "max": 9, "min": 3, "pop": 80}}}
        self.w.render_calendar()
        texts = [self.w.cal_cv.itemcget(i, "text") for i in self.w.cal_cv.find_all()
                 if self.w.cal_cv.type(i) == "text"]
        self.assertIn("December 2026", texts)
        lines = [i for i in self.w.cal_cv.find_all() if self.w.cal_cv.type(i) == "line"]
        self.assertEqual(lines, [])                     # 天気のアイコン（線で描く）が無い

    def test_band_text_edges_line_up(self):
        # 大きな日付の数字のてっぺん・基準線と、横の1行目のてっぺん・最後の行の基準線が同じ高さ
        dt = self.w.tiles_cv[0]
        big = self.w.band_font(60, bold=True)
        items = {dt.itemcget(i, "text"): i for i in dt.find_all() if dt.type(i) == "text"}
        top_of = lambda i, f: dt.coords(i)[1] + f.metrics("ascent") - self.w.cap(f)
        base_of = lambda i, f: dt.coords(i)[1] + f.metrics("ascent")
        self.assertAlmostEqual(top_of(items["9"], big), top_of(items["2026"], self.w.band_font(17)), delta=1)
        self.assertAlmostEqual(base_of(items["9"], big), base_of(items["12"], self.w.band_font(34, bold=True)), delta=1)
        self.assertAlmostEqual(base_of(items["9"], big), base_of(items["Wednesday"], self.w.band_font(19, bold=True)), delta=1)
        self.assertEqual(sorted(items), ["12", "2026", "9", "Wednesday"])          # 年月日と曜日だけ
        self.assertEqual(dt.coords(items["2026"])[0], dt.coords(items["12"])[0])     # 年と月は左端をそろえる

    def test_clock_minute_change(self):
        self.clock.t = datetime(2026, 12, 9, 14, 40, 27)
        self.w.render_clock()
        cv = self.w.clock_cv
        texts = [cv.itemcget(i, "text") for i in cv.find_withtag("clk_h") + cv.find_withtag("clk_c") + cv.find_withtag("clk_m")]
        self.assertEqual("".join(texts), "14:40")
        self.assertEqual(cv.itemcget("clk_s", "text"), "27")
        self.w.blink_colon(1)
        self.assertEqual(cv.itemcget("clk_c", "fill"), cw.C["faint"])

    def test_select_day_and_month_move(self):
        self.w.select(date(2026, 12, 22))
        self.assertIn("冬至", self.labels(self.w.detail_box))
        self.w.select(date(2026, 12, 22))             # もう一度押すと閉じる
        self.assertIn("UPCOMING", self.labels(self.w.detail_box))
        self.w.select(date(2026, 12, 22))
        self.assertIn("Tue, Dec 22", self.labels(self.w.detail_box))
        self.w.select(None)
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
        self.assertIn("Thursday", texts)
        # 年をまたぐ
        self.clock.t = datetime(2027, 1, 1, 0, 0, 3)
        self.w._tick()
        self.assertEqual(self.w.shown, date(2027, 1, 1))
        self.assertIn("2027", self.labels(self.w.tiles))
        self.assertIn("1", self.labels(self.w.tiles))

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
        self.assertIn("バイト", texts)                   # TODAY は1件（14:39 に進行中の予定）
        self.assertIn("Update failed", w2.foot_left.cget("text"))

    def test_todo_hover_highlights_due_on_calendar(self):
        self.type_todo("レポート提出", date(2026, 12, 12))
        self.type_todo("洗剤を買う")
        self.root.update()
        cv = self.w.cal_cv
        t = next(i for i in self.todo.snapshot()["items"] if i["title"] == "レポート提出")
        self.w.highlight_due(t, True)
        self.assertTrue(cv.find_withtag("duehl_2026-12-12"))                 # 12日に淡い丸が敷かれる
        # 丸は日付の数字より下（数字は読める）
        order = cv.find_all()
        text = [i for i in order if cv.type(i) == "text" and cv.itemcget(i, "text") == "12"][0]
        self.assertLess(order.index(cv.find_withtag("duehl_2026-12-12")[0]), order.index(text))
        self.w.highlight_due(t, False)
        # 期日なし・ほかの月は何もしない
        before = len(cv.find_all())
        self.w.highlight_due(next(i for i in self.todo.snapshot()["items"] if i["title"] == "洗剤を買う"), True)
        self.w.highlight_due({"title": "x", "due": "2027-01-05"}, True)
        self.assertEqual(len(cv.find_all()), before)

    def test_today_more_opens_all_events(self):
        self.w.refresh_calendar()
        self.root.update()
        # TODAY は1件だけ。右上は「ほかに何件あるか」
        self.assertEqual(self.labels(self.w.today_box).count("Now – 17:00"), 1)
        self.assertEqual(self.w.today_more.cget("text"), "+2")
        # 押すと、今日の予定を全部並べた欄が開く
        self.w.toggle_today_panel()
        self.root.update()
        texts = self.labels(self.w.today_panel)
        for t in ("ゼミ", "バイト", "夕食"):
            self.assertIn(t, texts)
        # 外を押すと閉じる
        self.w._click_anywhere(type("Ev", (), {"widget": self.w.todo_count})())
        self.assertIsNone(self.w.today_panel)
        # もう一度押して開き、Esc でも閉じる
        self.w.toggle_today_panel()
        self.w._escape()
        self.assertIsNone(self.w.today_panel)

    def test_pinned_widget_cannot_be_dragged(self):
        self.root.geometry("+100+100")
        self.root.update()
        def drag(dx):
            x0, y0 = self.root.winfo_x(), self.root.winfo_y()
            ev = lambda x: type("Ev", (), {"widget": self.w.tiles, "x_root": x, "y_root": y0 + 20})()
            self.w._drag_start(ev(x0 + 20))
            self.w._drag_move(ev(x0 + 20 + dx))
            self.w._drag_end(ev(x0 + 20 + dx))
            self.root.update()
            return self.root.winfo_x() - x0
        self.w.pinned.set(True)
        self.assertEqual(drag(50), 0)              # 留めているあいだは動かない
        self.w.pinned.set(False)
        self.assertEqual(drag(50), 50)             # 外すと動かせる

    def test_todo_scrolls_only_when_needed(self):
        self.root.geometry("+0+0")
        self.root.update()
        Ev = lambda d: type("Ev", (), {"delta": d, "num": 0})()
        # 少ないうちは、上にも下にも動かない
        self.type_todo("ひとつめ")
        self.root.update()
        for d in (120, -120):
            self.w._wheel(Ev(d))
            self.root.update()
            self.assertEqual(self.w.todo_cv.yview()[0], 0.0)
        # 欄に入りきらなくなったら、下へは動き、上は一番上で止まる
        for i in range(12):
            self.type_todo(f"やること {i}")
        self.root.update()
        self.w._wheel(Ev(120))
        self.root.update()
        self.assertEqual(self.w.todo_cv.yview()[0], 0.0)
        self.w._wheel(Ev(-120))
        self.root.update()
        self.assertGreater(self.w.todo_cv.yview()[0], 0.0)

    def test_new_task_does_not_stay_in_typing_state(self):
        e = self.w.e_title
        # 入力欄を押して何も書かずに外を押すと、「New task」の案内に戻る
        e.event_generate("<FocusIn>")
        self.assertEqual(e.get(), "")
        self.w._click_anywhere(type("Ev", (), {"widget": self.w.todo_count})())
        self.assertEqual(e.get(), "やることを入力")
        self.assertEqual(e.cget("fg"), cw.C["sub"])
        # 書きかけの文字は、外を押しても消さない
        e.event_generate("<FocusIn>")
        e.insert(0, "書きかけ")
        self.w._escape()
        self.assertEqual(self.w._entry_value(e), "書きかけ")
        # 追加したら、空の入力中ではなく案内に戻る
        self.w.add_todo()
        self.assertEqual(e.get(), "やることを入力")
        self.assertEqual(e.cget("fg"), cw.C["sub"])

    def test_gear_menu_instead_of_right_click(self):
        self.assertEqual(self.root.bind_all("<Button-3>"), "")       # 右クリックでは開かない
        cv = self.w.icon_cv
        self.assertTrue(cv.find_withtag("gear"))
        self.assertTrue(cv.find_withtag("pin"))
        # ピンは歯車の左
        self.assertLess(cv.bbox("pin")[0], cv.bbox("gear")[0])
        for name in ("gear", "pin"):
            self.assertEqual(cv.itemcget(name + "_t", "fill"), cw.C["bg"])   # 普段は見えない
        self.w._pointer_in(True)
        self.assertEqual(cv.itemcget("gear_t", "fill"), cw.C["sub"])          # マウスを乗せると出る
        self.w._pointer_in(False)
        self.assertEqual(cv.itemcget("gear_t", "fill"), cw.C["bg"])
        # 歯車で、日本語のメニューが開く
        self.w.open_menu()
        self.root.update()
        rows = [w.menu_text for w in self.w._all_children(self.w.menu_panel) if hasattr(w, "menu_text")]
        self.assertEqual(rows, ["今すぐ更新", "今月に戻る", "設定", "終了"])
        self.w.close_menu()
        self.assertIsNone(self.w.menu_panel)

    def test_pin_toggles_desktop_level(self):
        self.w.pinned.set(False)
        self.w._icons_apply()
        self.w._pointer_in(True)
        self.w.toggle_pin()
        self.assertTrue(self.w.pinned.get())
        self.assertFalse(int(self.root.attributes("-topmost")))                       # 最前面にはしない
        self.assertEqual(self.w.icon_cv.itemcget("pin_t", "fill"), cw.C["accent"])   # 固定中はオレンジ
        with open(os.path.join(self.dir, "state.json"), encoding="utf-8") as f:
            self.assertTrue(json.load(f)["pinned"])                                    # 次の起動でも固定
        self.w.toggle_pin()
        self.assertFalse(self.w.pinned.get())
        self.assertEqual(self.w.icon_cv.itemcget("pin_t", "fill"), cw.C["sub"])

    def test_settings_screen(self):
        path = os.path.join(self.dir, "widget_config.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"_説明": "残す", "calendar_ids": ["a@x"], "place_name": "東京", "latitude": 35.68,
                       "longitude": 139.77, "todo_sync_url": "", "width": 560, "height": 760}, f, ensure_ascii=False)
        self.w.config_path = path
        self.w.open_settings()
        self.root.update()
        self.assertEqual(self.w.s_ids.get("1.0", "end").strip(), "a@x")
        self.assertEqual(self.w.s_place.get(), "東京")
        # 転送先の URL（googleusercontent）は保存しない
        self.w.s_url.insert(0, "https://script.googleusercontent.com/macros/echo?user_content_key=x")
        self.assertFalse(self.w.save_settings())
        self.assertIn("転送先", self.w.s_error.cget("text"))
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["todo_sync_url"], "")                     # ファイルは変わらない
        # 数字でない緯度も保存しない
        self.w.s_url.delete(0, "end")
        self.w.s_lat.delete(0, "end")
        self.w.s_lat.insert(0, "とうきょう")
        self.assertFalse(self.w.save_settings())
        self.assertIn("緯度", self.w.s_error.cget("text"))
        # 正しい値なら保存して、起動し直す
        self.w.s_lat.delete(0, "end")
        self.w.s_lat.insert(0, "34.70")
        self.w.s_ids.insert("end", "\nb@y")
        self.w.s_url.insert(0, "https://script.google.com/macros/s/AKfy-123/exec")
        self.assertTrue(self.w.save_settings())
        self.assertTrue(self.w.restarted)
        self.assertIsNone(self.w.settings_win)
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["_説明"], "残す")
        self.assertEqual(saved["calendar_ids"], ["a@x", "b@y"])
        self.assertEqual(saved["latitude"], 34.70)
        self.assertEqual(saved["todo_sync_url"], "https://script.google.com/macros/s/AKfy-123/exec")

    def test_picker_opens_on_the_same_monitor(self):
        # ウィジェットが左のモニター（x がマイナス）にあるとき、小さなカレンダーも左のモニターに出る
        self.w.areas = [(0, 0, 1920, 1032), (-1920, 0, 0, 1032)]
        self.root.geometry("+-1912+11")
        self.root.update()
        x, y = self.w.picker_pos((240, 262))
        self.assertLess(x, 0)
        self.assertGreaterEqual(x, -1920)

    def test_window_position_saved(self):
        self.w._drag = (10, 10)
        self.w._drag_end(None)
        with open(os.path.join(self.dir, "state.json"), encoding="utf-8") as f:
            state = json.load(f)
        self.assertEqual(set(state), {"x", "y", "pinned"})

    def test_add_event_from_upcoming(self):
        w = self.w
        self.assertIsNotNone(w.add_event_btn)
        w.add_event_btn.event_generate("<ButtonRelease-1>")
        self.root.update()
        self.assertIsNotNone(w.event_panel)
        self.assertEqual(w.ev_day, date(2026, 12, 9))                  # 日を選んでいなければ今日
        self.assertEqual(w.ev_time, {"start": (15, 0), "end": (16, 0)})
        # 「+」は見出しの右端
        head = w.add_event_btn.master
        self.assertEqual(w.add_event_btn.pack_info()["side"], "right")
        self.assertGreater(w.add_event_btn.winfo_x(), head.winfo_width() // 2)
        # 「+」の真ん中は、UPCOMING の大文字の高さの真ん中
        lab = head.head_label
        f = w.font(10, "num", bold=True)
        cap_mid = lab.winfo_rooty() + (lab.winfo_height() - f.metrics("linespace")) / 2 + f.metrics("ascent") - w.cap(f) / 2
        self.assertLessEqual(abs(w.add_event_btn.winfo_rooty() + w.add_event_btn.plus_center[1] - cap_mid), 1)
        # 「NEW EVENT」は「UPCOMING」にちょうど重なる
        self.assertEqual(w.ev_head.head_label.cget("text"), "NEW EVENT")
        self.assertLessEqual(abs(w.ev_head.head_label.winfo_rootx() - lab.winfo_rootx()), 1)
        self.assertLessEqual(abs(w.ev_head.head_label.winfo_rooty() - lab.winfo_rooty()), 1)
        self.assertIn("私用", w.ev_cal_lbl.cget("text"))               # 追加先の名前を読んで出す
        # 名前が空なら、送らずに理由を出す
        w.submit_event()
        self.assertIn("名前", w.ev_msg.cget("text"))
        # 日を小さなカレンダーで選び、時刻を書いて、2つ目のカレンダーへ
        w.toggle_picker("event")
        self.root.update()
        w._pick_set(date(2026, 12, 18))
        self.assertIsNone(w.picker)
        self.assertEqual(w.ev_day, date(2026, 12, 18))
        w.ev_title.event_generate("<FocusIn>")
        w.ev_title.insert(0, "歯医者")
        # 始まりを一覧から 10:30 に → 終わりも同じ1時間のまま 11:30 に動く
        w.toggle_time_list("start")
        self.root.update()
        self.assertIsNotNone(w.time_pop)
        self.assertEqual(len(w.time_choices("start")), 96)              # 15分きざみ
        w.set_event_time("start", (10, 30))
        self.assertIsNone(w.time_pop)
        self.assertEqual(w.ev_time, {"start": (10, 30), "end": (11, 30)})
        self.assertTrue(all(t > (10, 30) for t in w.time_choices("end")))  # 終わりは始まりより後だけ
        self.assertEqual(w.ev_time_cv["end"].itemcget("time_t", "text"), "11:30")
        w.cycle_event_calendar()
        w.submit_event()
        self.root.update()
        calls = [c for c in w.cal_src._service.calls if "insert" in c]
        self.assertEqual(calls, [{"insert": "b", "body": {
            "summary": "歯医者", "start": {"dateTime": "2026-12-18T10:30:00+09:00"},
            "end": {"dateTime": "2026-12-18T11:30:00+09:00"}}}])
        self.assertIsNone(w.event_panel)                                # 追加できたら閉じて、読み直す
        self.assertTrue(any(e["title"] == "歯医者" for e in w.events))

    def test_add_event_all_day_on_selected_day_and_error(self):
        w = self.w
        w.select(date(2026, 12, 20))
        self.root.update()
        w.add_event_btn.event_generate("<ButtonRelease-1>")
        self.root.update()
        self.assertEqual(w.ev_day, date(2026, 12, 20))                 # 選んでいる日で開く
        w.ev_title.event_generate("<FocusIn>")
        w.ev_title.insert(0, "旅行")
        w.toggle_all_day()
        w.toggle_time_list("start")                                    # 終日のときは時刻の一覧を開かない
        self.assertIsNone(w.time_pop)
        w.cal_src._service._ev.pages_by_cal[("fail", "a")] = core.AddEventError("x")
        w.submit_event()
        self.root.update()
        self.assertIsNotNone(w.event_panel)                             # 失敗したら開いたまま、理由を出す
        self.assertTrue(w.ev_msg.cget("text"))
        self.assertEqual(w.ev_add_cv.itemcget("add_t", "text"), "追加")
        w._escape()
        self.assertIsNone(w.event_panel)


if __name__ == "__main__":
    unittest.main()
