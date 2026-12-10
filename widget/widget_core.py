"""Windows のカレンダーウィジェットの、画面に関係しない処理。

- 設定ファイル（widget_config.json）を読む
- Google カレンダーの予定を読む（ボットと同じ鍵・同じ読み方）と、日ごとに分ける
- 祝日の一覧（matcher/holidays.csv）を読む
- 天気（Open-Meteo）を読む
- ToDo をスプレッドシートと同期する（窓口は apps_script/ToDoSync.gs。iPhone の ToDo.js と同じやりとり）

画面（tkinter）は calendar_widget.py にある。ここは tkinter を使わないので、単体でテストできる。
"""
import json
import os
import random
import re
import string
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CONFIG_PATH = os.path.join(HERE, "widget_config.json")
STATE_PATH = os.path.join(HERE, "widget_state.json")        # 窓の位置など
TODO_PATH = os.path.join(HERE, "todo-data.json")            # ToDo の控え（まだ送れていない変更も）
HOLIDAYS_PATH = os.path.join(ROOT, "matcher", "holidays.csv")

USER_AGENT = "calendar-widget/1.0"


class ConfigError(Exception):
    pass


# ---------- 設定 ----------

DEFAULTS = {
    "service_account_file": "service_account.json",
    "calendar_ids": [],
    "latitude": 35.68,                 # 天気の場所（既定は東京駅付近）
    "longitude": 139.77,
    "place_name": "東京",
    "todo_sync_url": "",
    "width": 560,
    "height": 760,
    "calendar_refresh_minutes": 15,
    "weather_refresh_minutes": 60,
    "todo_refresh_minutes": 5,
}


def load_config(path=CONFIG_PATH):
    """設定を読む。足りない値は既定値で補う。直せない誤りは ConfigError（画面にそのまま出す文）"""
    if not os.path.exists(path):
        raise ConfigError("設定ファイルがありません: widget\\widget_config.json\n"
                          "widget_config.example.json をコピーして名前を変え、中身を書いてください。")
    try:
        with open(path, encoding="utf-8-sig") as f:
            raw = json.load(f)
    except ValueError as e:
        raise ConfigError(f"widget_config.json の書き方に誤りがあります（{e}）")
    if not isinstance(raw, dict):
        raise ConfigError("widget_config.json は { } で囲んだ形で書いてください")
    cfg = dict(DEFAULTS)
    cfg.update({k: v for k, v in raw.items() if not k.startswith("_")})

    ids = cfg["calendar_ids"]
    if isinstance(ids, str):
        ids = re.split(r"[,\n]", ids)
    cfg["calendar_ids"] = []
    for cid in ids or []:
        cid = str(cid).strip()
        if cid and cid not in cfg["calendar_ids"]:
            cfg["calendar_ids"].append(cid)

    sa = str(cfg["service_account_file"] or "").strip()
    if sa and not os.path.isabs(sa):
        # 相対の書き方は、プロジェクト直下（Calendar.py と同じ場所）から見る
        sa = os.path.join(ROOT, sa)
    cfg["service_account_file"] = sa

    for key in ("latitude", "longitude"):
        try:
            cfg[key] = float(cfg[key])
        except (TypeError, ValueError):
            raise ConfigError(f"{key} は数字で書いてください（例: 35.68）")
    if not (-90 <= cfg["latitude"] <= 90 and -180 <= cfg["longitude"] <= 180):
        raise ConfigError("latitude（緯度）・longitude（経度）の範囲が正しくありません")
    for key in ("width", "height", "calendar_refresh_minutes", "weather_refresh_minutes", "todo_refresh_minutes"):
        try:
            cfg[key] = max(1, int(cfg[key]))
        except (TypeError, ValueError):
            cfg[key] = DEFAULTS[key]
    cfg["calendar_refresh_minutes"] = max(5, cfg["calendar_refresh_minutes"])
    cfg["weather_refresh_minutes"] = max(30, cfg["weather_refresh_minutes"])
    cfg["todo_refresh_minutes"] = max(1, cfg["todo_refresh_minutes"])
    url = str(cfg["todo_sync_url"] or "").strip()
    if url and not re.match(r"^https?://", url):
        raise ConfigError("todo_sync_url は https:// で始まる URL を書いてください")
    cfg["todo_sync_url"] = url
    return cfg


