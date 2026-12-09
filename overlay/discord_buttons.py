# -*- coding: utf-8 -*-
"""Discord の通話ボタン（ミュート・スピーカーミュート）を、常に画面の手前に出す小窓。

start_overlay.bat / start_overlay.command から、overlay_launcher.py を通して起動する。

■ しくみ
  Discord の「ユーザー設定 → キー割り当て」に登録したショートカットは、
  Discord を前面にしていなくても効く。この小窓のボタンを押すと、
  そのショートカットと同じキー操作を送る。Discord の API は使わない
  （アクティビティやボットからは、ミュートを切り替える命令が無いため）。

■ できないこと
  今ミュート中かどうかは分からない。状態を読み取る公式の方法が無いため。
  推測で「ミュート中」と表示すると、Discord 側で切り替えたときにずれるので、
  ボタンは「切り替える」働きだけにして、状態は表示しない。

■ 設定
  同じフォルダの overlay_settings.json（初回に作る）。ボタンの名前・送るキー・
  透明度・窓の位置を持つ。壊れていたら既定の値で起動し、ファイルは上書きしない。
"""

import argparse
import json
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS_PATH = os.path.join(HERE, "overlay_settings.json")
LOG_PATH = os.path.join(HERE, "overlay_log.txt")

DEFAULT_SETTINGS = {
    "buttons": [
        {"label": "ミュート", "keys": "ctrl+shift+f9", "mode": "tap"},
        {"label": "スピーカーミュート", "keys": "ctrl+shift+f10", "mode": "tap"},
    ],
    "opacity": 0.92,
    "x": None,
    "y": None,
}

# キーを押してから離すまでの時間（ミリ秒）。押して即座に離すと、
# 押下の状態を一定間隔で調べるアプリが取りこぼすことがあるため、少し保つ。
TAP_HOLD_MS = 40

# 修飾キー。押す順はこの並び、離す順は逆。人が押す順と同じにする。
MODIFIERS = ("ctrl", "alt", "shift", "cmd")
ALIASES = {
    "control": "ctrl", "ctl": "ctrl",
    "option": "alt", "opt": "alt",
    "command": "cmd", "win": "cmd", "windows": "cmd", "super": "cmd", "meta": "cmd",
    "return": "enter", "escape": "esc", "spacebar": "space",
}
# 表示用の名前
SHOWN = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "cmd": "Win/Cmd"}

MODES = ("tap", "hold")


class SettingsError(Exception):
    pass


# ---------------------------------------------------------------------------
# キーの指定を読む（pynput に依存しない部分。テストしやすいように分けてある）
# ---------------------------------------------------------------------------

def parse_keys(text):
    """"ctrl+shift+f9" を ["ctrl", "shift", "f9"] にする。

    修飾キーは MODIFIERS の順に並べ替え、最後に修飾キーでないキーを1つだけ置く。
    形が正しくなければ SettingsError。キー名が実在するかは to_pynput で調べる。
    """
    if not isinstance(text, str) or not text.strip():
        raise SettingsError("キーが空です")
    parts = [p.strip().lower() for p in text.split("+")]
    if any(not p for p in parts):
        raise SettingsError("キーの書き方が正しくありません: %s" % text)
    parts = [ALIASES.get(p, p) for p in parts]
    mods = [p for p in parts if p in MODIFIERS]
    others = [p for p in parts if p not in MODIFIERS]
    if len(set(mods)) != len(mods):
        raise SettingsError("同じキーが2回あります: %s" % text)
    if len(others) != 1:
        raise SettingsError(
            "修飾キー（ctrl・shift・alt）以外のキーを1つだけ書いてください: %s" % text)
    return [m for m in MODIFIERS if m in mods] + others


def shown_keys(names):
    """表示用: ["ctrl", "shift", "f9"] → "Ctrl+Shift+F9" """
    out = []
    for n in names:
        if n in SHOWN:
            out.append(SHOWN[n])
        elif len(n) == 1:
            out.append(n.upper())
        else:
            out.append(n[:1].upper() + n[1:])
    return "+".join(out)


