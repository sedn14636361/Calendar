"""Windows のデスクトップに置く、縦長のカレンダーウィジェット。

    左の列: 日付・天気 ／ 今日の予定 ／ 月のカレンダー（日を押すとその日の予定）
    右の列: 時計 ／ TODO（スプレッドシートを通して iPhone の ToDo と同期）

見た目は iPhone のウィジェット（Scriptable の WeatherCalendar・Schedule・ToDo）に合わせている。
起動は start_widget.bat（プロジェクト直下）。設定は widget\\widget_config.json。
右クリックでメニュー（今すぐ更新・最前面に固定・設定ファイルを開く・終了）。ドラッグで動かせる。
"""
import calendar as pycal
import os
import queue
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import widget_core as core  # noqa: E402

C = {
    "bg": "#FFFFFF", "text": "#111111", "sub": "#6B6B6B", "line": "#EBEBEB", "faint": "#D4D4D4",
    "accent": "#FF5A1F", "accent_text": "#C2410C", "today_text": "#EEEEEE", "border": "#E2E2E2",
}
WEEK_JA = "月火水木金土日"            # date.weekday() の順
WEEK_HEAD = "日月火水木金土"          # カレンダーの見出し（iPhone 版と同じく日曜はじまり）
CACHE_PATH = os.path.join(core.HERE, "widget_cache.json")

UI_FONTS = ["Yu Gothic UI", "Meiryo UI", "Yu Gothic", "Meiryo", "Noto Sans JP", "IPAPGothic", "IPAGothic"]
UI_FONTS_BOLD = ["Yu Gothic UI Semibold", "Yu Gothic UI", "Meiryo UI", "Noto Sans JP", "IPAPGothic", "IPAGothic"]
NUM_FONTS = ["Segoe UI Semibold", "Segoe UI", "Yu Gothic UI", "DejaVu Sans", "IPAPGothic"]


def wd(d):
    return WEEK_JA[d.weekday()]


def md_w(d):
    return f"{d.month}/{d.day}({wd(d)})"


# ---------- 天気のアイコン（iPhone 版の細い線のアイコンを、24×24 の座標で描く） ----------

CLOUD = [(7, 18), (17, 18), (20.3, 16.6), (21.2, 13.6), (19.6, 10.8), (17.4, 10), (16.2, 6.8), (12, 4.8),
         (7.9, 6.4), (6.3, 10.6), (3.9, 12.6), (3.8, 15.8), (7, 18)]


def draw_weather_icon(cv, x, y, size, kind, color, width=1.6):
    s = size / 24.0
    P = lambda pts, dx=0, dy=0, k=1.0: [v for (a, b) in pts for v in (x + (a * k + dx) * s, y + (b * k + dy) * s)]
    w = max(1.0, width * s * 1.1)
    opts = dict(fill=color, width=w, capstyle=tk.ROUND, joinstyle=tk.ROUND)

    def cloud(dy=0.0, dx=0.0, k=1.0):
        cv.create_line(*P(CLOUD, dx, dy, k), smooth=True, **opts)

    def sun(cx, cy, r, ray0, ray1, rays=8):
        cv.create_oval(x + (cx - r) * s, y + (cy - r) * s, x + (cx + r) * s, y + (cy + r) * s, outline=color, width=w)
        import math
        for i in range(rays):
            a = math.pi * 2 * i / rays
            cv.create_line(x + (cx + math.cos(a) * ray0) * s, y + (cy + math.sin(a) * ray0) * s,
                           x + (cx + math.cos(a) * ray1) * s, y + (cy + math.sin(a) * ray1) * s, **opts)

    if kind == "sun":
        sun(12, 12, 4, 6.5, 9)
    elif kind == "partly":
        sun(8, 8.5, 2.8, 4.5, 6.2, rays=5)
        cloud(dy=2.5, dx=4, k=0.8)
    elif kind == "cloud":
        cloud()
    elif kind in ("rain", "heavyrain", "drizzle", "snow", "thunder", "fog"):
        cloud(dy=-4)
        if kind in ("rain", "heavyrain"):
            n = 3 if kind == "rain" else 4
            for i in range(n):
                bx = 8 + i * (8 / (n - 1))
                cv.create_line(*P([(bx + 1, 17), (bx - 1, 21.5)]), **opts)
        elif kind == "drizzle":
            for (a, b) in ((8.5, 18), (12.5, 18), (16.5, 18), (10.5, 21), (14.5, 21)):
                cv.create_line(*P([(a, b), (a, b + 0.6)]), **opts)
        elif kind == "snow":
            for (a, b) in ((8.5, 18.5), (12.5, 20.5), (16.5, 18.5)):
                r = 1.1
                cv.create_oval(x + (a - r) * s, y + (b - r) * s, x + (a + r) * s, y + (b + r) * s, fill=color, outline=color)
        elif kind == "thunder":
            cv.create_line(*P([(13, 14.5), (10.5, 18.5), (13.5, 18.5), (11, 22.5)]), **opts)
        elif kind == "fog":
            for b in (17.5, 20.5):
                cv.create_line(*P([(5, b), (19, b)]), **opts)
    else:
        cv.create_text(x + size / 2, y + size / 2, text="?", fill=color)


# ---------- ウィジェット本体 ----------