def check_sync_url(url):
    """ToDo の同期に使える URL か。だめなら ConfigError（画面にそのまま出す文）"""
    url = (url or "").strip()
    if not url:
        return ""
    if "googleusercontent.com" in url:
        raise ConfigError("この URL は、デプロイした URL をブラウザで開いたときの転送先です。同期には使えません。\n"
                          "Apps Script の「デプロイ」→「デプロイを管理」にある、"
                          "https://script.google.com/macros/s/…/exec の URL を貼ってください。")
    if not re.match(r"^https://script\.google\.com/macros/s/[^/]+/exec/?$", url):
        raise ConfigError("ToDo の同期 URL は https://script.google.com/macros/s/…/exec の形で書いてください。")
    return url


def save_config(values, path=CONFIG_PATH):
    """設定画面の値を保存する。今のファイルにあるほかの項目（説明など）は残す。
       誤りがあれば ConfigError を出し、ファイルは変えない"""
    raw = load_json(path, {}) if os.path.exists(path) else {}
    if not isinstance(raw, dict):
        raw = {}
    raw.update(values)
    raw["todo_sync_url"] = check_sync_url(raw.get("todo_sync_url"))
    tmp = path + ".check"
    try:
        save_json(tmp, raw)
        load_config(tmp)                          # 起動のときと同じ確かめ方
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False, indent=2)   # 人がメモ帳で読めるように
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def load_json(path, fallback):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return fallback


def save_json(path, value):
    """書きかけで止まっても壊れないよう、別名で書いてから置き換える"""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False)
    os.replace(tmp, path)


# ---------- 祝日 ----------

def load_holidays(path=HOLIDAYS_PATH):
    """{date: 祝日名}。内閣府の一覧の写し（matcher/holidays.csv。YYYY/M/D,名前）"""
    table = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                parts = line.strip().split(",", 1)
                if len(parts) != 2:
                    continue
                m = re.match(r"^(\d{4})/(\d{1,2})/(\d{1,2})$", parts[0])
                if not m:
                    continue
                try:
                    table[date(int(m[1]), int(m[2]), int(m[3]))] = parts[1].strip()
                except ValueError:
                    continue
    except OSError:
        pass
    return table


# ---------- 予定 ----------

API_PAGE_SIZE = 2500
API_MAX_PAGES = 20


def local_tz():
    return datetime.now().astimezone().tzinfo


def parse_event(e, cal_index, tz=None):
    """Google の予定 1件を扱いやすい形にする。読めないもの（取り消し済みなど）は None"""
    if e.get("status") == "cancelled":
        return None
    tz = tz or local_tz()
    start = e.get("start") or {}
    end = e.get("end") or {}
    title = (e.get("summary") or "").strip() or "（タイトルなし）"
    try:
        if "date" in start:
            s = date.fromisoformat(start["date"])
            en = date.fromisoformat(end.get("date") or start["date"])
            if en <= s:
                en = s + timedelta(days=1)
            return {"title": title, "all_day": True, "start": s, "end": en, "cal": cal_index}
        s = datetime.fromisoformat(start["dateTime"].replace("Z", "+00:00")).astimezone(tz)
        en = datetime.fromisoformat((end.get("dateTime") or start["dateTime"]).replace("Z", "+00:00")).astimezone(tz)
        if en < s:
            en = s
        return {"title": title, "all_day": False, "start": s, "end": en, "cal": cal_index}
    except (KeyError, ValueError, TypeError):
        return None


