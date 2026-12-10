"""widget_core.py のテスト（python -m unittest widget/tests/test_widget_core.py）

ToDo の同期は、偽の窓口サーバー（fake_gas_server.js。中身は本物の ToDoSync.gs）に本当に HTTP でつなぎ、
iPhone 側（ToDo.js を iphone_step.js で1手ずつ動かす）とのあいだの食い違いも確かめる。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from datetime import date, datetime, timedelta, timezone

# テストデータは日本時間で書いているので、PC の時間帯の設定によらず日本時間で動かす（Windows では効かない）
os.environ["TZ"] = "Asia/Tokyo"
if hasattr(time, "tzset"):
    time.tzset()

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import widget_core as core  # noqa: E402

JST = timezone(timedelta(hours=9))


# ---------- Google カレンダーの偽物 ----------

class FakeEvents:
    def __init__(self, pages_by_cal, calls):
        self.pages_by_cal = pages_by_cal
        self.calls = calls

    def list(self, **kw):
        self.calls.append(kw)
        pages = self.pages_by_cal[kw["calendarId"]]
        if isinstance(pages, Exception):
            raise pages
        i = int(kw.get("pageToken") or 0)

        class R:
            def execute(_):
                res = {"items": pages[i]}
                if i + 1 < len(pages):
                    res["nextPageToken"] = str(i + 1)
                return res
        return R()

    def insert(self, calendarId, body):
        self.calls.append({"insert": calendarId, "body": body})
        fail = self.pages_by_cal.get(("fail", calendarId))
        events = self.pages_by_cal

        class R:
            def execute(_):
                if fail:
                    raise fail
                events[calendarId][0].append(body)      # 次に読むと、足した予定も出る
                return dict(body, id="new")
        return R()


class FakeCalendars:
    def get(self, calendarId):
        class R:
            def execute(_):
                return {"summary": "私用" if calendarId == "a" else "b@example.com"}
        return R()


class FakeService:
    def __init__(self, pages_by_cal):
        self.calls = []
        self._ev = FakeEvents(pages_by_cal, self.calls)

    def events(self):
        return self._ev

    def calendars(self):
        return FakeCalendars()


def timed(title, s, e):
    return {"summary": title, "start": {"dateTime": s}, "end": {"dateTime": e}}


def allday(title, s, e):
    return {"summary": title, "start": {"date": s}, "end": {"date": e}}


# テストデータ（2026年12月。今日を 12/9（水）とする）
CAL_A = [[
    timed("ゼミ", "2026-12-09T10:30:00+09:00", "2026-12-09T12:00:00+09:00"),
    timed("夕食", "2026-12-09T19:00:00+09:00", "2026-12-09T21:00:00+09:00"),
    allday("冬至", "2026-12-22", "2026-12-23"),
], [  # 2ページ目（nextPageToken をたどらないと消える）
    allday("帰省", "2026-12-28", "2026-12-31"),
    timed("年越し準備", "2026-12-12T23:00:00+09:00", "2026-12-13T01:00:00+09:00"),
    timed("ちょうど0時まで", "2026-12-14T22:00:00+09:00", "2026-12-15T00:00:00+09:00"),
    {"start": {"dateTime": "2026-12-16T09:00:00+09:00"}, "end": {"dateTime": "2026-12-16T10:00:00+09:00"}},
    {"status": "cancelled", "summary": "取り消し", "start": {"date": "2026-12-17"}, "end": {"date": "2026-12-18"}},
]]
CAL_B = [[
    timed("バイト", "2026-12-09T13:00:00+09:00", "2026-12-09T17:00:00+09:00"),
    timed("長い題名の予定　長い題名の予定　長い題名の予定　長い題名の予定", "2026-12-10T18:00:00+09:00",
          "2026-12-10T20:00:00+09:00"),
]]


class CalendarTests(unittest.TestCase):
    def source(self, pages):
        return core.CalendarSource("unused.json", list(pages), service=FakeService(pages))

    def test_two_calendars_sorted_by_time(self):
        src = self.source({"a": CAL_A, "b": CAL_B})
        events, failures = src.fetch(date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(failures, 0)
        table = core.events_by_day(events, date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual([e["title"] for e in table[date(2026, 12, 9)]], ["ゼミ", "バイト", "夕食"])
        self.assertEqual([e["cal"] for e in table[date(2026, 12, 9)]], [0, 1, 0])
        # 2ページ目までたどる
        self.assertEqual([c.get("pageToken") for c in src._service.calls if c["calendarId"] == "a"], [None, "1"])

    def test_multi_day_and_midnight(self):
        events, _ = self.source({"a": CAL_A}).fetch(date(2026, 12, 1), date(2026, 12, 31))
        table = core.events_by_day(events, date(2026, 12, 1), date(2026, 12, 31))
        days_of = lambda title: sorted(d.day for d, evs in table.items() if any(e["title"] == title for e in evs))
        self.assertEqual(days_of("冬至"), [22])                    # 1日の終日予定
        self.assertEqual(days_of("帰省"), [28, 29, 30])            # 終わりの日（31日）は含まない
        self.assertEqual(days_of("年越し準備"), [12, 13])          # 日付をまたぐ
        self.assertEqual(days_of("ちょうど0時まで"), [14])         # 0時ちょうどに終わる日は含まない
        self.assertEqual(days_of("（タイトルなし）"), [16])        # 題名なし
        self.assertEqual(days_of("取り消し"), [])                  # 取り消し済みは出さない

    def test_when_text(self):
        events, _ = self.source({"a": CAL_A}).fetch(date(2026, 12, 1), date(2026, 12, 31))
        by = {e["title"]: e for e in events}
        now = datetime(2026, 12, 9, 11, 0, tzinfo=JST).astimezone(core.local_tz())
        d9 = date(2026, 12, 9)
        self.assertEqual(core.when_text(by["ゼミ"], d9, now), "Now – 12:00")
        self.assertEqual(core.when_text(by["夕食"], d9, now), "19:00–21:00")
        self.assertEqual(core.when_text(by["冬至"], date(2026, 12, 22), now), "All day")

    def test_when_text_overnight(self):
        tz = JST
        ev = core.parse_event(timed("夜勤", "2026-12-12T23:00:00+09:00", "2026-12-13T01:00:00+09:00"), 0, tz)
        now = datetime(2026, 12, 9, 9, 0, tzinfo=tz)
        self.assertEqual(core.when_text(ev, date(2026, 12, 12), now), "From 23:00")
        self.assertEqual(core.when_text(ev, date(2026, 12, 13), now), "Until 1:00")

    def test_one_calendar_fails(self):
        src = self.source({"a": CAL_A, "bad": RuntimeError("403 Forbidden")})
        events, failures = src.fetch(date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(failures, 1)                              # 黙って捨てず、数を返す
        self.assertTrue(events)

    def test_all_calendars_fail(self):
        with self.assertRaises(RuntimeError):
            self.source({"bad": RuntimeError("404")}).fetch(date(2026, 12, 1), date(2026, 12, 31))

    def test_no_calendar_ids(self):
        with self.assertRaises(core.ConfigError):
            core.CalendarSource("x.json", [], service=FakeService({})).fetch(date(2026, 12, 1), date(2026, 12, 2))


class HolidayTests(unittest.TestCase):
    def test_holidays_from_csv(self):
        h = core.load_holidays()
        self.assertEqual(h[date(2027, 1, 1)], "元日")
        self.assertEqual(h[date(2027, 1, 11)], "成人の日")
        self.assertNotIn(date(2026, 12, 23), h)                    # 平成の天皇誕生日は今は平日

    def test_missing_file(self):
        self.assertEqual(core.load_holidays("/nonexistent.csv"), {})


class WeatherTests(unittest.TestCase):
    SAMPLE = {  # Open-Meteo の返事の形（必要な部分）
        "current": {"time": "2026-12-09T12:00", "temperature_2m": 8.4, "weather_code": 0},
        "daily": {"time": ["2026-12-09", "2026-12-10", "2026-12-11", "2026-12-12"],
                  "weather_code": [0, 3, 61, 71],
                  "temperature_2m_max": [12.1, 10.0, 9.5, 4.2],
                  "temperature_2m_min": [3.2, 4.0, 5.1, -1.0],
                  "precipitation_probability_max": [10, 30, 90, 70]},
    }

    def test_parse(self):
        w = core.parse_weather(self.SAMPLE)
        self.assertEqual(w["temp"], 8.4)
        self.assertEqual(w["daily"]["2026-12-11"], {"code": 61, "max": 9.5, "min": 5.1, "pop": 90,
                                                         "sunrise": None, "sunset": None})
        labels = [core.weather_kind(w["daily"][d]["code"])[1] for d in sorted(w["daily"])]
        self.assertEqual(labels, ["Clear", "Cloudy", "Rain", "Snow"])

    def test_wmo_table(self):
        # WMO 天気コードの区切り（Open-Meteo の説明の表と照合）
        cases = {0: "Clear", 1: "Clear", 2: "Partly cloudy", 3: "Cloudy", 45: "Fog", 48: "Fog", 51: "Drizzle",
                 57: "Drizzle", 61: "Rain", 67: "Rain", 71: "Snow", 77: "Snow", 80: "Showers", 82: "Showers",
                 85: "Snow", 86: "Snow", 95: "Thunderstorm", 99: "Thunderstorm", 4: "Unknown", None: "Unknown"}
        for code, label in cases.items():
            self.assertEqual(core.weather_kind(code)[1], label, code)

    def test_bad_shape(self):
        with self.assertRaises(ValueError):
            core.parse_weather({"error": True})

    def test_url_rounds_location(self):
        self.assertIn("latitude=35.68&longitude=139.77", core.weather_url(35.681236, 139.767125))


class DueTests(unittest.TestCase):
    def test_parse_due_input(self):
        today = date(2026, 12, 9)
        cases = {"": "", "2026-12-20": "2026-12-20", "2026/12/20": "2026-12-20", "12/20": "2026-12-20",
                 "１２／２０": "2026-12-20", "12-20": "2026-12-20", "今日": "2026-12-09", "明日": "2026-12-10",
                 "1/5": "2027-01-05", "2/30": None, "あさって": "2026-12-11", "来週": None}
        for text, want in cases.items():
            self.assertEqual(core.parse_due_input(text, today), want, text)

    def test_due_info(self):
        today = date(2026, 12, 9)
        self.assertEqual(core.due_info({"due": "2026-12-06"}, today), ("期限切れ · 12/6", True))
        self.assertEqual(core.due_info({"due": "2026-12-09"}, today), ("今日", True))
        self.assertEqual(core.due_info({"due": "2026-12-10"}, today), ("明日", False))
        self.assertEqual(core.due_info({"due": "2026-12-24"}, today), ("12/24", False))
        self.assertEqual(core.due_info({"due": "", "dueRaw": "あした"}, today), ("期日: あした", False))
        self.assertEqual(core.due_info({"due": ""}, today), ("", False))


class ScreenTests(unittest.TestCase):
    # メインのモニター（右）と、その左にあるモニター（座標がマイナス）。下 48px はタスクバー
    MAIN = (0, 0, 1920, 1032)
    LEFT = (-1920, 0, 0, 1032)
    AREAS = [MAIN, LEFT]

    def test_area_at(self):
        self.assertEqual(core.area_at(100, 100, self.AREAS), self.MAIN)
        self.assertEqual(core.area_at(-1800, 500, self.AREAS), self.LEFT)
        self.assertEqual(core.area_at(-5000, 500, self.AREAS), self.LEFT)     # どれにも無い → 近いほう

    def test_popup_stays_on_left_monitor(self):
        # 左のモニターの左端近くにある欄の下に出す。メインのモニター（x=0）へ移さない
        x, y = core.popup_pos((-1890, 600, -1750, 632), (240, 262), self.LEFT, gap=6)
        self.assertEqual((x, y), (-1890, 638))
        # 下にはみ出すときは欄の上に出す
        x, y = core.popup_pos((-1890, 900, -1750, 932), (240, 262), self.LEFT, gap=6)
        self.assertEqual((x, y), (-1890, 632))
        # 右にはみ出すときは、そのモニターの中に収める
        x, _ = core.popup_pos((-100, 600, -20, 632), (240, 262), self.LEFT, gap=6)
        self.assertEqual(x, -240)

    def test_restore_pos(self):
        default = (1336, 40)
        self.assertEqual(core.restore_pos(-1912, 11, self.AREAS, default), (-1912, 11))   # 左のモニターのまま
        self.assertEqual(core.restore_pos(100, 50, self.AREAS, default), (100, 50))
        self.assertEqual(core.restore_pos(-5000, 11, self.AREAS, default), default)       # モニターを外したとき
        self.assertEqual(core.restore_pos(None, None, self.AREAS, default), default)


class AddEventTests(unittest.TestCase):
    def test_parse_hm(self):
        self.assertEqual(core.parse_hm("14:00"), (14, 0))
        self.assertEqual(core.parse_hm("９：３０"), (9, 30))
        self.assertEqual(core.parse_hm("7"), (7, 0))
        self.assertEqual(core.parse_hm("1405"), (14, 5))
        for bad in ("", "24:00", "12:60", "あした", "1:2"):
            self.assertIsNone(core.parse_hm(bad), bad)

    def test_event_body(self):
        tz = timezone(timedelta(hours=9))
        d = date(2026, 12, 11)
        self.assertEqual(core.event_body(" 打ち合わせ ", d, (14, 0), (15, 30), tz=tz), {
            "summary": "打ち合わせ", "start": {"dateTime": "2026-12-11T14:00:00+09:00"},
            "end": {"dateTime": "2026-12-11T15:30:00+09:00"}})
        # 終わりが無ければ1時間後。終日は終わりが翌日（含まない）
        self.assertEqual(core.event_body("a", d, (23, 30), None, tz=tz)["end"], {"dateTime": "2026-12-12T00:30:00+09:00"})
        self.assertEqual(core.event_body("a", d, all_day=True), {
            "summary": "a", "start": {"date": "2026-12-11"}, "end": {"date": "2026-12-12"}})
        with self.assertRaises(ValueError):
            core.event_body("", d, (14, 0))
        with self.assertRaises(ValueError):
            core.event_body("a", d, (15, 0), (14, 0), tz=tz)

    def test_default_times(self):
        self.assertEqual(core.default_times(datetime(2026, 12, 11, 14, 39)), ("15:00", "16:00"))
        self.assertEqual(core.default_times(datetime(2026, 12, 11, 22, 10)), ("9:00", "10:00"))

    def test_insert_and_errors(self):
        class HttpErr(Exception):
            status_code = 403
        pages = {"a": [[]], "b": [[]], ("fail", "b"): HttpErr("forbidden")}
        src = core.CalendarSource("unused.json", ["a", "b"], service=FakeService(pages))
        body = core.event_body("x", date(2026, 12, 11), all_day=True)
        self.assertEqual(src.insert(0, body)["id"], "new")
        with self.assertRaises(core.AddEventError) as cm:
            src.insert(1, body)
        self.assertIn("権限", str(cm.exception))
        self.assertEqual(src.calendar_names(), ["私用", "カレンダー 2"])   # メールアドレスの名前は出さない


class MoonAndSunTests(unittest.TestCase):
    def test_moon_phase_known_dates(self):
        # 2025-01-29 新月、2025-02-12 満月、2026-12-24 満月（国立天文台の暦と同じ日）
        self.assertEqual(core.moon_phase(date(2025, 1, 29))[1], "New moon")
        self.assertEqual(core.moon_phase(date(2025, 2, 12))[1], "Full moon")
        self.assertEqual(core.moon_phase(date(2026, 12, 24))[1], "Full moon")
        age, name, lit = core.moon_phase(date(2025, 2, 5))       # 上弦のころ
        self.assertIn(name, ("First quarter", "Waxing crescent", "Waxing gibbous"))
        self.assertTrue(0.3 < lit < 0.7)

    def test_weather_name_japanese(self):
        self.assertEqual(core.weather_name_ja(0), "晴れ")
        self.assertEqual(core.weather_name_ja(61), "雨")
        self.assertEqual(core.weather_name_ja(None), "不明")

    def test_sunrise_sunset_text(self):
        self.assertEqual(core.hm_of("2026-12-09T06:41"), "6:41")
        self.assertEqual(core.hm_of("2026-12-09T16:29"), "16:29")
        self.assertIsNone(core.hm_of(None))


class SyncUrlTests(unittest.TestCase):
    def test_check_sync_url(self):
        ok = "https://script.google.com/macros/s/AKfycbx-123_abc/exec"
        self.assertEqual(core.check_sync_url(ok), ok)
        self.assertEqual(core.check_sync_url("  "), "")
        for bad in ("https://script.googleusercontent.com/macros/echo?user_content_key=abc&lib=x",
                    "https://script.google.com/macros/s/AKfy/dev", "http://script.google.com/macros/s/A/exec",
                    "script.google.com/macros/s/A/exec"):
            with self.assertRaises(core.ConfigError, msg=bad):
                core.check_sync_url(bad)


class ConfigTests(unittest.TestCase):
    def write(self, obj):
        fd, path = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj))
        self.addCleanup(os.remove, path)
        return path

    def test_defaults_and_ids(self):
        cfg = core.load_config(self.write({"calendar_ids": "a@x, b@y\na@x"}))
        self.assertEqual(cfg["calendar_ids"], ["a@x", "b@y"])
        self.assertTrue(cfg["service_account_file"].endswith("service_account.json"))
        self.assertTrue(os.path.isabs(cfg["service_account_file"]))
        self.assertEqual(cfg["calendar_refresh_minutes"], 15)

    def test_errors(self):
        with self.assertRaises(core.ConfigError):
            core.load_config("/nonexistent/widget_config.json")
        with self.assertRaises(core.ConfigError):
            core.load_config(self.write("{壊れた"))
        with self.assertRaises(core.ConfigError):
            core.load_config(self.write({"latitude": "東京"}))
        with self.assertRaises(core.ConfigError):
            core.load_config(self.write({"todo_sync_url": "script.google.com/macros/s/x/exec"}))

    def test_example_file_loads(self):
        # 配る見本はそのまま読める（「_説明」は読み飛ばす）
        cfg = core.load_config(os.path.join(os.path.dirname(HERE), "widget_config.example.json"))
        self.assertEqual(cfg["todo_sync_url"], "")
        self.assertNotIn("_説明", cfg)
        self.assertEqual((cfg["width"], cfg["height"]), (560, 760))

    def test_refresh_lower_bounds(self):
        cfg = core.load_config(self.write({"calendar_refresh_minutes": 1, "weather_refresh_minutes": 1}))
        self.assertEqual((cfg["calendar_refresh_minutes"], cfg["weather_refresh_minutes"]), (5, 30))


# ---------- ToDo の同期（偽の窓口に本当につなぐ） ----------

class TodoSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proc = subprocess.Popen(["node", os.path.join(HERE, "fake_gas_server.js"), "0"],
                                    stdout=subprocess.PIPE, text=True)
        line = cls.proc.stdout.readline()
        cls.base = "http://127.0.0.1:" + line.split()[1]
        cls.url = cls.base + "/macros/s/test/exec"

    @classmethod
    def tearDownClass(cls):
        cls.proc.kill()
        cls.proc.wait()

    def setUp(self):
        self.ctl("/__fail?mode=ok")
        self.ctl("/__edit", [])
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def ctl(self, p, body=None):
        data = json.dumps(body).encode() if body is not None else None
        with urllib.request.urlopen(urllib.request.Request(self.base + p, data=data)) as r:
            return json.loads(r.read())

    def server_items(self):
        with urllib.request.urlopen(self.url) as r:
            return json.loads(r.read())["items"]

    def store(self, name="w.json", url=None):
        return core.TodoStore(os.path.join(self.dir, name), self.url if url is None else url)

    def iphone(self, cmd):
        cmd = dict(cmd, url=self.url)
        out = subprocess.run(["node", os.path.join(HERE, "iphone_step.js"), os.path.join(self.dir, "iphone"),
                              json.dumps(cmd)], capture_output=True, text=True, check=True)
        return json.loads(out.stdout)

    def test_add_sync_follows_302(self):
        s = self.store()
        s.add("レポート提出", "2026-12-10")
        self.assertEqual(s.status(), ("未送信 1件", False))
        self.assertTrue(s.sync())
        self.assertEqual([(t["title"], t["due"]) for t in self.server_items()], [("レポート提出", "2026-12-10")])
        self.assertEqual(s.status(), ("", False))     # うまくいっているときは何も出さない
        # 保存したファイルから読み直しても同じ
        again = self.store()
        self.assertEqual([t["title"] for t in again.snapshot()["items"]], ["レポート提出"])
        self.assertEqual(again.snapshot()["pending"], [])

    def test_post_blocked_falls_back_to_get(self):
        self.ctl("/__fail?mode=nopost")
        s = self.store()
        s.add("GET で届く", "")
        self.assertTrue(s.sync())
        self.assertEqual([t["title"] for t in self.server_items()], ["GET で届く"])
        self.assertIn("POST /macros/s/test/exec", self.ctl("/__log"))

    def test_offline_keeps_pending(self):
        self.ctl("/__fail?mode=down")
        s = self.store()
        s.add("電波なし", "")
        self.assertFalse(s.sync())
        text, bad = s.status()
        self.assertEqual(text, "同期できません · 未送信 1件")
        self.assertTrue(bad)
        self.assertEqual([t["title"] for t in s.snapshot()["items"]], ["電波なし"])
        self.ctl("/__fail?mode=ok")
        self.assertTrue(s.sync())
        self.assertEqual(s.snapshot()["pending"], [])

    def test_local_only_when_no_url(self):
        s = self.store(url="")
        s.add("この PC だけ", "")
        self.assertFalse(s.sync())
        self.assertEqual(s.status(), ("", False))

    def test_case1_iphone_offline_add_then_windows_completes(self):
        # ① iPhone で電波なしのまま追加 → iPhone がつながって送る → Windows がそれを完了にする → 両方そろう
        self.ctl("/__fail?mode=down")
        r = self.iphone({"ops": [{"op": "add", "id": "i-1", "title": "定期券を更新", "due": "2026-12-07",
                                  "createdAt": 1}], "sync": True})
        self.assertTrue(r["status"].startswith("同期できません"))
        self.ctl("/__fail?mode=ok")
        self.iphone({"sync": True})
        w = self.store()
        self.assertTrue(w.sync())
        self.assertEqual([t["title"] for t in w.snapshot()["items"]], ["定期券を更新"])
        w.set_done("i-1", True)
        self.assertTrue(w.sync())
        r = self.iphone({"sync": True})
        self.assertEqual([(t["title"], t["done"]) for t in r["data"]["items"]], [("定期券を更新", True)])
        self.assertEqual([(t["title"], t["done"]) for t in w.snapshot()["items"]], [("定期券を更新", True)])

    def test_case2_complete_on_iphone_delete_on_windows(self):
        # ② 同じものを iPhone で完了、Windows で削除（どちらも電波なしの間に）→ 削除が勝つ
        self.iphone({"ops": [{"op": "add", "id": "i-2", "title": "本を返却", "createdAt": 1}], "sync": True})
        w = self.store()
        w.sync()
        self.ctl("/__fail?mode=down")
        self.iphone({"ops": [{"op": "set", "id": "i-2", "done": True, "at": 5}], "sync": True})
        w.remove("i-2")
        w.sync()
        self.ctl("/__fail?mode=ok")
        self.assertTrue(w.sync())                       # Windows の削除が先に届く
        r = self.iphone({"sync": True})                 # iPhone の完了があとから届く
        self.assertEqual(r["data"]["items"], [])
        self.assertTrue(w.sync())
        self.assertEqual(w.snapshot()["items"], [])
        self.assertEqual(self.server_items(), [])

    def test_case3_row_added_in_sheet(self):
        # ③ スプレッドシートに「内容」だけの行を手で足す → id が付き、両方に出る
        self.ctl("/__edit", [[False, "牛乳を買う", "", "", "", "", ""]])
        w = self.store()
        self.assertTrue(w.sync())
        r = self.iphone({"sync": True})
        wi, ii = w.snapshot()["items"], r["data"]["items"]
        self.assertEqual([t["title"] for t in wi], ["牛乳を買う"])
        self.assertEqual([t["id"] for t in wi], [t["id"] for t in ii])
        self.assertRegex(wi[0]["id"], r"^s-")

    def test_case5_lost_reply_resend(self):
        # ⑤ 返事が届かなかったことにして、同じ追加を送り直す → 1行だけ
        w = self.store()
        w.add("送り直し", "")
        op = w.snapshot()["pending"][0]
        with urllib.request.urlopen(urllib.request.Request(self.url, data=json.dumps({"ops": [op]}).encode())):
            pass                                        # 先に届いていた（返事は失われた）
        self.assertTrue(w.sync())                       # 同じ操作をもう一度送る
        self.assertEqual([t["title"] for t in self.server_items()], ["送り直し"])

    def test_wrong_url(self):
        s = self.store(url=self.base + "/wrong")
        s.add("x", "")
        self.assertFalse(s.sync())
        self.assertEqual(len(s.snapshot()["pending"]), 1)


class ApplyOpTests(unittest.TestCase):
    def test_same_rules_as_server(self):
        items = []
        core.apply_op(items, {"op": "add", "id": "a", "title": " A ", "createdAt": 1})
        core.apply_op(items, {"op": "add", "id": "a", "title": "二度目", "createdAt": 2})
        self.assertEqual([(t["id"], t["title"]) for t in items], [("a", "A")])
        core.apply_op(items, {"op": "set", "id": "a", "done": True, "at": 9})
        self.assertEqual((items[0]["done"], items[0]["doneAt"]), (True, 9))
        core.apply_op(items, {"op": "edit", "id": "a", "due": "2026-12-20"})
        self.assertEqual(items[0]["due"], "2026-12-20")
        core.apply_op(items, {"op": "remove", "id": "a"})
        core.apply_op(items, {"op": "set", "id": "a", "done": False})
        self.assertEqual(items, [])

    def test_new_id_unique(self):
        ids = {core.new_id() for _ in range(2000)}
        self.assertEqual(len(ids), 2000)
        self.assertTrue(all(i.startswith("w-") for i in ids))


if __name__ == "__main__":
    unittest.main()