def load_settings(path):
    """設定を読む。戻り値は (設定, 問題の説明 or None, 書き戻してよいか)。

    ファイルが無ければ既定の値で作る。読めない・形が違うときは既定の値を使い、
    ファイルは上書きしない（利用者が書いた中身を消さないため）。
    """
    if not os.path.exists(path):
        settings = json.loads(json.dumps(DEFAULT_SETTINGS))
        try:
            save_settings(path, settings)
        except OSError as e:
            return settings, "設定ファイルを作れませんでした: %s" % e, False
        return settings, None, True
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        return (json.loads(json.dumps(DEFAULT_SETTINGS)),
                "設定ファイルが読めないので、最初の設定で開きました"
                "（%s）: %s" % (os.path.basename(path), e), False)
    problem = check_settings(data)
    if problem:
        return (json.loads(json.dumps(DEFAULT_SETTINGS)),
                "設定ファイルの内容に誤りがあるので、最初の設定で開きました: %s" % problem,
                False)
    return data, None, True


def check_settings(data):
    """設定の形を調べ、誤りがあればその説明を返す。キー名の実在は調べない"""
    if not isinstance(data, dict):
        return "全体が { } で囲まれていません"
    buttons = data.get("buttons")
    if not isinstance(buttons, list) or not buttons:
        return "buttons にボタンが1つもありません"
    for i, b in enumerate(buttons, 1):
        if not isinstance(b, dict):
            return "%d番目のボタンの形が正しくありません" % i
        if not isinstance(b.get("label"), str) or not b["label"].strip():
            return "%d番目のボタンに label（名前）がありません" % i
        if b.get("mode", "tap") not in MODES:
            return "%d番目のボタンの mode は tap か hold にしてください" % i
    op = data.get("opacity", 1)
    if isinstance(op, bool) or not isinstance(op, (int, float)) or not 0.3 <= op <= 1:
        return "opacity は 0.3〜1 の数にしてください"
    for k in ("x", "y"):
        v = data.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, int)):
            return "%s は整数か null にしてください" % k
    return None