def event_days(ev):
    """その予定がかかる日（date）の一覧。
       終日予定の終わりの日は含まない（Google の決まり）。時刻つきは、終わりちょうど0時の日は含まない"""
    if ev["all_day"]:
        d, last = ev["start"], ev["end"] - timedelta(days=1)
    else:
        d = ev["start"].date()
        last = (ev["end"] - timedelta(microseconds=1)).date() if ev["end"] > ev["start"] else d
    days = []
    while d <= last:
        days.append(d)
        d += timedelta(days=1)
    return days


def sort_key(ev):
    # 同じ日なら終日を先に、時刻つきは開始時刻順
    if ev["all_day"]:
        return (0, datetime.combine(ev["start"], datetime.min.time()).timestamp(), ev["title"])
    return (1, ev["start"].timestamp(), ev["title"])


def events_by_day(events, first, last):
    """{date: [予定…]}（first〜last の日だけ）。各日の中は終日→時刻順"""
    table = {}
    for ev in events:
        for d in event_days(ev):
            if first <= d <= last:
                table.setdefault(d, []).append(ev)
    for d in table:
        table[d].sort(key=sort_key)
    return table


def when_text(ev, day, now):
    """予定の「いつ」：All day／10:30–12:00／Now – 21:00／Until 1:00／From 23:00"""
    if ev["all_day"]:
        return "All day"
    s, e = ev["start"], ev["end"]
    hm = lambda t: f"{t.hour}:{t.minute:02d}"
    if s.date() < day and e.date() > day:
        return "All day"
    if day == now.date() and s <= now < e:
        return "Now – " + hm(e)
    if s.date() < day:
        return "Until " + hm(e)
    if e.date() > day:
        return "From " + hm(s)
    return hm(s) if e == s else hm(s) + "–" + hm(e)


def events_to_json(events):
    """予定を保存できる形にする（次に起動したとき、通信できなくても前回の予定を出すため）"""
    return [{"title": e["title"], "all_day": e["all_day"], "cal": e["cal"],
             "start": e["start"].isoformat(), "end": e["end"].isoformat()} for e in events]


def events_from_json(rows):
    out = []
    for r in rows or []:
        try:
            if r["all_day"]:
                s, e = date.fromisoformat(r["start"]), date.fromisoformat(r["end"])
            else:
                s, e = datetime.fromisoformat(r["start"]), datetime.fromisoformat(r["end"])
            out.append({"title": r["title"], "all_day": bool(r["all_day"]), "start": s, "end": e,
                        "cal": int(r.get("cal", 0))})
        except (KeyError, TypeError, ValueError):
            continue
    return out


def event_key(e):
    """同じ予定を二度数えないための印（月ごとに読んだとき、月をまたぐ予定は両方の月に入る）"""
    return (e["title"], e["all_day"], e["start"].isoformat(), e["end"].isoformat(), e["cal"])