class CalendarWidget:
    def __init__(self, root, cfg, calendar_source, weather_fn, todo, holidays, now_fn=datetime.now,
                 state_path=core.STATE_PATH, cache_path=CACHE_PATH, background=True):
        self.root = root
        self.cfg = cfg
        self.cal_src = calendar_source
        self.weather_fn = weather_fn
        self.todo = todo
        self.holidays = holidays
        self.now_fn = now_fn
        self.state_path = state_path
        self.cache_path = cache_path
        self.background = background
        self.q = queue.Queue()
        self.S = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.fonts = {}
        self.families = set(tkfont.families(root))

        now = now_fn()
        self.today = now.date()
        self.shown = date(self.today.year, self.today.month, 1)
        self.selected = None
        self.events = []               # 読めた予定（月をまたいで合わせたもの）
        self.months = {}               # {(年, 月): (予定, 読めなかった数, 読んだ時刻)}
        self.cal_error = None
        self.cal_updated = None
        self.weather = None
        self.weather_error = None
        self._busy = set()
        self._sync_after = None
        self._last_clock = None
        self._load_cache()
        if calendar_source is None:
            self.cal_error = "widget_config.json の calendar_ids にカレンダーIDを書いてください"

        self.state = core.load_json(state_path, {}) if state_path else {}
        self._build_window()
        self._build_layout()
        self.render_all()
        if background:
            self.root.after(150, self._poll)
            self.root.after(200, self.refresh_all)
            self.root.after(1000, self._tick)

    # --- 寸法・文字 ---

    def px(self, v):
        return int(round(v * self.S))

    def pick(self, candidates):
        for f in candidates:
            if f in self.families:
                return f
        return "TkDefaultFont"

    def font(self, size, kind="ui", bold=False, strike=False):
        key = (size, kind, bold, strike)
        if key not in self.fonts:
            fam = self.pick(NUM_FONTS if kind == "num" else (UI_FONTS_BOLD if bold else UI_FONTS))
            bold_by_name = "Semibold" in fam
            self.fonts[key] = tkfont.Font(root=self.root, family=fam, size=-self.px(size),
                                          weight="bold" if bold and not bold_by_name else "normal",
                                          overstrike=1 if strike else 0)
        return self.fonts[key]

    def fit(self, text, font, width):
        """幅に収まらない文字は「…」で切る（tkinter の Label は自動では切らないため）"""
        if font.measure(text) <= width:
            return text
        while text and font.measure(text + "…") > width:
            text = text[:-1]
        return text + "…"

    # --- 窓 ---

    def _build_window(self):
        r = self.root
        r.title("カレンダー")
        r.configure(bg=C["bg"])
        r.overrideredirect(True)
        self.W = self.px(self.cfg["width"])
        sh = r.winfo_screenheight()
        self.H = min(self.px(self.cfg["height"]), sh - self.px(60))
        sw = r.winfo_screenwidth()
        x = self.state.get("x", sw - self.W - self.px(24))
        y = self.state.get("y", self.px(40))
        x = min(max(0, int(x)), max(0, sw - self.px(80)))       # 画面の外に出ていたら戻す
        y = min(max(0, int(y)), max(0, sh - self.px(80)))
        r.geometry(f"{self.W}x{self.H}+{x}+{y}")
        self.topmost = tk.BooleanVar(value=bool(self.state.get("topmost", False)))
        r.attributes("-topmost", self.topmost.get())

        self.menu = tk.Menu(r, tearoff=0)
        self.menu.add_command(label="今すぐ更新", command=lambda: self.refresh_all(force=True))
        self.menu.add_checkbutton(label="最前面に固定", variable=self.topmost, command=self._toggle_top)
        self.menu.add_command(label="今月に戻る", command=self.go_today)
        self.menu.add_command(label="設定ファイルを開く", command=self._open_config)
        self.menu.add_separator()
        self.menu.add_command(label="終了", command=self.quit)
        r.bind_all("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))
        r.bind_all("<ButtonPress-1>", self._drag_start, add="+")
        r.bind_all("<B1-Motion>", self._drag_move, add="+")
        r.bind_all("<ButtonRelease-1>", self._drag_end, add="+")
        self._drag = None

    def _interactive(self, w):
        while w is not None:
            if getattr(w, "_interactive", False) or isinstance(w, tk.Entry):
                return True
            w = getattr(w, "master", None)
        return False

    def _drag_start(self, e):
        self._drag = None if self._interactive(e.widget) else (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

    def _drag_move(self, e):
        if self._drag:
            self.root.geometry(f"+{e.x_root - self._drag[0]}+{e.y_root - self._drag[1]}")

    def _drag_end(self, e):
        if self._drag:
            self._drag = None
            self._save_state()

    def _save_state(self):
        if not self.state_path:
            return
        self.state.update(x=self.root.winfo_x(), y=self.root.winfo_y(), topmost=self.topmost.get())
        try:
            core.save_json(self.state_path, self.state)
        except OSError:
            pass

    def _toggle_top(self):
        self.root.attributes("-topmost", self.topmost.get())
        self._save_state()

    def _open_config(self):
        path = core.CONFIG_PATH
        if hasattr(os, "startfile") and os.path.exists(path):
            os.startfile(path)              # Windows のメモ帳などで開く

    def quit(self):
        self._save_state()
        self.root.destroy()

    # --- 組み立て ---

    def _frame(self, parent, w, h, **kw):
        f = tk.Frame(parent, bg=C["bg"], width=w, height=h, **kw)
        f.pack_propagate(False)
        f.grid_propagate(False)
        return f

    def _hline(self, parent, w):
        return tk.Frame(parent, bg=C["line"], width=w, height=max(1, self.px(1)))

    def _build_layout(self):
        px = self.px
        outer = tk.Frame(self.root, bg=C["bg"], highlightthickness=max(1, px(1)), highlightbackground=C["border"])
        outer.pack(fill="both", expand=True)
        pad = px(18)
        gap = px(16)
        inner_w = self.W - pad * 2 - px(2)
        inner_h = self.H - pad * 2 - px(2)
        self.footer_h = px(16)
        body_h = inner_h - self.footer_h - px(6)
        self.LW = int((inner_w - gap * 2 - 1) * 0.56)
        self.RW = inner_w - gap * 2 - 1 - self.LW
        hr_gap = px(12)
        self.tile_h = px(76)
        self.today_h = px(132)
        self.cal_h = px(304)
        self.detail_h = max(px(60), body_h - self.tile_h - self.today_h - self.cal_h - (hr_gap * 2 + 1) * 3)

        body = tk.Frame(outer, bg=C["bg"])
        body.pack(padx=pad, pady=(pad, 0), anchor="nw")
        left = self._frame(body, self.LW, body_h)
        left.pack(side="left")
        tk.Frame(body, bg=C["line"], width=max(1, px(1)), height=body_h).pack(side="left", padx=gap)
        right = self._frame(body, self.RW, body_h)
        right.pack(side="left")

        # 左の列
        self.tiles = self._frame(left, self.LW, self.tile_h)
        self.tiles.pack()
        self._hline(left, self.LW).pack(pady=hr_gap)
        self.today_box = self._frame(left, self.LW, self.today_h)
        self.today_box.pack()
        self._hline(left, self.LW).pack(pady=hr_gap)
        self.cal_cv = tk.Canvas(left, width=self.LW, height=self.cal_h, bg=C["bg"], highlightthickness=0)
        self.cal_cv._interactive = True
        self.cal_cv.pack()
        self._hline(left, self.LW).pack(pady=hr_gap)
        self.detail_box = self._frame(left, self.LW, self.detail_h)
        self.detail_box.pack()

        # 右の列：時計は「日付・天気＋今日の予定」と同じ高さ、TODO は残り
        clock_h = self.tile_h + hr_gap * 2 + 1 + self.today_h
        self.clock_cv = tk.Canvas(right, width=self.RW, height=clock_h, bg=C["bg"], highlightthickness=0)
        self.clock_cv.pack()
        self._hline(right, self.RW).pack(pady=hr_gap)
        todo_h = body_h - clock_h - hr_gap * 2 - 1
        self.todo_box = self._frame(right, self.RW, todo_h)
        self.todo_box.pack()
        self._build_todo(todo_h)

        foot = self._frame(outer, inner_w, self.footer_h)
        foot.pack(padx=pad, pady=(px(6), 0), anchor="nw")
        self.foot_left = tk.Label(foot, bg=C["bg"], fg=C["sub"], font=self.font(10), anchor="w")
        self.foot_left.pack(side="left")
        tk.Label(foot, text="天気: Open-Meteo.com", bg=C["bg"], fg=C["sub"], font=self.font(9)).pack(side="right")

    def _label(self, parent, text, size, color="text", bold=False, kind="ui", **kw):
        return tk.Label(parent, text=text, bg=C["bg"], fg=C[color], font=self.font(size, kind, bold), **kw)

    def _section_head(self, parent, left, right="", right_color="sub"):
        row = tk.Frame(parent, bg=C["bg"])
        row.pack(fill="x")
        self._label(row, left, 10, "sub", bold=True).pack(side="left")
        if right:
            self._label(row, right, 10, right_color).pack(side="right")
        return row

    # --- 描画 ---

    def render_all(self):
        self.render_tiles()
        self.render_today()
        self.render_calendar()
        self.render_detail()
        self.render_clock(force=True)
        self.render_todo()
        self.render_footer()

    def render_tiles(self):
        for w in self.tiles.winfo_children():
            w.destroy()
        px = self.px
        half = (self.LW - px(25)) // 2
        dt = self._frame(self.tiles, half, self.tile_h)
        dt.pack(side="left")
        tk.Frame(self.tiles, bg=C["line"], width=max(1, px(1)), height=self.tile_h - px(8)).pack(side="left", padx=px(12))
        wt = self._frame(self.tiles, self.LW - half - px(25), self.tile_h)
        wt.pack(side="left")

        # 日付
        d = self.today
        top = tk.Frame(dt, bg=C["bg"])
        top.pack(anchor="w", fill="x")
        self._label(top, str(d.day), 34, "text", bold=True, kind="num").pack(side="left", anchor="s")
        col = tk.Frame(top, bg=C["bg"])
        col.pack(side="left", padx=(px(8), 0), anchor="s", pady=(0, px(5)))
        self._label(col, WEEK_JA[d.weekday()] + "曜日", 13, "text", bold=True).pack(anchor="w")
        self._label(col, f"{d.year}年{d.month}月", 11, "sub").pack(anchor="w")
        hol = self.holidays.get(d)
        if hol:
            self._label(dt, self.fit(hol, self.font(11, bold=True), half), 11, "accent_text", bold=True).pack(anchor="w")

        # 天気
        w = self.weather
        if not w:
            self._label(wt, "天気", 10, "sub", bold=True).pack(anchor="w")
            self._label(wt, "天気を取得できません" if self.weather_error else "読み込み中…", 12, "text").pack(anchor="w", pady=(px(4), 0))
            if self.weather_error:
                self._label(wt, "通信できませんでした", 10, "sub").pack(anchor="w")
            return
        kind, label = core.weather_kind(w.get("code"))
        top = tk.Frame(wt, bg=C["bg"])
        top.pack(anchor="w", fill="x")
        icon = tk.Canvas(top, width=px(28), height=px(28), bg=C["bg"], highlightthickness=0)
        draw_weather_icon(icon, 0, 0, px(28), kind, C["text"])
        icon.pack(side="left", anchor="s", pady=(0, px(4)))
        temp = w.get("temp")
        self._label(top, f"{round(temp)}°" if isinstance(temp, (int, float)) else "–°", 30, "text", bold=True,
                    kind="num").pack(side="left", padx=(px(6), 0))
        self._label(wt, label, 12, "text", bold=True).pack(anchor="w")
        day = (w.get("daily") or {}).get(self.today.isoformat())
        sub = ""
        if day and day.get("max") is not None and day.get("min") is not None:
            sub = f"{round(day['max'])}° / {round(day['min'])}°"
            if day.get("pop") is not None:
                sub += f" · 降水 {day['pop']}%"
        place = self.cfg.get("place_name") or ""
        if w.get("stale"):
            t = datetime.fromtimestamp(w.get("fetched_at", 0))
            place = f"前回 {t.hour}:{t.minute:02d}"
        line = " · ".join(x for x in (sub, place) if x)
        self._label(wt, self.fit(line, self.font(10), self.LW - half - px(25)), 10, "sub").pack(anchor="w")

    def _event_row(self, parent, title, when, strong, faded, width):
        px = self.px
        row = tk.Frame(parent, bg=C["bg"])
        row.pack(fill="x", pady=(px(7), 0))
        bar = tk.Frame(row, bg=C["accent"] if strong else C["faint"], width=px(3), height=px(30))
        bar.pack(side="left", fill="y")
        col = tk.Frame(row, bg=C["bg"])
        col.pack(side="left", padx=(px(8), 0), fill="x")
        tf = self.font(13, bold=True)
        self._label(col, self.fit(title, tf, width - px(12)), 13, "sub" if faded else "text", bold=True).pack(anchor="w")
        self._label(col, self.fit(when, self.font(11), width - px(12)), 11, "sub").pack(anchor="w")

    def day_events(self, d):
        return core.events_by_day(self.events, d, d).get(d, [])

    def render_today(self):
        box = self.today_box
        for w in box.winfo_children():
            w.destroy()
        now = self.now_fn().astimezone()
        evs = self.day_events(self.today)
        loaded = self._month_loaded(self.today)
        self._section_head(box, "TODAY", f"{len(evs)}件" if evs else "")
        if not evs:
            msg = "予定はありません" if loaded else ("予定を読めません" if self.cal_error else "読み込み中…")
            self._label(box, msg, 13, "sub", bold=True).pack(anchor="w", pady=(self.px(8), 0))
            return
        # 進行中か、これからの最初の予定を強調する
        upcoming = [e for e in evs if e["all_day"] or e["end"] > now]
        strong = upcoming[0] if upcoming else None
        rows = 3
        shown = evs if len(evs) <= rows else (upcoming + [e for e in evs if e not in upcoming])[:rows]
        shown.sort(key=core.sort_key)
        for e in shown:
            ended = (not e["all_day"]) and e["end"] <= now
            self._event_row(box, e["title"], core.when_text(e, self.today, now), e is strong, ended, self.LW)
        if len(evs) > rows:
            self._label(box, f"ほか {len(evs) - rows}件", 10, "sub").pack(anchor="e")

    def render_calendar(self):
        cv = self.cal_cv
        cv.delete("all")
        px = self.px
        W = self.LW
        y = 0
        first = self.shown
        cv.create_text(0, y, anchor="nw", text=f"{first.year} {first.month}", fill=C["sub"], font=self.font(10, bold=True))
        # 月の移動（‹ ›）と、今月に戻る
        nav_y = y + px(6)
        for tag, x, text in (("prev", W - px(46), "‹"), ("next", W - px(8), "›")):
            cv.create_text(x, nav_y, text=text, fill=C["sub"], font=self.font(16), tags=(tag,))
            cv.create_rectangle(x - px(14), nav_y - px(11), x + px(14), nav_y + px(11), outline="", fill="", tags=(tag,))
        cv.tag_bind("prev", "<Button-1>", lambda e: self.move_month(-1))
        cv.tag_bind("next", "<Button-1>", lambda e: self.move_month(1))
        if (first.year, first.month) != (self.today.year, self.today.month):
            cv.create_text(W - px(64), nav_y, anchor="e", text="今月", fill=C["accent_text"], font=self.font(10, bold=True),
                           tags=("home",))
            cv.tag_bind("home", "<Button-1>", lambda e: self.go_today())

        y += px(26)
        col_w = W / 7.0
        for i, ch in enumerate(WEEK_HEAD):
            cv.create_text(col_w * i + col_w / 2, y, text=ch, fill=C["sub"], font=self.font(10), anchor="n")
        y += px(20)

        weeks = pycal.Calendar(firstweekday=6).monthdatescalendar(first.year, first.month)
        row_h = (self.cal_h - y) / 6.0
        table = core.events_by_day(self.events, weeks[0][0], weeks[-1][-1])
        wx = (self.weather or {}).get("daily") or {}
        num = px(22)
        for wi, week in enumerate(weeks):
            for di, d in enumerate(week):
                cx = col_w * di + col_w / 2
                top = y + wi * row_h
                tag = "d" + d.isoformat()
                cv.create_rectangle(col_w * di, top, col_w * (di + 1), top + row_h, outline="", fill="", tags=(tag,))
                cv.tag_bind(tag, "<Button-1>", lambda e, d=d: self.select(d))
                if d.month != first.month:
                    continue                       # 前後の月の日は出さない（iPhone 版のように、すっきり）
                is_today = d == self.today
                if is_today:
                    cv.create_oval(cx - num / 2, top, cx + num / 2, top + num, fill=C["accent"], outline="", tags=(tag,))
                if self.selected == d and not is_today:
                    cv.create_oval(cx - num / 2, top, cx + num / 2, top + num, outline=C["text"], width=max(1, px(1)), tags=(tag,))
                color = C["today_text"] if is_today else (C["sub"] if d < self.today else C["text"])
                cv.create_text(cx, top + num / 2, text=str(d.day), fill=color,
                               font=self.font(12, "num", bold=is_today), tags=(tag,))
                # 14日先までの天気（今日から）
                day = wx.get(d.isoformat())
                if day and d >= self.today:
                    draw_weather_icon(cv, cx - px(6.5), top + num + px(2), px(13), core.weather_kind(day.get("code"))[0],
                                      C["text"], width=1.8)
                if table.get(d):
                    dy = top + num + px(18)
                    r = px(1.8)
                    cv.create_oval(cx - r, dy - r, cx + r, dy + r, fill=C["text"], outline="", tags=(tag,))

    def render_detail(self):
        box = self.detail_box
        for w in box.winfo_children():
            w.destroy()
        px = self.px
        now = self.now_fn().astimezone()
        row_h = px(44)
        fit_rows = max(1, int((self.detail_h - px(18)) // row_h))
        if self.selected:
            d = self.selected
            head = f"{d.month}月{d.day}日（{wd(d)}）"
            hol = self.holidays.get(d)
            row = self._section_head(box, head)
            if hol:
                self._label(row, " · " + hol, 10, "accent_text", bold=True).pack(side="left")
            close = self._label(row, "✕", 11, "sub")
            close._interactive = True
            close.pack(side="right")
            close.bind("<Button-1>", lambda e: self.select(None))
            evs = self.day_events(d)
            if not evs:
                loaded = self._month_loaded(d)
                self._label(box, "予定はありません" if loaded else "読み込み中…", 13, "sub", bold=True).pack(anchor="w", pady=(px(8), 0))
                return
            for e in evs[:fit_rows]:
                self._event_row(box, e["title"], core.when_text(e, d, now), False, False, self.LW)
            if len(evs) > fit_rows:
                self._label(box, f"ほか {len(evs) - fit_rows}件", 10, "sub").pack(anchor="e")
            return
        # 日を選んでいないときは、明日から先の予定
        self._section_head(box, "UPCOMING")
        start = self.today + timedelta(days=1)
        table = core.events_by_day(self.events, start, start + timedelta(days=45))
        items = []
        for d in sorted(table):
            for e in table[d]:
                if e["all_day"] or e["start"].date() == d or d == start:
                    items.append((d, e))
        seen = set()
        uniq = []
        for d, e in items:                         # 何日も続く予定は、始まりの日だけ出す
            k = core.event_key(e)
            if k not in seen:
                seen.add(k)
                uniq.append((d, e))
        if not uniq:
            self._label(box, "これからの予定はありません" if self.events or self.cal_updated else "読み込み中…",
                        13, "sub", bold=True).pack(anchor="w", pady=(px(8), 0))
            return
        for d, e in uniq[:fit_rows]:
            when = core.when_text(e, d, now)
            label = ("明日" if d == start else md_w(d)) + " " + when
            self._event_row(box, e["title"], label, False, False, self.LW)

    def render_clock(self, force=False):
        now = self.now_fn()
        key = (now.hour, now.minute)
        if not force and key == self._last_clock:
            return
        self._last_clock = key
        cv = self.clock_cv
        cv.delete("all")
        px = self.px
        w, h = int(cv["width"]), int(cv["height"])
        cv.create_text(0, 0, anchor="nw", text="TIME", fill=C["sub"], font=self.font(10, bold=True))
        big = self.font(54, "num", bold=True)
        text = f"{now.hour}:{now.minute:02d}"
        cv.create_text(w / 2, h / 2 + px(4), text=text, fill=C["text"], font=big)
        ampm = "午前" if now.hour < 12 else "午後"
        cv.create_text(w / 2, h / 2 + px(48), text=f"{ampm} {now.hour % 12 or 12}時{now.minute}分",
                       fill=C["sub"], font=self.font(11))

    # --- TODO ---

    def _build_todo(self, h):
        px = self.px
        box = self.todo_box
        head = tk.Frame(box, bg=C["bg"])
        head.pack(fill="x")
        self._label(head, "TODO", 10, "sub", bold=True).pack(side="left")
        self.todo_count = self._label(head, "", 10, "sub")
        self.todo_count.pack(side="right")

        # 下から：同期の様子・追加の欄
        self.todo_status = self._label(box, "", 10, "sub", anchor="w")
        self.todo_status.pack(side="bottom", fill="x", pady=(px(4), 0))
        form = tk.Frame(box, bg=C["bg"])
        form.pack(side="bottom", fill="x")
        tk.Frame(box, bg=C["text"], height=max(1, px(1))).pack(side="bottom", fill="x", pady=(px(8), px(10)))

        self.e_title = self._entry(form, "やることを入力", 13)
        self.e_title.pack(fill="x")
        tk.Frame(form, bg=C["faint"], height=max(1, px(1))).pack(fill="x", pady=(px(2), px(8)))
        line = tk.Frame(form, bg=C["bg"])
        line.pack(fill="x")
        self._label(line, "期日", 11, "sub").pack(side="left")
        due_wrap = tk.Frame(line, bg=C["bg"], highlightthickness=max(1, px(1)), highlightbackground=C["faint"],
                            highlightcolor=C["faint"])
        due_wrap.pack(side="left", padx=(px(6), px(8)), fill="x", expand=True)
        self.due_wrap = due_wrap
        self.e_due = self._entry(due_wrap, "12/20・明日", 12, width=8)
        self.e_due.pack(fill="x", padx=px(6), pady=px(4))
        add = tk.Canvas(line, width=px(62), height=px(30), bg=C["bg"], highlightthickness=0, cursor="hand2")
        add._interactive = True
        r = px(15)
        add.create_oval(0, 0, 2 * r, 2 * r, fill=C["accent"], outline="")
        add.create_oval(px(62) - 2 * r, 0, px(62), 2 * r, fill=C["accent"], outline="")
        add.create_rectangle(r, 0, px(62) - r, 2 * r, fill=C["accent"], outline="")
        add.create_text(px(31), r, text="追加", fill=C["text"], font=self.font(13, bold=True))
        add.bind("<Button-1>", lambda e: self.add_todo())
        add.pack(side="right")
        for e in (self.e_title, self.e_due):
            e.bind("<Return>", lambda ev: self.add_todo())

        # 一覧（多いときはホイールで送る）
        self.todo_cv = tk.Canvas(box, bg=C["bg"], highlightthickness=0, width=self.RW)
        self.todo_cv._interactive = True
        self.todo_cv.pack(fill="both", expand=True, pady=(px(4), 0))
        self.todo_inner = tk.Frame(self.todo_cv, bg=C["bg"])
        self.todo_cv.create_window(0, 0, anchor="nw", window=self.todo_inner, width=self.RW)
        self.todo_inner.bind("<Configure>", lambda e: self.todo_cv.configure(scrollregion=self.todo_cv.bbox("all")))
        wheel = lambda e: self.todo_cv.yview_scroll(-1 if (e.delta > 0 or getattr(e, "num", 0) == 4) else 1, "units")
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.todo_cv.bind(seq, wheel)
            self.todo_inner.bind(seq, wheel)
        self._wheel = wheel

    def _entry(self, parent, placeholder, size, width=None):
        e = tk.Entry(parent, bd=0, relief="flat", bg=C["bg"], fg=C["sub"], insertbackground=C["text"],
                     font=self.font(size), highlightthickness=0, **({"width": width} if width else {}))
        e._placeholder = placeholder
        e.insert(0, placeholder)

        def on_in(_):
            if e.get() == placeholder and e.cget("fg") == C["sub"]:
                e.delete(0, "end")
                e.configure(fg=C["text"])

        def on_out(_):
            if not e.get():
                e.insert(0, placeholder)
                e.configure(fg=C["sub"])
        e.bind("<FocusIn>", on_in)
        e.bind("<FocusOut>", on_out)
        e.bind("<Button-1>", lambda _: e.focus_force(), add="+")   # 枠なしの窓でも文字を入れられるように
        return e

    def _entry_value(self, e):
        v = e.get()
        return "" if (v == e._placeholder and e.cget("fg") == C["sub"]) else v.strip()

    def _clear_entry(self, e):
        e.delete(0, "end")
        if self.root.focus_get() is not e:
            e.insert(0, e._placeholder)
            e.configure(fg=C["sub"])

    def add_todo(self):
        title = self._entry_value(self.e_title)
        if not title:
            return
        due = core.parse_due_input(self._entry_value(self.e_due), self.today)
        if due is None:
            self.due_wrap.configure(highlightbackground=C["accent_text"], highlightcolor=C["accent_text"])
            self._status_override = ("期日は 12/20・2026-12-20・明日 のように書いてください", True)
            self.render_todo_status()
            return
        self.due_wrap.configure(highlightbackground=C["faint"], highlightcolor=C["faint"])
        self._status_override = None
        self.todo.add(title, due)
        self._clear_entry(self.e_title)
        self._clear_entry(self.e_due)
        self.render_todo()
        self.schedule_sync()

    def toggle_todo(self, item):
        self.todo.set_done(item["id"], not item.get("done"))
        self.render_todo()
        self.schedule_sync()

    def remove_todo(self, item):
        self.todo.remove(item["id"])
        self.render_todo()
        self.schedule_sync()

    def render_todo(self):
        px = self.px
        for w in self.todo_inner.winfo_children():
            w.destroy()
        snap = self.todo.snapshot()
        open_items, done_items = core.sorted_items(snap["items"])
        self.todo_count.configure(text=f"未完了 {len(open_items)}件")
        title_w = self.RW - px(48)
        if not open_items:
            self._label(self.todo_inner, "ToDo はありません", 13, "sub").pack(anchor="w", pady=(px(10), px(6)))
        for t in open_items:
            self._todo_row(t, title_w)
        if done_items:
            self._label(self.todo_inner, f"完了 {len(done_items)}件", 10, "sub", bold=True).pack(anchor="w", pady=(px(14), px(2)))
            for t in done_items:
                self._todo_row(t, title_w)
        for w in self._all_children(self.todo_inner):
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                w.bind(seq, self._wheel)
        self.render_todo_status()

    def _all_children(self, w):
        out = []
        for c in w.winfo_children():
            out.append(c)
            out.extend(self._all_children(c))
        return out

    def _todo_row(self, t, title_w):
        px = self.px
        done = bool(t.get("done"))
        row = tk.Frame(self.todo_inner, bg=C["bg"])
        row.pack(fill="x")
        inner = tk.Frame(row, bg=C["bg"])
        inner.pack(fill="x", pady=px(6))
        ring = tk.Canvas(inner, width=px(18), height=px(18), bg=C["bg"], highlightthickness=0, cursor="hand2")
        ring._interactive = True
        if done:
            ring.create_oval(px(1), px(1), px(17), px(17), fill=C["sub"], outline="")
            ring.create_line(px(5), px(9.5), px(8), px(12.5), px(13.5), px(6), fill="#FFFFFF", width=max(1, px(2)),
                             capstyle=tk.ROUND, joinstyle=tk.ROUND)
        else:
            ring.create_oval(px(2), px(2), px(16), px(16), outline=C["text"], width=max(1, px(1.5)))
        ring.bind("<Button-1>", lambda e, t=t: self.toggle_todo(t))
        ring.pack(side="left", anchor="n", pady=(px(1), 0))
        x = tk.Label(inner, text="✕", bg=C["bg"], fg=C["sub"], font=self.font(11), cursor="hand2")
        x._interactive = True
        x.bind("<Button-1>", lambda e, t=t: self.remove_todo(t))
        x.pack(side="right", anchor="n")
        col = tk.Frame(inner, bg=C["bg"])
        col.pack(side="left", padx=(px(8), 0), fill="x", expand=True)
        f = self.font(13, strike=done)
        tk.Label(col, text=self.fit(t.get("title", ""), f, title_w), bg=C["bg"], fg=C["sub"] if done else C["text"],
                 font=f, anchor="w").pack(anchor="w")
        if not done:
            text, urgent = core.due_info(t, self.today)
            if text:
                self._label(col, text, 11, "accent_text" if urgent else "sub", bold=urgent).pack(anchor="w")
        tk.Frame(row, bg=C["line"], height=max(1, px(1))).pack(fill="x")

    def render_todo_status(self):
        text, bad = getattr(self, "_status_override", None) or self.todo.status()
        self.todo_status.configure(text=self.fit(text, self.font(10), self.RW), fg=C["accent_text"] if bad else C["sub"])

    def render_footer(self):
        if self.cal_error and not self.months:
            text, color = "予定を読めません: " + self.cal_error, "accent_text"
        else:
            parts = []
            if self.cal_updated:
                parts.append(f"予定 {self.cal_updated.hour}:{self.cal_updated.minute:02d} 更新")
            # 月ごとに読むので、同じカレンダーの失敗が月の数だけ数えられる。いちばん多い月の数を出す
            failures = max([v[1] for v in self.months.values()] or [0])
            if self.cal_error:
                parts.append("更新できませんでした（前回の予定を表示中）")
            elif failures:
                parts.append(f"読めないカレンダーが {failures}件あります")
            text = " · ".join(parts)
            color = "accent_text" if (self.cal_error or failures) else "sub"
        self.foot_left.configure(text=self.fit(text, self.font(10), self.LW + self.RW - self.px(120)), fg=C[color])

    # --- 操作 ---

    def select(self, d):
        if d is not None and d.month != self.shown.month:
            return
        self.selected = None if (d is None or d == self.selected) else d
        self.render_calendar()
        self.render_detail()

    def move_month(self, step):
        y, m = divmod(self.shown.year * 12 + self.shown.month - 1 + step, 12)
        m += 1
        self.shown = date(y, m, 1)
        self.selected = None
        self.render_calendar()
        self.render_detail()
        if (y, m) not in self.months:
            self.refresh_calendar(months=[(y, m)])

    def go_today(self):
        self.shown = date(self.today.year, self.today.month, 1)
        self.selected = None
        self.render_calendar()
        self.render_detail()

    def _month_loaded(self, d):
        return (d.year, d.month) in self.months

    # --- 読み込み（別のスレッドで通信し、結果は queue で画面のスレッドに渡す） ---

    def _run(self, name, fn):
        if name in self._busy:
            return
        self._busy.add(name)

        def work():
            try:
                res = fn()
                self.q.put((name, res, None))
            except Exception as e:                  # 画面には文で出す
                self.q.put((name, None, e))
        if self.background:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()
            self._drain()

    def months_needed(self):
        t = self.today
        nxt = date(t.year + (t.month == 12), t.month % 12 + 1, 1)
        ms = {(t.year, t.month), (nxt.year, nxt.month), (self.shown.year, self.shown.month)}
        return sorted(ms)

    def refresh_calendar(self, months=None):
        if not self.cal_src:
            return
        months = months or self.months_needed()

        def fn():
            out = {}
            for (y, m) in months:
                first = date(y, m, 1)
                last = date(y, m, pycal.monthrange(y, m)[1])
                out[(y, m)] = self.cal_src.fetch(first, last)
            return out
        self._run("calendar:" + ",".join(f"{y}-{m}" for y, m in months), fn)

    def refresh_weather(self):
        if not self.weather_fn:
            return
        self._run("weather", lambda: self.weather_fn(self.cfg["latitude"], self.cfg["longitude"]))

    def sync_todo(self):
        self._run("todo", self.todo.sync)

    def schedule_sync(self, delay_ms=1500):
        """操作が続くあいだは待ち、手が止まってから送る"""
        if self._sync_after:
            self.root.after_cancel(self._sync_after)
        self._sync_after = self.root.after(delay_ms, self.sync_todo)
        self.render_todo_status()

    def refresh_all(self, force=False):
        self.refresh_calendar()
        self.refresh_weather()
        self.sync_todo()
        if self.background:
            now = time.time()
            self._next = {"calendar": now + self.cfg["calendar_refresh_minutes"] * 60,
                          "weather": now + self.cfg["weather_refresh_minutes"] * 60,
                          "todo": now + self.cfg["todo_refresh_minutes"] * 60}

    def _poll(self):
        self._drain()
        self.root.after(150, self._poll)

    def _drain(self):
        changed = set()
        while True:
            try:
                name, res, err = self.q.get_nowait()
            except queue.Empty:
                break
            self._busy.discard(name)
            if name.startswith("calendar:"):
                if err is None:
                    for k, v in res.items():
                        self.months[k] = (v[0], v[1], time.time())
                    self._merge_events()
                    self.cal_error = None
                    self.cal_updated = self.now_fn()
                    self._save_cache()
                else:
                    self.cal_error = str(err)[:160]
                changed.add("calendar")
            elif name == "weather":
                if err is None:
                    self.weather = res
                    self.weather_error = None
                    self._save_cache()
                else:
                    self.weather_error = str(err)[:160]
                    if self.weather:
                        self.weather["stale"] = True
                changed.add("weather")
            elif name == "todo":
                changed.add("todo")
        if "calendar" in changed or "weather" in changed:
            self.render_tiles()
            self.render_today()
            self.render_calendar()
            self.render_detail()
            self.render_footer()
        if "todo" in changed:
            self.render_todo()

    def _merge_events(self):
        seen, merged = set(), []
        for k in sorted(self.months):
            for e in self.months[k][0]:
                key = core.event_key(e)
                if key not in seen:
                    seen.add(key)
                    merged.append(e)
        merged.sort(key=core.sort_key)
        self.events = merged

    def _tick(self):
        now = self.now_fn()
        if now.date() != self.today:                # 日付が変わった
            if (self.shown.year, self.shown.month) == (self.today.year, self.today.month):
                self.shown = date(now.year, now.month, 1)
            self.today = now.date()
            self.selected = None
            self.render_all()
            self.refresh_all()
        else:
            self.render_clock()
            t = time.time()
            nxt = getattr(self, "_next", {})
            if t >= nxt.get("calendar", 1e18):
                nxt["calendar"] = t + self.cfg["calendar_refresh_minutes"] * 60
                self.refresh_calendar()
            if t >= nxt.get("weather", 1e18):
                nxt["weather"] = t + self.cfg["weather_refresh_minutes"] * 60
                self.refresh_weather()
            if t >= nxt.get("todo", 1e18):
                nxt["todo"] = t + self.cfg["todo_refresh_minutes"] * 60
                self.sync_todo()
            if self._last_clock and now.minute != self._last_clock[1]:
                self.render_today()                 # 「進行中」などの表示を分ごとに直す
        self.root.after(1000 - int(time.time() * 1000) % 1000 + 5, self._tick)

    # --- 前回の表示を覚えておく（次に起動したとき、通信できなくてもすぐ出す） ---

    def _load_cache(self):
        if not self.cache_path:
            return
        c = core.load_json(self.cache_path, {})
        if not isinstance(c, dict):
            return
        months = {}
        for k, v in (c.get("months") or {}).items():
            try:
                y, m = (int(x) for x in k.split("-"))
                months[(y, m)] = (core.events_from_json(v.get("events")), int(v.get("failures", 0)), float(v.get("at", 0)))
            except (ValueError, AttributeError):
                continue
        self.months = months
        self._merge_events()
        if months:                                  # 前回読めた時刻（下の欄の「予定 14:30 更新」）
            self.cal_updated = datetime.fromtimestamp(max(v[2] for v in months.values()))
        w = c.get("weather")
        if isinstance(w, dict) and isinstance(w.get("daily"), dict):
            w["stale"] = True
            self.weather = w

    def _save_cache(self):
        if not self.cache_path:
            return
        data = {"months": {f"{y}-{m}": {"events": core.events_to_json(v[0]), "failures": v[1], "at": v[2]}
                           for (y, m), v in self.months.items()},
                "weather": {k: v for k, v in (self.weather or {}).items() if k != "stale"} or None}
        try:
            core.save_json(self.cache_path, data)
        except OSError:
            pass


def show_error(root, message):
    """設定に誤りがあるときの小さな窓"""
    root.title("カレンダー ウィジェット")
    root.configure(bg=C["bg"])
    tk.Label(root, text="起動できませんでした", bg=C["bg"], fg=C["text"], font=("Yu Gothic UI", 13, "bold")).pack(
        anchor="w", padx=20, pady=(18, 6))
    tk.Label(root, text=message, bg=C["bg"], fg=C["sub"], justify="left", wraplength=460,
             font=("Yu Gothic UI", 10)).pack(anchor="w", padx=20)
    tk.Button(root, text="閉じる", command=root.destroy).pack(anchor="e", padx=20, pady=16)


def set_dpi_aware():
    """高解像度の画面で文字がぼやけないようにする（Windows だけ）"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def main():
    set_dpi_aware()
    root = tk.Tk()
    try:
        cfg = core.load_config()
    except core.ConfigError as e:
        show_error(root, str(e))
        root.mainloop()
        return
    cal = core.CalendarSource(cfg["service_account_file"], cfg["calendar_ids"]) if cfg["calendar_ids"] else None
    todo = core.TodoStore(core.TODO_PATH, cfg["todo_sync_url"])
    CalendarWidget(root, cfg, cal, core.fetch_weather, todo, core.load_holidays())
    root.mainloop()


if __name__ == "__main__":
    main()