def save_settings(path, settings):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(settings, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def log(text):
    """画面の無い起動（pythonw）でも原因を追えるよう、ファイルに残す"""
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text.rstrip() + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# キーを送る
# ---------------------------------------------------------------------------

class KeySender:
    """pynput でキーを送る。pynput が読み込めないときは error に理由を持つ"""

    def __init__(self):
        self.error = None
        self.keyboard = None
        self.held = {}          # ボタンの番号 → 押したままのキー（hold 用）
        try:
            from pynput import keyboard
        except Exception as e:  # 未導入・画面が無い（Linux の DISPLAY）など
            self.error = "キーを送る仕組み（pynput）を読み込めません: %s" % e
            return
        self.keyboard = keyboard
        self.controller = keyboard.Controller()

    def to_pynput(self, names):
        """キーの名前を pynput のキーに直す。実在しないキー名なら SettingsError"""
        kb = self.keyboard
        keys = []
        for n in names:
            if len(n) == 1:
                keys.append(kb.KeyCode.from_char(n))
                continue
            k = getattr(kb.Key, n, None)
            if k is None:
                raise SettingsError("キー名が読めません: %s" % n)
            keys.append(k)
        return keys

    def press(self, keys):
        for k in keys:
            self.controller.press(k)

    def release(self, keys):
        for k in reversed(keys):
            self.controller.release(k)

    def release_all(self):
        """押したままのキーをすべて離す。窓を閉じるときなどの安全策"""
        for keys in list(self.held.values()):
            try:
                self.release(keys)
            except Exception:
                log(traceback.format_exc())
        self.held.clear()


# ---------------------------------------------------------------------------
# 小窓
# ---------------------------------------------------------------------------

BG = "#1e1f22"
BTN = "#3a3c42"
BTN_HOVER = "#4a4d55"
BTN_DOWN = "#5865f2"
BTN_BAD = "#4a2a2d"
FG = "#f2f3f5"
SUB = "#a8abb3"
ERR = "#ff8a8a"


class Overlay:
    def __init__(self, tk, settings_path):
        self.tk = tk
        self.settings_path = settings_path
        self.settings, problem, self.can_save = load_settings(settings_path)
        self.sender = KeySender()

        self.root = tk.Tk()
        self.root.title("通話ボタン")
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)
        if sys.platform == "win32":
            # タイトルバーを細くし、タスクバーにも並べない
            try:
                self.root.attributes("-toolwindow", True)
            except tk.TclError:
                pass
        try:
            self.root.attributes("-alpha", float(self.settings.get("opacity", 1)))
        except tk.TclError:
            pass
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.report_callback_exception = self.on_error

        frame = tk.Frame(self.root, bg=BG, padx=6, pady=6)
        frame.pack(fill="both", expand=True)
        row = tk.Frame(frame, bg=BG)
        row.pack()

        self.buttons = []
        for i, spec in enumerate(self.settings["buttons"]):
            self.buttons.append(self.make_button(row, i, spec))

        self.status = tk.Label(frame, text="", bg=BG, fg=SUB,
                               font=("", 9), justify="left",
                               wraplength=max(220, 120 * len(self.buttons)))
        # メッセージがあるときだけ出す（常に手前に置く窓なので、なるべく小さくする）
        self.status_after = None
        self.pending = set()      # 予約した after の id
        self.tap_count = 0

        if self.sender.error:
            self.show(self.sender.error, error=True, keep=True)
            log(self.sender.error)
        elif problem:
            self.show(problem, error=True, keep=True)
            log(problem)
        else:
            bad = [b for b in self.buttons if b["error"]]
            if bad:
                self.show("「%s」: %s" % (bad[0]["label"], bad[0]["error"]),
                          error=True, keep=True)

        self.place_window()
        # 窓が手前でなくなったとき（別の窓を押した）に、押したままのキーを残さない
        self.root.bind("<FocusOut>", lambda e: self.sender.release_all(), add="+")

    # ----- ボタン -----

    def make_button(self, parent, index, spec):
        tk = self.tk
        label = spec["label"]
        mode = spec.get("mode", "tap")
        info = {"label": label, "mode": mode, "keys": None, "names": None,
                "error": None, "pressed": False}
        try:
            info["names"] = parse_keys(spec.get("keys"))
            if self.sender.keyboard is not None:
                info["keys"] = self.sender.to_pynput(info["names"])
        except SettingsError as e:
            info["error"] = str(e)

        w = tk.Label(parent, text=label, bg=BTN, fg=FG, padx=14, pady=10,
                     font=("", 12, "bold"), cursor="hand2")
        w.pack(side="left", padx=3)
        info["widget"] = w
        if info["error"] or info["keys"] is None:
            w.configure(bg=BTN_BAD, fg=SUB, cursor="arrow")
            return info

        w.bind("<Enter>", lambda e: self.paint(info, hover=True))
        w.bind("<Leave>", lambda e: self.on_leave(info))
        w.bind("<ButtonPress-1>", lambda e: self.on_down(index, info))
        w.bind("<ButtonRelease-1>", lambda e: self.on_up(index, info, e))
        return info

    def paint(self, info, hover=False):
        if info["pressed"]:
            color = BTN_DOWN
        else:
            color = BTN_HOVER if hover else BTN
        info["widget"].configure(bg=color)

    def on_leave(self, info):
        if info["mode"] == "tap":
            info["pressed"] = False      # 外で離したら送らない（普通のボタンと同じ）
        self.paint(info)

    def on_down(self, index, info):
        info["pressed"] = True
        self.paint(info)
        if info["mode"] == "hold":
            self.sender.press(info["keys"])
            self.sender.held[index] = info["keys"]
            self.show("押している間: %s" % shown_keys(info["names"]))

    def on_up(self, index, info, event):
        was = info["pressed"]
        info["pressed"] = False
        w = info["widget"]
        inside = 0 <= event.x < w.winfo_width() and 0 <= event.y < w.winfo_height()
        self.paint(info, hover=inside)
        if info["mode"] == "hold":
            keys = self.sender.held.pop(index, None)
            if keys:
                self.sender.release(keys)
                self.show("離しました: %s" % shown_keys(info["names"]))
            return
        if was and inside:
            self.tap(info)

    def tap(self, info):
        keys = info["keys"]
        # 離す前に窓が閉じられても release_all で離せるよう、held にも入れておく
        self.tap_count += 1
        token = ("tap", self.tap_count)
        self.sender.press(keys)
        self.sender.held[token] = keys

        def release():
            if self.sender.held.pop(token, None) is not None:
                self.sender.release(keys)
        self.later(TAP_HOLD_MS, release)
        self.show("送りました: %s" % shown_keys(info["names"]))

    # ----- 表示 -----

    def later(self, ms, fn):
        """root.after と同じ。閉じるときにまとめて取り消せるよう、予約を覚えておく"""
        box = []

        def run():
            self.pending.discard(box[0])
            fn()
        box.append(self.root.after(ms, run))
        self.pending.add(box[0])
        return box[0]

    def show(self, text, error=False, keep=False):
        if self.status_after in self.pending:
            self.root.after_cancel(self.status_after)
            self.pending.discard(self.status_after)
        self.status_after = None
        self.status.configure(text=text, fg=ERR if error else SUB)
        if text:
            self.status.pack(fill="x", pady=(4, 0))
        else:
            self.status.pack_forget()
        if text and not keep:
            self.status_after = self.later(1500, lambda: self.show(""))

    def on_error(self, exc, value, tb):
        text = "".join(traceback.format_exception(exc, value, tb))
        log(text)
        self.sender.release_all()
        self.show("問題が起きました: %s（overlay_log.txt に記録）" % value,
                  error=True, keep=True)

    # ----- 窓の位置 -----

    def place_window(self):
        self.root.update_idletasks()
        x, y = self.settings.get("x"), self.settings.get("y")
        if x is None or y is None:
            return
        # 前回の位置が今の画面の外（モニターを外した など）なら、画面の中へ戻す
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        w, h = self.root.winfo_reqwidth(), self.root.winfo_reqheight()
        x = min(max(0, x), max(0, sw - w))
        y = min(max(0, y), max(0, sh - h))
        self.root.geometry("+%d+%d" % (x, y))

    def close(self):
        self.sender.release_all()
        # 予約したままの処理を取り消す。残すと、窓を消したあとに走って警告が出る
        for after_id in list(self.pending):
            try:
                self.root.after_cancel(after_id)
            except self.tk.TclError:
                pass
        self.pending.clear()
        if self.can_save:
            try:
                self.settings["x"] = self.root.winfo_x()
                self.settings["y"] = self.root.winfo_y()
                save_settings(self.settings_path, self.settings)
            except Exception:
                log(traceback.format_exc())
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main(argv=None):
    p = argparse.ArgumentParser(description="Discord の通話ボタンを常に手前に出す小窓")
    p.add_argument("--settings", default=SETTINGS_PATH, help="設定ファイルの場所")
    args = p.parse_args(argv)
    try:
        import tkinter as tk
    except ImportError as e:
        msg = ("この Python には窓を出す部品（tkinter）が入っていません: %s\n"
               "python.org の Python を入れ直すか、macOS の Homebrew なら "
               "brew install python-tk、Linux なら sudo apt install python3-tk "
               "を実行してください。" % e)
        log(msg)
        print(msg, file=sys.stderr)
        return 1
    try:
        Overlay(tk, args.settings).run()
    except Exception:
        text = traceback.format_exc()
        log(text)
        print(text, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