class CalendarSource:
    """Google カレンダーから予定を読む（ボットと同じ鍵で、読み取りだけ）"""

    SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]

    def __init__(self, service_account_file, calendar_ids, service=None):
        self.file = service_account_file
        self.ids = list(calendar_ids)
        self._service = service
        self._injected = service is not None       # テストで差し込んだものは、書き込みにも使う
        self._write_service = None

    def _svc(self):
        if self._service is None:
            if not self.file or not os.path.exists(self.file):
                raise ConfigError("鍵のファイルが見つかりません: " + (self.file or "（未設定）"))
            from google.oauth2 import service_account          # 必要になったときに読む（起動を速く）
            from googleapiclient.discovery import build
            creds = service_account.Credentials.from_service_account_file(self.file, scopes=self.SCOPES)
            self._service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        return self._service

    def _fetch_one(self, cid, time_min, time_max):
        items = []
        token = None
        for _ in range(API_MAX_PAGES):
            res = self._svc().events().list(
                calendarId=cid, timeMin=time_min, timeMax=time_max, maxResults=API_PAGE_SIZE,
                singleEvents=True, orderBy="startTime", pageToken=token).execute()
            items.extend(res.get("items", []))
            token = res.get("nextPageToken")
            if not token:
                return items
        raise RuntimeError(f"予定が多すぎて取りきれません（{API_MAX_PAGES}ページで打ち切り）")

    def fetch(self, first, last):
        """first〜last（date、両端を含む）の予定。戻り値は (予定のリスト, 読めなかったカレンダーの数)。
           1つ読めなくても他は返すが、失敗は黙って捨てない"""
        if not self.ids:
            raise ConfigError("calendar_ids にカレンダーIDが1つもありません")
        tz = local_tz()
        time_min = datetime.combine(first, datetime.min.time(), tz).isoformat()
        time_max = datetime.combine(last + timedelta(days=1), datetime.min.time(), tz).isoformat()
        events, failures = [], []
        for i, cid in enumerate(self.ids):
            try:
                for e in self._fetch_one(cid, time_min, time_max):
                    ev = parse_event(e, i, tz)
                    if ev:
                        events.append(ev)
            except ConfigError:
                raise
            except Exception as e:                        # 1つ読めなくても、他は表示する
                failures.append((cid, str(e)))
        if failures and len(failures) == len(self.ids):
            raise RuntimeError("カレンダーを読めません: " + failures[0][1][:200])
        events.sort(key=sort_key)
        return events, len(failures)

    # --- 予定の追加（このときだけ、書き込みの権限で鍵を使う。ボットの add と同じ権限） ---

    WRITE_SCOPES = ["https://www.googleapis.com/auth/calendar.events"]

    def _wsvc(self):
        if self._injected:
            return self._service
        if self._write_service is None:
            if not self.file or not os.path.exists(self.file):
                raise ConfigError("鍵のファイルが見つかりません: " + (self.file or "（未設定）"))
            from google.oauth2 import service_account
            from googleapiclient.discovery import build
            creds = service_account.Credentials.from_service_account_file(self.file, scopes=self.WRITE_SCOPES)
            self._write_service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        return self._write_service

    def calendar_names(self):
        """追加先を選ぶときの呼び名（読めないものや、名前がメールアドレスのものは「カレンダー n」）"""
        names = []
        for i, cid in enumerate(self.ids):
            name = ""
            try:
                name = (self._svc().calendars().get(calendarId=cid).execute() or {}).get("summary", "")
            except Exception:
                pass
            names.append(name if name and "@" not in name else f"カレンダー {i + 1}")
        return names

    def insert(self, index, body):
        """index 番目のカレンダーに予定を足す。失敗したら、利用者向けの理由を付けて AddEventError"""
        if not 0 <= index < len(self.ids):
            raise AddEventError("追加先のカレンダーがありません")
        try:
            return self._wsvc().events().insert(calendarId=self.ids[index], body=body).execute()
        except ConfigError:
            raise
        except Exception as e:
            raise AddEventError(add_error_text(e)) from e


class AddEventError(Exception):
    pass


def add_error_text(e):
    """予定を追加できなかった理由（Google のエラーの番号から）"""
    status = getattr(e, "status_code", None) or getattr(getattr(e, "resp", None), "status", None)
    try:
        status = int(status)
    except (TypeError, ValueError):
        status = None
    if status == 403:
        return "書き込む権限がありません。カレンダーの共有で、鍵の client_email を「予定の変更」ができる権限にしてください"
    if status == 404:
        return "カレンダーが見つかりません。calendar_ids と共有の設定を確かめてください"
    if status:
        return f"Google がエラーを返しました（HTTP {status}）"
    if isinstance(e, (OSError, urllib.error.URLError)):
        return "通信できませんでした。つながってから、もう一度押してください"
    return f"追加できませんでした（{type(e).__name__}）"


def parse_hm(text):
    """「14:00」「14」「1400」「９：３０」→ (時, 分)。読めなければ None"""
    t = unicodedata.normalize("NFKC", text or "").strip().replace("：", ":")
    m = re.fullmatch(r"(\d{1,2})(?::?(\d{2}))?", t)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if h > 23 or mi > 59:
        return None
    return h, mi


