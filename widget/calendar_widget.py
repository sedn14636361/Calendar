"""Windows のデスクトップに置く、縦長のカレンダーウィジェット。

    左の列: 日付・天気 ／ 今日の予定 ／ 月のカレンダー（日を押すとその日の予定）
    右の列: 時計 ／ TODO（スプレッドシートを通して iPhone の ToDo と同期）

見た目は iPhone のウィジェット（Scriptable の WeatherCalendar・Schedule・ToDo）に合わせた、白地のフラットなもの。
表示はできるだけ英語で短く。起動は start_widget.bat（プロジェクト直下）。設定は widget\\widget_config.json。
マウスを乗せると時計の右上に歯車が出て、押すとメニュー（Refresh・Always on top・Settings・Quit）。ドラッグで動かせる。
"""
import calendar as pycal
import ctypes
import os
import queue
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shapes  # noqa: E402
import widget_core as core  # noqa: E402

# iPhone 版と同じ色
C = {
    "bg": "#FFFFFF", "text": "#111111", "sub": "#6B6B6B", "line": "#EBEBEB", "faint": "#D4D4D4",
    "accent": "#FF5A1F", "accent_hover": "#FF7646", "accent_press": "#E84E14", "accent_text": "#C2410C",
    "today_text": "#FFFFFF", "border": "#E2E2E2", "hover": "#F3F3F3", "day_hover": "#E9E9E9", "due_soft": "#FFE5D8",
}
WEEK_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]   # date.weekday() の順
WEEK_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
WEEK_JA = "月火水木金土日"                      # ToDo の期日（iPhone 版と同じ日本語）
WEEK_HEAD = "SMTWTFS"                 # カレンダーの見出し（iPhone 版と同じく日曜はじまり）
MONTHS = ["", "January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]
MONTHS_SHORT = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
CACHE_PATH = os.path.join(core.HERE, "widget_cache.json")

UI_FONTS = ["Yu Gothic UI", "Meiryo UI", "Yu Gothic", "Meiryo", "Noto Sans JP", "IPAPGothic", "IPAGothic"]
UI_FONTS_BOLD = ["Yu Gothic UI Semibold", "Yu Gothic UI", "Meiryo UI", "Noto Sans JP", "IPAPGothic", "IPAGothic"]
NUM_FONTS = ["Segoe UI Semibold", "Segoe UI", "Yu Gothic UI", "DejaVu Sans", "IPAPGothic"]
SYMBOL_FONTS = ["Segoe UI Symbol", "Segoe UI", "DejaVu Sans"]
ICON_FONTS = ["Segoe Fluent Icons", "Segoe MDL2 Assets"]      # Windows の線のアイコン
# アイコン：(Windows のアイコン用の字, それが無いときの字)
ICONS = {"gear": ("", "⚙"), "pin": ("", "⊙"), "pinned": ("", "●"), "refresh": ("", "⟳"),
         "calendar": ("", "▦"), "settings": ("", "⚙"), "quit": ("", "⏻")}
ANIM_MS, ANIM_STEPS = 140, 6        # 触れたときの色の変わり方（時間・段数）


def wd(d):
    return WEEK_SHORT[d.weekday()]


def md_w(d):
    return f"{d.month}/{d.day} {wd(d)}"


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


# ---------- 動き（触れたら色をふわっと変える） ----------

class Tweens:
    """key ごとに 0→1（触れた）／1→0（離れた）へ、少しずつ値を進めて apply(t) を呼ぶ。
       途中で向きが変わったら、その位置から戻る。部品が消えていたら止める。"""

    def __init__(self, root, enabled=True):
        self.root = root
        self.enabled = enabled
        self.pos = {}
        self.jobs = {}

    def go(self, key, apply, forward, ms=ANIM_MS, steps=ANIM_STEPS):
        target = 1.0 if forward else 0.0
        job = self.jobs.pop(key, None)
        if job:
            self.root.after_cancel(job)
        if not self.enabled:
            self.pos[key] = target
            self._apply(key, apply, target)
            return
        step = 1.0 / steps
        delay = max(10, ms // steps)

        def tick():
            p = self.pos.get(key, 0.0)
            p = min(target, p + step) if forward else max(target, p - step)
            self.pos[key] = p
            if not self._apply(key, apply, p):
                return
            if p != target:
                self.jobs[key] = self.root.after(delay, tick)
            else:
                self.jobs.pop(key, None)
                if p == 0.0:
                    self.pos.pop(key, None)
        tick()

    def _apply(self, key, apply, p):
        try:
            apply(p)
            return True
        except tk.TclError:                      # 描き直しで部品が消えた
            self.pos.pop(key, None)
            self.jobs.pop(key, None)
            return False

    def fade_window(self, win, show=True, ms=160, then=None):
        """窓をふわっと出す／消す（-alpha を少しずつ変える）"""
        if not self.enabled:
            if then:
                then()
            return
        steps = 8
        vals = [i / steps for i in range(1, steps + 1)]
        if not show:
            vals = list(reversed([i / steps for i in range(0, steps)]))

        def tick(i=0):
            try:
                win.attributes("-alpha", vals[i])
            except tk.TclError:
                return
            if i + 1 < len(vals):
                win.after(max(10, ms // steps), lambda: tick(i + 1))
            elif then:
                then()
        tick()


# ---------- Windows の画面まわり ----------

class _LOGFONTW(ctypes.Structure if sys.platform == "win32" else object):
    if sys.platform == "win32":
        _fields_ = [("lfHeight", ctypes.c_long), ("lfWidth", ctypes.c_long), ("lfEscapement", ctypes.c_long),
                    ("lfOrientation", ctypes.c_long), ("lfWeight", ctypes.c_long), ("lfItalic", ctypes.c_byte),
                    ("lfUnderline", ctypes.c_byte), ("lfStrikeOut", ctypes.c_byte), ("lfCharSet", ctypes.c_byte),
                    ("lfOutPrecision", ctypes.c_byte), ("lfClipPrecision", ctypes.c_byte),
                    ("lfQuality", ctypes.c_byte), ("lfPitchAndFamily", ctypes.c_byte),
                    ("lfFaceName", ctypes.c_wchar * 32)]


def ime_font(widget):
    """日本語入力の変換前の文字を、入力欄と同じ字体・大きさで出す。
       Tk は変換中の窓の位置だけを決め、字体は渡さない（Windows の既定の字になる）ので、ここで渡す"""
    if sys.platform != "win32":
        return False
    try:
        f = tkfont.Font(root=widget, font=widget.cget("font"))
        size = int(f.cget("size"))
        height = -size if size < 0 else round(size * widget.winfo_fpixels("1p"))
        imm = ctypes.windll.imm32
        imm.ImmGetContext.restype = ctypes.c_void_p
        imm.ImmGetContext.argtypes = [ctypes.c_void_p]
        imm.ImmReleaseContext.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        imm.ImmSetCompositionFontW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        hwnd = widget.winfo_id()
        himc = imm.ImmGetContext(hwnd)
        if not himc:
            return False
        lf = _LOGFONTW()
        lf.lfHeight = -abs(height)
        lf.lfWeight = 700 if f.cget("weight") == "bold" else 400
        lf.lfCharSet = 1                               # DEFAULT_CHARSET
        lf.lfQuality = 5                               # CLEARTYPE_QUALITY
        lf.lfFaceName = f.actual("family")[:31]
        ok = bool(imm.ImmSetCompositionFontW(himc, ctypes.byref(lf)))
        imm.ImmReleaseContext(hwnd, himc)
        return ok
    except Exception:
        return False


def round_corners(win):
    """Windows 11 では窓の角を丸くする（ほかの環境では何もしない）"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        pref = ctypes.c_int(2)                  # DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
    except Exception:
        pass


class DesktopLevel:
    """ピン留め中は、窓をいつも一番下（壁紙のすぐ上）に置く。
       Windows が窓の重なり順を変えようとするたびに（クリックしたときも）、一番下へ置き直させる"""
    WM_WINDOWPOSCHANGING = 0x0046
    SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE = 0x1, 0x2, 0x4, 0x10
    HWND_BOTTOM = 1

    def __init__(self, win):
        import ctypes
        from ctypes import wintypes
        self.on = False
        u = ctypes.windll.user32
        win.update_idletasks()
        self.hwnd = u.GetParent(win.winfo_id()) or win.winfo_id()
        LRESULT = ctypes.c_ssize_t
        self.WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        u.SetWindowLongPtrW.restype = ctypes.c_void_p
        u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        u.CallWindowProcW.restype = LRESULT
        u.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, wintypes.UINT]

        class WINDOWPOS(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("hwndInsertAfter", wintypes.HWND), ("x", ctypes.c_int),
                        ("y", ctypes.c_int), ("cx", ctypes.c_int), ("cy", ctypes.c_int), ("flags", wintypes.UINT)]
        self._u, self._ct, self._WP = u, ctypes, WINDOWPOS

        def proc(hwnd, msg, wp, lp):
            if self.on and msg == self.WM_WINDOWPOSCHANGING and lp:
                pos = ctypes.cast(lp, ctypes.POINTER(WINDOWPOS)).contents
                if not pos.flags & self.SWP_NOZORDER:
                    pos.hwndInsertAfter = self.HWND_BOTTOM
            return u.CallWindowProcW(self._old, hwnd, msg, wp, lp)
        self._proc = self.WNDPROC(proc)                 # 消えないように持っておく
        self._old = u.SetWindowLongPtrW(self.hwnd, -4, ctypes.cast(self._proc, ctypes.c_void_p))   # GWLP_WNDPROC

    def set(self, on):
        self.on = on
        if on:
            self._u.SetWindowPos(self.hwnd, self.HWND_BOTTOM, 0, 0, 0, 0,
                                 self.SWP_NOMOVE | self.SWP_NOSIZE | self.SWP_NOACTIVATE)


def monitor_areas(root):
    """つながっているモニターごとの作業領域（タスクバーを除いた範囲）。(左, 上, 右, 下) の並び"""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class MONITORINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
            out = []
            proc_t = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC,
                                        ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

            def cb(hmon, _hdc, _rect, _lp):
                mi = MONITORINFO()
                mi.cbSize = ctypes.sizeof(MONITORINFO)
                if ctypes.windll.user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                    r = mi.rcWork
                    out.append((r.left, r.top, r.right, r.bottom))
                return 1
            ctypes.windll.user32.EnumDisplayMonitors(None, None, proc_t(cb), 0)
            if out:
                return out
        except Exception:
            pass
    return [(0, 0, root.winfo_screenwidth(), root.winfo_screenheight())]


# ---------- ウィジェット本体 ----------

class CalendarWidget:
    def __init__(self, root, cfg, calendar_source, weather_fn, todo, holidays, now_fn=datetime.now,
                 state_path=core.STATE_PATH, cache_path=CACHE_PATH, background=True, areas=None,
                 config_path=core.CONFIG_PATH):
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
        self.areas = areas            # テストでモニターの並びを決めるとき用。None なら Windows に聞く
        self.config_path = config_path
        self.q = queue.Queue()
        self.S = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.fonts = {}
        self.families = set(tkfont.families(root))
        self.tw = Tweens(root, enabled=background)
        self._caps = {}
        self._imgs = {}

        now = now_fn()
        self.today = now.date()
        self.shown = date(self.today.year, self.today.month, 1)
        self.selected = None
        self.due = ""                   # ToDo に付ける期日（YYYY-MM-DD）。小さなカレンダーで選ぶ
        self.picker = None
        self.pick_for = "due"           # 小さなカレンダーで選ぶもの："due"（ToDo の期日）か "event"（予定の日）
        self.events = []               # 読めた予定（月をまたいで合わせたもの）
        self.months = {}               # {(年, 月): (予定, 読めなかった数, 読んだ時刻)}
        self.cal_error = None
        self.cal_updated = None
        self.weather = None
        self.weather_error = None
        self._busy = set()
        self._sync_after = None
        self._last_clock = None
        self._status_override = None
        self._load_cache()
        if calendar_source is None:
            self.cal_error = "Add calendar IDs to widget_config.json"

        self.state = core.load_json(state_path, {}) if state_path else {}
        self._build_window()
        self._build_layout()
        self.render_all()
        if background:
            self.root.attributes("-alpha", 0.0)       # 透明にしてから角を丸め、ふわっと出す
            round_corners(self.root)
            self.root.after(30, lambda: self.tw.fade_window(self.root, True, ms=260))
            self.root.after(150, self._poll)
            self.root.after(200, self.refresh_all)
            self.root.after(1000, self._tick)

    # --- 寸法・文字・画像 ---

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
            if kind == "symbol":
                fam = self.pick(SYMBOL_FONTS)
            elif kind == "icon":
                fam = self.pick(ICON_FONTS + SYMBOL_FONTS)
            else:
                fam = self.pick(NUM_FONTS if kind == "num" else (UI_FONTS_BOLD if bold else UI_FONTS))
            bold_by_name = "Semibold" in fam
            self.fonts[key] = tkfont.Font(root=self.root, family=fam, size=-self.px(size),
                                          weight="bold" if bold and not bold_by_name else "normal",
                                          overstrike=1 if strike else 0)
        return self.fonts[key]

    def icon(self, name):
        """アイコンの字。Windows のアイコン用フォントが無いときは、似た記号にする"""
        has = any(f in self.families for f in ICON_FONTS)
        return ICONS[name][0 if has else 1]

    def fit(self, text, font, width):
        """幅に収まらない文字は「…」で切る（tkinter の Label は自動では切らないため）"""
        if font.measure(text) <= width:
            return text
        while text and font.measure(text + "…") > width:
            text = text[:-1]
        return text + "…"

    def img(self, key, make):
        """作った画像は覚えておき、同じものは作り直さない"""
        if key not in self._imgs:
            self._imgs[key] = make()
        return self._imgs[key]

    def circle_img(self, size, fill=None, ring=None, ring_w=1.0, check=None, bg=None, scale=1.0):
        bg = bg or C["bg"]
        return self.img(("circle", size, fill, ring, ring_w, check, bg, round(scale, 3)),
                        lambda: shapes.circle(self.root, size, bg, fill=fill, ring=ring, ring_w=ring_w, scale=scale,
                                              check=check, check_w=max(1.4, self.px(1.7))))

    def frames(self, a, b, make):
        """色 a から b へ ANIM_STEPS 段の画像（触れたときの動き用）"""
        return [make(shapes.lerp(a, b, i / ANIM_STEPS)) for i in range(ANIM_STEPS + 1)]

    def screen_areas(self):
        return self.areas or monitor_areas(self.root)

    # --- 窓 ---

    def _build_window(self):
        r = self.root
        r.title("Calendar")
        r.configure(bg=C["bg"])
        r.overrideredirect(True)
        self.W = self.px(self.cfg["width"])
        sh = r.winfo_screenheight()
        self.H = min(self.px(self.cfg["height"]), sh - self.px(60))
        # 前回の位置に出す。モニターが2台以上でも、そのモニターの上にあればそのまま（メインの左のモニターは x がマイナス）
        areas = self.screen_areas()
        main = core.area_at(0, 0, areas)
        default = (main[2] - self.W - self.px(24), main[1] + self.px(40))
        x, y = core.restore_pos(self.state.get("x"), self.state.get("y"), areas, default)
        r.geometry(f"{self.W}x{self.H}+{x}+{y}")
        # ピン留め（壁紙のすぐ上に固定）。はじめは留めておく（前の版の「最前面」の記録は使わない）
        self.pinned = tk.BooleanVar(value=bool(self.state.get("pinned", True)))
        r.attributes("-topmost", False)
        self.desk = None
        if self.background and sys.platform == "win32":
            try:
                self.desk = DesktopLevel(r)
            except Exception:
                self.desk = None
        r.after_idle(self._apply_pin)

        # メニューは時計の右上の歯車から開く（右クリックでは開かない）。最前面の固定は歯車の左のピン
        self.menu_panel = None
        self.settings_win = None
        self.today_panel = None
        self.event_panel = None
        self.cal_names = []
        self.today_more = None
        r.bind_all("<ButtonPress-1>", self._click_anywhere, add="+")
        r.bind_all("<ButtonPress-1>", self._drag_start, add="+")
        r.bind_all("<B1-Motion>", self._drag_move, add="+")
        r.bind_all("<ButtonRelease-1>", self._drag_end, add="+")
        r.bind_all("<Escape>", self._escape, add="+")
        # 日本語入力の変換前の文字も、入力欄と同じ字体で（入力欄に入るたびに渡す）
        r.bind_class("Entry", "<FocusIn>", lambda e: ime_font(e.widget), add="+")
        r.bind("<Enter>", lambda e: self._pointer_in(True), add="+")
        r.bind("<Leave>", lambda e: self.root.after(60, self._check_pointer), add="+")
        self._drag = None

    def _interactive(self, w):
        while w is not None:
            if getattr(w, "_interactive", False) or isinstance(w, tk.Entry):
                return True
            w = getattr(w, "master", None)
        return False

    def _drag_start(self, e):
        if not hasattr(e.widget, "winfo_toplevel") or e.widget.winfo_toplevel() is not self.root:
            self._drag = None                      # 小さなカレンダーの上では動かさない
            return
        tags = self.icon_cv.gettags("current") if e.widget is self.icon_cv else ()
        on_icon = "gear" in tags or "pin" in tags
        # ピン留め中は、位置も動かさない
        self._drag = None if (self.pinned.get() or on_icon or self._interactive(e.widget)) else (
            e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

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
        self.state.pop("topmost", None)
        self.state.update(x=self.root.winfo_x(), y=self.root.winfo_y(), pinned=self.pinned.get())
        try:
            core.save_json(self.state_path, self.state)
        except OSError:
            pass

    def toggle_pin(self, e=None):
        """ピン：押すたびに、壁紙のすぐ上への固定／解除を切り替える（解除するとふつうの窓になる）"""
        self.pinned.set(not self.pinned.get())
        self._apply_pin()
        if not self.pinned.get():
            self.root.lift()                          # 解除したら、ほかの窓の前に出す
        self._save_state()
        self._icons_apply()

    def _apply_pin(self):
        if self.desk:
            self.desk.set(self.pinned.get())

    def quit(self):
        self._save_state()
        self.root.destroy()

    def _click_anywhere(self, e):
        """入力欄の外を押したら、入力欄から離れる（文字を入れる縦棒が残り続けないように）。
           小さなカレンダーの外を押したら、それを閉じる"""
        w = e.widget
        if w is not self.e_title:
            self.leave_entry()
        try:
            top = w.winfo_toplevel()
        except (AttributeError, tk.TclError):
            top = None
        if self.picker and top is not self.picker and w is not self.pick_anchor():
            self.close_picker()
        tp = getattr(self, "time_pop", None)
        if tp and top is not tp and w not in getattr(self, "ev_time_cv", {}).values():
            self.close_time_list()
        on_gear = w is self.icon_cv and "gear" in self.icon_cv.gettags("current")
        if self.menu_panel and top is not self.menu_panel and not on_gear:
            self.close_menu()
        if self.today_panel and top is not self.today_panel and w is not self.today_more:
            self.close_today_panel()

    def _escape(self, e=None):
        if self.picker or getattr(self, "time_pop", None):
            self.close_picker()                    # 小さなカレンダー・時刻の一覧だけ先に閉じる
            self.close_time_list()
            return
        self.close_menu()
        self.close_today_panel()
        self.close_event_panel()
        self.leave_entry()

    def leave_entry(self):
        """入力欄から離れる。空なら「New task」の案内に戻す"""
        e = self.e_title
        try:
            focused = self.root.focus_get()
        except (KeyError, tk.TclError):            # メニューが開いているときなど
            focused = None
        if focused is e:
            self.root.focus_set()
        if not e.get() or (e.get() == e._placeholder and e.cget("fg") == C["sub"]):
            e.delete(0, "end")
            e.insert(0, e._placeholder)
            e.configure(fg=C["sub"])

    # --- ピンと歯車（マウスがウィジェットの上にあるときだけ見せる） ---

    def _pointer_in(self, inside):
        if not inside and (self.menu_panel or self.settings_win or self.today_panel or self.event_panel):
            return                                 # メニューや設定を開いているあいだは出したまま
        self.tw.go(("icons", "show"), self._icons_show, inside, ms=180)

    def _check_pointer(self):
        try:
            x, y = self.root.winfo_pointerxy()
            rx, ry = self.root.winfo_rootx(), self.root.winfo_rooty()
            inside = rx <= x < rx + self.root.winfo_width() and ry <= y < ry + self.root.winfo_height()
        except tk.TclError:
            return
        if not inside:
            self._pointer_in(False)

    def _icons_show(self, t):
        self._icons_t = t
        self._icons_apply()

    def _icon_hover(self, name, t):
        self._icons_hot[name] = t
        self._icons_apply()

    def _icons_apply(self):
        """ピンは固定中ならオレンジ、そうでなければ灰色。触れると濃くなる。普段は地の色（見えない）"""
        t = getattr(self, "_icons_t", 0.0)
        pinned = self.pinned.get()
        cv = self.icon_cv
        for name in ("pin", "gear"):
            if name == "pin" and pinned:
                base, hot = C["accent"], C["accent_press"]
            else:
                base, hot = C["sub"], C["text"]
            col = shapes.lerp(base, hot, self._icons_hot.get(name, 0.0))
            cv.itemconfigure(name + "_t", fill=shapes.lerp(C["bg"], col, t))
        cv.itemconfigure("pin_t", text=self.icon("pinned" if pinned else "pin"))

    def open_menu(self, e=None):
        """歯車の下に、ウィジェットと同じ見た目のメニューを出す"""
        if self.menu_panel:
            self.close_menu()
            return
        px = self.px
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.configure(bg=C["bg"], highlightthickness=max(1, px(1)), highlightbackground=C["border"])
        win.attributes("-topmost", True)
        self.menu_panel = win
        body = tk.Frame(win, bg=C["bg"])
        body.pack(padx=px(6), pady=px(6))
        items = [("refresh", "今すぐ更新", lambda: self.refresh_all(force=True)),
                 ("calendar", "今月に戻る", self.go_today),
                 ("settings", "設定", self.open_settings),
                 None,
                 ("quit", "終了", self.quit)]
        for it in items:
            if it is None:
                tk.Frame(body, bg=C["line"], height=max(1, px(1))).pack(fill="x", pady=px(4), padx=px(8))
                continue
            self._menu_row(body, *it)
        tk.Label(body, text="天気データ: Open-Meteo.com", bg=C["bg"], fg=C["faint"],
                 font=self.font(9, "num"), anchor="w").pack(fill="x", padx=px(12), pady=(px(6), px(2)))
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        cv = self.icon_cv
        x0, y0, x1, y1 = cv.bbox("gear")
        ax1, ay0 = cv.winfo_rootx() + x1, cv.winfo_rooty() + y0
        anchor = (ax1 - w, ay0, ax1, cv.winfo_rooty() + y1)       # 右端を歯車にそろえる
        area = core.area_at(ax1, ay0, self.screen_areas())
        x, y = core.popup_pos(anchor, (w, h), area, gap=px(4))
        win.geometry(f"+{x}+{y}")
        if self.background:
            win.attributes("-alpha", 0.0)
        win.deiconify()
        if self.background:
            round_corners(win)
            self.tw.fade_window(win, True, ms=120)

    def _menu_row(self, parent, icon, text, action):
        px = self.px
        row = tk.Frame(parent, bg=C["bg"], cursor="hand2")
        row.pack(fill="x")
        ic = tk.Label(row, text=self.icon(icon), bg=C["bg"], fg=C["sub"], font=self.font(13, "icon"),
                      width=2, cursor="hand2")
        ic.pack(side="left", padx=(px(8), px(4)), pady=px(7))
        lb = tk.Label(row, text=text, bg=C["bg"], fg=C["text"], font=self.font(12), anchor="w", width=12,
                      cursor="hand2")
        lb.pack(side="left", padx=(0, px(14)))
        parts = (row, ic, lb)
        key = ("menu", str(row))

        def apply(t):
            bg = shapes.lerp(C["bg"], C["hover"], t)
            for w in parts:
                w.configure(bg=bg)
            ic.configure(fg=shapes.lerp(C["sub"], C["text"], t))

        def run(_e):
            self.close_menu()
            action()
        for w in parts:
            w._interactive = True
            w.bind("<Enter>", lambda e: self.tw.go(key, apply, True))
            w.bind("<Leave>", lambda e: self._todo_leave(row, key, apply))
            w.bind("<ButtonRelease-1>", run)
        row.menu_text = text                      # テストで項目を確かめる用

    def close_menu(self):
        win, self.menu_panel = self.menu_panel, None
        if win:
            self.tw.fade_window(win, False, ms=100, then=win.destroy)
            self._check_pointer()

    # --- 設定画面（設定ファイルを、ウィジェットの中で書き換える） ---

    def open_settings(self):
        if self.settings_win:
            self.settings_win.lift()
            return
        px = self.px
        raw = core.load_json(self.config_path, {})
        raw = raw if isinstance(raw, dict) else {}
        cfg = dict(core.DEFAULTS, **{k: v for k, v in raw.items() if not k.startswith("_")})
        ids = cfg.get("calendar_ids") or []
        if isinstance(ids, str):
            ids = [s for s in ids.replace(",", "\n").split("\n")]

        win = tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.configure(bg=C["bg"], highlightthickness=max(1, px(1)), highlightbackground=C["border"])
        win.attributes("-topmost", True)
        self.settings_win = win
        win.bind("<Escape>", lambda e: self.close_settings())
        body = tk.Frame(win, bg=C["bg"])
        body.pack(padx=px(22), pady=px(18), fill="both")
        fw = px(330)

        head = tk.Frame(body, bg=C["bg"])
        head.pack(fill="x")
        tk.Label(head, text="設定", bg=C["bg"], fg=C["text"], font=self.font(15, bold=True)).pack(side="left")
        close = tk.Label(head, text="✕", bg=C["bg"], fg=C["sub"], font=self.font(12))
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: self.close_settings())
        self._hover_fg(close, "sub", "text")

        def section(title, note=""):
            row = tk.Frame(body, bg=C["bg"])
            row.pack(fill="x", pady=(px(14), px(4)))
            tk.Label(row, text=title, bg=C["bg"], fg=C["sub"], font=self.font(10, bold=True)).pack(side="left")
            if note:
                tk.Label(row, text=note, bg=C["bg"], fg=C["faint"], font=self.font(9)).pack(side="left", padx=px(8))

        def field(parent, value, width=None, **pack):
            e = tk.Entry(parent, bd=0, relief="flat", bg=C["bg"], fg=C["text"], insertbackground=C["text"],
                         font=self.font(11), highlightthickness=max(1, px(1)), highlightbackground=C["faint"],
                         highlightcolor=C["accent"], **({"width": width} if width else {}))
            e.insert(0, value)
            e.bind("<Button-1>", lambda _: e.focus_force(), add="+")
            e.pack(**pack)
            return e

        def small(parent, text):
            tk.Label(parent, text=text, bg=C["bg"], fg=C["sub"], font=self.font(10)).pack(side="left", padx=(0, px(4)))

        section("カレンダー ID", "1行に1つ")
        self.s_ids = tk.Text(body, height=3, width=1, bd=0, relief="flat", bg=C["bg"], fg=C["text"],
                             insertbackground=C["text"], font=self.font(10, "num"), wrap="none",
                             highlightthickness=max(1, px(1)), highlightbackground=C["faint"],
                             highlightcolor=C["accent"], padx=px(4), pady=px(3))
        self.s_ids.insert("1.0", "\n".join(str(i) for i in ids))
        self.s_ids.bind("<Button-1>", lambda _: self.s_ids.focus_force(), add="+")
        self.s_ids.pack(fill="x", ipady=0)
        tk.Frame(body, bg=C["bg"], width=fw, height=1).pack()

        section("天気の場所", "緯度・経度は Google マップで右クリックすると出ます")
        row = tk.Frame(body, bg=C["bg"])
        row.pack(fill="x")
        small(row, "地名")
        self.s_place = field(row, str(cfg.get("place_name", "")), width=8, side="left", ipady=px(3))
        small(row, "  緯度")
        self.s_lat = field(row, str(cfg.get("latitude", "")), width=8, side="left", ipady=px(3))
        small(row, "  経度")
        self.s_lon = field(row, str(cfg.get("longitude", "")), width=8, side="left", ipady=px(3))

        section("ToDo の同期 URL", "空ならこの PC だけに保存")
        self.s_url = field(body, str(cfg.get("todo_sync_url", "")), fill="x", ipady=px(3))
        tk.Label(body, text="https://script.google.com/macros/s/…/exec の形（README 20-3）", bg=C["bg"],
                 fg=C["faint"], font=self.font(9), anchor="w").pack(fill="x", pady=(px(3), 0))

        section("ウィジェットの大きさ")
        row = tk.Frame(body, bg=C["bg"])
        row.pack(fill="x")
        small(row, "幅")
        self.s_w = field(row, str(cfg.get("width", "")), width=6, side="left", ipady=px(3))
        small(row, "  高さ")
        self.s_h = field(row, str(cfg.get("height", "")), width=6, side="left", ipady=px(3))

        self.s_error = tk.Label(body, text="", bg=C["bg"], fg=C["accent_text"], font=self.font(10), anchor="w",
                                justify="left", wraplength=fw)
        self.s_error.pack(fill="x", pady=(px(12), 0))

        # 保存すると、ウィジェットを起動し直して反映する
        btns = tk.Frame(body, bg=C["bg"])
        btns.pack(fill="x", pady=(px(8), 0))
        bw, bh, radius = px(96), px(32), px(9)
        save = tk.Canvas(btns, width=bw, height=bh, bg=C["bg"], highlightthickness=0, bd=0, cursor="hand2")
        save._interactive = True
        frames = self.frames(C["accent"], C["accent_hover"],
                             lambda c: shapes.rrect(self.root, bw, bh, radius, C["bg"], fill=c))
        item = save.create_image(0, 0, anchor="nw", image=frames[0])
        save.create_text(bw / 2, bh / 2, text="保存して反映", fill=C["today_text"], font=self.font(11, bold=True))
        save.pack(side="right")
        skey = ("settings", "save")
        sapply = lambda t: save.itemconfigure(item, image=frames[int(round(t * ANIM_STEPS))])
        save.bind("<Enter>", lambda e: self.tw.go(skey, sapply, True))
        save.bind("<Leave>", lambda e: self.tw.go(skey, sapply, False))
        save.bind("<ButtonRelease-1>", lambda e: self.save_settings())
        cancel = tk.Label(btns, text="キャンセル", bg=C["bg"], fg=C["sub"], font=self.font(11))
        cancel.pack(side="right", padx=px(16))
        cancel.bind("<Button-1>", lambda e: self.close_settings())
        self._hover_fg(cancel, "sub", "text")
        tk.Label(body, text="設定ファイル: widget\\widget_config.json", bg=C["bg"], fg=C["faint"],
                 font=self.font(9), anchor="w").pack(fill="x", pady=(px(12), 0))

        # ウィジェットと同じモニターの、ウィジェットの上の真ん中に出す
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        cx = self.root.winfo_rootx() + self.root.winfo_width() // 2
        cy = self.root.winfo_rooty() + px(60)
        area = core.area_at(cx, cy, self.screen_areas())
        x, y = core.popup_pos((cx - w // 2, cy, cx + w // 2, cy), (w, h), area)
        win.geometry(f"+{x}+{y}")
        if self.background:
            win.attributes("-alpha", 0.0)
        win.deiconify()
        if self.background:
            round_corners(win)
            self.tw.fade_window(win, True, ms=140)

    def settings_values(self):
        """設定画面に書いた値（数字は数字にする。だめなら ConfigError）"""
        def num(e, name, kind):
            v = e.get().strip()
            try:
                return kind(v)
            except ValueError:
                raise core.ConfigError(f"{name}は数字で書いてください（例: {'35.68' if kind is float else '560'}）")
        ids = [s.strip() for s in self.s_ids.get("1.0", "end").splitlines() if s.strip()]
        return {"calendar_ids": ids, "place_name": self.s_place.get().strip(),
                "latitude": num(self.s_lat, "緯度", float), "longitude": num(self.s_lon, "経度", float),
                "todo_sync_url": self.s_url.get().strip(),
                "width": num(self.s_w, "幅", int), "height": num(self.s_h, "高さ", int)}

    def save_settings(self):
        try:
            core.save_config(self.settings_values(), self.config_path)
        except core.ConfigError as e:
            self.s_error.configure(text=str(e))
            return False
        self.close_settings()
        self.restart()
        return True

    def close_settings(self):
        win, self.settings_win = self.settings_win, None
        if win:
            self.tw.fade_window(win, False, ms=100, then=win.destroy)
            self._check_pointer()

    def restart(self):
        """設定を反映するため、ウィジェットを起動し直す（位置などは覚えておく）"""
        self._save_state()
        if not self.background:
            self.restarted = True                  # テストでは起動し直さない
            return
        import subprocess
        subprocess.Popen([sys.executable, os.path.abspath(__file__)], cwd=core.ROOT)
        self.root.destroy()

    # --- 組み立て（iPhone 版のように、白地に細い線で区切るだけ） ---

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
        self.outer = outer
        pad = px(18)
        pad_y = px(28)       # 上下の余白は左右より少し広く
        # 罫線と中身のあいだは、縦の線も横の線も、どこでもこの1つの幅にそろえる
        self.sp = gap = px(14)
        inner_w = self.W - pad * 2 - px(2)
        inner_h = self.H - pad_y * 2 - px(2)
        self.LW = int((inner_w - gap * 2 - 1) * 0.56)
        self.RW = inner_w - gap * 2 - 1 - self.LW
        self.todo_x = pad + self.LW + gap * 2 + 1      # 右の列の左端（外枠の中での位置）
        hr_gap = gap
        # 上：日付・天気の帯（横幅いっぱい）→ 横線 → 左右2つの列
        # 帯の高さは文字の高さぶんだけ。上下の余白は、ほかの欄と同じく外枠の余白と罫線の間隔にまかせる
        cb = self.cap(self.band_font(60, bold=True))
        self.band_lead = px(5)                                          # 文字の上下にある、ほかの欄と同じくらいのすき間
        desc = self.band_font(19, bold=True).metrics("descent")        # 曜日の y などの下にはみ出す部分
        self.tile_h = self.band_lead + cb + desc + self.band_lead
        body_h = inner_h - self.tile_h - 1 - hr_gap * 2
        # 左の列：今日の予定は1件、UPCOMING は3件ちょうど（3件目の下端が欄の下端）。残りはカレンダー
        self.today_h = self._events_height(1)
        self.detail_h = self._events_height(3)
        self.cal_h = body_h - self.today_h - self.detail_h - (hr_gap * 2 + 1) * 2

        self.tiles = self._frame(outer, inner_w, self.tile_h)
        self.tiles.pack(padx=pad, pady=(pad_y, 0), anchor="nw")
        tk.Frame(outer, bg=C["line"], width=inner_w, height=max(1, px(1))).pack(padx=pad, pady=hr_gap, anchor="nw")

        body = tk.Frame(outer, bg=C["bg"])
        body.pack(padx=pad, anchor="nw")
        left = self._frame(body, self.LW, body_h)
        left.pack(side="left")
        tk.Frame(body, bg=C["line"], width=max(1, px(1)), height=body_h).pack(side="left", padx=gap)
        right = self._frame(body, self.RW, body_h)
        right.pack(side="left")
        self._gap = gap

        # 左の列
        self.today_box = self._frame(left, self.LW, self.today_h)
        self.today_box.pack()
        self._hline(left, self.LW).pack(pady=hr_gap)
        self.cal_cv = tk.Canvas(left, width=self.LW, height=self.cal_h, bg=C["bg"], highlightthickness=0, bd=0)
        self.cal_cv._interactive = True
        self.cal_cv.pack()
        self._hline(left, self.LW).pack(pady=hr_gap)
        self.detail_box = self._frame(left, self.LW, self.detail_h)
        self.detail_box.pack()

        # 右の列：時計は TODAY と同じ高さ（下の横線が左右でそろう）。数字はこの欄の真ん中。残りは ToDo
        clock_h = self.today_h
        self.clock_cv = tk.Canvas(right, width=self.RW, height=clock_h, bg=C["bg"], highlightthickness=0, bd=0)
        self.clock_cv.pack()
        self._hline(right, self.RW).pack(pady=hr_gap)
        todo_h = body_h - clock_h - hr_gap * 2 - 1
        self.todo_box = self._frame(right, self.RW, todo_h)
        self.todo_box.pack()
        self._build_todo(todo_h)

        # ピンと歯車は、窓の右上の角（触れたときだけ出る）
        self._build_gear()
        # 困ったことがあるときだけの一行は、下の余白の中に重ねて出す（ふだんは場所を取らない）
        self.foot_left = tk.Label(outer, bg=C["bg"], fg=C["accent_text"], font=self.font(9), anchor="w",
                                  bd=0, padx=0, pady=0)
        self.foot_left.place(x=pad, rely=1.0, y=-max(1, px(1)), anchor="sw")

    def _build_gear(self):
        """窓の右上の角に、ピン（壁紙のすぐ上に固定）と歯車（メニュー）を置く"""
        s = self.px(26)                            # 天気の文字に重ならないよう、角に小さめに
        w = 2 * s
        cv = tk.Canvas(self.outer, width=w, height=s, bg=C["bg"], highlightthickness=0, bd=0)
        cv.place(relx=1.0, x=-self.px(6), y=self.px(5), anchor="ne")
        tk.Misc.lift(cv)                           # Canvas.lift は中の図形用なので、窓の重なりはこちらで
        self.icon_cv = cv
        self._icons_hot = {}
        for name, x0, action in (("pin", w - 2 * s, self.toggle_pin), ("gear", w - s, self.open_menu)):
            cv.create_rectangle(x0, 0, x0 + s, s, outline="", fill=C["bg"], tags=(name,))
            cv.create_text(x0 + s / 2, s / 2, text=self.icon(name), fill=C["bg"], font=self.font(14, "icon"),
                           tags=(name + "_t",), state="disabled")
            cv.tag_bind(name, "<Enter>", lambda e, n=name: (cv.configure(cursor="hand2"), self.tw.go(
                ("icon", n), lambda t, n=n: self._icon_hover(n, t), True)))
            cv.tag_bind(name, "<Leave>", lambda e, n=name: (cv.configure(cursor=""), self.tw.go(
                ("icon", n), lambda t, n=n: self._icon_hover(n, t), False)))
            cv.tag_bind(name, "<ButtonRelease-1>", lambda e, a=action: a())
        self._icons_apply()

    def _label(self, parent, text, size, color="text", bold=False, kind="ui", **kw):
        return tk.Label(parent, text=text, bg=C["bg"], fg=C[color], font=self.font(size, kind, bold), **kw)

    def _events_height(self, n):
        """見出し＋予定 n 件を並べたときの高さ（実際に組んで測る）"""
        probe = tk.Frame(self.root, bg=C["bg"])
        self._section_head(probe, "UPCOMING")
        for _ in range(n):
            self._event_row(probe, "予定 Ag", "Tomorrow  18:00–20:00", False, False, self.px(200))
        probe.update_idletasks()
        h = probe.winfo_reqheight()
        probe.destroy()
        return h

    def _section_head(self, parent, left, right="", right_color="sub"):
        row = tk.Frame(parent, bg=C["bg"])
        row.pack(fill="x")
        row.head_label = self._label(row, left, 10, "sub", bold=True, kind="num")
        row.head_label.pack(side="left")
        if right:
            self._label(row, right, 10, right_color, kind="num").pack(side="right")
        return row

    def _hover_fg(self, label, base, hot):
        """文字の色を、触れたら hot に、離れたら base に、ふわっと変える"""
        label._interactive = True
        label.configure(cursor="hand2")
        key = ("fg", str(label))
        set_fg = lambda t: label.configure(fg=shapes.lerp(C[base], C[hot], t))
        label.bind("<Enter>", lambda e: self.tw.go(key, set_fg, True), add="+")
        label.bind("<Leave>", lambda e: self.tw.go(key, set_fg, False), add="+")

    # --- 描画 ---

    def render_all(self):
        self.render_tiles()
        self.render_today()
        self.render_calendar()
        self.render_detail()
        self.render_clock(force=True)
        self.render_todo()
        self.render_footer()

    def cap(self, font):
        """字の「上端（大文字・数字のてっぺん）から基準線まで」の高さ。Windows では字の形から正確に測る"""
        key = str(font)
        if key in self._caps:
            return self._caps[key]
        pix = abs(int(font.cget("size")))
        h = None
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes

                class GM(ctypes.Structure):
                    _fields_ = [("bx", wintypes.UINT), ("by", wintypes.UINT), ("ox", ctypes.c_long),
                                ("oy", ctypes.c_long), ("cx", ctypes.c_short), ("cy", ctypes.c_short)]

                class MAT2(ctypes.Structure):
                    _fields_ = [("v", ctypes.c_short * 8)]
                gdi, user = ctypes.windll.gdi32, ctypes.windll.user32
                gdi.CreateFontW.restype = wintypes.HANDLE
                gdi.SelectObject.restype = wintypes.HANDLE
                gdi.SelectObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
                gdi.DeleteObject.argtypes = [wintypes.HANDLE]
                user.GetDC.restype = wintypes.HANDLE
                user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HANDLE]
                gdi.GetGlyphOutlineW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                                                 wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
                act = font.actual()
                hf = gdi.CreateFontW(-pix, 0, 0, 0, 700 if act["weight"] == "bold" else 400, 0, 0, 0, 1, 0, 0, 4, 0,
                                     act["family"])
                dc = user.GetDC(None)
                prev = gdi.SelectObject(dc, hf)
                mat = MAT2()
                mat.v[1] = 1
                mat.v[7] = 1                         # 拡大縮小なし
                tops = []
                for ch in "0H":
                    gm = GM()
                    if gdi.GetGlyphOutlineW(dc, ord(ch), 0, ctypes.byref(gm), 0, None, ctypes.byref(mat)) != 0xFFFFFFFF:
                        tops.append(gm.oy)
                gdi.SelectObject(dc, prev)
                gdi.DeleteObject(hf)
                user.ReleaseDC(None, dc)
                if tops and max(tops) > 0:
                    h = max(tops)
            except Exception:
                h = None
        self._caps[key] = h or round(pix * 0.7)
        return self._caps[key]

    def _text_at(self, cv, x, baseline, text, font, color, anchor="w", **kw):
        """基準線（字の下の線）の位置を決めて字を置く"""
        y = baseline - font.metrics("ascent")
        return cv.create_text(x, y, text=text, font=font, fill=C[color] if color in C else color,
                              anchor={"w": "nw", "e": "ne", "c": "n"}[anchor], **kw)

    def _stack(self, cv, x, top, bottom, lines, anchor="w"):
        """何行かの字を、1行目のてっぺんを top、最後の行の基準線を bottom にそろえ、行の間を等しく並べる"""
        caps = [self.cap(f) for _, f, _ in lines]
        if len(lines) == 1:
            base = [bottom]
        else:
            gap = (bottom - top - sum(caps)) / (len(lines) - 1)
            base, y = [], top
            for c in caps:
                y += c
                base.append(y)
                y += gap
        for (text, f, color), b in zip(lines, base):
            if isinstance(text, list):              # 記号と文字を並べた行：[(字, フォント), …]
                xx = x
                mid = b - self.cap(f) / 2               # 記号は、字の高さの真ん中にそろえる
                for t, rf in text:
                    if rf is None:                      # アイコンの字（Segoe Fluent Icons）
                        ic = self.font(11, "icon")
                        cv.create_text(xx, mid, text=t, font=ic, fill=C[color], anchor="w")
                        xx += ic.measure(t) + self.px(3)
                    else:
                        self._text_at(cv, xx, b, t, rf, color)
                        xx += rf.measure(t)
            else:
                self._text_at(cv, x, b, text, f, color, anchor)

    def render_tiles(self):
        """日付と天気の帯。大きな数字のてっぺんと基準線に、横の文字の1行目のてっぺん・最後の行の基準線をそろえる"""
        for w in self.tiles.winfo_children():
            w.destroy()
        px = self.px
        H = self.tile_h
        dt = tk.Canvas(self.tiles, width=self.LW, height=H, bg=C["bg"], highlightthickness=0, bd=0)
        dt.pack(side="left")
        tk.Frame(self.tiles, bg=C["line"], width=max(1, px(1)), height=H).pack(side="left", padx=self.sp)
        wt = tk.Canvas(self.tiles, width=self.RW, height=H, bg=C["bg"], highlightthickness=0, bd=0)
        wt.pack(side="left")
        self.tiles_cv = (dt, wt)

        big = self.band_font(60, bold=True)
        cb = self.cap(big)
        T = self.band_lead
        B = T + cb

        # 日付：左に「2026」と「12」を左寄せで2段 → 大きな日 → 曜日（てっぺん・基準線は大きな日にそろえる）
        d = self.today
        f_year, f_md = self.band_font(17), self.band_font(34, bold=True)
        md, year = str(d.month), str(d.year)
        sw = max(f_md.measure(md), f_year.measure(year))
        self._stack(dt, 0, T, B, [(year, f_year, "sub"), (md, f_md, "text")])
        # 月と日のあいだに、日付の高さいっぱいの斜めの線（「2026」のてっぺんから「12」の基準線まで）
        sl = round(cb * 0.32)
        x0 = sw + px(10)
        dt.create_line(x0, B, x0 + sl, T, fill=C["sub"], width=max(1.5, px(2)), capstyle="round")
        day = str(d.day)
        x = x0 + sl + px(10)
        self._text_at(dt, x, B, day, big, "text")
        x += big.measure(day) + px(16)
        f_wd = self.band_font(19, bold=True)        # 曜日は太さはそのまま、灰色で控えめに
        self._text_at(dt, x, B, self.fit(WEEK_EN[d.weekday()], f_wd, self.LW - x), f_wd, "sub")
        # 天気：アイコン・気温（日付と同じ大きさ）｜1行目 天気の名前、2行目 最高/最低・降水確率、3行目 日の出〜日の入り（ラベルは記号）
        w = self.weather
        f_name = self.font(11, bold=True)
        f_info = self.band_font(11)
        # 右の文字は2行。行の間隔は3行のときと同じにして、下の行を大きな数字の基準線にそろえる（上を空ける）
        top2 = T + round((B - T - self.cap(f_name)) / 2)
        if not w:
            self._stack(wt, 0, top2, B, [("天気", f_name, "sub"),
                                      ("取得できません" if self.weather_error else "読み込み中…", self.font(12), "sub")])
            return
        kind, _ = core.weather_kind(w.get("code"))
        draw_weather_icon(wt, 0, T, cb, kind, C["text"])
        temp = w.get("temp")
        t_text = f"{round(temp)}°" if isinstance(temp, (int, float)) else "–°"
        tx = cb + px(8)
        self._text_at(wt, tx, B, t_text, big, "text")
        ix = tx + big.measure(t_text) + px(12)
        room = self.RW - ix
        dd = (w.get("daily") or {}).get(self.today.isoformat()) or {}
        lines = [(self.fit(core.weather_name_ja(w.get("code")), f_name, room), f_name, "text")]
        # ラベルは記号で：温度計＝最高/最低、しずく＝降水確率（Windows のアイコンの字）
        has_icons = any(fm in self.families for fm in ICON_FONTS)
        thermo, drop = ("", "") if has_icons else ("", "☂")
        second = []
        if dd.get("max") is not None and dd.get("min") is not None:
            second += [(thermo, None), (f"{round(dd['max'])}°/{round(dd['min'])}°   ", f_info)]
        if dd.get("pop") is not None:
            second += [(drop, None), (f"{dd['pop']}%", f_info)]
        if second:
            lines.append((second, f_info, "sub"))
        self._stack(wt, ix, top2, B, lines)
    def _event_row(self, parent, title, when, strong, faded, width, top=None):
        px = self.px
        row = tk.Frame(parent, bg=C["bg"])
        row.pack(fill="x", pady=(px(9) if top is None else top, 0))
        bar = tk.Frame(row, bg=C["accent"] if strong else C["faint"], width=px(3), height=px(30))
        bar.pack(side="left", fill="y")
        col = tk.Frame(row, bg=C["bg"])
        col.pack(side="left", padx=(px(9), 0), fill="x")
        tf = self.font(13, bold=True)
        self._label(col, self.fit(title, tf, width - px(12)), 13, "sub" if faded else "text", bold=True).pack(anchor="w")
        self._label(col, self.fit(when, self.font(11, "num"), width - px(12)), 11, "sub", kind="num").pack(anchor="w")

    def day_events(self, d):
        return core.events_by_day(self.events, d, d).get(d, [])

    def render_today(self):
        box = self.today_box
        for w in box.winfo_children():
            w.destroy()
        now = self.now_fn().astimezone()
        evs = self.day_events(self.today)
        loaded = self._month_loaded(self.today)
        head = self._section_head(box, "TODAY")
        self.today_more = None
        if len(evs) > 1:
            # ほかにも予定があるときだけ「+2」のように出す。押すと今日の予定を全部並べた欄が重なって開く
            more = self._label(head, f"+{len(evs) - 1}", 10, "accent_text", bold=True, kind="num")
            more.pack(side="right")
            more.bind("<ButtonRelease-1>", lambda e: self.toggle_today_panel())
            self._hover_fg(more, "accent_text", "accent")
            self.today_more = more
        if self.today_panel:
            self._fill_today_panel()               # 開いているあいだに予定が変わったら中身も描き直す
        if not evs:
            msg = "No events" if loaded else ("Can't load events" if self.cal_error else "Loading…")
            self._label(box, msg, 13, "sub", kind="num").pack(anchor="w", pady=(self.px(9), 0))
            return
        # 出すのは1件だけ：進行中か、次に始まる予定（全部終わっていたら最後の予定を薄く）
        upcoming = [e for e in evs if e["all_day"] or e["end"] > now]
        e = upcoming[0] if upcoming else sorted(evs, key=core.sort_key)[-1]
        ended = not upcoming
        self._event_row(box, e["title"], core.when_text(e, self.today, now), not ended, ended, self.LW)

    # --- 今日の予定を全部並べる欄（TODAY の「+N」を押すと、TODAY に重なって開く） ---

    def toggle_today_panel(self):
        if self.today_panel:
            self.close_today_panel()
        else:
            self.open_today_panel()

    def open_today_panel(self):
        px = self.px
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.configure(bg=C["bg"], highlightthickness=max(1, px(1)), highlightbackground=C["border"])
        win.attributes("-topmost", True)
        self.today_panel = win
        self.today_panel_body = tk.Frame(win, bg=C["bg"])
        self.today_panel_body.pack(padx=px(14), pady=(px(10), px(14)), fill="both")
        self._fill_today_panel()
        win.update_idletasks()
        # TODAY の欄にぴったり重ねる（枠と余白のぶん、少し外側から）
        b = self.today_box
        x = b.winfo_rootx() - px(14) - max(1, px(1))
        y = b.winfo_rooty() - px(10) - max(1, px(1))
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        area = core.area_at(b.winfo_rootx(), b.winfo_rooty(), self.screen_areas())
        x, y = core.popup_pos((x, y, x + w, y), (w, h), area)
        win.geometry(f"+{x}+{y}")
        if self.background:
            win.attributes("-alpha", 0.0)
        win.deiconify()
        if self.background:
            round_corners(win)
            self.tw.fade_window(win, True, ms=120)

    def _fill_today_panel(self):
        body = self.today_panel_body
        for w in body.winfo_children():
            w.destroy()
        now = self.now_fn().astimezone()
        evs = sorted(self.day_events(self.today), key=core.sort_key)
        upcoming = [e for e in evs if e["all_day"] or e["end"] > now]
        strong = upcoming[0] if upcoming else None
        head = self._section_head(body, "TODAY")
        self._label(head, f"{len(evs)}", 10, "sub", kind="num").pack(side="left", padx=(self.px(8), 0))
        close = self._label(head, "✕", 11, "sub")
        close.pack(side="right")
        close.bind("<ButtonRelease-1>", lambda e: self.close_today_panel())
        self._hover_fg(close, "sub", "text")
        if not evs:
            self._label(body, "No events", 13, "sub", kind="num").pack(anchor="w", pady=(self.px(8), 0))
            return
        for e in evs:
            ended = (not e["all_day"]) and e["end"] <= now
            self._event_row(body, e["title"], core.when_text(e, self.today, now), e is strong, ended, self.LW)
        tk.Frame(body, bg=C["bg"], width=self.LW, height=1).pack()

    def close_today_panel(self):
        win, self.today_panel = self.today_panel, None
        if win:
            self.tw.fade_window(win, False, ms=100, then=win.destroy)
            self._check_pointer()
    # --- 予定の追加（UPCOMING の見出しの「+」を押すと、UPCOMING の欄に重なって開く） ---

    def _add_event_button(self, head):
        """見出しの右端に「+」。押すと予定を足す欄が開く（日を選んでいれば、その日で）"""
        if not self.cal_src:
            return
        px = self.px
        lab = head.head_label
        f = self.font(10, "num", bold=True)
        lab.update_idletasks()
        H = lab.winfo_reqheight()
        # 「+」は線で描き、真ん中を見出しの文字（UPCOMING）の大文字の高さの真ん中にそろえる
        base = (H - f.metrics("linespace")) / 2 + f.metrics("ascent")
        cy = base - self.cap(f) / 2
        W = px(22)
        b = tk.Canvas(head, width=W, height=H, bg=C["bg"], highlightthickness=0, bd=0, cursor="hand2")
        b._interactive = True
        # 線は画像にして、縦と横がちょうど真ん中で交わるようにする（Canvas の線は端数で太さがずれる）
        size = px(15) | 1                           # 奇数の大きさにして、真ん中を画素の真ん中に
        arm, lw = (size - 1) / 2 - px(1.5), max(1.6, px(1.8))
        frames = self.img(("plus", size), lambda: self.frames(
            C["accent_text"], C["accent"], lambda c: shapes.plus(self.root, size, C["bg"], c, arm, lw)))
        cx = W - px(4) - size // 2
        cy_i = int(round(cy))
        item = b.create_image(cx, cy_i, image=frames[0])
        b.pack(side="right")
        b.plus_center = (cx, cy_i)
        b.bind("<ButtonRelease-1>", lambda e: self.toggle_event_panel())
        key = ("plus", "hover")
        ap = lambda t: b.itemconfigure(item, image=frames[int(round(t * ANIM_STEPS))])
        b.bind("<Enter>", lambda e: self.tw.go(key, ap, True))
        b.bind("<Leave>", lambda e: self.tw.go(key, ap, False))
        self.add_event_btn = b

    def toggle_event_panel(self):
        if self.event_panel:
            self.close_event_panel()
        else:
            self.open_event_panel()

    def _field(self, parent, w, h, hot=False):
        """角の丸い枠（ToDo の期日の欄と同じ見た目）。触れると枠が濃くなる"""
        px = self.px
        cv = tk.Canvas(parent, width=w, height=h, bg=C["bg"], highlightthickness=0, bd=0)
        cv._interactive = True
        fr = self.img(("field", w, h), lambda: self.frames(C["faint"], C["sub"], lambda c: shapes.rrect(
            self.root, w, h, px(9), C["bg"], border=c, border_w=max(1.0, px(1)))))
        item = cv.create_image(0, 0, anchor="nw", image=fr[0])
        if hot:
            cv.configure(cursor="hand2")
            key = ("field", str(cv))
            apply = lambda t: cv.itemconfigure(item, image=fr[int(round(t * ANIM_STEPS))])
            cv.bind("<Enter>", lambda e: self.tw.go(key, apply, True), add="+")
            cv.bind("<Leave>", lambda e: self.tw.go(key, apply, False), add="+")
        return cv

    def open_event_panel(self):
        if self.event_panel or not self.cal_src:
            return
        px = self.px
        self.close_today_panel()
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.configure(bg=C["bg"], highlightthickness=max(1, px(1)), highlightbackground=C["border"])
        win.attributes("-topmost", True)
        self.event_panel = win
        self.ev_busy = False
        self.ev_all_day = False
        self.ev_cal = 0
        body = tk.Frame(win, bg=C["bg"])
        body.pack(padx=px(14), pady=(px(10), px(14)), fill="both")
        W = self.LW

        head = self._section_head(body, "NEW EVENT")
        close = self._label(head, "✕", 11, "sub")
        close.pack(side="right")
        close.bind("<ButtonRelease-1>", lambda e: self.close_event_panel())
        self._hover_fg(close, "sub", "text")

        # 予定の名前
        self.ev_title = self._entry(body, "予定の名前", 13)
        self.ev_title.pack(fill="x", pady=(px(10), 0))
        tk.Frame(body, bg=C["faint"], height=max(1, px(1))).pack(fill="x", pady=(px(2), px(10)))
        self.ev_title.bind("<Return>", lambda e: self.submit_event())

        # 日（押すと小さなカレンダー）・始まり〜終わりの時刻・終日
        bh = px(32)
        line = tk.Frame(body, bg=C["bg"])
        line.pack(fill="x")
        dw = px(100)
        self.ev_day_cv = self._field(line, dw, bh, hot=True)
        self.ev_day_cv.create_text(px(12), bh / 2, anchor="w", text="", fill=C["text"], font=self.font(12),
                                   tags=("day_t",))
        self.ev_day_cv.create_text(dw - px(12), bh / 2, anchor="e", text="▾", fill=C["sub"],
                                   font=self.font(10, "num"))
        self.ev_day_cv.pack(side="left")
        self.ev_day_cv.bind("<ButtonRelease-1>", lambda e: (self.close_time_list(), self.toggle_picker("event")))

        # 始まり・終わりの時刻（押すと15分きざみの一覧が開く）
        tw_ = px(58)
        s0, e0 = core.default_times(self.now_fn())
        self.ev_time = {"start": core.parse_hm(s0), "end": core.parse_hm(e0)}
        self.ev_time_cv = {}
        self.time_pop = None
        for i, which in enumerate(("start", "end")):
            if i:
                self.ev_dash = self._label(line, "–", 12, "sub", kind="num")
                self.ev_dash.pack(side="left", padx=px(3))
            cv = self._field(line, tw_, bh, hot=True)
            cv.create_text(tw_ / 2 - px(5), bh / 2, text="", fill=C["text"], font=self.font(12, "num"),
                           tags=("time_t",))
            cv.create_text(tw_ - px(9), bh / 2, anchor="e", text="▾", fill=C["sub"], font=self.font(9, "num"),
                           tags=("time_a",))
            cv.pack(side="left", padx=(px(6) if i == 0 else 0, 0))
            cv.bind("<ButtonRelease-1>", lambda e, w_=which: self.toggle_time_list(w_))
            self.ev_time_cv[which] = cv
        self._render_times()

        self.ev_allday_lbl = self._label(line, "終日", 12, "sub")
        self.ev_allday_lbl.pack(side="right")
        self.ev_allday_lbl.bind("<ButtonRelease-1>", lambda e: self.toggle_all_day())
        self.ev_allday_lbl._interactive = True
        self.ev_allday_lbl.configure(cursor="hand2")

        # 追加先のカレンダー（2つ以上あるときだけ。押すたびに次へ）と、追加のボタン
        foot = tk.Frame(body, bg=C["bg"])
        foot.pack(fill="x", pady=(px(12), 0))
        self.ev_cal_lbl = None
        if len(self.cal_src.ids) > 1:
            self.ev_cal_lbl = self._label(foot, "", 11, "sub")
            self.ev_cal_lbl.pack(side="left")
            self.ev_cal_lbl.bind("<ButtonRelease-1>", lambda e: self.cycle_event_calendar())
            self._hover_fg(self.ev_cal_lbl, "sub", "text")
            if not self.cal_names:
                self._run("cal_names", self.cal_src.calendar_names)
        bw = px(64)
        self.ev_add_cv = tk.Canvas(foot, width=bw, height=bh, bg=C["bg"], highlightthickness=0, bd=0, cursor="hand2")
        self.ev_add_cv._interactive = True
        self.ev_add_item = self.ev_add_cv.create_image(0, 0, anchor="nw", image=self.add_frames[0])
        self.ev_add_cv.create_text(bw / 2, bh / 2, text="追加", fill=C["today_text"], font=self.font(13, bold=True),
                                   tags=("add_t",))
        self.ev_add_cv.pack(side="right")
        key = ("evadd", "hover")
        ap = lambda t: self.ev_add_cv.itemconfigure(self.ev_add_item, image=self.add_frames[int(round(t * ANIM_STEPS))])
        self.ev_add_cv.bind("<Enter>", lambda e: self.tw.go(key, ap, True))
        self.ev_add_cv.bind("<Leave>", lambda e: self.tw.go(key, ap, False))
        self.ev_add_cv.bind("<ButtonPress-1>", lambda e: self.ev_add_cv.itemconfigure(
            self.ev_add_item, image=self.add_pressed))
        self.ev_add_cv.bind("<ButtonRelease-1>", lambda e: (ap(1.0), self.submit_event()))
        # うまくいかなかったときの理由（ふだんは空）
        self.ev_msg = tk.Label(body, text="", bg=C["bg"], fg=C["accent_text"], font=self.font(10), anchor="w",
                               justify="left", wraplength=W)
        self.ev_msg.pack(fill="x", pady=(px(6), 0))
        tk.Frame(body, bg=C["bg"], width=W, height=1).pack()

        self.ev_head = head
        self.set_event_day(self.selected if self.selected and self.selected >= self.today else self.today)
        self._render_event_calendar()
        win.update_idletasks()
        # 「NEW EVENT」の文字が「UPCOMING」の文字にちょうど重なる位置に出す（上に跳ねたりしない）
        x, y = self.event_panel_pos(win)
        win.geometry(f"+{x}+{y}")
        if self.background:
            win.attributes("-alpha", 0.0)
        win.deiconify()
        if self.background:
            round_corners(win)
            self.tw.fade_window(win, True, ms=120)
        self.ev_title.focus_force()
        self.ev_title.event_generate("<FocusIn>")

    def event_panel_pos(self, win):
        """窓の中の「NEW EVENT」の位置を測り、それが本体の見出しの文字と同じ場所に来る窓の位置。
           画面の下にはみ出すときだけ、はみ出すぶん上にずらす"""
        # 窓の中の「NEW EVENT」の位置：枠の太さ＋余白、行の中では上下の真ん中（窓を出す前なので、求めた大きさから計算）
        lab = self.ev_head.head_label
        border = int(win.cget("highlightthickness"))
        inner = (border + self.px(14),
                 border + self.px(10) + (self.ev_head.winfo_reqheight() - lab.winfo_reqheight()) // 2)
        target = self.detail_box.winfo_children()[0].head_label if self.detail_box.winfo_children() else None
        if target is not None:
            tx, ty = target.winfo_rootx(), target.winfo_rooty()
        else:
            tx, ty = self.detail_box.winfo_rootx(), self.detail_box.winfo_rooty()
        x, y = tx - inner[0], ty - inner[1]
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        area = core.area_at(tx, ty, self.screen_areas())
        x = max(area[0], min(x, area[2] - w))
        y = max(area[1], min(y, area[3] - h))
        return x, y

    def set_event_day(self, d):
        self.ev_day = d
        text = "今日" if d == self.today else ("明日" if d == self.today + timedelta(days=1)
                                             else f"{d.month}/{d.day}（{WEEK_JA[d.weekday()]}）")
        self.ev_day_cv.itemconfigure("day_t", text=text)
        if self.picker:
            self._render_picker()

    def toggle_all_day(self):
        """終日にすると、時刻の欄は薄くなって使わない"""
        self.ev_all_day = not self.ev_all_day
        on = self.ev_all_day
        self.ev_allday_lbl.configure(fg=C["accent_text"] if on else C["sub"], font=self.font(12, bold=on))
        self.close_time_list()
        self._render_times()
        self.ev_dash.configure(fg=C["faint"] if on else C["sub"])

    # --- 時刻の一覧（始まり・終わりの欄を押すと、欄のすぐ下に開く） ---

    def _render_times(self):
        off = self.ev_all_day
        for which, cv in self.ev_time_cv.items():
            h, m = self.ev_time[which]
            cv.itemconfigure("time_t", text=f"{h}:{m:02d}", fill=C["faint"] if off else C["text"])
            cv.itemconfigure("time_a", fill=C["faint"] if off else C["sub"])
            cv.configure(cursor="" if off else "hand2")

    def time_choices(self, which):
        """一覧に出す時刻。終わりは始まりより後だけ（15分きざみ。最後は 23:59）"""
        all_ = [(h, m) for h in range(24) for m in (0, 15, 30, 45)]
        if which == "end":
            st = self.ev_time["start"]
            all_ = [t for t in all_ if t > st] + [(23, 59)]
        return all_

    def set_event_time(self, which, t):
        """時刻を決める。始まりを動かしたら、終わりも同じ長さのまま動かす"""
        if which == "start":
            old_s, old_e = self.ev_time["start"], self.ev_time["end"]
            length = (old_e[0] * 60 + old_e[1]) - (old_s[0] * 60 + old_s[1])
            end = t[0] * 60 + t[1] + max(15, length)
            self.ev_time["start"] = t
            self.ev_time["end"] = divmod(min(end, 23 * 60 + 59), 60)
        else:
            self.ev_time["end"] = t
        self._render_times()
        self.close_time_list()

    def toggle_time_list(self, which):
        if self.ev_all_day:
            return
        same = self.time_pop is not None and self.time_for == which
        self.close_time_list()
        if not same:
            self.open_time_list(which)

    def open_time_list(self, which):
        px = self.px
        self.close_picker()
        self.time_for = which
        anchor_cv = self.ev_time_cv[which]
        choices = self.time_choices(which)
        cur = self.ev_time[which]
        row_h, rows = px(30), 6
        w = int(anchor_cv["width"]) + px(12)
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.configure(bg=C["bg"], highlightthickness=max(1, px(1)), highlightbackground=C["border"])
        win.attributes("-topmost", True)
        self.time_pop = win
        cv = tk.Canvas(win, width=w, height=row_h * rows, bg=C["bg"], highlightthickness=0, bd=0)
        cv._interactive = True
        cv.pack(padx=px(4), pady=px(4))
        self.time_cv = cv
        radius = px(7)
        fr = self.img(("timerow", w - px(8), row_h - px(4)), lambda: self.frames(
            C["bg"], C["day_hover"], lambda c: shapes.rrect(self.root, w - px(8), row_h - px(4), radius, C["bg"], fill=c)))
        for i, t in enumerate(choices):
            y = i * row_h
            tag = f"t{i}"
            chosen = t == cur
            cv.create_rectangle(0, y, w, y + row_h, outline="", fill=C["bg"], tags=(tag,))
            item = cv.create_image(w / 2, y + row_h / 2, image=fr[-1] if chosen else fr[0], state="disabled")
            cv.create_text(w / 2, y + row_h / 2, text=f"{t[0]}:{t[1]:02d}", state="disabled",
                           fill=C["accent"] if chosen else C["text"], font=self.font(12, "num", bold=chosen))
            if not chosen:
                key = ("timerow", tag)
                ap = lambda p, item=item: cv.itemconfigure(item, image=fr[int(round(p * ANIM_STEPS))])
                cv.tag_bind(tag, "<Enter>", lambda e, k=key, a=ap: (cv.configure(cursor="hand2"), self.tw.go(k, a, True)))
                cv.tag_bind(tag, "<Leave>", lambda e, k=key, a=ap: (cv.configure(cursor=""), self.tw.go(k, a, False)))
            cv.tag_bind(tag, "<ButtonRelease-1>", lambda e, t=t, w_=which: self.set_event_time(w_, t))
        total = row_h * len(choices)
        cv.configure(scrollregion=(0, 0, w, total), yscrollincrement=row_h)
        # 選んでいる時刻が、上から2行目に来るように
        idx = choices.index(cur) if cur in choices else 0
        cv.yview_moveto(max(0, idx - 1) * row_h / total)

        def wheel(e):
            cv.yview_scroll(-1 if (e.delta > 0 or getattr(e, "num", 0) == 4) else 1, "units")
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            cv.bind(seq, wheel)
        win.update_idletasks()
        x0, y0 = anchor_cv.winfo_rootx(), anchor_cv.winfo_rooty()
        anchor = (x0, y0, x0 + anchor_cv.winfo_width(), y0 + anchor_cv.winfo_height())
        area = core.area_at(x0, y0, self.screen_areas())
        x, y = core.popup_pos(anchor, (win.winfo_reqwidth(), win.winfo_reqheight()), area, gap=px(6))
        win.geometry(f"+{x}+{y}")
        if self.background:
            win.attributes("-alpha", 0.0)
        win.deiconify()
        if self.background:
            round_corners(win)
            self.tw.fade_window(win, True, ms=120)

    def close_time_list(self):
        win, self.time_pop = getattr(self, "time_pop", None), None
        if win:
            self.tw.fade_window(win, False, ms=100, then=win.destroy)

    def cycle_event_calendar(self):
        self.ev_cal = (self.ev_cal + 1) % len(self.cal_src.ids)
        self._render_event_calendar()

    def _render_event_calendar(self):
        if not self.ev_cal_lbl:
            return
        names = self.cal_names or [f"カレンダー {i + 1}" for i in range(len(self.cal_src.ids))]
        self.ev_cal_lbl.configure(text="追加先：" + self.fit(names[self.ev_cal], self.font(11), self.LW // 2) + "  ⇄")

    def submit_event(self):
        """入れた内容で予定を足す（通信は別のスレッドで。終わるまでボタンは「追加中」）"""
        if not self.event_panel or self.ev_busy:
            return
        title = self._entry_value(self.ev_title)
        try:
            start, end = self.ev_time["start"], self.ev_time["end"]
            body = core.event_body(title, self.ev_day, start, end, self.ev_all_day)
        except ValueError as e:
            self.ev_msg.configure(text=str(e))
            return
        self.ev_msg.configure(text="")
        self.ev_busy = True
        self.ev_add_cv.itemconfigure("add_t", text="…")
        day, index = self.ev_day, self.ev_cal
        self._run("add_event", lambda: (self.cal_src.insert(index, body), day)[1])

    def _event_added(self, day, err):
        if err is not None:
            if self.event_panel:
                self.ev_busy = False
                self.ev_add_cv.itemconfigure("add_t", text="追加")
                self.ev_msg.configure(text=str(err))
            return
        self.close_event_panel()
        self.refresh_calendar(months=sorted({(day.year, day.month)} | set(self.months_needed())))

    def close_event_panel(self):
        win, self.event_panel = self.event_panel, None
        if win:
            if self.picker and self.pick_for == "event":
                self.close_picker()
            self.close_time_list()
            self.tw.fade_window(win, False, ms=100, then=win.destroy)
            self._check_pointer()

    def _canvas_hover_text(self, cv, tag, base, hot):
        key = ("cvtext", str(cv), tag)
        apply = lambda t: cv.itemconfigure(tag + "_t", fill=shapes.lerp(C[base], C[hot], t))
        cv.tag_bind(tag, "<Enter>", lambda e: (cv.configure(cursor="hand2"), self.tw.go(key, apply, True)))
        cv.tag_bind(tag, "<Leave>", lambda e: (cv.configure(cursor=""), self.tw.go(key, apply, False)))

    def _draw_month(self, cv, first, width, height, top_y, pick_mode=False):
        """月の表を描く（本体のカレンダーと、期日を選ぶ小さなカレンダーで共通）"""
        px = self.px
        col_w = width / 7.0
        for i, ch in enumerate(WEEK_HEAD):
            cv.create_text(col_w * i + col_w / 2, top_y, text=ch, fill=C["sub"], font=self.font(10, "num"), anchor="n")
        y = top_y + px(24)
        weeks = pycal.Calendar(firstweekday=6).monthdatescalendar(first.year, first.month)
        # その月の週の数で高さを割り、行のあいだにゆとりを持たせる（下に空きを残さない）
        if pick_mode:
            row_h = (height - y) / max(5, len(weeks))
        else:
            ink = px(22) + px(6)                    # 1行の丸と、その下の点まで
            row_h = (height - y - ink) / max(1, len(weeks) - 1)
        table = {} if pick_mode else core.events_by_day(self.events, weeks[0][0], weeks[-1][-1])
        num = px(23) if pick_mode else px(22)
        cell_w = int(min(col_w - px(4), num + px(16)))
        cell_h = num + px(4)
        radius = px(7)
        hover_frames = self.img(("hoverr", cell_w, cell_h), lambda: self.frames(
            C["bg"], C["day_hover"], lambda c: shapes.rrect(self.root, cell_w, cell_h, radius, C["bg"], fill=c)))
        due = self._pick_value() if pick_mode else ""
        for wi, week in enumerate(weeks):
            for di, d in enumerate(week):
                cx = col_w * di + col_w / 2
                top = y + wi * row_h
                tag = ("p" if pick_mode else "d") + d.isoformat()
                if d.month != first.month:
                    continue                       # 前後の月の日は出さない（iPhone 版のように、すっきり）
                is_today = d == self.today
                past = d < self.today
                chosen = pick_mode and due == d.isoformat()
                if pick_mode and past:
                    cv.create_text(cx, top + num / 2, text=str(d.day), fill=C["faint"], font=self.font(12, "num"))
                    continue                       # 過ぎた日は期日に選べない
                # マウスを受けるのは、この見えない枠だけ（丸や数字の上を動いても、出たり入ったりにならない）
                cv.create_rectangle(col_w * di, top, col_w * (di + 1), top + row_h, outline="", fill=C["bg"], tags=(tag,))
                if chosen or (is_today and not pick_mode):
                    fr = self.img(("accentc", num), lambda: self.frames(
                        C["accent"], C["accent_hover"], lambda c: self.circle_img(num, fill=c)))
                    color = C["today_text"]
                elif not pick_mode and self.selected == d:
                    # 選んだ日：触れたときと同じ灰色の背景が残り、数字はアクセント色
                    fr = hover_frames
                    color = C["accent"]
                else:
                    fr = hover_frames
                    color = C["sub"] if past else C["text"]
                    if pick_mode and is_today:
                        color = C["accent_text"]
                item = cv.create_image(cx, top + num / 2, image=fr[0], state="disabled")
                bold = is_today or chosen or (not pick_mode and self.selected == d)
                text_item = cv.create_text(cx, top + num / 2, text=str(d.day), fill=color,
                                           font=self.font(12, "num", bold=bold), state="disabled")
                if not pick_mode:
                    accent = is_today or self.selected == d
                    self._cal_cells[d.isoformat()] = (cx, top + num / 2, num, item, text_item, accent)
                if table.get(d):
                    dot = self.circle_img(max(3, px(4)), fill=C["text"] if not past else C["faint"])
                    cv.create_image(cx, top + num + px(4), image=dot, state="disabled")
                if not pick_mode and self.selected == d and not is_today:
                    def grow(p, item=item, fr=fr, ti=text_item):
                        cv.itemconfigure(item, image=fr[int(round(p * ANIM_STEPS))])
                        cv.itemconfigure(ti, fill=shapes.lerp(C["text"], C["accent"], p))
                    cv.itemconfigure(item, image=fr[0])
                    cv.itemconfigure(text_item, fill=C["text"])
                    self.tw.pos.pop(("sel", d.isoformat()), None)
                    self.tw.go(("sel", d.isoformat()), grow, True, ms=220)
                    fr = [fr[-1]] * (ANIM_STEPS + 1)   # 選んだ日は、カーソルを外しても背景を消さない
                key = ("day", str(cv), tag)
                apply = lambda t, item=item, fr=fr: cv.itemconfigure(item, image=fr[int(round(t * ANIM_STEPS))])
                if fr is hover_frames:              # 数字も、触れているあいだは少し濃く
                    base = color

                    def apply(t, item=item, fr=fr, ti=text_item, base=base):
                        cv.itemconfigure(item, image=fr[int(round(t * ANIM_STEPS))])
                        cv.itemconfigure(ti, fill=shapes.lerp(base, C["text"], t))
                cv.tag_bind(tag, "<Enter>", lambda e, k=key, a=apply: (cv.configure(cursor="hand2"), self.tw.go(k, a, True)))
                cv.tag_bind(tag, "<Leave>", lambda e, k=key, a=apply: (cv.configure(cursor=""), self.tw.go(k, a, False)))
                if pick_mode:
                    cv.tag_bind(tag, "<ButtonRelease-1>", lambda e, d=d: self._pick_set(d))
                else:
                    cv.tag_bind(tag, "<Button-1>", lambda e, d=d: self.select(d))

    def _month_header(self, cv, first, width, on_move, show_home=False, on_home=None):
        px = self.px
        cv.create_text(0, 0, anchor="nw", text=f"{MONTHS[first.month]} {first.year}", fill=C["sub"],
                       font=self.font(10, "num", bold=True))
        nav_y = px(8)
        for tag, x, text, step in (("prev", width - px(40), "‹", -1), ("next", width - px(8), "›", 1)):
            cv.create_rectangle(x - px(13), nav_y - px(11), x + px(13), nav_y + px(11), outline="", fill=C["bg"],
                                tags=(tag,))
            cv.create_text(x, nav_y, text=text, fill=C["sub"], font=self.font(16, "num"), tags=(tag + "_t",),
                           state="disabled")
            cv.tag_bind(tag, "<Button-1>", lambda e, s=step: on_move(s))
            self._canvas_hover_text(cv, tag, "sub", "text")
        if show_home:
            cv.create_text(width - px(58), nav_y, anchor="e", text="Today", fill=C["accent_text"],
                           font=self.font(10, "num", bold=True), tags=("home", "home_t"))
            cv.tag_bind("home", "<Button-1>", lambda e: on_home())
            self._canvas_hover_text(cv, "home", "accent_text", "accent")

    def render_calendar(self):
        cv = self.cal_cv
        cv.delete("all")
        self._cal_cells = {}
        first = self.shown
        self._month_header(cv, first, self.LW, self.move_month,
                           show_home=(first.year, first.month) != (self.today.year, self.today.month),
                           on_home=self.go_today)
        self._draw_month(cv, first, self.LW, self.cal_h, self.px(28))

    def render_detail(self):
        box = self.detail_box
        for w in box.winfo_children():
            w.destroy()
        px = self.px
        now = self.now_fn().astimezone()
        fit_rows = 3                               # 欄はちょうど3件ぶんの高さ
        if self.selected:
            d = self.selected
            head = f"{wd(d)}, {MONTHS_SHORT[d.month]} {d.day}"
            hol = self.holidays.get(d)
            row = self._section_head(box, head)
            self._add_event_button(row)
            if hol:
                self._label(row, " · " + hol, 10, "accent_text", bold=True).pack(side="left")
            close = self._label(row, "✕", 11, "sub")
            close.pack(side="right")
            close.bind("<Button-1>", lambda e: self.select(None))
            self._hover_fg(close, "sub", "text")
            evs = self.day_events(d)
            if not evs:
                loaded = self._month_loaded(d)
                self._label(box, "No events" if loaded else "Loading…", 13, "sub", kind="num").pack(
                    anchor="w", pady=(px(8), 0))
                return
            shown = evs if len(evs) <= fit_rows else evs[:fit_rows - 1]    # 入りきらないときは2件と「ほか」
            for e in shown:
                self._event_row(box, e["title"], core.when_text(e, d, now), False, False, self.LW)
            if len(evs) > len(shown):
                self._label(box, f"+{len(evs) - len(shown)} more", 10, "sub", kind="num").pack(anchor="e")
            return
        # 日を選んでいないときは、明日から先の予定
        self._add_event_button(self._section_head(box, "UPCOMING"))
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
            self._label(box, "No upcoming events" if self.events or self.cal_updated else "Loading…",
                        13, "sub", kind="num").pack(anchor="w", pady=(px(8), 0))
            return
        for d, e in uniq[:fit_rows]:
            when = core.when_text(e, d, now)
            label = ("Tomorrow" if d == start else md_w(d)) + "  " + when
            self._event_row(box, e["title"], label, False, False, self.LW)

    def band_font(self, size, bold=False):
        """日付・天気の帯の数字：Bahnschrift（時計と同じ仲間で、幅はふつう）。無いときはいつもの数字の字"""
        key = ("band", size, bold)
        if key not in self.fonts:
            fam = self.pick(["Bahnschrift SemiBold" if bold else "Bahnschrift"] + NUM_FONTS)
            self.fonts[key] = tkfont.Font(root=self.root, family=fam, size=-self.px(size),
                                          weight="bold" if bold and fam in NUM_FONTS and "Semibold" not in fam else "normal")
        return self.fonts[key]

    def clock_font(self, size, light=False):
        """時計の字：縦長の Bahnschrift Condensed（無いときはいつもの数字の字）"""
        key = ("clock", size, light)
        if key not in self.fonts:
            fam = self.pick(["Bahnschrift SemiLight Condensed" if light else "Bahnschrift SemiBold Condensed",
                             "Bahnschrift Condensed"] + NUM_FONTS)
            self.fonts[key] = tkfont.Font(root=self.root, family=fam, size=-self.px(size),
                                          weight="bold" if fam in NUM_FONTS and not light else "normal")
        return self.fonts[key]

    def render_clock(self, force=False):
        """時計（縦長の数字＋横に小さくオレンジの秒）。時・「:」・分を別々に描き、分が変わったら数字が下から上へ
           入れ替わる。「:」は1秒ごとにゆっくり点滅。秒は毎秒書き換える"""
        now = self.now_fn()
        cv = self.clock_cv
        f, fs = self.clock_font(70), self.clock_font(22, light=True)
        w, h = int(cv["width"]), int(cv["height"])
        base = round(h / 2 + self.cap(f) / 2)
        gap = self.px(6)
        parts = [("clk_h", str(now.hour)), ("clk_c", ":"), ("clk_m", f"{now.minute:02d}")]
        widths = [f.measure(t) for _, t in parts]
        x = w / 2 - (sum(widths) + gap + fs.measure("00")) / 2
        # 秒（並びの右端。幅は「00」で決めて、数字が変わっても全体が揺れないように）
        sx = x + sum(widths) + gap
        sec = f"{now.second:02d}"
        if cv.find_withtag("clk_s"):
            cv.itemconfigure("clk_s", text=sec)
            cv.coords("clk_s", sx, base - fs.metrics("ascent"))
        else:
            cv.create_text(sx, base - fs.metrics("ascent"), text=sec, font=fs, fill=C["accent"], anchor="nw",
                           tags=("clock", "clk_s"))
        key = (now.hour, now.minute)
        if not force and key == self._last_clock:
            return
        old = self._last_clock
        self._last_clock = key
        cy = base - f.metrics("ascent")              # 字の上の位置（基準線から決める）
        animate = not force and old is not None and self.tw.enabled
        for (tag, text), pw in zip(parts, widths):
            cx = x + pw / 2
            x += pw
            items = cv.find_withtag(tag)
            if not items:
                cv.create_text(cx, cy, text=text, fill=C["text"], font=f, anchor="n", tags=("clock", tag))
                continue
            item = items[0]
            if cv.itemcget(item, "text") == text:
                cv.coords(item, cx, cy)
                continue
            if not animate:
                cv.itemconfigure(item, text=text)
                cv.coords(item, cx, cy)
                continue
            # 古い数字は上へ消え、新しい数字は下から出てくる
            cv.dtag(item, tag)
            cv.addtag_withtag("clk_old", item)
            new = cv.create_text(cx, cy, text=text, fill=C["bg"], font=f, anchor="n", tags=("clock", tag))
            dist = self.px(18)
            ox = cv.coords(item)[0]

            def apply(p, item=item, new=new, cx=cx, ox=ox, dist=dist):
                e = 1 - (1 - p) ** 3                  # はじめ速く、終わりはゆっくり
                cv.coords(item, ox, cy - dist * e)
                cv.itemconfigure(item, fill=shapes.lerp(C["text"], C["bg"], min(1.0, e * 1.6)))
                cv.coords(new, cx, cy + dist * (1 - e))
                cv.itemconfigure(new, fill=shapes.lerp(C["bg"], C["text"], e))
                if p >= 1.0:
                    cv.delete(item)
            self.tw.pos.pop(("clock", tag), None)    # 毎回 0 から動かす
            self.tw.go(("clock", tag), apply, True, ms=420, steps=14)
        cv.tag_lower("clock")
    def blink_colon(self, second):
        """「:」を1秒ごとに薄く→濃く（ぱっと消さず、ふわっと）"""
        cv = self.clock_cv
        if not cv.find_withtag("clk_c"):
            return
        apply = lambda p: cv.itemconfigure("clk_c", fill=shapes.lerp(C["text"], C["faint"], p))
        self.tw.go(("clock", "colon"), apply, second % 2 == 1, ms=380, steps=10)
    # --- TODO ---

    def _build_todo(self, h):
        px = self.px
        box = self.todo_box
        head = tk.Frame(box, bg=C["bg"])
        head.pack(fill="x")
        self._label(head, "ToDo", 10, "sub", bold=True).pack(side="left")
        self.todo_count = self._label(head, "", 10, "sub")
        self.todo_count.pack(side="right")

        # 下から：異常のときだけの一行・追加の欄（iPhone 版のように、線だけで区切る）
        # 同期の様子の一行は、右の列の下の余白に重ねて出す（追加の欄の下端は、いつも欄の下端にそろう）
        self.todo_status = tk.Label(self.outer, text="", bg=C["bg"], fg=C["sub"], font=self.font(9), anchor="w",
                                    bd=0, padx=0, pady=0)
        self.todo_status.place(x=self.todo_x, rely=1.0, y=-max(1, px(1)), anchor="sw")
        form = tk.Frame(box, bg=C["bg"])
        form.pack(side="bottom", fill="x", pady=(self.sp, 0))
        self.todo_form = form

        self.e_title = self._entry(form, "やることを入力", 13)
        self.e_title.pack(fill="x")
        tk.Frame(form, bg=C["faint"], height=max(1, px(1))).pack(fill="x", pady=(px(2), px(10)))

        # 期日（押すと小さなカレンダー）と、追加のボタン
        line = tk.Frame(form, bg=C["bg"])
        line.pack(fill="x")
        bw, bh = px(64), px(32)
        dw = self.RW - bw - px(10)
        self.due_cv = tk.Canvas(line, width=dw, height=bh, bg=C["bg"], highlightthickness=0, bd=0, cursor="hand2")
        self.due_cv._interactive = True
        radius = px(9)
        self.due_frames = self.frames(C["faint"], C["sub"], lambda c: shapes.rrect(
            self.root, dw, bh, radius, C["bg"], border=c, border_w=max(1.0, px(1))))
        self.due_item = self.due_cv.create_image(0, 0, anchor="nw", image=self.due_frames[0])
        self.due_cv.create_text(px(12), bh / 2, anchor="w", text="期日", fill=C["sub"],
                                font=self.font(12), tags=("due_t",))
        self.due_cv.create_text(dw - px(12), bh / 2, anchor="e", text="▾", fill=C["sub"],
                                font=self.font(10, "num"), tags=("due_a",))
        self.due_cv.pack(side="left")
        self.due_cv.bind("<ButtonRelease-1>", lambda e: self.toggle_picker())
        self._due_hover = 0.0
        dkey = ("due", "hover")
        self.due_cv.bind("<Enter>", lambda e: self.tw.go(dkey, self._due_hover_apply, True))
        self.due_cv.bind("<Leave>", lambda e: self.tw.go(dkey, self._due_hover_apply, False))

        self.add_cv = tk.Canvas(line, width=bw, height=bh, bg=C["bg"], highlightthickness=0, bd=0, cursor="hand2")
        self.add_cv._interactive = True
        mk = lambda fill: shapes.rrect(self.root, bw, bh, radius, C["bg"], fill=fill)
        self.add_frames = self.frames(C["accent"], C["accent_hover"], mk)
        self.add_pressed = mk(C["accent_press"])
        self.add_item = self.add_cv.create_image(0, 0, anchor="nw", image=self.add_frames[0])
        self.add_cv.create_text(bw / 2, bh / 2, text="追加", fill=C["today_text"], font=self.font(13, bold=True))
        self.add_cv.pack(side="right")
        akey = ("add", "hover")
        self._add_apply = lambda t: self.add_cv.itemconfigure(self.add_item,
                                                              image=self.add_frames[int(round(t * ANIM_STEPS))])
        self.add_cv.bind("<Enter>", lambda e: self.tw.go(akey, self._add_apply, True))
        self.add_cv.bind("<Leave>", lambda e: self.tw.go(akey, self._add_apply, False))
        self.add_cv.bind("<ButtonPress-1>", lambda e: self.add_cv.itemconfigure(self.add_item, image=self.add_pressed))
        self.add_cv.bind("<ButtonRelease-1>", self._add_release)
        self.e_title.bind("<Return>", lambda ev: self.add_todo())

        # 一覧（多いときはホイールで送る）
        self.todo_cv = tk.Canvas(box, bg=C["bg"], highlightthickness=0, width=self.RW, bd=0)
        self.todo_cv._interactive = True
        self.todo_cv.pack(fill="both", expand=True, pady=(px(4), 0))
        self.todo_inner = tk.Frame(self.todo_cv, bg=C["bg"])
        self.todo_cv.create_window(0, 0, anchor="nw", window=self.todo_inner, width=self.RW)
        self.todo_inner.bind("<Configure>", lambda e: self._todo_region())
        self.todo_cv.bind("<Configure>", lambda e: self._todo_region())

        def wheel(e):
            # ToDo が欄に入りきらないときだけ動かす。上は一番上の ToDo で止まる
            if not self._todo_overflow():
                return
            self.todo_cv.yview_scroll(-1 if (e.delta > 0 or getattr(e, "num", 0) == 4) else 1, "units")
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.todo_cv.bind(seq, wheel)
            self.todo_inner.bind(seq, wheel)
        self._wheel = wheel

    def _todo_overflow(self):
        return self.todo_inner.winfo_reqheight() > self.todo_cv.winfo_height()

    def _todo_region(self):
        """スクロールできる範囲は、上端 0 から ToDo の下端まで（欄より短ければ欄の高さ＝動かない）"""
        cv = self.todo_cv
        h = max(self.todo_inner.winfo_reqheight(), cv.winfo_height())
        cv.configure(scrollregion=(0, 0, self.RW, h))
        if not self._todo_overflow():
            cv.yview_moveto(0)

    def _due_hover_apply(self, t):
        base = C["text"] if self.due else C["sub"]
        self.due_cv.itemconfigure("due_t", fill=shapes.lerp(base, C["text"], t))
        self.due_cv.itemconfigure("due_a", fill=shapes.lerp(C["sub"], C["text"], t))
        self.due_cv.itemconfigure(self.due_item, image=self.due_frames[int(round(t * ANIM_STEPS))])
        self._due_hover = t

    def _add_release(self, e):
        inside = 0 <= e.x < int(self.add_cv["width"]) and 0 <= e.y < int(self.add_cv["height"])
        self._add_apply(1.0 if inside else 0.0)
        if inside:
            self.add_todo()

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

    # --- 期日（小さなカレンダーで選ぶ） ---

    def set_due(self, d, close=False):
        """期日を決める（d は date か None）。欄の文字も変える"""
        self.due = d.isoformat() if d else ""
        if d:
            text = "今日" if d == self.today else ("明日" if d == self.today + timedelta(days=1)
                                                 else f"{d.month}/{d.day}（{WEEK_JA[d.weekday()]}）")
        else:
            text = "期日"
        self.due_cv.itemconfigure("due_t", text=text)
        self._due_hover_apply(self._due_hover)
        if close:
            self.close_picker()
        elif self.picker:
            self._render_picker()

    def toggle_picker(self, target="due"):
        if self.picker:
            same = self.pick_for == target
            self.close_picker()
            if same:
                return
        self.pick_for = target
        self.open_picker()

    def pick_anchor(self):
        """小さなカレンダーを開いた欄（ToDo の期日か、予定の日）"""
        return self.ev_day_cv if self.pick_for == "event" and self.event_panel else self.due_cv

    def _pick_value(self):
        if self.pick_for == "event":
            return self.ev_day.isoformat()
        return self.due

    def _pick_set(self, d):
        if self.pick_for == "event":
            if d is not None:
                self.set_event_day(d)
            self.close_picker()
        else:
            self.set_due(d, close=True)

    def picker_pos(self, size):
        """小さなカレンダーを出す位置：開いた欄があるモニターの中で、欄のすぐ下（はみ出すなら上）"""
        cv = self.pick_anchor()
        x0, y0 = cv.winfo_rootx(), cv.winfo_rooty()
        anchor = (x0, y0, x0 + cv.winfo_width(), y0 + cv.winfo_height())
        area = core.area_at((anchor[0] + anchor[2]) // 2, (anchor[1] + anchor[3]) // 2, self.screen_areas())
        return core.popup_pos(anchor, size, area, gap=self.px(6))

    def open_picker(self):
        if self.picker:
            return
        px = self.px
        self.leave_entry()
        v = self._pick_value()
        d0 = date.fromisoformat(v) if v else self.today
        self.pick_month = date(d0.year, d0.month, 1)
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.configure(bg=C["bg"], highlightthickness=max(1, px(1)), highlightbackground=C["border"])
        win.attributes("-topmost", True)
        pw, ph = px(240), px(262)
        self.pick_cv = tk.Canvas(win, width=pw - px(24), height=ph - px(24), bg=C["bg"], highlightthickness=0, bd=0)
        self.pick_cv._interactive = True
        self.pick_cv.pack(padx=px(12), pady=px(12))
        self.picker = win
        self._render_picker()
        self.root.update_idletasks()
        x, y = self.picker_pos((pw, ph))
        win.geometry(f"{pw}x{ph}+{x}+{y}")
        if self.background:
            win.attributes("-alpha", 0.0)
        win.deiconify()
        if self.background:
            round_corners(win)
            self.tw.fade_window(win, True, ms=140)

    def _render_picker(self):
        cv = self.pick_cv
        cv.delete("all")
        px = self.px
        w, h = int(cv["width"]), int(cv["height"])
        foot = px(26)
        self._month_header(cv, self.pick_month, w, self._pick_move)
        self._draw_month(cv, self.pick_month, w, h - foot, px(28), pick_mode=True)
        if self.pick_for == "due":
            cv.create_text(0, h - foot / 2, anchor="w", text="期日なし", fill=C["sub"], font=self.font(11),
                           tags=("clear", "clear_t"))
            cv.tag_bind("clear", "<ButtonRelease-1>", lambda e: self.set_due(None, close=True))
            self._canvas_hover_text(cv, "clear", "sub", "text")
        cv.create_text(w - px(4), h - foot / 2, anchor="e", text="今日", fill=C["accent_text"],
                       font=self.font(11, bold=True), tags=("ptoday", "ptoday_t"))
        cv.tag_bind("ptoday", "<ButtonRelease-1>", lambda e: self._pick_set(self.today))
        self._canvas_hover_text(cv, "ptoday", "accent_text", "accent")

    def _pick_move(self, step):
        y, m = divmod(self.pick_month.year * 12 + self.pick_month.month - 1 + step, 12)
        first = date(y, m + 1, 1)
        if first < date(self.today.year, self.today.month, 1):
            return                                 # 過ぎた月へは戻らない
        self.pick_month = first
        self._render_picker()

    def close_picker(self):
        win, self.picker = self.picker, None
        if not win:
            return
        self.tw.fade_window(win, False, ms=110, then=win.destroy)

    # --- ToDo の操作 ---

    def add_todo(self):
        title = self._entry_value(self.e_title)
        if not title:
            return
        self.todo.add(title, self.due)
        self.e_title.delete(0, "end")
        self.leave_entry()                         # 追加したら入力欄から離れ、「New task」の案内に戻す
        self.set_due(None)
        self.close_picker()
        self.render_todo()
        self.schedule_sync()

    def toggle_todo(self, item):
        self.todo.set_done(item["id"], not item.get("done"))
        self.render_todo()
        self.schedule_sync()

    def complete_todo(self, item, ring, ring_item, title, size):
        """チェックを付けたら、丸がチェックに変わり、題名に左から横線が引かれてから「完了」へ移る"""
        if getattr(title, "_striking", False):
            return
        title._striking = True
        if not self.tw.enabled:
            self.toggle_todo(item)
            return
        px = self.px
        steps = [i / ANIM_STEPS for i in range(ANIM_STEPS + 1)]
        bg = title.cget("bg")
        checks = [self.circle_img(size, fill=shapes.lerp(bg, C["text"], s), check=shapes.lerp(bg, "#FFFFFF", s), bg=bg)
                  for s in steps]
        full = title.winfo_reqwidth()
        line = tk.Frame(title, bg=C["text"], height=max(1, px(1.5)), width=1)
        line.place(x=0, rely=0.56, anchor="w", width=1)

        def apply(p):
            e = 1 - (1 - p) ** 2
            ring.itemconfigure(ring_item, image=checks[min(ANIM_STEPS, int(round(min(1.0, p * 2) * ANIM_STEPS)))])
            line.place_configure(width=max(1, int(full * e)))
            col = shapes.lerp(C["text"], C["sub"], e)
            line.configure(bg=col)
            title.configure(fg=col)
            if p >= 1.0:
                self.root.after(220, lambda: self.toggle_todo(item))
        key = ("strike", str(title))
        self.tw.pos.pop(key, None)
        self.tw.go(key, apply, True, ms=360, steps=14)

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
        title_w = self.RW - px(52)
        if not open_items:
            self._label(self.todo_inner, "ToDo はありません", 13, "sub").pack(anchor="w", pady=(px(10), px(6)))
        for t in open_items:
            self._todo_row(t, title_w)
        if done_items:
            self._label(self.todo_inner, f"完了 {len(done_items)}件", 10, "sub", bold=True).pack(
                anchor="w", pady=(px(14), px(2)))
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
        size = px(18)
        ring = tk.Canvas(inner, width=size, height=size, bg=C["bg"], highlightthickness=0, cursor="hand2", bd=0)
        ring._interactive = True
        # 丸の画像は、行の背景（触れると少し灰色になる）と一緒に色を変える
        steps = [i / ANIM_STEPS for i in range(ANIM_STEPS + 1)]
        bgs = [shapes.lerp(C["bg"], C["hover"], s) for s in steps]
        if done:
            fr = self.img(("done", size), lambda: [self.circle_img(
                size, fill=shapes.lerp(C["sub"], C["text"], s), check="#FFFFFF", bg=b) for s, b in zip(steps, bgs)])
        else:
            fr = self.img(("ring", size), lambda: [self.circle_img(
                size, ring=shapes.lerp(C["text"], C["accent"], s), ring_w=max(1.2, px(1.5)), bg=b)
                for s, b in zip(steps, bgs)])
        ring_item = ring.create_image(size // 2, size // 2, image=fr[0])
        ring.pack(side="left", anchor="n", pady=(px(1), 0))
        x = tk.Label(inner, text="✕", bg=C["bg"], fg=C["sub"], font=self.font(11), cursor="hand2")
        x.bind("<Button-1>", lambda e, t=t: self.remove_todo(t))
        x.pack(side="right", anchor="n")
        self._hover_fg(x, "sub", "text")
        col = tk.Frame(inner, bg=C["bg"])
        col.pack(side="left", padx=(px(9), 0), fill="x", expand=True)
        f = self.font(13, strike=done)
        title = tk.Label(col, text=self.fit(t.get("title", ""), f, title_w), bg=C["bg"],
                         fg=C["sub"] if done else C["text"], font=f, anchor="w")
        title.pack(anchor="w")
        # 丸（完了ボタン）は、タイトルの1行目の真ん中の高さに置く（タイトルが丸の真横で上下中央にそろう）
        top = max(0, (title.winfo_reqheight() - size) // 2)
        ring.pack_configure(pady=(top, 0))
        x.pack_configure(pady=(max(0, (title.winfo_reqheight() - x.winfo_reqheight()) // 2), 0))
        if done:
            ring.bind("<Button-1>", lambda e, t=t: self.toggle_todo(t))
        else:
            ring.bind("<Button-1>", lambda e, t=t: self.complete_todo(t, ring, ring_item, title, size))
        if not done:
            text, urgent = core.due_info(t, self.today)
            if text:
                self._label(col, text, 11, "accent_text" if urgent else "sub", bold=urgent).pack(anchor="w")
        tk.Frame(row, bg=C["line"], height=max(1, px(1))).pack(fill="x")

        # 行に触れたら、背景が少し灰色になり、丸がオレンジに近づく
        tint = [row, inner, col, x, ring] + list(col.winfo_children())
        key = ("todo", str(row))

        def apply(p):
            bg = shapes.lerp(C["bg"], C["hover"], p)
            for w in tint:
                w.configure(bg=bg)
            if not getattr(title, "_striking", False):
                ring.itemconfigure(ring_item, image=fr[int(round(p * ANIM_STEPS))])
        for w in [row, inner, col, ring, x] + list(col.winfo_children()):
            w.bind("<Enter>", lambda e, t=t: (self.tw.go(key, apply, True), self.highlight_due(t, True)), add="+")
            w.bind("<Leave>", lambda e, t=t: self._todo_leave(row, key, apply, lambda: self.highlight_due(t, False)),
                   add="+")

    def highlight_due(self, t, on):
        """ToDo に触れているあいだ、カレンダーのその期日に淡いオレンジの丸を敷く（ふわっと出して、ふわっと消す）"""
        iso = "" if t.get("done") else (t.get("due") or "")
        if iso not in getattr(self, "_cal_cells", {}):
            return                                 # 期日なし・ほかの月のときは何もしない
        px = self.px
        tag = "duehl_" + iso

        def apply(p, iso=iso, tag=tag):
            cell = self._cal_cells.get(iso)
            if not cell:
                return                             # カレンダーが描き直されて、もう無い
            cx, cy, num, img_item, text_item, accent = cell
            cv = self.cal_cv
            size = num + px(10) if accent else num  # 今日（オレンジの丸）は、まわりに淡い輪を出す
            fr = self.img(("duehl", size), lambda: self.frames(C["bg"], C["due_soft"],
                                                              lambda c: self.circle_img(size, fill=c)))
            if not cv.find_withtag(tag):
                cv.create_image(cx, cy, image=fr[0], state="disabled", tags=(tag,))
                cv.tag_lower(tag, img_item if accent else text_item)
            cv.itemconfigure(tag, image=fr[int(round(p * ANIM_STEPS))])
        self.tw.go(("duehl", iso), apply, on)

    def _todo_leave(self, row, key, apply, on_out=None):
        """行の中の部品から部品へ移っただけなら、色は戻さない"""
        try:
            x, y = row.winfo_pointerxy()
            inside = (row.winfo_rootx() <= x < row.winfo_rootx() + row.winfo_width()
                      and row.winfo_rooty() <= y < row.winfo_rooty() + row.winfo_height())
        except tk.TclError:
            return
        if not inside:
            self.tw.go(key, apply, False)
            if on_out:
                on_out()

    def render_todo_status(self):
        text, bad = self._status_override or self.todo.status()
        self.todo_status.configure(text=self.fit(text, self.font(9), self.RW),
                                   fg=C["accent_text"] if bad else C["sub"])

    def render_footer(self):
        """下の欄は、困ったことがあるときだけ出す（更新の時刻などは出さない）"""
        if self.cal_error and not self.months:
            text = "Can't load events: " + self.cal_error
        else:
            # 月ごとに読むので、同じカレンダーの失敗が月の数だけ数えられる。いちばん多い月の数を出す
            failures = max([v[1] for v in self.months.values()] or [0])
            if self.cal_error:
                text = "Update failed (showing last data)"
            elif failures:
                text = f"{failures} calendar{'s' if failures > 1 else ''} can't be read"
            else:
                text = ""
        self.foot_left.configure(text=self.fit(text, self.font(10, "num"), self.LW + self.RW))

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
            elif name == "add_event":
                self._event_added(res, err)
            elif name == "cal_names":
                if err is None and res:
                    self.cal_names = res
                    if self.event_panel:
                        self._render_event_calendar()
        if "calendar" in changed:
            self.render_today()
            self.render_calendar()
            self.render_detail()
            self.render_footer()
        if "weather" in changed:
            self.render_tiles()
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
            self.blink_colon(now.second)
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
                self.render_today()                 # 「Now – 17:00」などの表示を分ごとに直す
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
        if months:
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
    """設定に誤りがあるときの小さな窓（直し方の説明なので日本語のまま）"""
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
