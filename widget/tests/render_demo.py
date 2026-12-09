"""テストデータでウィジェットを描き、スクリーンショットを撮る（Linux の仮想画面で使う）。

    xvfb-run -s "-screen 0 1400x1100x24 -dpi 96" python3 widget/tests/render_demo.py out.png [場面]

場面: normal（ふつう）／ select（日を選んだ）／ offline（通信できない・カレンダーが1つ読めない）／ next（翌月を表示）
今日は 2026-12-09（水）14:39 として描く。Google・天気・窓口には通信しない。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tkinter as tk
from datetime import date, datetime

os.environ["TZ"] = "Asia/Tokyo"
import time  # noqa: E402
if hasattr(time, "tzset"):
    time.tzset()

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import calendar_widget as cw  # noqa: E402
import widget_core as core  # noqa: E402
from test_widget_core import CAL_A, CAL_B, FakeService  # noqa: E402

NOW = datetime(2026, 12, 9, 14, 39, 5)


def weather_sample():
    codes = [0, 3, 61, 71, 2, 1, 80, 45, 51, 95, 0, 3, 61, 2]
    days = {}
    for i, c in enumerate(codes):
        d = date(2026, 12, 9 + i) if 9 + i <= 31 else date(2027, 1, 9 + i - 31)
        days[d.isoformat()] = {"code": c, "max": 12 - i * 0.5, "min": 3 - i * 0.3, "pop": [10, 30, 90, 70][i % 4]}
    return {"temp": 8.4, "code": 0, "daily": days, "fetched_at": time.time()}


def main():
    out = sys.argv[1]
    scene = sys.argv[2] if len(sys.argv) > 2 else "normal"
    tmp = tempfile.mkdtemp()
    try:
        cfg = dict(core.DEFAULTS, calendar_ids=["a", "b"], place_name="東京")
        pages = {"a": CAL_A, "b": CAL_B}
        if scene == "offline":
            pages = {"a": CAL_A, "b": RuntimeError("403")}
        src = core.CalendarSource("unused.json", ["a", "b"], service=FakeService(pages))
        todo = core.TodoStore(os.path.join(tmp, "todo.json"), "https://example.invalid/exec")
        T = int(datetime(2026, 12, 9, 9, 0).timestamp() * 1000)
        todo.data["items"] = [
            {"id": "a", "title": "レポート提出", "due": "2026-12-09", "done": False, "createdAt": T},
            {"id": "b", "title": "シフト希望を出す", "due": "2026-12-10", "done": False, "createdAt": T + 1},
            {"id": "c", "title": "定期券を更新", "due": "2026-12-07", "done": False, "createdAt": T + 2},
            {"id": "d", "title": "洗剤を買う", "due": "", "done": False, "createdAt": T + 3},
            {"id": "e", "title": "年賀状の住所をまとめて確認して、足りない分を買い足す", "due": "2026-12-20",
             "done": False, "createdAt": T + 4},
            {"id": "f", "title": "買い物", "due": "", "dueRaw": "あした", "done": False, "createdAt": T + 5},
            {"id": "g", "title": "本を返却", "due": "2026-12-05", "done": True, "createdAt": T - 9, "doneAt": T},
        ]
        todo.data["syncedAt"] = int(datetime(2026, 12, 9, 14, 38).timestamp() * 1000)
        if scene == "offline":
            todo.data["pending"] = [{"op": "set", "id": "x"}, {"op": "set", "id": "y"}]
            todo.data["syncError"] = "窓口から読める返事がありません"

        weather_fn = (lambda lat, lon: weather_sample()) if scene != "offline" else None
        root = tk.Tk()
        w = cw.CalendarWidget(root, cfg, src, weather_fn, todo, core.load_holidays(), now_fn=lambda: NOW,
                              state_path=None, cache_path=None, background=False)
        root.geometry("+40+40")
        w.refresh_calendar()
        w.refresh_weather()
        if scene == "offline":
            w.weather_error = "通信できません"
            w.render_tiles()
        if scene == "select":
            w.select(date(2026, 12, 22))
        if scene == "next":
            w.move_month(1)
            w.select(date(2027, 1, 11))
        w.render_todo()
        root.update()
        time.sleep(0.3)
        root.update()
        x, y = root.winfo_rootx(), root.winfo_rooty()
        subprocess.run(["import", "-window", "root", "-crop", f"{w.W}x{w.H}+{x}+{y}", out], check=True)
        print(json.dumps({"S": w.S, "W": w.W, "H": w.H, "font_ui": w.pick(cw.UI_FONTS), "font_num": w.pick(cw.NUM_FONTS)}))
        root.destroy()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