def default_times(now):
    """新しい予定の初めの時刻：次のちょうどの時刻から1時間（夜遅くなら翌朝ふうに 9:00）"""
    h = now.hour + 1
    if h > 22:
        h = 9
    return f"{h}:00", f"{h + 1}:00"


def event_body(title, day, start=None, end=None, all_day=False, tz=None):
    """events.insert に渡す中身。終日は date（終わりは翌日＝含まない）、時刻つきは dateTime（時差つき）。
       start・end は parse_hm の (時, 分)。end が None なら1時間後。おかしなときは ValueError（理由の文）"""
    title = (title or "").strip()
    if not title:
        raise ValueError("予定の名前を入れてください")
    if all_day:
        return {"summary": title, "start": {"date": day.isoformat()},
                "end": {"date": (day + timedelta(days=1)).isoformat()}}
    if start is None:
        raise ValueError("始まりの時刻を「14:00」のように入れてください")
    tz = tz or local_tz()
    s = datetime(day.year, day.month, day.day, start[0], start[1], tzinfo=tz)
    e = s + timedelta(hours=1) if end is None else datetime(day.year, day.month, day.day, end[0], end[1], tzinfo=tz)
    if e <= s:
        raise ValueError("終わりの時刻は、始まりより後にしてください")
    return {"summary": title, "start": {"dateTime": s.isoformat()}, "end": {"dateTime": e.isoformat()}}


# ---------- 天気 ----------

def weather_kind(code):
    """WMO 天気コード → (アイコンの種類, 表示名)。iPhone の WeatherCalendar.js と同じ分け方"""
    if code in (0, 1):
        return "sun", "Clear"
    if code == 2:
        return "partly", "Partly cloudy"
    if code == 3:
        return "cloud", "Cloudy"
    if code in (45, 48):
        return "fog", "Fog"
    if code is not None and 51 <= code <= 57:
        return "drizzle", "Drizzle"
    if code is not None and 61 <= code <= 67:
        return "rain", "Rain"
    if code is not None and 71 <= code <= 77:
        return "snow", "Snow"
    if code is not None and 80 <= code <= 82:
        return "heavyrain", "Showers"
    if code in (85, 86):
        return "snow", "Snow"
    if code is not None and 95 <= code <= 99:
        return "thunder", "Thunderstorm"
    return "unknown", "Unknown"


WEATHER_JA = {"Clear": "晴れ", "Partly cloudy": "晴れ時々くもり", "Cloudy": "くもり", "Fog": "霧", "Drizzle": "霧雨",
              "Rain": "雨", "Snow": "雪", "Showers": "にわか雨", "Thunderstorm": "雷雨", "Unknown": "不明"}


def weather_name_ja(code):
    """WMO 天気コード → 日本語の天気の名前"""
    return WEATHER_JA[weather_kind(code)[1]]


def weather_url(lat, lon):
    # 座標は小数2桁（約1km）に丸めて送る（iPhone 版と同じ）
    return ("https://api.open-meteo.com/v1/forecast"
            f"?latitude={lat:.2f}&longitude={lon:.2f}"
            "&current=temperature_2m,weather_code"
            "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset"
            "&timezone=auto&forecast_days=14")


def hm_of(iso):
    """「2026-12-09T06:41」→「6:41」。読めなければ None"""
    m = re.match(r"^\d{4}-\d{2}-\d{2}T(\d{2}):(\d{2})", str(iso or ""))
    return f"{int(m.group(1))}:{m.group(2)}" if m else None


# ---------- 月の満ち欠け ----------

SYNODIC_DAYS = 29.530588853                     # 新月から次の新月までの平均の日数
MOON_NAMES = [(1.85, "New moon"), (5.54, "Waxing crescent"), (9.23, "First quarter"), (12.92, "Waxing gibbous"),
              (16.61, "Full moon"), (20.30, "Waning gibbous"), (23.99, "Last quarter"), (27.68, "Waning crescent"),
              (99.0, "New moon")]


