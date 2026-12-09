# -*- coding: utf-8 -*-
"""通話ボタンの小窓（discord_buttons.py）の起動準備をする。

プロジェクト直下の start_overlay.bat / start_overlay.command から呼ばれる。
  1. Python のバージョンと、窓を出す部品（tkinter）があるかを確かめる
  2. 専用の作業場所（overlay/.venv）を作る
  3. キーを送るライブラリ（pynput）を入れる
  4. 小窓を起動し、この黒い画面（ターミナル）からは切り離す

作りは setup/setup_launcher.py と同じ（理由もそちらの説明のとおり）。
バッチ側は ASCII だけにし、日本語の案内はこちらで出す。仮想環境に入れるので、
パソコンに元から入っている Python には触れない。

小窓は起動したあとも動き続けるので、ランチャーの画面からは切り離して起動する。
そうしないと、ランチャーの画面を閉じたときに小窓も一緒に閉じてしまう。
切り離したあとの出来事は overlay/overlay_log.txt に記録される。
"""

import os
import subprocess
import sys

MIN_VERSION = (3, 10)
DOWNLOAD_URL = "https://www.python.org/downloads/"

HERE = os.path.dirname(os.path.abspath(__file__))
VENV_PATH = os.path.join(HERE, ".venv")
VENV_SHOWN = os.path.join("overlay", ".venv")
REQUIREMENTS = os.path.join(HERE, "requirements.txt")
APP = os.path.join(HERE, "discord_buttons.py")

NO_PAUSE = "--no-pause" in sys.argv[1:]


def say(text=""):
    try:
        print(text)
    except UnicodeEncodeError:
        print(text.encode("ascii", "replace").decode("ascii"))


def pause():
    if NO_PAUSE:
        return
    try:
        input("\nEnter キーを押すと閉じます ")
    except (EOFError, KeyboardInterrupt):
        pass


def venv_python(windowless=False):
    if os.name == "nt":
        name = "pythonw.exe" if windowless else "python.exe"
        return os.path.join(VENV_PATH, "Scripts", name)
    return os.path.join(VENV_PATH, "bin", "python")


def run(args, what):
    try:
        result = subprocess.run(args, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT)
    except Exception as e:
        say("%s に失敗しました: %s" % (what, e))
        return False
    if result.returncode != 0:
        say("%s に失敗しました。" % what)
        say()
        text = (result.stdout or b"").decode("utf-8", "replace").strip()
        for line in text.splitlines()[-15:]:
            say("  " + line)
        return False
    return True


def tkinter_help():
    if sys.platform == "darwin":
        say("  python.org の Python を入れ直すか、Homebrew の Python なら")
        say("    brew install python-tk")
        say("  を実行してから、もう一度ダブルクリックしてください。")
    elif os.name == "nt":
        say("  %s から Python を入れ直してください。" % DOWNLOAD_URL)
        say("  インストールの途中の「Optional Features」で")
        say("  「tcl/tk and IDLE」にチェックを入れてください。")
    else:
        say("  sudo apt install python3-tk  （Debian / Ubuntu の場合）")
        say("  を実行してから、もう一度実行してください。")


def main():
    say("=" * 60)
    say(" 通話ボタンの小窓")
    say("=" * 60)
    say()

    if sys.version_info < MIN_VERSION:
        say("この Python はバージョンが足りません（%d.%d.%d）。" % sys.version_info[:3])
        say("%s から %d.%d 以上を入れてください。" % ((DOWNLOAD_URL,) + MIN_VERSION))
        return 1

    try:
        import tkinter  # noqa: F401  仮想環境はこの Python の tkinter をそのまま使う
    except ImportError:
        say("この Python には、窓を出す部品（tkinter）が入っていません。")
        say()
        tkinter_help()
        return 1

    py = venv_python()
    if not os.path.exists(py):
        say("初回のみ、専用の作業場所を作ります（1分ほどかかります）…")
        if not run([sys.executable, "-m", "venv", VENV_PATH], "作業場所の作成"):
            say()
            if os.name != "nt":
                say("Linux の場合、python3-venv パッケージが要ることがあります:")
                say("  sudo apt install python3-venv")
            else:
                say("%s フォルダがあれば削除してから、もう一度お試しください。" % VENV_SHOWN)
            return 1
    if not os.path.exists(py):
        say("作業場所が壊れています。%s フォルダを削除してやり直してください。" % VENV_SHOWN)
        return 1

    say("必要なライブラリを確認しています…")
    if not run([py, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                "-r", REQUIREMENTS], "ライブラリの取得"):
        say()
        say("インターネットに繋がっているか確認して、もう一度お試しください。")
        return 1

    # 起動してから気づくより、ここで分かる問題はここで伝える
    # （切り離したあとの小窓のエラーは、この画面には出ないため）
    if not run([py, "-c", "import tkinter; from pynput import keyboard"],
               "部品の読み込みの確認"):
        say()
        if sys.platform.startswith("linux"):
            say("Linux では、X の画面（DISPLAY）が要ります。Wayland だけの環境では")
            say("キーを送れないことがあります。")
        return 1

    # 切り離して起動する
    pyw = venv_python(windowless=True)
    if not os.path.exists(pyw):
        pyw = py
    try:
        if os.name == "nt":
            flags = (getattr(subprocess, "DETACHED_PROCESS", 0x8)
                     | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200))
            subprocess.Popen([pyw, APP], creationflags=flags, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen([pyw, APP], start_new_session=True, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    except Exception as e:
        say("小窓を起動できませんでした: %s" % e)
        return 1

    say("小窓を起動しました。この画面は閉じて構いません。")
    say("小窓が出ないときは overlay/overlay_log.txt を確認してください。")
    return 0


if __name__ == "__main__":
    code = main()
    if code:
        pause()
    sys.exit(code)