def moon_phase(d):
    """その日の正午（日本時間）の月齢・呼び名・明るい部分の割合（0〜1）。
       2000年1月6日 18:14（世界時）の新月からの日数で求める（誤差は半日ほど）"""
    import math
    ref = datetime(2000, 1, 6, 18, 14, tzinfo=timezone.utc)
    noon = datetime(d.year, d.month, d.day, 3, 0, tzinfo=timezone.utc)      # 日本時間の正午
    age = ((noon - ref).total_seconds() / 86400.0) % SYNODIC_DAYS
    name = next(n for limit, n in MOON_NAMES if age < limit)
    lit = (1 - math.cos(2 * math.pi * age / SYNODIC_DAYS)) / 2
    return age, name, lit


def parse_weather(j):
    if not isinstance(j, dict) or not isinstance(j.get("current"), dict) or not isinstance(j.get("daily"), dict):
        raise ValueError("天気の返事の形が違います")
    d = j["daily"]
    days = {}
    for i, t in enumerate(d.get("time") or []):
        def at(key):
            v = d.get(key) or []
            return v[i] if i < len(v) else None
        days[t] = {"code": at("weather_code"), "max": at("temperature_2m_max"),
                   "min": at("temperature_2m_min"), "pop": at("precipitation_probability_max"),
                   "sunrise": hm_of(at("sunrise")), "sunset": hm_of(at("sunset"))}
    return {"temp": j["current"].get("temperature_2m"), "code": j["current"].get("weather_code"),
            "daily": days, "fetched_at": time.time()}


def fetch_weather(lat, lon, opener=None):
    req = urllib.request.Request(weather_url(lat, lon), headers={"User-Agent": USER_AGENT})
    with (opener or urllib.request.build_opener()).open(req, timeout=15) as res:
        return parse_weather(json.loads(res.read().decode("utf-8")))


# ---------- ToDo ----------

def new_id():
    """端末どうしで重ならない ToDo の番号（w- は Windows で作ったもの）"""
    t = int(time.time() * 1000)
    digits = string.digits + string.ascii_lowercase
    b36 = ""
    while t:
        t, r = divmod(t, 36)
        b36 = digits[r] + b36
    return "w-" + b36 + "-" + "".join(random.choice(digits) for _ in range(5))


def apply_op(items, op):
    """操作を一覧に当てる。窓口（ToDoSync.gs）と iPhone（ToDo.js の applyOp）と同じ決まり"""
    if not isinstance(op, dict) or not op.get("id"):
        return items
    idx = next((i for i, t in enumerate(items) if t.get("id") == op["id"]), -1)
    kind = op.get("op")
    now_ms = int(time.time() * 1000)
    if kind == "add":
        title = str(op.get("title") or "").strip()
        if idx < 0 and title:
            done = op.get("done") is True
            items.append({"id": op["id"], "title": title, "due": op.get("due") or "", "done": done,
                          "createdAt": op.get("createdAt") if isinstance(op.get("createdAt"), (int, float)) else now_ms,
                          "doneAt": (op.get("doneAt") or op.get("at") or now_ms) if done else None})
    elif kind == "set":
        if idx >= 0:
            done = op.get("done") is True
            items[idx]["done"] = done
            items[idx]["doneAt"] = (op.get("at") or now_ms) if done else None
    elif kind == "edit":
        if idx >= 0:
            if op.get("title") is not None and str(op["title"]).strip():
                items[idx]["title"] = str(op["title"]).strip()
            if op.get("due") is not None:
                items[idx]["due"] = op["due"]
                items[idx].pop("dueRaw", None)
    elif kind == "remove":
        if idx >= 0:
            items.pop(idx)
    return items


def parse_due_input(text, today):
    """追加の欄に書いた期日を「YYYY-MM-DD」にする。空なら ''、読めなければ None。
       書ける形: 2026-12-20 ／ 2026/12/20 ／ 12/20 ／ 12-20 ／ 今日 ／ 明日 ／ 明後日"""
    s = unicodedata.normalize("NFKC", text or "").strip()
    if not s:
        return ""
    words = {"今日": 0, "きょう": 0, "明日": 1, "あした": 1, "あす": 1, "明後日": 2, "あさって": 2}
    if s in words:
        return (today + timedelta(days=words[s])).isoformat()
    m = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$", s)
    y = None
    if m:
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
    else:
        m = re.match(r"^(\d{1,2})[-/.](\d{1,2})$", s)
        if not m:
            return None
        mo, d = int(m[1]), int(m[2])
    try:
        if y is None:
            cand = date(today.year, mo, d)
            # 年を書かずに過ぎた日を書いたときは来年とみなす（12月に「1/5」と書いたとき）
            if cand < today - timedelta(days=60):
                cand = date(today.year + 1, mo, d)
            return cand.isoformat()
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def due_info(item, today):
    """期日の表示：（文字, 急ぎか）"""
    due = item.get("due") or ""
    if not due:
        raw = item.get("dueRaw")
        return ("期日: " + raw, False) if raw else ("", False)
    t, tm = today.isoformat(), (today + timedelta(days=1)).isoformat()
    try:
        md = f"{int(due[5:7])}/{int(due[8:10])}"
    except ValueError:
        return (due, False)
    if due < t:
        return ("期限切れ · " + md, True)
    if due == t:
        return ("今日", True)
    if due == tm:
        return ("明日", False)
    return (md, False)


def sorted_items(items):
    """期日の近い順（期日なしは最後、同じなら追加順）。未完了・完了に分けて返す"""
    key = lambda t: (t.get("due") or "9999-99-99", t.get("createdAt") or 0)
    all_ = sorted(items, key=key)
    return [t for t in all_ if not t.get("done")], [t for t in all_ if t.get("done")]


# ---------- 画面（モニター）の上の位置 ----------
# area は (左, 上, 右, 下)。モニターが 2 台以上あると、メインの左や上のモニターは座標がマイナスになる

def area_at(x, y, areas):
    """点 (x, y) があるモニターの作業領域。どれにも無いときは、いちばん近いもの"""
    def gap(a):
        dx = max(a[0] - x, 0, x - (a[2] - 1))
        dy = max(a[1] - y, 0, y - (a[3] - 1))
        return dx * dx + dy * dy
    return min(areas, key=gap)


def popup_pos(anchor, size, area, gap=0):
    """anchor（押した部品の画面上の四角）のすぐ下に、size の窓を出す位置。
       下にはみ出すときは上に出し、左右もそのモニターの中に収める"""
    ax0, ay0, ax1, ay1 = anchor
    w, h = size
    x, y = ax0, ay1 + gap
    if y + h > area[3]:
        y = ay0 - h - gap
    x = max(area[0], min(x, area[2] - w))
    y = max(area[1], min(y, area[3] - h))
    return x, y


def restore_pos(x, y, areas, default):
    """前回の位置を使う。窓の左上の辺りがどのモニターにも乗っていなければ（モニターを外したときなど）default"""
    if x is None or y is None:
        return default
    px, py = int(x) + 40, int(y) + 20
    for a in areas:
        if a[0] <= px < a[2] and a[1] <= py < a[3]:
            return int(x), int(y)
    return default


class SyncError(Exception):
    pass


class TodoStore:
    """ToDo の一覧と、まだ窓口に送れていない操作を持つ。
       画面のスレッドと同期のスレッドの両方から触るので、中身は lock の中でだけ変える"""

    def __init__(self, path=TODO_PATH, sync_url="", opener=None):
        self.path = path
        self.sync_url = sync_url
        self.opener = opener or urllib.request.build_opener()   # 302 の転送は GET で読み直す
        self.lock = threading.RLock()
        self._sync_lock = threading.Lock()
        d = load_json(path, None)
        if not isinstance(d, dict) or not isinstance(d.get("items"), list):
            d = {"version": 2, "items": [], "pending": []}
        d.setdefault("pending", [])
        d.setdefault("syncedAt", None)
        d.setdefault("syncError", None)
        self.data = d

    def save(self):
        with self.lock:
            self.data["updatedAt"] = int(time.time() * 1000)
            save_json(self.path, self.data)

    def snapshot(self):
        with self.lock:
            return json.loads(json.dumps(self.data))

    def queue(self, op):
        with self.lock:
            apply_op(self.data["items"], op)
            self.data["pending"].append(op)
            self.save()

    def add(self, title, due):
        title = " ".join(str(title).split())
        if not title:
            return None
        op = {"op": "add", "id": new_id(), "title": title, "due": due or "", "createdAt": int(time.time() * 1000)}
        self.queue(op)
        return op["id"]

    def set_done(self, item_id, done):
        self.queue({"op": "set", "id": item_id, "done": bool(done), "at": int(time.time() * 1000)})

    def remove(self, item_id):
        self.queue({"op": "remove", "id": item_id})

    def status(self):
        """ToDo の下の欄：（文字, 異常か）。うまくいっているときは何も出さない"""
        with self.lock:
            if not self.sync_url:
                return "", False
            n = len(self.data["pending"])
            if self.data.get("syncError"):
                return "同期できません" + (f" · 未送信 {n}件" if n else ""), True
            if n:
                return f"未送信 {n}件", False
            return "", False

    # --- 通信 ---

    def _request(self, url, body=None):
        headers = {"User-Agent": USER_AGENT}
        data = None
        if body is not None:
            headers["Content-Type"] = "text/plain;charset=utf-8"
            data = body.encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
        with self.opener.open(req, timeout=15) as res:
            return res.read().decode("utf-8", "replace")

    @staticmethod
    def _parse(text):
        try:
            j = json.loads(text)
        except ValueError:
            return None
        return j if isinstance(j, dict) and isinstance(j.get("ok"), bool) else None

    def _call(self, ops):
        """操作を送り、窓口の一覧を返す。POST の返事が読めなければ、操作を URL に入れた GET で送り直す
           （同じ操作が二度届いても窓口の結果は変わらない）"""
        url = self.sync_url
        sep = "&" if "?" in url else "?"
        reply = None
        if not ops:
            reply = self._parse(self._request(url + sep + "t=" + str(int(time.time()))))
        else:
            try:
                reply = self._parse(self._request(url, json.dumps({"ops": ops}, ensure_ascii=False)))
            except (urllib.error.URLError, OSError):
                reply = None
            fallback = url + sep + "ops=" + urllib.parse.quote(json.dumps(ops, ensure_ascii=False))
            if reply is None and len(fallback) <= 6000:
                reply = self._parse(self._request(fallback))
        if reply is None:
            raise SyncError("窓口から読める返事がありません（URL を確かめてください）")
        if not reply["ok"]:
            raise SyncError(reply.get("error") or "窓口がエラーを返しました")
        if not isinstance(reply.get("items"), list):
            raise SyncError("窓口の返事の形が違います")
        return reply["items"]

    def sync(self):
        """まだ送れていない操作を送り、窓口の一覧に置き換える。送っているあいだに積まれた操作は残して当て直す。
           同期は同時に1つだけ。戻り値: 同期できたか"""
        if not self.sync_url:
            return False
        if not self._sync_lock.acquire(blocking=False):
            return False
        try:
            with self.lock:
                ops = list(self.data["pending"])
            try:
                items = self._call(ops)
            except (SyncError, urllib.error.URLError, OSError, ValueError) as e:
                with self.lock:
                    self.data["syncError"] = str(getattr(e, "reason", None) or e)[:200]
                    self.save()
                return False
            with self.lock:
                rest = self.data["pending"][len(ops):]
                self.data["pending"] = rest
                self.data["items"] = [dict(t) for t in items]
                for op in rest:
                    apply_op(self.data["items"], op)
                self.data["syncedAt"] = int(time.time() * 1000)
                self.data["syncError"] = None
                self.save()
            return True
        finally:
            self._sync_lock.release()
