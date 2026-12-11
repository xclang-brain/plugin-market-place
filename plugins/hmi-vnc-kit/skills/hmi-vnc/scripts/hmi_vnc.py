#!/usr/bin/env python3
"""HMI を VNC で見て、操作するスクリプト（hmi-vnc スキル）。

VNC（RFB、RFC 6143）で HMI につなぎ、画面を撮り、タップ、長押し、ドラッグ、文字、キーを送る。
試験の記録（実行のフォルダ）と、報告のひな形も作る。Python の標準ライブラリだけで動く。

  uv run --no-project --no-config <スキルのフォルダ>/scripts/hmi_vnc.py <操作> [引数...]

結果は、標準出力に、ASCII だけの JSON を1つ、1行で書く。標準エラー出力には、ふだん何も書かない。
作りは、プラグインの docs/design/design.md の 3〜7章のとおりである。
HMI から受け取るものは、データとして扱い、上限を超えたら読まずに切る。VNC のパスワードは、どこにも書かない。
"""
import argparse
import datetime
import errno
import hashlib
import json
import math
import os
import re
import signal
import socket
import struct
import sys
import threading
import time
import traceback
import unicodedata
import zlib

VERSION = "0.1.0"  # スクリプトの版

# ---- 時間の上限（設計書 3.7）。どれも、使うたびにモジュールの値を読む ----
TIME_LIMIT = 60  # 1回の呼び出しの上限（秒）。監視タイマーが止める
NET_LIMIT = 55  # 呼び出しの始めから、通信を終えるまでの上限（秒）
CONNECT_TIMEOUT = 10  # TCP でつなぐまでの上限（秒）
READ_TIMEOUT = 10  # HMI からの返事を待つ上限（秒）

# ---- 操作のあと、画面が落ち着くのを待つ（設計書 4.6） ----
SETTLE_MIN = 1.0  # 離してから、少なくともこれだけ待つ（秒）
SETTLE_STILL = 0.5  # 画素が変わらない時間が、これだけ続けば落ち着いたとする（秒）
SETTLE_MAX = 5.0  # 離してから、これだけ待っても落ち着かなければ、やめる（秒）
REQUEST_GAP = 0.05  # 画素の変わらない答えのあと、次の要求を送るまでの、前の要求からの間（秒。待つ操作でも使う）

# ---- 引数の範囲（設計書 3.2） ----
SECONDS_MIN = 0.1  # 秒の数の下限
LONGPRESS_DEFAULT = 2  # 長押しの秒数の既定
LONGPRESS_MAX = 30  # 長押しの秒数の上限
DRAG_DEFAULT = 0.5  # ドラッグの秒数の既定
DRAG_MAX = 10  # ドラッグの秒数の上限
WAIT_DEFAULT = 30  # 待つ操作の --timeout の既定
WAIT_MAX = 50  # 待つ操作の --timeout と --seconds の上限
STILL_DEFAULT = 1  # 待つ操作の --still の既定
STILL_MAX = 10  # 待つ操作の --still の上限
TEXT_MAX = 200  # type の文字の数の上限
FACTOR_DEFAULT = 2  # zoom の倍率の既定
FACTOR_MIN, FACTOR_MAX = 2, 4  # zoom の倍率の範囲
NAME_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,40}")  # --name と、設定ファイルの接続先の名前
STEP_PATTERN = re.compile(r"[A-Za-z0-9.-]{1,16}")  # --step と、試験手順書の No

# ---- 入力の送り方（設計書 4.5） ----
MOVE_WAIT = 0.05  # 位置を動かしてから押すまで（秒）
DRAG_STEP = 0.05  # ドラッグで動かす間隔（秒）
TYPE_DOWN = 0.02  # 文字のキーを押している時間（秒）
TYPE_GAP = 0.03  # 文字のキーを離してから、次の文字まで（秒）
KEY_DOWN = 0.05  # キーを押している時間（秒）
SLICE = 0.1  # 待つときに、1回で眠る長さと、HMI からの受け取りを1回で待つ長さの上限（秒。設計書 3.9）
KEYS = {
    "Enter": 0xFF0D, "Tab": 0xFF09, "BackSpace": 0xFF08, "Escape": 0xFF1B, "Delete": 0xFFFF,
    "Left": 0xFF51, "Up": 0xFF52, "Right": 0xFF53, "Down": 0xFF54, "Home": 0xFF50, "End": 0xFF57,
    "F1": 0xFFBE, "F2": 0xFFBF, "F3": 0xFFC0, "F4": 0xFFC1, "F5": 0xFFC2, "F6": 0xFFC3,
    "F7": 0xFFC4, "F8": 0xFFC5, "F9": 0xFFC6, "F10": 0xFFC7, "F11": 0xFFC8, "F12": 0xFFC9,
}
INPUT_OPS = ("tap", "longpress", "drag", "type", "key")  # HMI に入力を送る操作

# ---- HMI から受け取るものの上限（設計書 4.2） ----
SCREEN_MAX = ((1920, 1080), (1080, 1920))  # 扱える画面の大きさ（横長、縦長）
STRING_LIMIT = 4096  # 名前と理由の文の長さ（バイト）
RECT_LIMIT = 10000  # 1つの FramebufferUpdate の四角形の数
AREA_TIMES = 4  # 1つの FramebufferUpdate の四角形の面積の合計の上限は、画面の面積のこの倍
HEIGHT_TIMES = 256  # 1つの FramebufferUpdate の四角形の高さの合計の上限は、画面の高さのこの倍（幅か高さが 0 のものは数えない）
CUT_TEXT_LIMIT = 1048576  # ServerCutText の長さ（バイト）
COLOUR_MAP_LIMIT = 65536  # SetColourMapEntries の、最初の番号 + 色の数
NAME_CHARS = 100  # HMI の名前を切る長さ（文字）
REASON_CHARS = 200  # 理由の文を切る長さ（文字）
CHUNK = 262144  # 1回に受け取るバイトの上限

# ---- 画像（設計書 5章） ----
FRAME_WIDE = (1456, 819)  # AI に見せる画像の枠（横長の画面）
FRAME_TALL = (819, 1456)  # AI に見せる画像の枠（縦長の画面）
PNG_LEVEL = 6  # zlib の強さ

# ---- ファイル（設計書 3.3、7章） ----
CONFIG_DIR = ".hmi-vnc"
CONFIG_NAME = "config.json"
CONFIG_TEXT = ".hmi-vnc/config.json"
RUNS = "hmi-vnc-runs"  # 実行のフォルダを置くフォルダ
LOG_NAME = "log.jsonl"
PROCEDURE_NAME = "procedure.md"
REPORT_NAME = "report.md"
PROCEDURE_LIMIT = 1048576  # 試験手順書の大きさの上限（バイト）
DEFAULT_PORT = 5900
DEFAULT_PRESS_MS = 100

# 32 ビット、深さ 24、リトルエンディアン、トゥルーカラーの画素の形式（カラーマップの HMI に求める）
PF32 = {"bits": 32, "depth": 24, "big_endian": False, "true_colour": True, "max": [255, 255, 255],
        "shift": [16, 8, 0]}

# 失敗の名前と終了コード（設計書 3.8）。2 は利用者が直せる失敗、1 はそれ以外
EXIT_CODES = {
    "bad_arguments": 2, "out_of_range": 2, "config_missing": 2, "config_invalid": 2, "unknown_target": 2,
    "password_env_missing": 2, "bad_run": 2, "bad_procedure": 2, "connect_refused": 2, "connect_failed": 2,
    "network_blocked": 2, "not_vnc": 2, "refused": 2, "closed": 2, "unsupported_security": 2,
    "password_required": 2, "auth_failed": 2, "screen_too_large": 2, "unsupported_pixel_format": 1,
    "protocol_error": 1, "unknown_message": 1, "no_response": 1, "incomplete_frame": 1, "outside_screen": 2,
    "not_ascii": 2, "unknown_key": 2, "wait_timeout": 1, "time_limit": 1, "no_image": 2, "report_exists": 2,
    "file_exists": 1, "connection_lost": 1, "write_failed": 1, "internal_error": 1, "interrupted": 1,
}

# 外から止める知らせ（設計書 3.9）。その OS にあるものだけに、関数を付ける
STOP_SIGNALS = ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK")

# ネットワークに出られないときの番号（Linux と macOS の errno と、Windows の WSA の番号）
BLOCKED_ERRNOS = {errno.ENETUNREACH, errno.EHOSTUNREACH, errno.EACCES, errno.EPERM, 10051, 10065, 10013}

UNCHANGED_TEXT = ("操作の前と後で、画面が変わりませんでした。考えられる理由：見るだけ用のパスワードでつないでいる。"
                  "ほかの機器が操作の権利を持っている。ボタンのない所を押した。"
                  "HMI の反応が遅い（そのときは、wait で待ってから、もう一度撮る）。")

# ---- 1回の呼び出しの状態 ----
CALL = {}  # main の始めに作り直す。記録の行と、監視タイマーが使う
OUTPUT_LOCK = threading.Lock()  # 記録の行と標準出力を書くときのロック（設計書 3.7）
# 外から止められたときの状態（設計書 3.9）。main の始めに作り直す。
#   name：最初に受けた知らせの名前。これが決まったら、あとの知らせは無視する
#   calm：途中で止まってはいけない所（HMI とつないでから切り終えるまでと、ファイルを書く間）の深さ
#   pending：calm の間に受けた知らせを、まだ KeyboardInterrupt にしていない
#   quiet：結果を書き始めた。このあとの知らせは無視する
INTERRUPT = {"name": None, "calm": 0, "pending": False, "quiet": False}
# CLI から動かしたとき（__main__）だけ True。main が終わるとき、止める知らせを、前の扱いに戻さずに無視にする。
# 結果は書き終えていて、プロセスはすぐ終わる。戻すと、終わるまでの間に届いた知らせで、終了コードが変わったり、
# 標準エラー出力に書かれたりする（設計書 3.9 の「2回目の知らせは無視する」）
IGNORE_AFTER_MAIN = False


class Stop(Exception):
    """失敗（設計書 3.8）。error は失敗の名前、message は利用者に見せる文、extra は結果に足す項目。"""

    def __init__(self, error, message, **extra):
        super().__init__(error)
        self.error = error
        self.message = message
        self.extra = extra


class Parser(argparse.ArgumentParser):
    """引数の誤りを、使い方の表示と終了でなく、F1 の失敗にする。"""

    def error(self, message):
        raise Stop("bad_arguments", "引数の書き方が違います（%s）。使い方は、SKILL.md の「コマンド」を見てください。"
                   % show(message, 300))


# ---- 小さな道具 ----

def num(value):
    """整数と同じ値の float を int にする（結果と文で 2.0 を 2 と書くため）。"""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def clean(text, limit):
    """Unicode の分類が C の文字（制御文字など）を除き、先頭の limit 文字に切る（設計書 4.2）。"""
    return "".join(ch for ch in text if not unicodedata.category(ch).startswith("C"))[:limit]


def show(text, limit=60):
    """利用者が渡した文字を、文に入れられる形にする。"""
    text = clean(str(text), limit + 1)
    return text if len(text) <= limit else text[:limit] + "…"


def now_text():
    """その PC の時刻を、時差付きの ISO 8601、ミリ秒までで返す（設計書 7.2）。"""
    return datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")


def elapsed():
    """呼び出しの始めからの秒数。"""
    return time.monotonic() - CALL["began"]


def net_end():
    """通信を終える時刻（time.monotonic の値）。"""
    return CALL["began"] + NET_LIMIT


def hold(seconds):
    """押している間と、キーの間の待ち。待ちは、いつもこの関数で行う（設計書 10.2）。

    SLICE（0.1 秒）以下に分けて眠り、そのたびに、外から止められていないかを見る（設計書 3.9）。
    Windows の Python は、眠っている間に届いた知らせのうち、SIGINT でしか目を覚まさないためである。
    終わりの時刻は time.perf_counter で測る。Windows の Python 3.12 までの time.monotonic は、15.6 ミリ秒
    ごとにしか進まず、短い待ちが長くなるためである。
    """
    end = time.perf_counter() + seconds
    while True:
        stop_if_asked()
        left = end - time.perf_counter()
        if left <= 0:
            return
        time.sleep(min(left, SLICE))


def integer(text):
    """整数の引数。半角の数字（と、前の -）だけを受け付ける（設計書 3.2）。"""
    if not re.fullmatch(r"-?[0-9]+", text):
        raise ValueError(text)
    return int(text)


def number(text):
    """秒の数の引数。inf と nan は受け付けない（設計書 3.2）。"""
    if not re.fullmatch(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?", text):
        raise ValueError(text)
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(text)
    return value


def keep_secret(value):
    """この呼び出しで読んだパスワードを覚える。思わぬ誤りの文に、その文字があるかを見るため（設計書 3.6）。"""
    secrets = CALL.setdefault("secrets", [])
    if value and value not in secrets:
        secrets.append(value)
    return value


def has_secret(*texts):
    """この呼び出しで読んだパスワードの文字が、どれかの文にあるか（設計書 3.6）。

    パスワードに \\ か ' か " があると、repr（KeyError の文、%r、bytes の表示）や JSON は、\\ を足して書く
    （\\ は \\\\、' は \\'）。そのままでは見つからないので、両方から \\ を除いても比べる。伏せる場合が増えるだけである。
    """
    for secret in CALL.get("secrets") or ():
        bare = secret.replace("\\", "") if any(ch in secret for ch in "\\'\"") else None
        for text in texts:
            if secret in text or (bare is not None and bare in text.replace("\\", "")):
                return True
    return False


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


# ---- 外から止められたとき（設計書 3.9） ----

def signal_name(number):
    """知らせの番号を、SIGTERM のような名前にする。"""
    try:
        return signal.Signals(number).name
    except ValueError:
        return "知らせ %d" % number


def on_stop_signal(number, frame):
    """止める知らせを受けたときの関数。KeyboardInterrupt を出す（設計書 3.9）。

    2回目からの知らせと、結果を書き始めたあとの知らせは、無視する（後始末の途中で止まらないため）。
    HMI とつないでいる間とファイルを書く間（calm）は、その場では出さない。次に待つ所（hold、受け取り、送る前）か、
    calm を出る所で出す。どこで止められても、押したボタンとキーを離して切る所（close）まで、必ず進むためである。
    """
    if INTERRUPT["name"] is not None or INTERRUPT["quiet"]:
        return
    INTERRUPT["name"] = signal_name(number)
    if INTERRUPT["calm"]:
        INTERRUPT["pending"] = True
        return
    raise KeyboardInterrupt(INTERRUPT["name"])


def stop_if_asked():
    """calm の間に止める知らせを受けていたら、ここで KeyboardInterrupt を出す。"""
    if INTERRUPT["pending"]:
        INTERRUPT["pending"] = False
        raise KeyboardInterrupt(INTERRUPT["name"])


def calm_begin():
    """途中で止まってはいけない所に入る。"""
    INTERRUPT["calm"] += 1


def calm_end():
    """途中で止まってはいけない所を出る。その間に止める知らせを受けていたら、ここで KeyboardInterrupt を出す。"""
    INTERRUPT["calm"] -= 1
    if INTERRUPT["calm"] <= 0:
        INTERRUPT["calm"] = 0
        stop_if_asked()


def catch_signals(saved):
    """止める知らせに on_stop_signal を付け、前の扱いを saved に入れる（main が終わるときに戻す）。"""
    INTERRUPT.update(name=None, calm=0, pending=False, quiet=False)
    if threading.current_thread() is not threading.main_thread():
        return  # signal.signal は、メインのスレッドでしか使えない
    for name in STOP_SIGNALS:
        number = getattr(signal, name, None)
        if number is None:
            continue
        try:
            saved[number] = signal.getsignal(number)
            signal.signal(number, on_stop_signal)
        except (OSError, ValueError, RuntimeError):
            saved.pop(number, None)


def restore_signals(saved):
    """止める知らせの扱いを、付ける前に戻す（設計書 3.9）。Python の外で付けた扱い（None）は、既定の扱いに戻す。

    CLI から動かしたとき（IGNORE_AFTER_MAIN）は、戻さずに無視にする。on_stop_signal から無視へ、間を空けずに移る。
    戻した扱い（呼び出し元の関数）が、届いた知らせで例外を出しても、残りを全部戻してから、その例外を出す。
    途中で出ると、残りの知らせに on_stop_signal が付いたままになり、呼び出し元が、その知らせを受けられなくなる。
    """
    left = dict(saved)
    error = None
    while left:
        try:
            for number in list(left):
                previous = left[number]
                if IGNORE_AFTER_MAIN:
                    handler = signal.SIG_IGN
                else:
                    handler = signal.SIG_DFL if previous is None else previous
                try:
                    if signal.getsignal(number) != handler:  # 付け替えたあとで例外が出たときは、付け直さない
                        signal.signal(number, handler)
                except (OSError, ValueError, TypeError, RuntimeError):
                    pass
                del left[number]
        except BaseException as e:
            # signal.signal は、付け替える前に、届いていた知らせの関数を動かす。そこで出たなら、まだ付け替えていない。
            # どちらか分からないので、同じ知らせから続ける
            if error is None:
                error = e
    if error is not None:
        raise error


def interrupted(e):
    """外から止められたときの失敗（F35）。e は KeyboardInterrupt。"""
    name = INTERRUPT["name"]
    if name is None:
        # 知らせの関数を通らない KeyboardInterrupt（Python の SIGINT の扱いなど）。このあとの知らせは無視する
        name = e.args[0] if e.args and isinstance(e.args[0], str) else "SIGINT"
        INTERRUPT["name"] = name
    text = "呼び出しが、途中で止められました（%s）。" % show(name, 40)
    if not CALL.get("pressed"):
        text += "ボタンとキーは、押していません。"
        if CALL.get("op") in CONNECTING:
            text += "screenshot で、HMI の画面を確かめてください。"
        else:
            text += "必要なら、もう一度動かしてください。"
    elif CALL.get("release_failed"):
        text += ("押していたボタンとキーを離す知らせを、送れませんでした。HMI の画面で、ボタンが押されたままに"
                 "なっていないかを確かめてください。")
    else:
        text += "押していたボタンとキーは、離してから切りました。screenshot で、HMI の画面を確かめてください。"
    return Stop("interrupted", text)


# ---- 結果と記録（設計書 3.4、7.2） ----

def emit(result):
    """結果を、ASCII だけの1行の JSON にして、標準出力に書く。"""
    try:
        sys.stdout.write(json.dumps(result, ensure_ascii=True, separators=(",", ":")) + "\n")
        sys.stdout.flush()
    except (OSError, ValueError):
        pass


def append_log(ok, error, message):
    """実行のフォルダの log.jsonl に、この操作の1行を足す。"""
    line = {
        "seq": CALL["seq"], "time": CALL["time"], "version": VERSION, "target": CALL.get("target"),
        "step": CALL.get("step"), "op": CALL.get("op"), "args": CALL.get("args") or {}, "ok": ok,
        "error": error, "message": message, "before": CALL.get("before"), "after": CALL.get("after"),
        "size": CALL.get("size"), "ai_size": CALL.get("ai_size"), "images": list(CALL.get("images") or []),
    }
    path = os.path.join(CALL["run_dir"], LOG_NAME)
    with open(path, "a", encoding="utf-8", errors="backslashreplace", newline="\n") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")


def failure_result(stop):
    """失敗の結果の dict。記録の行を書くときは、message のあとに seq を入れる。"""
    result = {"ok": False, "error": stop.error, "message": stop.message}
    if CALL.get("run_dir"):
        result["seq"] = CALL["seq"]
    result.update(stop.extra)
    return result


def finish(result, code):
    """記録の行と結果を、ロックの中で書く。終了コードを返す。

    書き始めたら、止める知らせは無視する（設計書 3.9）。結果は、いつも1つだけ書く。
    """
    INTERRUPT["quiet"] = True
    with OUTPUT_LOCK:
        if CALL.get("finished"):
            return code
        if CALL.get("run_dir"):
            try:
                append_log(result["ok"], result.get("error"), result["message"])
            except OSError as e:
                result = {"ok": False, "error": "write_failed",
                          "message": "実行のフォルダに書けませんでした（%s）。" % show(e, 300)}
                code = EXIT_CODES["write_failed"]
        emit(result)
        CALL.update(finished=True, code=code)
    return code


def watchdog():
    """TIME_LIMIT に達したら、F28 を書いて、プロセスを終える（設計書 3.7）。"""
    if not OUTPUT_LOCK.acquire(timeout=1):
        return  # ふつうの結果を書いている途中
    try:
        if CALL.get("finished"):
            return
        message = "1回の呼び出しの上限（%s 秒）に達したので、止めました。" % num(TIME_LIMIT)
        result = {"ok": False, "error": "time_limit", "message": message}
        if CALL.get("run_dir"):
            try:
                if CALL.get("before_frame"):
                    note_before(*CALL["before_frame"])  # 最初の画面のあとなら、操作の前の画面の識別子も書く（設計書 7.2）
                append_log(False, "time_limit", message)
                result["seq"] = CALL["seq"]
            except Exception:
                pass
        emit(result)
        CALL["finished"] = True
        try:
            sys.stdout.flush()
        except Exception:
            pass
        os._exit(1)
    finally:
        OUTPUT_LOCK.release()


# ---- 引数（設計書 3.2） ----

def build_parser():
    plain = {"add_help": False, "allow_abbrev": False}
    parser = Parser(prog="hmi_vnc.py", **plain)
    ops = parser.add_subparsers(dest="op", parser_class=Parser)
    ops.required = True

    def run_step(p, step=True):
        p.add_argument("--run", required=True)
        if step:
            p.add_argument("--step")

    p = ops.add_parser("check", **plain)
    p.add_argument("--target")
    p = ops.add_parser("start", **plain)
    p.add_argument("--target", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--procedure")
    p = ops.add_parser("screenshot", **plain)
    run_step(p)
    p = ops.add_parser("tap", **plain)
    p.add_argument("x", type=integer)
    p.add_argument("y", type=integer)
    run_step(p)
    p = ops.add_parser("longpress", **plain)
    p.add_argument("x", type=integer)
    p.add_argument("y", type=integer)
    p.add_argument("--seconds", type=number)
    run_step(p)
    p = ops.add_parser("drag", **plain)
    for name in ("x1", "y1", "x2", "y2"):
        p.add_argument(name, type=integer)
    p.add_argument("--seconds", type=number)
    run_step(p)
    p = ops.add_parser("type", **plain)
    p.add_argument("--text", required=True)
    run_step(p)
    p = ops.add_parser("key", **plain)
    p.add_argument("name")
    run_step(p)
    p = ops.add_parser("wait", **plain)
    p.add_argument("mode", choices=("change", "still", "time"))
    p.add_argument("--timeout", type=number)
    p.add_argument("--still", type=number)
    p.add_argument("--seconds", type=number)
    p.add_argument("--region", type=integer, nargs=4, metavar=("X", "Y", "W", "H"))
    run_step(p)
    p = ops.add_parser("zoom", **plain)
    for name in ("x", "y", "w", "h"):
        p.add_argument(name, type=integer)
    p.add_argument("--factor", type=integer)
    p.add_argument("--image", type=integer)
    run_step(p)
    p = ops.add_parser("color", **plain)
    p.add_argument("x", type=integer)
    p.add_argument("y", type=integer)
    p.add_argument("size", type=integer, nargs="*", metavar="W H")
    p.add_argument("--image", type=integer)
    run_step(p)
    p = ops.add_parser("report", **plain)
    run_step(p, step=False)
    return parser


def bad_arguments(text):
    return Stop("bad_arguments", "引数の書き方が違います（%s）。使い方は、SKILL.md の「コマンド」を見てください。" % text)


def out_of_range(message):
    return Stop("out_of_range", message)


def check_seconds(value, low, high, what):
    if not low <= value <= high:
        raise out_of_range("--%s %s は、範囲の外です。%sは、%s から %s までで書いてください。"
                           % (what[0], num(value), what[1], num(low), num(high)))


def check_arguments(a):
    """引数の形（F1）と値の範囲（F2、F25、F26）を確かめ、書かなかった値に既定の値を入れる。

    設計書 3.2 の順のとおり、引数の形を先に、すべて確かめてから、値の範囲を確かめる。
    """
    op = a.op
    check_shape(a)
    if getattr(a, "step", None) is not None and not STEP_PATTERN.fullmatch(a.step):
        raise out_of_range("--step「%s」は使えません。行の番号は、半角の英数字と -、. だけで、1 から 16 文字の範囲で"
                           "書いてください。" % show(a.step, 40))
    if op == "start" and not NAME_PATTERN.fullmatch(a.name):
        raise out_of_range("--name「%s」は使えません。実行の名前は、半角の英数字と -、_ だけで、1 から 40 文字の範囲で"
                           "書いてください。" % show(a.name, 40))
    if op == "longpress":
        if a.seconds is None:
            a.seconds = LONGPRESS_DEFAULT
        check_seconds(a.seconds, SECONDS_MIN, LONGPRESS_MAX, ("seconds", "長押しの秒数"))
    elif op == "drag":
        if a.seconds is None:
            a.seconds = DRAG_DEFAULT
        check_seconds(a.seconds, SECONDS_MIN, DRAG_MAX, ("seconds", "ドラッグの秒数"))
    elif op == "type":
        if not 1 <= len(a.text) <= TEXT_MAX:
            raise out_of_range("--text の文字の数（%d 文字）が、範囲の外です。1 から %d 文字までで書いてください。"
                               % (len(a.text), TEXT_MAX))
        for index, ch in enumerate(a.text, 1):
            if not 0x20 <= ord(ch) <= 0x7E:
                shown = "「%s」" % ch if not unicodedata.category(ch).startswith("C") else "U+%04X" % ord(ch)
                raise Stop("not_ascii", "入れられるのは、半角の英数字と記号だけです（%d文字目の%sは入れられません）。"
                                        "HMI には何も送っていません。日本語は、HMI の画面に出るキーボードを"
                                        "タップして入れてください。" % (index, shown))
    elif op == "key":
        if a.name not in KEYS:
            raise Stop("unknown_key", "キーの名前「%s」は使えません。使える名前：Enter、Tab、BackSpace、Escape、"
                                      "Delete、Left、Up、Right、Down、Home、End、F1〜F12。" % show(a.name, 40))
    elif op == "wait":
        check_wait(a)
    elif op == "zoom":
        if a.factor is None:
            a.factor = FACTOR_DEFAULT
        if not FACTOR_MIN <= a.factor <= FACTOR_MAX:
            raise out_of_range("--factor %d は、範囲の外です。倍率は、%d から %d までで書いてください。"
                               % (a.factor, FACTOR_MIN, FACTOR_MAX))
        check_size(a.w, a.h)
    elif op == "color":
        if a.size:
            check_size(*a.size)


def check_shape(a):
    """引数の形（F1）のうち、argparse では確かめられないもの。値の範囲より先に確かめる。"""
    if a.op == "color" and len(a.size) not in (0, 2):
        raise bad_arguments("color の位置の引数は、X Y か、X Y 幅 高さ です")
    if a.op != "wait":
        return
    if a.mode == "time":
        if a.seconds is None:
            raise bad_arguments("wait time には --seconds が要ります")
        for name in ("timeout", "still", "region"):
            if getattr(a, name) is not None:
                raise bad_arguments("wait time では --%s を使えません" % name)
        return
    if a.seconds is not None:
        raise bad_arguments("--seconds は wait time だけで使えます")
    if a.mode == "change" and a.still is not None:
        raise bad_arguments("--still は wait still だけで使えます")


def check_size(w, h):
    if w < 1 or h < 1:
        raise out_of_range("幅 %d、高さ %d は、範囲の外です。幅と高さは、1 以上で書いてください。" % (w, h))


def check_wait(a):
    mode = a.mode
    if mode == "time":
        check_seconds(a.seconds, SECONDS_MIN, WAIT_MAX, ("seconds", "待つ秒数"))
        return
    if a.timeout is None:
        a.timeout = WAIT_DEFAULT
    check_seconds(a.timeout, SECONDS_MIN, WAIT_MAX, ("timeout", "待つ上限の秒数"))
    if mode == "still":
        if a.still is None:
            a.still = STILL_DEFAULT
        check_seconds(a.still, SECONDS_MIN, STILL_MAX, ("still", "変わらない時間の秒数"))
        if a.still > a.timeout:
            raise out_of_range("--still %s が、--timeout %s より長いです。--still は、--timeout 以下の範囲で"
                               "書いてください。" % (num(a.still), num(a.timeout)))
    if a.region is not None:
        check_size(a.region[2], a.region[3])


def log_args(a):
    """記録の行の args（設計書 7.2）。--run と --step は入れない。"""
    op = a.op
    if op == "start":
        return {"name": a.name, "procedure": a.procedure, "procedure_sha256": None}
    if op in ("screenshot", "report"):
        return {}
    if op == "tap":
        return {"x": a.x, "y": a.y}
    if op == "longpress":
        return {"x": a.x, "y": a.y, "seconds": num(a.seconds)}
    if op == "drag":
        return {"x1": a.x1, "y1": a.y1, "x2": a.x2, "y2": a.y2, "seconds": num(a.seconds)}
    if op == "type":
        return {"text": a.text}
    if op == "key":
        return {"name": a.name}
    if op == "wait":
        return {"mode": a.mode, "timeout": num(a.timeout) if a.timeout is not None else None,
                "still": num(a.still) if a.still is not None else None,
                "seconds": num(a.seconds) if a.seconds is not None else None,
                "region": list(a.region) if a.region is not None else None}
    if op == "zoom":
        return {"x": a.x, "y": a.y, "w": a.w, "h": a.h, "factor": a.factor, "image": a.image}
    if op == "color":
        w, h = (a.size[0], a.size[1]) if a.size else (None, None)
        return {"x": a.x, "y": a.y, "w": w, "h": h, "image": a.image}
    return {}


# ---- 設定ファイル（設計書 3.3） ----

def config_path():
    return os.path.join(os.getcwd(), CONFIG_DIR, CONFIG_NAME)


def config_invalid(where, fix):
    return Stop("config_invalid", "設定ファイル %s の書き方が違います（%s：%s）。" % (CONFIG_TEXT, where, fix))


class Pairs(dict):
    """JSON のオブジェクト。同じ項目が2つあれば、最初のものの名前を twice に入れる。"""
    twice = None


def unique_pairs(pairs):
    """JSON の読み方に渡す関数。同じ項目に印を付ける。誤りにするのは、読み終えてから（場所が分かるため）。"""
    out = Pairs()
    for key, value in pairs:
        if key in out and out.twice is None:
            out.twice = key
        out[key] = value
    return out


def no_twice(obj, where):
    """obj に同じ項目が2つあれば、F4 にする。message に、targets.pump-hmi.port のような場所を書く（設計書 3.3）。

    where は obj の場所（いちばん外なら空）。設定ファイルのオブジェクトは3段だけで、それより深い所は、型の誤りになる。
    """
    if obj.twice is not None:
        raise config_invalid((where + "." if where else "") + show(obj.twice, 40),
                             "同じ項目が2つあります。1つにしてください")


def is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def read_config():
    """設定ファイルを読み、確かめて、{名前: 接続先} を書いた順に返す（F3、F4）。"""
    path = config_path()
    try:
        with open(path, "rb") as f:
            data = f.read()
    except (FileNotFoundError, NotADirectoryError):
        raise Stop("config_missing", "設定ファイル %s がありません。作業フォルダに作ってください。書き方は、README の"
                                     "「設定ファイル」にあります。" % CONFIG_TEXT)
    except OSError as e:
        raise config_invalid("ファイル", "読めませんでした（%s）" % show(e, 200))
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise config_invalid("ファイル", "UTF-8 で書いてください")
    try:
        config = json.loads(text, object_pairs_hook=unique_pairs)
    except json.JSONDecodeError as e:
        raise config_invalid("%d 行、%d 列" % (e.lineno, e.colno), "JSON の書き方が違います（%s）" % show(e.msg, 80))
    if not isinstance(config, dict):
        raise config_invalid("いちばん外", "{\"targets\": {...}} の形のオブジェクトにしてください")
    no_twice(config, "")
    for key in config:
        if key != "targets":
            raise config_invalid(show(key, 40), "知らない項目です。いちばん外に書ける項目は targets だけです")
    targets = config.get("targets")
    if not isinstance(targets, dict) or not targets:
        raise config_invalid("targets", "接続先を1つ以上書いたオブジェクトにしてください")
    no_twice(targets, "targets")
    checked = {}
    for name, target in targets.items():
        where = "targets.%s" % show(name, 40)
        if not NAME_PATTERN.fullmatch(name):
            raise config_invalid(where, "接続先の名前は、半角の英数字と -、_ だけで、1 から 40 文字にしてください")
        if not isinstance(target, dict):
            raise config_invalid(where, "host などを書いたオブジェクトにしてください")
        no_twice(target, where)
        for key in target:
            if key not in ("host", "port", "password", "password_env", "press_ms"):
                raise config_invalid("%s.%s" % (where, show(key, 40)),
                                     "知らない項目です。書ける項目は host、port、password、password_env、press_ms です")
        host = target.get("host")
        if not isinstance(host, str) or not 1 <= len(host) <= 253 or re.search(r"\s", host):
            raise config_invalid(where + ".host", "IP アドレスか名前を、空白のない 1 から 253 文字で書いてください")
        port = target.get("port", DEFAULT_PORT)
        if not is_int(port) or not 1 <= port <= 65535:
            raise config_invalid(where + ".port", "1 から 65535 までの整数にしてください")
        press_ms = target.get("press_ms", DEFAULT_PRESS_MS)
        if not is_int(press_ms) or not 10 <= press_ms <= 1000:
            raise config_invalid(where + ".press_ms", "10 から 1000 までの整数（ミリ秒）にしてください")
        if "password" in target and "password_env" in target:
            raise config_invalid(where, "password と password_env は、どちらか1つだけを書いてください")
        entry = {"host": host, "port": port, "press_ms": press_ms}
        if "password" in target:
            password = target["password"]
            if isinstance(password, str):
                # 設定ファイルから読んだパスワードは、どの接続先のものでも、どの操作でも覚える（設計書 3.6）
                keep_secret(password)
            if not isinstance(password, str) or not 1 <= len(password) <= 64 or \
                    any(not 0x20 <= ord(ch) <= 0x7E for ch in password):
                raise config_invalid(where + ".password", "半角の英数字と記号だけで、1 から 64 文字にしてください")
            entry["password"] = password
        if "password_env" in target:
            variable = target["password_env"]
            if not isinstance(variable, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", variable):
                raise config_invalid(where + ".password_env", "環境変数の名前（半角の英数字と _。数字で始めない）にしてください")
            entry["password_env"] = variable
        checked[name] = entry
    return checked


def find_target(targets, name):
    if name not in targets:
        raise Stop("unknown_target", "接続先「%s」は、設定ファイルにありません。設定ファイルにある接続先：%s。"
                   % (show(name, 40), "、".join(targets)))
    return targets[name]


def target_password(name, target):
    """接続先のパスワードを返す。なければ None。環境変数がない、空、決まりに合わないなら F6（設計書 3.3）。

    読んだパスワードは、HMI が認証を求めなくても、keep_secret で覚える（設計書 3.6）。
    """
    if "password" in target:
        return keep_secret(target["password"])
    if "password_env" in target:
        variable = target["password_env"]
        value = keep_secret(os.environ.get(variable))
        if not value:
            raise Stop("password_env_missing", "接続先「%s」のパスワードを入れる環境変数 %s が%s。CLI を起動する前に、"
                                               "その環境変数に、パスワード（半角の英数字と記号だけで、1 から 64 文字）を"
                                               "設定してください。"
                       % (name, variable, "空です" if value == "" else "ありません"))
        if len(value) > 64 or any(not 0x20 <= ord(ch) <= 0x7E for ch in value):
            # 設定ファイルの password と同じ決まり（設計書 3.3）。値は、長さも中身も見せない
            raise Stop("password_env_missing", "接続先「%s」のパスワードを入れる環境変数 %s の値が使えません。"
                                               "パスワードは、半角の英数字と記号だけで、1 から 64 文字にしてください。"
                                               "直したら、CLI を起動し直してください。" % (name, variable))
        return value
    return None


def password_bytes(password):
    if isinstance(password, bytes):
        return password
    try:
        return password.encode("utf-8", "surrogateescape")
    except UnicodeError:
        return password.encode("utf-8", "replace")


# ---- VNC の認証の答え（DES。設計書 4.1） ----

DES_IP = (58, 50, 42, 34, 26, 18, 10, 2, 60, 52, 44, 36, 28, 20, 12, 4, 62, 54, 46, 38, 30, 22, 14, 6,
          64, 56, 48, 40, 32, 24, 16, 8, 57, 49, 41, 33, 25, 17, 9, 1, 59, 51, 43, 35, 27, 19, 11, 3,
          61, 53, 45, 37, 29, 21, 13, 5, 63, 55, 47, 39, 31, 23, 15, 7)
DES_FP = (40, 8, 48, 16, 56, 24, 64, 32, 39, 7, 47, 15, 55, 23, 63, 31, 38, 6, 46, 14, 54, 22, 62, 30,
          37, 5, 45, 13, 53, 21, 61, 29, 36, 4, 44, 12, 52, 20, 60, 28, 35, 3, 43, 11, 51, 19, 59, 27,
          34, 2, 42, 10, 50, 18, 58, 26, 33, 1, 41, 9, 49, 17, 57, 25)
DES_E = (32, 1, 2, 3, 4, 5, 4, 5, 6, 7, 8, 9, 8, 9, 10, 11, 12, 13, 12, 13, 14, 15, 16, 17,
         16, 17, 18, 19, 20, 21, 20, 21, 22, 23, 24, 25, 24, 25, 26, 27, 28, 29, 28, 29, 30, 31, 32, 1)
DES_P = (16, 7, 20, 21, 29, 12, 28, 17, 1, 15, 23, 26, 5, 18, 31, 10,
         2, 8, 24, 14, 32, 27, 3, 9, 19, 13, 30, 6, 22, 11, 4, 25)
DES_PC1 = (57, 49, 41, 33, 25, 17, 9, 1, 58, 50, 42, 34, 26, 18, 10, 2, 59, 51, 43, 35, 27,
           19, 11, 3, 60, 52, 44, 36, 63, 55, 47, 39, 31, 23, 15, 7, 62, 54, 46, 38, 30, 22,
           14, 6, 61, 53, 45, 37, 29, 21, 13, 5, 28, 20, 12, 4)
DES_PC2 = (14, 17, 11, 24, 1, 5, 3, 28, 15, 6, 21, 10, 23, 19, 12, 4, 26, 8, 16, 7, 27, 20, 13, 2,
           41, 52, 31, 37, 47, 55, 30, 40, 51, 45, 33, 48, 44, 49, 39, 56, 34, 53, 46, 42, 50, 36, 29, 32)
DES_SHIFTS = (1, 1, 2, 2, 2, 2, 2, 2, 1, 2, 2, 2, 2, 2, 2, 1)
DES_SBOX = (
    (14, 4, 13, 1, 2, 15, 11, 8, 3, 10, 6, 12, 5, 9, 0, 7, 0, 15, 7, 4, 14, 2, 13, 1, 10, 6, 12, 11, 9, 5, 3, 8,
     4, 1, 14, 8, 13, 6, 2, 11, 15, 12, 9, 7, 3, 10, 5, 0, 15, 12, 8, 2, 4, 9, 1, 7, 5, 11, 3, 14, 10, 0, 6, 13),
    (15, 1, 8, 14, 6, 11, 3, 4, 9, 7, 2, 13, 12, 0, 5, 10, 3, 13, 4, 7, 15, 2, 8, 14, 12, 0, 1, 10, 6, 9, 11, 5,
     0, 14, 7, 11, 10, 4, 13, 1, 5, 8, 12, 6, 9, 3, 2, 15, 13, 8, 10, 1, 3, 15, 4, 2, 11, 6, 7, 12, 0, 5, 14, 9),
    (10, 0, 9, 14, 6, 3, 15, 5, 1, 13, 12, 7, 11, 4, 2, 8, 13, 7, 0, 9, 3, 4, 6, 10, 2, 8, 5, 14, 12, 11, 15, 1,
     13, 6, 4, 9, 8, 15, 3, 0, 11, 1, 2, 12, 5, 10, 14, 7, 1, 10, 13, 0, 6, 9, 8, 7, 4, 15, 14, 3, 11, 5, 2, 12),
    (7, 13, 14, 3, 0, 6, 9, 10, 1, 2, 8, 5, 11, 12, 4, 15, 13, 8, 11, 5, 6, 15, 0, 3, 4, 7, 2, 12, 1, 10, 14, 9,
     10, 6, 9, 0, 12, 11, 7, 13, 15, 1, 3, 14, 5, 2, 8, 4, 3, 15, 0, 6, 10, 1, 13, 8, 9, 4, 5, 11, 12, 7, 2, 14),
    (2, 12, 4, 1, 7, 10, 11, 6, 8, 5, 3, 15, 13, 0, 14, 9, 14, 11, 2, 12, 4, 7, 13, 1, 5, 0, 15, 10, 3, 9, 8, 6,
     4, 2, 1, 11, 10, 13, 7, 8, 15, 9, 12, 5, 6, 3, 0, 14, 11, 8, 12, 7, 1, 14, 2, 13, 6, 15, 0, 9, 10, 4, 5, 3),
    (12, 1, 10, 15, 9, 2, 6, 8, 0, 13, 3, 4, 14, 7, 5, 11, 10, 15, 4, 2, 7, 12, 9, 5, 6, 1, 13, 14, 0, 11, 3, 8,
     9, 14, 15, 5, 2, 8, 12, 3, 7, 0, 4, 10, 1, 13, 11, 6, 4, 3, 2, 12, 9, 5, 15, 10, 11, 14, 1, 7, 6, 0, 8, 13),
    (4, 11, 2, 14, 15, 0, 8, 13, 3, 12, 9, 7, 5, 10, 6, 1, 13, 0, 11, 7, 4, 9, 1, 10, 14, 3, 5, 12, 2, 15, 8, 6,
     1, 4, 11, 13, 12, 3, 7, 14, 10, 15, 6, 8, 0, 5, 9, 2, 6, 11, 13, 8, 1, 4, 10, 7, 9, 5, 0, 15, 14, 2, 3, 12),
    (13, 2, 8, 4, 6, 15, 11, 1, 10, 9, 3, 14, 5, 0, 12, 7, 1, 15, 13, 8, 10, 3, 7, 4, 12, 5, 6, 11, 0, 14, 9, 2,
     7, 11, 4, 1, 9, 12, 14, 2, 0, 6, 10, 13, 15, 3, 5, 8, 2, 1, 14, 7, 4, 10, 8, 13, 15, 12, 9, 0, 3, 5, 6, 11),
)


def des_permute(value, table, width):
    """width ビットの value を、表（1 から数えたビットの位置。先頭が最上位）のとおりに並べ替える。"""
    out = 0
    for position in table:
        out = (out << 1) | ((value >> (width - position)) & 1)
    return out


def des_encrypt(key, block):
    """8 バイトの鍵で、8 バイトを DES（ECB）で暗号にする。"""
    k = des_permute(int.from_bytes(key, "big"), DES_PC1, 64)
    c, d = k >> 28, k & 0xFFFFFFF
    subkeys = []
    for shift in DES_SHIFTS:
        c = ((c << shift) | (c >> (28 - shift))) & 0xFFFFFFF
        d = ((d << shift) | (d >> (28 - shift))) & 0xFFFFFFF
        subkeys.append(des_permute((c << 28) | d, DES_PC2, 56))
    b = des_permute(int.from_bytes(block, "big"), DES_IP, 64)
    left, right = b >> 32, b & 0xFFFFFFFF
    for subkey in subkeys:
        x = des_permute(right, DES_E, 32) ^ subkey
        s = 0
        for i in range(8):
            six = (x >> (42 - 6 * i)) & 0x3F
            s = (s << 4) | DES_SBOX[i][(((six >> 4) & 2) | (six & 1)) * 16 + ((six >> 1) & 0xF)]
        left, right = right, left ^ des_permute(s, DES_P, 32)
    return des_permute((right << 32) | left, DES_FP, 64).to_bytes(8, "big")


def vnc_response(password, challenge):
    """VNC パスワードの認証の答え（16 バイト）。

    鍵は、パスワードのバイトの先頭 8 バイト（足りなければ NUL で埋める）の、各バイトのビットを逆に並べたもの。
    問いの前の 8 バイトと後ろの 8 バイトを、それぞれ DES で暗号にする（RFC 6143 の正誤表 4951）。
    """
    raw = password_bytes(password)[:8].ljust(8, b"\x00")
    key = bytes(int("{:08b}".format(b)[::-1], 2) for b in raw)
    challenge = bytes(challenge)
    return des_encrypt(key, challenge[:8]) + des_encrypt(key, challenge[8:16])


# ---- 通信（設計書 4章） ----

def disconnected(st):
    """HMI が接続を切った。最初の画面を受け取る前なら F14、後なら F32。"""
    if st["first_done"]:
        return Stop("connection_lost", "操作の途中で、HMI との接続が切れました。画面を撮り直して、HMI の状態を"
                                       "確かめてください。")
    return Stop("closed", "HMI が、つないでいる途中で接続を切りました。理由の知らせはありません。1台しかつなげない HMI"
                          " では、ほかの VNC ビューアーがつながっていると、こうなります。ほかの接続を切ってから、"
                          "もう一度試してください。")


def time_limit():
    return Stop("time_limit", "1回の呼び出しの上限（%s 秒）に達したので、止めました。" % num(TIME_LIMIT))


def no_response():
    return Stop("no_response", "HMI が、%s 秒、返事をしませんでした。HMI が動いているかを確かめてください。"
                % num(READ_TIMEOUT))


def protocol_error(detail):
    return Stop("protocol_error", "HMI から、決まりに合わないデータが来たので、接続を切りました（%s）。" % detail)


def fill(st, until=None):
    """HMI から受け取ったバイトを、受け取りの buf に足す。

    until が None なら、READ_TIMEOUT まで待つ。来なければ F22（NET_LIMIT が先なら F28）。
    until があれば、その時刻まで待ち、来なければ False を返す（誤りではない）。
    1回の受け取りは、SLICE（0.1 秒）までしか待たず、そのたびに、外から止められていないかを見る（設計書 3.9）。
    """
    sock = st["sock"]
    begun = time.monotonic()
    limit = net_end()
    by_limit = until is None and limit <= begun + READ_TIMEOUT  # NET_LIMIT が先に来るか
    end = until if until is not None else min(begun + READ_TIMEOUT, limit)
    while True:
        stop_if_asked()
        left = end - time.monotonic()
        if left <= 0:
            if until is not None:
                return False
            raise time_limit() if by_limit else no_response()
        sock.settimeout(min(left, SLICE))
        try:
            chunk = sock.recv(CHUNK)
        except socket.timeout:
            continue  # 上で時刻を見直す
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            raise disconnected(st)
        if not chunk:
            raise disconnected(st)
        st["buf"] += chunk
        return True


def read(st, n):
    """HMI から n バイトを受け取る。知らせの途中なので、READ_TIMEOUT で F22 にする。"""
    buf = st["buf"]
    while len(buf) < n:
        fill(st)
    data = bytes(buf[:n])
    del buf[:n]
    return data


def discard(st, n):
    """HMI から n バイトを受け取って捨てる。"""
    while n > 0:
        part = min(n, CHUNK)
        read(st, part)
        n -= part


def next_kind(st, until=None):
    """次の知らせの種類（1 バイト）を受け取る。until までに来なければ None。"""
    buf = st["buf"]
    if not buf:
        if not fill(st, until):
            return None
    kind = buf[0]
    del buf[:1]
    return kind


def send(st, data, check=True):
    """HMI に送る。check なら、外から止められていたとき、送らずに KeyboardInterrupt を出す（設計書 3.9）。

    入力の知らせ（pointer、key_event）は、状態を変える前に確かめるので、check=False で送る。
    """
    if check:
        stop_if_asked()
    sock = st["sock"]
    sock.settimeout(max(0.1, min(READ_TIMEOUT, net_end() - time.monotonic())))
    try:
        sock.sendall(data)
    except socket.timeout:
        raise no_response()
    except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
        raise disconnected(st)


def connect(target):
    """接続先に TCP でつなぐ（設計書 4.1）。"""
    host, port = target["host"], target["port"]
    where = "%s:%d" % (host, port)
    check = ("IP アドレスか名前、ネットワーク（ケーブル、設定）、HMI の電源を確かめてください。")
    try:
        sock = socket.create_connection((host, port), timeout=CONNECT_TIMEOUT)
    except ConnectionRefusedError:
        raise Stop("connect_refused", "HMI（%s）につながりませんでした。接続を断られました。ポートの番号と、HMI の"
                                      " VNC サーバーの機能が有効かを確かめてください。" % where)
    except socket.gaierror:
        raise Stop("connect_failed", "HMI の名前「%s」から、IP アドレスが分かりませんでした。設定ファイルの host の"
                                     " IP アドレスか名前と、ネットワークの設定を確かめてください。" % show(host, 80))
    except socket.timeout:
        raise Stop("connect_failed", "HMI（%s）に、%s 秒でつながりませんでした。%s"
                   % (where, num(CONNECT_TIMEOUT), check))
    except OSError as e:
        numbers = {e.errno, getattr(e, "winerror", None)}
        if errno.ECONNREFUSED in numbers or 10061 in numbers:
            raise Stop("connect_refused", "HMI（%s）につながりませんでした。接続を断られました。ポートの番号と、HMI の"
                                          " VNC サーバーの機能が有効かを確かめてください。" % where)
        if numbers & BLOCKED_ERRNOS:
            raise Stop("network_blocked", "HMI（%s）へのネットワークに出られませんでした。CLI のサンドボックスが、VNC"
                                          " の通信を止めているかもしれません（README の「サンドボックス」）。HMI"
                                          " までのネットワークも確かめてください。" % where)
        raise Stop("connect_failed", "HMI（%s）につながりませんでした（%s）。%s" % (where, show(e, 200), check))
    # ここから、close で切り終えるまで、止める知らせでは、その場で止まらない（設計書 3.9）
    calm_begin()
    st = {"sock": sock, "buf": bytearray(), "first_done": False, "pressed": False, "pos": (0, 0), "key": None,
          "rects": 0, "painted": 0, "asked": None, "due": None}
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    return st


# 上限を超えたデータか、決まりに合わないデータが来たときの失敗。このあとは、HMI から読まない（設計書 4.2）
LIMIT_ERRORS = ("screen_too_large", "unsupported_pixel_format", "protocol_error", "unknown_message")


def release(st, sock):
    """押したままのボタンとキーを離す（設計書 4.5）。離す知らせを送ったかを返す。

    送れなかったときは、先へ進み、そのことを CALL に残す（F35 の文で使う）。
    """
    released = False
    try:
        sock.settimeout(1.0)
    except OSError:
        pass
    if st.get("pressed"):
        x, y = st["pos"]
        st["pressed"] = False
        released = True
        try:
            sock.sendall(struct.pack(">BBHH", 5, 0, x, y))
        except OSError:
            CALL["release_failed"] = True
    if st.get("key") is not None:
        key, st["key"] = st["key"], None
        released = True
        try:
            sock.sendall(struct.pack(">BBxxI", 4, 0, key))
        except OSError:
            CALL["release_failed"] = True
    return released


def close(st):
    """押したままなら離してから、接続を切る（設計書 4.1、4.5）。

    connect で入った calm（設計書 3.9）は、切り終えてから出る。その間に止める知らせを受けていたら、
    切り終えたあとで KeyboardInterrupt を出す。
    """
    sock = st.get("sock")
    if sock is None:
        return
    st["sock"] = None
    try:
        released = release(st, sock)
        in_flight = sys.exc_info()[1]
        limit_hit = isinstance(in_flight, Stop) and in_flight.error in LIMIT_ERRORS
        try:
            sock.shutdown(socket.SHUT_WR)
            if limit_hit and not released:
                # 上限を超えたデータのあとは、残りを読まずに切る（設計書 4.2）
                return
            # 送ったもの（離す入力など）を HMI が読み終えてから切れるよう、こちらの送信を閉じ、
            # HMI が切るのを少しだけ（0.5 秒まで）待つ。届いたものは読み捨てる
            end = time.monotonic() + 0.5
            while True:
                left = end - time.monotonic()
                if left <= 0:
                    break
                sock.settimeout(left)
                if not sock.recv(CHUNK):
                    break
        except OSError:
            pass
    finally:
        try:
            sock.close()
        except OSError:
            pass
        calm_end()


def read_reason(st):
    """理由の文（U32 の長さと文字）を受け取り、制御文字を除いて切る（設計書 4.2）。"""
    (length,) = struct.unpack(">I", read(st, 4))
    if length > STRING_LIMIT:
        raise protocol_error("理由の文の長さ %d バイトが、上限の %d バイトを超えています" % (length, STRING_LIMIT))
    return clean(read(st, length).decode("utf-8", "replace"), REASON_CHARS)


def refused(reason):
    return Stop("refused", "HMI が接続を断りました。HMI が送った理由：「%s」。理由を読んで、ほかの VNC ビューアーが"
                           "つながっていないか、パスワードを何回も間違えて締め出されていないかを確かめてください。"
                % reason, reason=reason)


def unsupported_security(offered):
    return Stop("unsupported_security", "HMI が出した認証の方式（%s）に、対応していません。対応しているのは、VNC "
                                        "パスワード（2）と、認証なし（1）です。HMI の設定を確かめてください。"
                % ("、".join(str(n) for n in offered) if offered else "なし"), offered=offered)


def password_required(name):
    return Stop("password_required", "HMI がパスワードを求めました。設定ファイルの接続先「%s」に、password か "
                                     "password_env を書いてください。" % name)


def handshake(st, name, password):
    """版、認証、ClientInit、ServerInit（設計書 4.1）。"""
    try:
        head = read(st, 12)
    except Stop as stop:
        if stop.error == "closed" and st["buf"]:
            raise Stop("not_vnc", "相手が、VNC サーバーとして返事をしませんでした。ポートの番号を確かめてください。")
        raise
    match = re.fullmatch(rb"RFB (\d{3})\.(\d{3})\n", head)
    if not match:
        raise Stop("not_vnc", "相手が、VNC サーバーとして返事をしませんでした。ポートの番号を確かめてください。")
    number = (int(match.group(1)), int(match.group(2)))
    version = "3.8" if number >= (3, 8) else "3.7" if number == (3, 7) else "3.3"
    send(st, b"RFB 003.%03d\n" % int(version[2]))
    if version == "3.3":
        (kind,) = struct.unpack(">I", read(st, 4))
        if kind == 0:
            raise refused(read_reason(st))
        offered = [kind]
        if kind == 2 and password is None:
            raise password_required(name)
        if kind not in (1, 2):
            raise unsupported_security(offered)
        security = kind
    else:
        count = read(st, 1)[0]
        if count == 0:
            raise refused(read_reason(st))
        offered = list(read(st, count))
        if password is not None:
            security = 2 if 2 in offered else 1 if 1 in offered else None
        else:
            security = 1 if 1 in offered else None
            if security is None and 2 in offered:
                raise password_required(name)
        if security is None:
            raise unsupported_security(offered)
        send(st, bytes([security]))
    if security == 2:
        challenge = read(st, 16)
        send(st, vnc_response(password, challenge))
    if version == "3.8" or security == 2:
        (status,) = struct.unpack(">I", read(st, 4))
        if status != 0:
            reason = None
            if version == "3.8":
                try:
                    reason = read_reason(st)
                except Stop as stop:
                    if stop.error not in ("closed", "no_response"):
                        raise
            extra = {} if reason is None else {"reason": reason}
            told = "" if reason is None else "（HMI が送った理由：「%s」）" % reason
            raise Stop("auth_failed", "認証に失敗しました%s。やり直していません。何回か失敗すると、しばらくつなげなく"
                                      "なる HMI があるためです。VNC のパスワードは、最初の8文字しか使われません。設定の"
                                      "パスワードを確かめてください。" % told, **extra)
    send(st, b"\x01")  # ClientInit：共有する
    init = read(st, 24)
    width, height = struct.unpack(">HH", init[:4])
    pf = parse_pixel_format(init[4:20])
    (name_length,) = struct.unpack(">I", init[20:24])
    if width == 0 or height == 0:
        raise protocol_error("画面の大きさ %d×%d に 0 があります" % (width, height))
    if name_length > STRING_LIMIT:
        raise protocol_error("名前の長さ %d バイトが、上限の %d バイトを超えています" % (name_length, STRING_LIMIT))
    hmi_name = clean(read(st, name_length).decode("utf-8", "replace"), NAME_CHARS)
    if not any(width <= w and height <= h for w, h in SCREEN_MAX):
        raise Stop("screen_too_large", "HMI の画面（%d×%d）が、扱える大きさ（1920×1080。縦長の画面では 1080×1920）を"
                                       "超えています。" % (width, height), size=[width, height])
    check_pixel_format(pf)
    st.update(version=version, server_version=head[:11].decode("ascii"), offered=offered, security=security,
              W=width, H=height, server_pf=pf, pf=pf, name=hmi_name)


def parse_pixel_format(data):
    bits, depth, big, true, rmax, gmax, bmax, rshift, gshift, bshift = struct.unpack(">BBBBHHHBBB3x", data)
    return {"bits": bits, "depth": depth, "big_endian": big != 0, "true_colour": true != 0,
            "max": [rmax, gmax, bmax], "shift": [rshift, gshift, bshift]}


def check_pixel_format(pf):
    """8、16、32 ビットで、トゥルーカラーなら、各色の最大値とシフト量が画素の中に収まること（設計書 4.3）。"""
    bits = pf["bits"]
    if bits not in (8, 16, 32):
        raise Stop("unsupported_pixel_format", "HMI が送る画素の形式（%d ビット）を読めません。" % bits)
    if pf["true_colour"]:
        for colour, maximum, shift in zip(("赤", "緑", "青"), pf["max"], pf["shift"]):
            if maximum < 1 or shift + maximum.bit_length() > bits:
                raise Stop("unsupported_pixel_format", "HMI が送る画素の形式（%d ビット、%sの最大値 %d、シフト量 %d）を"
                                                       "読めません。" % (bits, colour, maximum, shift))


def setup(st):
    """画素の形式（カラーマップのときだけ）と、送り方（CopyRect と Raw）を伝え、画面のバッファを作る。"""
    if not st["server_pf"]["true_colour"]:
        send(st, b"\x00\x00\x00\x00" + struct.pack(">BBBBHHHBBB3x", 32, 24, 0, 1, 255, 255, 255, 16, 8, 0))
        st["pf"] = dict(PF32, max=list(PF32["max"]), shift=list(PF32["shift"]))
    send(st, struct.pack(">BxHii", 2, 2, 1, 0))
    st["bpp"] = st["pf"]["bits"] // 8
    st["fb"] = bytearray(st["W"] * st["H"] * st["bpp"])
    st["covered"] = bytearray(st["W"] * st["H"])


def request(st, incremental, x=0, y=0, w=None, h=None):
    """画面の要求（FramebufferUpdateRequest）を送る。"""
    w = st["W"] if w is None else w
    h = st["H"] if h is None else h
    send(st, struct.pack(">BBHHHH", 3, 1 if incremental else 0, x, y, w, h))


def ask_changes(st):
    """画面全体の、変わった所を求める要求を送り、送った時刻を覚える（設計書 4.6）。出しておく要求は、いつも1つだけ。"""
    request(st, True)
    st["asked"] = time.monotonic()
    st["due"] = None


def next_request(st, dirty):
    """FramebufferUpdate を読み終えたあと、次の要求を送る（設計書 4.6、4.7）。

    バッファの画素が変わったなら（dirty）、すぐに送る。1つも変わらなかったなら（四角形が 0 のときも）、
    前の要求から REQUEST_GAP たつまで送らない（その時刻を due に覚え、paced で送る）。
    変わらない画面にすぐ答える HMI に、要求を休みなく送り続けないためである。
    """
    if dirty:
        ask_changes(st)
    else:
        st["due"] = st["asked"] + REQUEST_GAP


def paced(st, until):
    """次の知らせを待つ時刻を返す。送るのを待っている要求があり、その時刻になっていれば、ここで送る（設計書 4.6）。

    待っている要求があれば、その時刻までしか待たない。REQUEST_GAP の待ちのたびに、ここと、受け取りの待ち（fill）で、
    外から止められていないか（設計書 3.9）を見る。受け取ったバイトがバッファに残っていて、fill を通らないときも
    止まれるよう、ここでも見る。その段を終える時刻（NET_LIMIT を含む）は、呼び出し元が until に入れ、送る前に見ている。
    """
    due = st["due"]
    if due is None:
        return until
    stop_if_asked()
    if time.monotonic() >= due:
        ask_changes(st)
        return until
    return min(until, due)


def region_differs(st, x, y, w, h, region, new_segment):
    """四角形 (x, y, w, h) の新しい画素が、見る範囲の中で、今の画面のバッファと違うか。"""
    rx0, ry0, rx1, ry1 = region
    x0, x1 = max(x, rx0), min(x + w, rx1)
    y0, y1 = max(y, ry0), min(y + h, ry1)
    if x0 >= x1 or y0 >= y1:
        return False
    fb, width, bpp = st["fb"], st["W"], st["bpp"]
    for yy in range(y0, y1):
        old = fb[(yy * width + x0) * bpp:(yy * width + x1) * bpp]
        if old != new_segment(yy - y, x0 - x, x1 - x):
            return True
    return False


def compare_rect(st, x, y, w, h, region, new_segment, seen):
    """四角形の新しい画素を、書く前に、今の画面のバッファと比べる（設計書 4.6、4.7）。

    seen は、それまでの四角形の (見る範囲の画素が変わったか, バッファの画素が変わったか)。この四角形も入れた値を返す。
    """
    in_region, anywhere = seen
    if in_region:
        return seen
    whole = (0, 0, st["W"], st["H"])
    if not anywhere:
        anywhere = region_differs(st, x, y, w, h, whole, new_segment)
        if not anywhere:
            return seen
    in_region = anywhere if region == whole else region_differs(st, x, y, w, h, region, new_segment)
    return in_region, anywhere


def read_update(st, region):
    """FramebufferUpdate を読み、画面のバッファに書く。

    (見る範囲の画素が変わったか, バッファの画素が1つでも変わったか) を返す。region が None なら比べない。
    """
    (count,) = struct.unpack(">xH", read(st, 3))
    if count > RECT_LIMIT:
        raise protocol_error("四角形の数 %d が、上限の %d を超えています" % (count, RECT_LIMIT))
    width, height, bpp = st["W"], st["H"], st["bpp"]
    fb, covered = st["fb"], st["covered"]
    seen = (False, False)
    area = heights = 0
    for _ in range(count):
        # 四角形の頭ごとに、外から止められていないか（設計書 3.9）と、NET_LIMIT（3.7。知らせの途中なので F28）を見る。
        # 受け取ったバイトがバッファにあるうちは fill を通らないので、ここで見ないと、1つの知らせを読み終えるまで止まらない
        stop_if_asked()
        if time.monotonic() >= net_end():
            raise time_limit()
        x, y, w, h, encoding = struct.unpack(">HHHHi", read(st, 12))
        if x + w > width or y + h > height:
            raise protocol_error("四角形 (%d, %d, %d, %d) が、画面からはみ出しています" % (x, y, w, h))
        # 面積の合計は、四角形の頭を読むたびに足して確かめる。CopyRect は、16 バイトで画面全体を写させられる（設計書 4.2）
        area += w * h
        if area > AREA_TIMES * width * height:
            raise protocol_error("1つの知らせの四角形の面積の合計が、画面の面積の %d 倍を超えています" % AREA_TIMES)
        if w == 0 or h == 0:
            # 画素のない四角形。数には入れるが、高さの合計には数えない（設計書 4.2）。Raw はデータがない。CopyRect は
            # 元の位置だけを読んで確かめる。画面は変わらないので、行ごとに比べたり書いたりしない（幅 0、高さ 1080 の
            # 四角形で、行の数だけ空回りしないため）
            if encoding == 1:
                sx, sy = struct.unpack(">HH", read(st, 4))
                if sx + w > width or sy + h > height:
                    raise protocol_error("CopyRect の元 (%d, %d, %d, %d) が、画面の外です" % (sx, sy, w, h))
            elif encoding != 0:
                raise protocol_error("四角形の送り方 %d は、頼んでいません（読めるのは Raw と CopyRect だけです）" % encoding)
            st["rects"] += 1
            continue
        # 高さの合計も、四角形の頭を読むたびに足して確かめる。四角形は1行ずつ処理するので、面積の上限の中でも、
        # 幅 1 で高さ H の四角形をたくさん送られると、行の数だけ時間がかかる（設計書 4.2）
        heights += h
        if heights > HEIGHT_TIMES * height:
            raise protocol_error("1つの知らせの四角形の高さの合計が、画面の高さの %d 倍を超えています" % HEIGHT_TIMES)
        row = w * bpp
        ones = b"\x01" * w
        if encoding == 0:
            data = memoryview(read(st, row * h))
            if region is not None:
                seen = compare_rect(st, x, y, w, h, region,
                                    lambda r, a, b: data[r * row + a * bpp:r * row + b * bpp], seen)
            for r in range(h):
                start = ((y + r) * width + x) * bpp
                fb[start:start + row] = data[r * row:(r + 1) * row]
                covered[(y + r) * width + x:(y + r) * width + x + w] = ones
        elif encoding == 1:
            sx, sy = struct.unpack(">HH", read(st, 4))
            if sx + w > width or sy + h > height:
                raise protocol_error("CopyRect の元 (%d, %d, %d, %d) が、画面の外です" % (sx, sy, w, h))
            rows = [bytes(fb[((sy + r) * width + sx) * bpp:((sy + r) * width + sx) * bpp + row]) for r in range(h)]
            marks = [bytes(covered[(sy + r) * width + sx:(sy + r) * width + sx + w]) for r in range(h)]
            if region is not None:
                seen = compare_rect(st, x, y, w, h, region, lambda r, a, b: rows[r][a * bpp:b * bpp], seen)
            for r in range(h):
                start = ((y + r) * width + x) * bpp
                fb[start:start + row] = rows[r]
                covered[(y + r) * width + x:(y + r) * width + x + w] = marks[r]
        else:
            raise protocol_error("四角形の送り方 %d は、頼んでいません（読めるのは Raw と CopyRect だけです）" % encoding)
        st["rects"] += 1
        st["painted"] += 1  # 画素と印を書いた四角形の数（first_frame が、印を数え直すかを決める）
    return seen


def handle_message(st, kind, region):
    """HMI の知らせを1つ読み、扱う（設計書 4.2）。

    (見る範囲の画素が変わったか, バッファの画素が1つでも変わったか) を返す。FramebufferUpdate のほかは、どちらも偽。
    """
    if kind == 0:
        return read_update(st, region)
    if kind == 1:
        first, count = struct.unpack(">xHH", read(st, 5))
        if first + count > COLOUR_MAP_LIMIT:
            raise protocol_error("カラーマップの番号 %d + 色の数 %d が、上限の %d を超えています"
                                 % (first, count, COLOUR_MAP_LIMIT))
        discard(st, count * 6)
        return False, False
    if kind == 2:
        return False, False  # Bell：何もしない
    if kind == 3:
        (length,) = struct.unpack(">3xI", read(st, 7))
        if length > CUT_TEXT_LIMIT:
            raise protocol_error("クリップボードの文字の長さ %d バイトが、上限の %d バイトを超えています"
                                 % (length, CUT_TEXT_LIMIT))
        discard(st, length)  # クリップボードの文字は、読んで捨てる。どこにも出さない
        return False, False
    raise Stop("unknown_message", "HMI から、知らない種類の知らせ（番号 %d）が来たので、接続を切りました。" % kind)


def first_frame(st, whole=True):
    """画面全体（whole が偽なら左上の1画素）の全部を求め、全部の画素を受け取るまで読む（設計書 4.4）。"""
    width, height = st["W"], st["H"]
    full = width * height
    covered = st["covered"]
    if whole:
        request(st, False)
    else:
        request(st, False, 0, 0, 1, 1)
    st["rects"] = 0
    while True:
        try:
            kind = next_kind(st)
        except Stop as stop:
            if stop.error == "no_response" and st["rects"]:
                part = covered.count(1) * 100 // full if whole else 0
                raise Stop("incomplete_frame", "画面の一部しか受け取れませんでした（受け取れたのは %d%%）。画像は保存して"
                                               "いません。もう一度試してください。" % part, covered=part)
            raise
        painted = st["painted"]
        handle_message(st, kind, None)
        # 印は、画素のある四角形を書いたときしか変わらない。四角形が 0 の FramebufferUpdate や、幅か高さが 0 の
        # 四角形だけのもののあとは、数え直さない（前に数えたときから変わらず、まだ全部ではない）。数え直しは
        # 1920×1080 で 1 ms ほどかかる。空の知らせ（4 バイト）を続けて送られると、受け取りで待たず、四角形の頭も
        # ないので、NET_LIMIT（設計書 3.7）と止める知らせ（3.9）を見ないまま、数え直しだけで長く止まらなくなる
        if st["painted"] != painted and ((covered.count(1) == full) if whole else covered[0]):
            break
    st["first_done"] = True


def settle(st, released):
    """入力のあと、画面が落ち着くのを待つ（設計書 4.6）。落ち着いたかを返す。"""
    whole = (0, 0, st["W"], st["H"])
    ask_changes(st)
    last_change = released
    end = released + SETTLE_MAX
    while True:
        now = time.monotonic()
        if now >= released + SETTLE_MIN and now >= last_change + SETTLE_STILL:
            return True
        limit = min(end, net_end())
        if now >= limit:
            return False
        until = min(max(released + SETTLE_MIN, last_change + SETTLE_STILL), limit)
        kind = next_kind(st, paced(st, until))
        if kind is None:
            continue
        arrived = time.monotonic()
        changed, dirty = handle_message(st, kind, whole)
        if kind == 0:
            if changed:
                last_change = arrived
            next_request(st, dirty)


def connect_hmi(ctx):
    """設定の接続先につなぎ、ServerInit まで進める。"""
    st = connect(ctx["target"])
    try:
        handshake(st, ctx["target_name"], ctx["password"])
    except BaseException:
        close(st)
        raise
    return st


# ---- 画素と画像（設計書 4.3、5章） ----

def channel_values(data, bpp, big_endian, maximum, shift, n):
    """画素のバイトから、1つの色の値（0〜255 に広げたもの）を、画素ごとに1バイトで返す。"""
    width = 2 if maximum > 255 else 1  # 色の値のバイトの数
    parts = []
    for k in range(width):
        acc = 0
        for j in range(bpp):
            significance = (bpp - 1 - j) if big_endian else j
            table = bytes(((((b << (8 * significance)) >> shift) & maximum) >> (8 * k)) & 0xFF for b in range(256))
            if not any(table):
                continue
            acc |= int.from_bytes(data[j::bpp].translate(table), "little")
        parts.append(acc.to_bytes(n, "little"))
    if width == 1:
        scale = bytes(v * 255 // maximum if v <= maximum else 0 for v in range(256))
        return parts[0].translate(scale)
    # 最大値が 255 を超えるとき：8 バイトの欄に値を入れ、v * 255 // 最大値 を、掛け算とシフトでまとめて計算する
    fields = bytearray(n * 8)
    fields[0::8] = parts[0]
    fields[1::8] = parts[1]
    multiplier = -(-(255 << 40) // maximum)
    product = int.from_bytes(fields, "little") * multiplier
    return product.to_bytes(n * 8, "little")[5::8]


def to_rgb(data, pf, n):
    """HMI の画素の形式のバイトを、RGB のバイト（1画素3バイト）に直す。"""
    bpp = pf["bits"] // 8
    out = bytearray(n * 3)
    if bpp == 4 and pf["max"] == [255, 255, 255] and all(s % 8 == 0 for s in pf["shift"]):
        for c in range(3):
            index = pf["shift"][c] // 8
            if pf["big_endian"]:
                index = 3 - index
            out[c::3] = data[index::4]
        return bytes(out)
    for c in range(3):
        out[c::3] = channel_values(data, bpp, pf["big_endian"], pf["max"][c], pf["shift"][c], n)
    return bytes(out)


def ai_size(width, height):
    """AI に見せる画像の大きさ（設計書 5.1）。"""
    bw, bh = FRAME_WIDE if width >= height else FRAME_TALL
    if width <= bw and height <= bh:
        return width, height
    if width * bh >= height * bw:
        return bw, (2 * height * bw + width) // (2 * width)
    return (2 * width * bh + height) // (2 * height), bh


def ai_view(width, height, aw, ah):
    return {"size": [aw, ah], "scale": round(aw / width, 6)}


def shrink(rgb, width, height, aw, ah):
    """4点の平均で縮める（設計書 5.1）。1画素ずつの繰り返しを使わず、バイトの切り出しと大きな整数で計算する。"""
    stride = width * 3
    starts_a = [((4 * j + 1) * height // (4 * ah)) * stride for j in range(ah)]
    starts_b = [((4 * j + 3) * height // (4 * ah)) * stride for j in range(ah)]
    rows_a = b"".join(rgb[s:s + stride] for s in starts_a)
    rows_b = b"".join(rgb[s:s + stride] for s in starts_b)
    g = math.gcd(width, aw)
    p, q = width // g, aw // g  # 縮めた画像の q 画素ごとに、元の p 画素ずつ進む
    xa = [(4 * i + 1) * width // (4 * aw) for i in range(q)]
    xb = [(4 * i + 3) * width // (4 * aw) for i in range(q)]
    n = aw * ah * 3
    total = int.from_bytes(b"\x02\x00" * n, "little")
    for rows in (rows_a, rows_b):
        for xs in (xa, xb):
            picked = bytearray(n)
            for r in range(q):
                for c in range(3):
                    picked[r * 3 + c::q * 3] = rows[xs[r] * 3 + c::p * 3]
            wide = bytearray(2 * n)
            wide[0::2] = picked
            total += int.from_bytes(wide, "little")
    return (total >> 2).to_bytes(2 * n, "little")[0::2]


def png_bytes(width, height, rgb):
    """8 ビットの RGB、フィルタ 0、IDAT 1つの PNG（設計書 5.3）。"""
    stride = width * 3
    raw = b"".join(b"\x00" + rgb[r * stride:(r + 1) * stride] for r in range(height))

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, PNG_LEVEL)) + chunk(b"IEND", b""))


def no_image(detail=None):
    text = "調べる画面の画像がありません。先に screenshot か、ほかの操作で画面を撮ってください。"
    if detail:
        text = "調べる画面の画像を読めません（%s）。screenshot で画面を撮り直してください。" % detail
    return Stop("no_image", text)


def read_png(path, width, height):
    """このスクリプトが書いた PNG（フィルタ 0）を読み、RGB のバイトを返す。読めなければ F29。"""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise no_image(show(e, 200))
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise no_image("PNG ではありません")
    pos, idat, header = 8, [], None
    try:
        while pos + 8 <= len(data):
            length, kind = struct.unpack_from(">I4s", data, pos)
            body = data[pos + 8:pos + 8 + length]
            pos += 12 + length
            if kind == b"IHDR":
                header = struct.unpack(">IIBBBBB", body)
            elif kind == b"IDAT":
                idat.append(body)
            elif kind == b"IEND":
                break
    except struct.error:
        raise no_image("PNG の形が違います")
    if header != (width, height, 8, 2, 0, 0, 0):
        raise no_image("画像の形が、記録と違います")
    stride = width * 3
    expected = (stride + 1) * height
    try:
        inflater = zlib.decompressobj()
        raw = inflater.decompress(b"".join(idat), expected + 1)
    except zlib.error:
        raise no_image("PNG の中身が壊れています")
    if len(raw) != expected or raw[0::stride + 1] != bytes(height):
        raise no_image("このスクリプトが書いた形の PNG ではありません")
    return b"".join(raw[r * (stride + 1) + 1:(r + 1) * (stride + 1)] for r in range(height))


def write_image(name, data):
    """画像を images/ に書く。あれば上書きしない（F31）。記録の images に足し、絶対の場所を返す。"""
    folder = os.path.join(CALL["run_dir"], "images")
    relative = "images/" + name
    path = os.path.join(folder, name)
    calm_begin()  # 書きかけのファイルを残さない（設計書 3.9）
    try:
        os.makedirs(folder, exist_ok=True)
        with open(path, "xb") as f:
            f.write(data)
        CALL["images"].append(relative)
    except FileExistsError:
        raise Stop("file_exists", "画像のファイル %s が、もうあります。上書きしないので、止めました。同じ実行のフォルダ"
                                  "で、2つの呼び出しを同時に動かしていないかを確かめてください。" % relative)
    except OSError as e:
        raise Stop("write_failed", "実行のフォルダに書けませんでした（%s）。" % show(e, 300))
    finally:
        calm_end()
    return os.path.abspath(path)


def save_screen(rgb, width, height):
    """撮った画面を保存する（元の画像と、縮めたときは AI に見せる画像）。結果の共通の項目を返す。"""
    aw, ah = ai_size(width, height)
    screen_id = sha256_hex(rgb)
    CALL.update(after=screen_id, size=[width, height], ai_size=[aw, ah])
    seq = CALL["seq"]
    original = write_image("%04d_screen.png" % seq, png_bytes(width, height, rgb))
    ai = original
    if (aw, ah) != (width, height):
        ai = write_image("%04d_ai.png" % seq, png_bytes(aw, ah, shrink(rgb, width, height, aw, ah)))
    return {
        "screen": {"id": screen_id, "size": [width, height], "uniform": rgb == rgb[:3] * (width * height)},
        "ai_view": ai_view(width, height, aw, ah),
        "images": {"original": original, "ai": ai},
    }


def screen_result(message, shot):
    result = {"ok": True, "message": message, "seq": CALL["seq"], "step": CALL.get("step")}
    result.update(shot)
    return result


def hmi_point(x, y, width, height, aw, ah):
    """AI の座標の点を、HMI の座標に直す（設計書 5.2）。"""
    return (2 * x + 1) * width // (2 * aw), (2 * y + 1) * height // (2 * ah)


def hmi_box(x, y, w, h, width, height, aw, ah):
    """AI の座標の範囲を、HMI の範囲 (X0, Y0, X1, Y1) に直す（設計書 5.2）。"""
    return (x * width // aw, y * height // ah, ((x + w) * width + aw - 1) // aw, ((y + h) * height + ah - 1) // ah)


def outside_point(x, y, width, height, aw, ah):
    if not (0 <= x < aw and 0 <= y < ah):
        raise Stop("outside_screen", "座標 (%d, %d) は、画面の外です。AI に見せた画像（%d×%d）の中の座標を書いてください。"
                                     "HMI には何も送っていません。" % (x, y, aw, ah),
                   ai_view=ai_view(width, height, aw, ah))


def outside_region(x, y, w, h, width, height, aw, ah):
    if not (x >= 0 and y >= 0 and x + w <= aw and y + h <= ah):
        raise Stop("outside_screen", "範囲 (%d, %d, %d, %d) は、画面の外にはみ出しています。AI に見せた画像（%d×%d）の"
                                     "中の範囲を書いてください。HMI には何も送っていません。" % (x, y, w, h, aw, ah),
                   ai_view=ai_view(width, height, aw, ah))


def changed_box(before, after, width, height, aw, ah):
    """前と後で違う画素を全部含む、いちばん小さい四角形を、AI の座標で返す（設計書 4.6）。同じなら None。"""
    stride = width * 3
    rows = [y for y in range(height) if before[y * stride:(y + 1) * stride] != after[y * stride:(y + 1) * stride]]
    if not rows:
        return None
    left, right = width, 0  # 違う画素の左の端と、右の端の次
    for y in rows:
        a = before[y * stride:(y + 1) * stride]
        b = after[y * stride:(y + 1) * stride]
        if left > 0 and a[:left * 3] != b[:left * 3]:
            low, high = 0, left - 1  # 最初に違う画素は [low, high] の中
            while low < high:
                middle = (low + high) // 2
                if a[:(middle + 1) * 3] != b[:(middle + 1) * 3]:
                    high = middle
                else:
                    low = middle + 1
            left = low
        if right < width and a[right * 3:] != b[right * 3:]:
            low, high = right, width - 1  # 最後に違う画素は [low, high] の中
            while low < high:
                middle = (low + high + 1) // 2
                if a[middle * 3:] != b[middle * 3:]:
                    low = middle
                else:
                    high = middle - 1
            right = low + 1
    x0, y0, x1, y1 = left, rows[0], right, rows[-1] + 1
    ax0, ay0 = x0 * aw // width, y0 * ah // height
    ax1, ay1 = (x1 * aw + width - 1) // width, (y1 * ah + height - 1) // height
    return [ax0, ay0, ax1 - ax0, ay1 - ay0]


# ---- 実行のフォルダと記録（設計書 7章） ----

def bad_run(text, detail="がありません"):
    return Stop("bad_run", "実行のフォルダ %s %s。start が返した run の値を、--run に書いてください。"
                % (show(text, 120), detail))


def read_log_lines(path):
    """log.jsonl の行を読み、行ごとの dict（読めない行は None）の並びを返す。"""
    with open(path, "rb") as f:
        text = f.read().decode("utf-8", "replace")
    lines = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except ValueError:
            value = None
        lines.append(value if isinstance(value, dict) else None)
    return lines


def open_run(text):
    """--run の実行のフォルダを確かめ（F7）、記録の文脈を決める。"""
    cwd = os.getcwd()
    base = os.path.join(cwd, RUNS)
    try:
        path = text if os.path.isabs(text) else os.path.join(cwd, text)
        real = os.path.realpath(path)
        name = os.path.basename(real)
        inside = text != "" and name not in ("", ".", "..") and \
            os.path.normcase(os.path.dirname(real)) == os.path.normcase(os.path.realpath(base))
        found = inside and os.path.isdir(real)
        logged = found and os.path.isfile(os.path.join(real, LOG_NAME))
    except (OSError, ValueError):
        inside = found = logged = False
    if not inside:
        raise bad_run(text, "は、作業フォルダの %s/ の直下のフォルダではありません" % RUNS)
    if not found:
        raise bad_run(text)
    if not logged:
        raise bad_run(text, "に、操作の記録（%s）がありません" % LOG_NAME)
    run_dir = os.path.join(base, name)
    try:
        lines = read_log_lines(os.path.join(run_dir, LOG_NAME))
    except OSError as e:
        raise bad_run(text, "の操作の記録を読めません（%s）" % show(e, 200))
    first = lines[0] if lines else None
    if not first or first.get("op") != "start" or not isinstance(first.get("target"), str):
        raise bad_run(text, "の操作の記録の最初の行が、start の行ではありません")
    return {"run_dir": run_dir, "run": RUNS + "/" + name, "lines": lines, "target_name": first["target"],
            "start": first}


def image_source(lines, image):
    """zoom と color が調べる画面の行を探す（--image か、最後に撮った画面）。(seq, 行, 場所) を返す。"""
    def screen_of(line):
        if not isinstance(line, dict):
            return None
        images = line.get("images")
        size, size_ai = line.get("size"), line.get("ai_size")
        if not isinstance(images, list) or not isinstance(line.get("after"), str):
            return None
        if not (isinstance(size, list) and len(size) == 2 and all(is_int(v) and v > 0 for v in size)):
            return None
        if not (isinstance(size_ai, list) and len(size_ai) == 2 and all(is_int(v) and v > 0 for v in size_ai)):
            return None
        for item in images:
            if isinstance(item, str) and re.fullmatch(r"images/[0-9]{4,}_screen\.png", item):
                return item
        return None

    for index in range(len(lines) - 1, -1, -1):
        line = lines[index]
        seq = line.get("seq") if isinstance(line, dict) else None
        if image is not None and seq != image:
            continue
        item = screen_of(line)
        if item is not None:
            return seq, line, item
        if image is not None:
            break
    if image is not None:
        raise Stop("no_image", "通し番号 %d の行に、画面の画像がありません。--image には、screenshot などの、画面を撮った"
                               "操作の結果の seq を書いてください。" % image)
    raise no_image()


# ---- 試験手順書（設計書 7.3） ----

def split_cells(line):
    """表の行を、前に \\ のない | で分けたセルの並びにする。表の行でなければ None。"""
    text = line.strip()
    if "|" not in text:
        return None
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|") and not text.endswith("\\|"):
        text = text[:-1]
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", text)]


def parse_procedure(data):
    """試験手順書のバイトを確かめ、(試験の名前, [(No, 操作, 期待値)]) を返す。違えば、何が違うかの文で ValueError。"""
    if len(data) > PROCEDURE_LIMIT:
        raise ValueError("大きさが 1 MiB を超えています")
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("UTF-8 で読めません")
    lines = text.splitlines()
    title = next((line[2:].strip() for line in lines if line.startswith("# ")), None)
    if title is None:
        raise ValueError("「# 」で始まる、試験の名前の行がありません")
    if not title:
        raise ValueError("「# 」の行に、試験の名前がありません")
    for heading in ("## 対象", "## 前提"):
        if not any(line.rstrip() == heading for line in lines):
            raise ValueError("「%s」の行がありません" % heading)
    start = next((i for i, line in enumerate(lines) if split_cells(line) == ["No", "操作", "期待値"]), None)
    if start is None:
        raise ValueError("「No ｜ 操作 ｜ 期待値」の表がありません")
    separator = split_cells(lines[start + 1]) if start + 1 < len(lines) else None
    if not separator or len(separator) != 3 or not all(re.fullmatch(r"[-:]+", cell) for cell in separator):
        raise ValueError("「No ｜ 操作 ｜ 期待値」の表の見出しの次の行が、区切りの行（| --- | --- | --- |）ではありません")
    rows, seen = [], set()
    for number, line in enumerate(lines[start + 2:], 1):
        cells = split_cells(line)
        if cells is None:
            break
        if len(cells) != 3:
            raise ValueError("表の %d 行目のセルが3つではありません（No、操作、期待値の3つにしてください）" % number)
        if not STEP_PATTERN.fullmatch(cells[0]):
            raise ValueError("表の %d 行目の No「%s」は使えません。No は、半角の英数字と -、. だけで、1 から 16 文字にして"
                             "ください" % (number, show(cells[0], 40)))
        if cells[0] in seen:
            raise ValueError("表に、同じ No「%s」が2つあります" % cells[0])
        seen.add(cells[0])
        rows.append(tuple(cells))
    if not rows:
        raise ValueError("「No ｜ 操作 ｜ 期待値」の表に、行がありません")
    return title, rows


def bad_procedure(name, detail):
    return Stop("bad_procedure", "試験手順書 %s の形が違います（%s）。書き方は、スキルの reference/test-procedure.md に"
                                 "あります。" % (show(name, 120), detail))


# ---- 操作 ----

def op_check(a):
    """設定ファイルを読み、--target があれば、その HMI につないで確かめる（設計書 6.1）。"""
    targets = read_config()
    listed, warnings = [], []
    for name, target in targets.items():
        if "password" in target:
            source = {"from": "config"}
            secret = keep_secret(target["password"])
        elif "password_env" in target:
            value = keep_secret(os.environ.get(target["password_env"]))
            source = {"from": "env", "name": target["password_env"], "set": bool(value)}
            secret = value or None
        else:
            source, secret = {"from": "none"}, None
        listed.append({"name": name, "host": target["host"], "port": target["port"], "password": source,
                       "press_ms": target["press_ms"]})
        if secret is not None and len(password_bytes(secret)) > 8:
            warnings.append("接続先「%s」のパスワードは、8文字より長いです。VNC では、最初の8文字しか使われません。" % name)
    result = {"ok": True, "message": "設定ファイルを読みました。接続先は %d 件です。" % len(targets),
              "version": VERSION, "config": {"path": config_path(), "targets": listed}, "warnings": warnings}
    if a.target is None:
        return result
    target = find_target(targets, a.target)
    password = target_password(a.target, target)
    st = connect_hmi({"target": target, "target_name": a.target, "password": password})
    try:
        setup(st)
        first_frame(st, whole=False)
    finally:
        close(st)
    width, height = st["W"], st["H"]
    aw, ah = ai_size(width, height)
    pf = st["server_pf"]
    result["message"] = "設定ファイルを読みました。接続先「%s」につながりました。" % a.target
    result["hmi"] = {
        "target": a.target, "rfb": st["version"], "server_version": st["server_version"],
        "security_types": st["offered"], "security": st["security"], "size": [width, height],
        "pixel_format": {"bits": pf["bits"], "depth": pf["depth"], "big_endian": pf["big_endian"],
                         "true_colour": pf["true_colour"], "max": pf["max"], "shift": pf["shift"]},
        "name": st["name"],
    }
    result["ai_view"] = ai_view(width, height, aw, ah)
    return result


def op_start(a):
    """実行のフォルダを作る（設計書 6.2、7.1）。"""
    targets = read_config()
    find_target(targets, a.target)
    procedure, title = None, None
    if a.procedure is not None:
        try:
            with open(a.procedure, "rb") as f:
                procedure = f.read(PROCEDURE_LIMIT + 1)
        except (OSError, ValueError) as e:
            raise Stop("bad_procedure", "試験手順書 %s を読めませんでした（%s）。ファイルの場所を確かめてください。"
                       % (show(a.procedure, 120), show(e, 200)))
        try:
            title = parse_procedure(procedure)[0]
        except ValueError as e:
            raise bad_procedure(a.procedure, e)
    base = os.path.join(os.getcwd(), RUNS)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "_" + a.name
    # フォルダを作り、記録の行を書ける（CALL の run_dir が決まる）まで、止めずに進む。書きかけの写しも残さない（設計書 3.9）
    calm_begin()
    try:
        try:
            os.makedirs(base, exist_ok=True)
            name = stamp
            for suffix in range(2, 10000):
                try:
                    os.mkdir(os.path.join(base, name))
                    break
                except FileExistsError:
                    name = "%s-%d" % (stamp, suffix)
            else:
                raise FileExistsError(errno.EEXIST, "同じ名前のフォルダが多すぎます", name)
        except OSError as e:
            raise Stop("write_failed", "実行のフォルダに書けませんでした（%s）。" % show(e, 300))
        run_dir = os.path.join(base, name)
        run = RUNS + "/" + name
        CALL.update(run_dir=run_dir, seq=1, target=a.target)
        relative = None
        try:
            os.makedirs(os.path.join(run_dir, "images"), exist_ok=True)
            if procedure is not None:
                with open(os.path.join(run_dir, PROCEDURE_NAME), "xb") as f:
                    f.write(procedure)
                CALL["args"]["procedure_sha256"] = sha256_hex(procedure)
                relative = run + "/" + PROCEDURE_NAME
        except OSError as e:
            raise Stop("write_failed", "実行のフォルダに書けませんでした（%s）。" % show(e, 300))
    finally:
        calm_end()
    return {"ok": True, "message": "実行のフォルダを作りました。", "seq": 1, "run": run, "target": a.target,
            "procedure": relative, "test_name": title}


def op_screenshot(a, ctx):
    """画面全体を受け取り、保存する（設計書 6.3）。"""
    st = connect_hmi(ctx)
    try:
        setup(st)
        first_frame(st)
        data = bytes(st["fb"])
    finally:
        close(st)
    rgb = to_rgb(data, st["pf"], st["W"] * st["H"])
    return screen_result("画面を撮りました。", save_screen(rgb, st["W"], st["H"]))


def pointer(st, x, y, mask):
    """ポインターの知らせを送る（設計書 4.5）。

    外から止められていたら、状態を変える前に、KeyboardInterrupt を出す（設計書 3.9）。確かめたあとに届いた知らせは、
    calm の中なので、送り終えてから、次の hold で出る。こうして、離す位置（st["pos"]）と、押したかどうか
    （CALL["pressed"]）が、HMI に送ったものと合う。
    """
    stop_if_asked()
    st["pos"] = (x, y)
    if mask:
        st["pressed"] = True  # 送る前に印を付ける。送る途中で失敗しても、close で離す
        CALL["pressed"] = True
    send(st, struct.pack(">BBHH", 5, mask, x, y), check=False)
    if not mask:
        st["pressed"] = False


def key_event(st, keysym, down):
    """キーの知らせを送る（設計書 4.5）。止められていたときの扱いは、pointer と同じ。"""
    stop_if_asked()
    if down:
        st["key"] = keysym  # 送る前に印を付ける。送る途中で失敗しても、close で離す
        CALL["pressed"] = True
    send(st, struct.pack(">BBxxI", 4, 1 if down else 0, keysym), check=False)
    if not down:
        st["key"] = None


def plan_input(a, ctx, width, height, aw, ah):
    """入力の中身を決める。(送る関数, 入力にかかる秒数, 結果に足す項目) を返す。画面の外なら F24。"""
    op = a.op
    if op in ("tap", "longpress"):
        outside_point(a.x, a.y, width, height, aw, ah)
        x, y = hmi_point(a.x, a.y, width, height, aw, ah)
        seconds = ctx["target"]["press_ms"] / 1000 if op == "tap" else a.seconds

        def act(st):
            pointer(st, x, y, 0)
            hold(MOVE_WAIT)
            pointer(st, x, y, 1)
            hold(seconds)
            pointer(st, x, y, 0)

        extra = {"hmi_point": [x, y]}
        if op == "longpress":
            extra["seconds"] = num(a.seconds)
        return act, MOVE_WAIT + seconds, extra
    if op == "drag":
        outside_point(a.x1, a.y1, width, height, aw, ah)
        outside_point(a.x2, a.y2, width, height, aw, ah)
        x1, y1 = hmi_point(a.x1, a.y1, width, height, aw, ah)
        x2, y2 = hmi_point(a.x2, a.y2, width, height, aw, ah)
        n = max(2, int(math.floor(a.seconds / DRAG_STEP + 0.5)))
        points = [(x1 + (2 * (x2 - x1) * i + n) // (2 * n), y1 + (2 * (y2 - y1) * i + n) // (2 * n))
                  for i in range(1, n + 1)]

        def act(st):
            pointer(st, x1, y1, 0)
            hold(MOVE_WAIT)
            pointer(st, x1, y1, 1)
            for x, y in points:
                hold(DRAG_STEP)
                pointer(st, x, y, 1)
            hold(DRAG_STEP)
            pointer(st, x2, y2, 0)

        return act, MOVE_WAIT + n * DRAG_STEP + DRAG_STEP, {"seconds": num(a.seconds), "hmi_from": [x1, y1],
                                                             "hmi_to": [x2, y2]}
    if op == "type":
        def act(st):
            for ch in a.text:
                key_event(st, ord(ch), True)
                hold(TYPE_DOWN)
                key_event(st, ord(ch), False)
                hold(TYPE_GAP)

        return act, len(a.text) * (TYPE_DOWN + TYPE_GAP), {"text": a.text}
    keysym = KEYS[a.name]

    def act(st):
        key_event(st, keysym, True)
        hold(KEY_DOWN)
        key_event(st, keysym, False)

    return act, KEY_DOWN, {"key": a.name}


def note_before(st, data):
    """途中で失敗したときも、受け取っていた操作の前の画面の識別子を、記録の行に残す。"""
    if data is not None and CALL.get("before") is None:
        try:
            CALL["before"] = sha256_hex(to_rgb(data, st["pf"], st["W"] * st["H"]))
        except Exception:
            pass


INPUT_DONE = {"tap": "タップしました。", "longpress": "長押ししました。", "drag": "ドラッグしました。",
              "type": "文字を入れました。", "key": "キーを押しました。"}


def op_input(a, ctx):
    """入力を送り、画面が落ち着くのを待って撮る（設計書 4.5、4.6、6.4〜6.8）。"""
    st = connect_hmi(ctx)
    before_data = None
    try:
        try:
            width, height = st["W"], st["H"]
            aw, ah = ai_size(width, height)
            act, seconds, extra = plan_input(a, ctx, width, height, aw, ah)
            setup(st)
            first_frame(st)
            before_data = bytes(st["fb"])
            CALL["before_frame"] = (st, before_data)  # 監視タイマーが止めるときも、before を書くため（設計書 7.2）
            if elapsed() + seconds + SETTLE_MAX > NET_LIMIT:
                raise Stop("time_limit", "入力を送ると、1回の呼び出しの上限（%s 秒）に収まらないので、何も送って"
                                         "いません。" % num(TIME_LIMIT))
            act(st)
            settled = settle(st, time.monotonic())
            after_data = bytes(st["fb"])
        finally:
            close(st)
        n = width * height
        before = to_rgb(before_data, st["pf"], n)
        CALL["before"] = sha256_hex(before)
        after = to_rgb(after_data, st["pf"], n)
        shot = save_screen(after, width, height)
    except BaseException:
        # 最初の画面のあとで失敗したとき（外から止められたときも）、操作の前の画面の識別子を記録に残す（設計書 7.2）
        note_before(st, before_data)
        raise
    changed = shot["screen"]["id"] != CALL["before"]
    box = changed_box(before, after, width, height, aw, ah) if changed else None
    message = INPUT_DONE[a.op] + ("画面が変わりました。" if changed else UNCHANGED_TEXT)
    if not settled:
        message += "画面は、%s 秒待っても落ち着きませんでした（点滅などで、変わり続けているかもしれません）。" % num(SETTLE_MAX)
    result = screen_result(message, shot)
    result.update(extra)
    result.update(before=CALL["before"], changed=changed, changed_box=box, settled=settled)
    return result


def wait_loop(st, a, t0, region):
    """待つ操作の、条件を確かめる繰り返し（設計書 4.7）。(満たしたか, やめた時刻, NET_LIMIT で止めたか) を返す。"""
    mode = a.mode
    stop_at = t0 + (a.seconds if mode == "time" else a.timeout)
    end = min(stop_at, net_end())
    ask_changes(st)
    last_change = t0
    while True:
        now = time.monotonic()
        if mode == "time" and now >= stop_at:
            return True, now, False
        if mode == "still" and now >= last_change + a.still:
            return True, now, False
        if now >= end:
            return False, now, end < stop_at
        until = min(last_change + a.still, end) if mode == "still" else end
        kind = next_kind(st, paced(st, until))
        if kind is None:
            continue
        arrived = time.monotonic()
        changed, dirty = handle_message(st, kind, region)
        if kind == 0:
            if changed:
                if mode == "change":
                    return True, arrived, False
                last_change = arrived
            next_request(st, dirty)


def op_wait(a, ctx):
    """画面が変わるか、落ち着くか、決めた秒数が過ぎるまで待ち、画面を撮る（設計書 4.7、6.9）。"""
    st = connect_hmi(ctx)
    start_data = None
    try:
        try:
            width, height = st["W"], st["H"]
            aw, ah = ai_size(width, height)
            region = (0, 0, width, height)
            if a.region is not None:
                x, y, w, h = a.region
                outside_region(x, y, w, h, width, height, aw, ah)
                region = hmi_box(x, y, w, h, width, height, aw, ah)
            setup(st)
            first_frame(st)
            t0 = time.monotonic()
            start_data = bytes(st["fb"])
            CALL["before_frame"] = (st, start_data)  # 監視タイマーが止めるときも、before を書くため（設計書 7.2）
            met, stopped, cut = wait_loop(st, a, t0, region)
            end_data = bytes(st["fb"])
        finally:
            close(st)
        n = width * height
        before = to_rgb(start_data, st["pf"], n)
        CALL["before"] = sha256_hex(before)
        after = to_rgb(end_data, st["pf"], n)
        shot = save_screen(after, width, height)
    except BaseException:
        # 最初の画面のあとで失敗したとき（外から止められたときも）、始めの画面の識別子を記録に残す（設計書 7.2）
        note_before(st, start_data)
        raise
    changed = shot["screen"]["id"] != CALL["before"]
    box = changed_box(before, after, width, height, aw, ah) if changed else None
    fields = dict(shot)
    fields.update(mode=a.mode, met=met, waited=round(stopped - t0, 2),
                  region=list(a.region) if a.region is not None else None,
                  before=CALL["before"], changed=changed, changed_box=box)
    if met:
        text = {"change": "画面が変わりました。",
                "still": "画面が %s 秒、変わらなくなりました。" % num(a.still or 0),
                "time": "%s 秒待ちました。" % num(a.seconds or 0)}[a.mode]
        return screen_result(text + "今の画面を撮りました。", fields)
    if cut:
        text = "1回の呼び出しの通信の上限（%s 秒）に達したので、待つのをやめました。" % num(NET_LIMIT)
    elif a.mode == "change":
        text = "%s 秒待ちましたが、画面が変わりませんでした。" % num(a.timeout)
    else:
        text = "%s 秒待ちましたが、画面が %s 秒続けて変わらないことは、ありませんでした。" % (num(a.timeout), num(a.still))
    fields = dict({"step": CALL.get("step")}, **fields)
    raise Stop("wait_timeout", text + "条件を満たしていません。今の画面を撮りました。", **fields)


def image_context(a, ctx):
    """zoom と color の元にする画面を決める。(seq, 元の幅, 高さ, aw, ah, 識別子, 場所) を返す。"""
    seq, line, item = image_source(ctx["lines"], a.image)
    (width, height), (aw, ah) = line["size"], line["ai_size"]
    return seq, width, height, aw, ah, line["after"], os.path.join(ctx["run_dir"], *item.split("/"))


def op_zoom(a, ctx):
    """保存した画面の一部を切り抜き、拡大した画像を作る（設計書 5.5、6.10）。"""
    seq, width, height, aw, ah, screen_id, path = image_context(a, ctx)
    outside_region(a.x, a.y, a.w, a.h, width, height, aw, ah)
    x0, y0, x1, y1 = hmi_box(a.x, a.y, a.w, a.h, width, height, aw, ah)
    w, h = x1 - x0, y1 - y0
    zw, zh = w * a.factor, h * a.factor
    if not any(zw <= bw and zh <= bh for bw, bh in (FRAME_WIDE, FRAME_TALL)):
        raise out_of_range("拡大した画像（%d×%d）が、大きすぎます。1456×819 か 819×1456 に収まる範囲と倍率にして"
                           "ください。" % (zw, zh))
    rgb = read_png(path, width, height)
    crop = b"".join(rgb[((y0 + r) * width + x0) * 3:((y0 + r) * width + x1) * 3] for r in range(h))
    wide = bytearray(len(crop) * a.factor)
    for k in range(a.factor):
        for c in range(3):
            wide[k * 3 + c::a.factor * 3] = crop[c::3]
    row = w * a.factor * 3
    out = b"".join(bytes(wide[r * row:(r + 1) * row]) * a.factor for r in range(h))
    image = write_image("%04d_zoom.png" % CALL["seq"], png_bytes(zw, zh, out))
    return {"ok": True, "message": "拡大した画像を作りました。", "seq": CALL["seq"], "step": CALL.get("step"),
            "source": seq, "screen": {"id": screen_id, "size": [width, height]},
            "ai_view": ai_view(width, height, aw, ah), "region": [a.x, a.y, a.w, a.h],
            "hmi_region": [x0, y0, w, h], "factor": a.factor, "size": [zw, zh], "image": image}


def op_color(a, ctx):
    """保存した画面の、1点か範囲の色を返す（設計書 5.6、6.11）。"""
    seq, width, height, aw, ah, screen_id, path = image_context(a, ctx)
    result = {"ok": True, "message": "色を調べました。", "seq": CALL["seq"], "step": CALL.get("step"), "source": seq,
              "screen": {"id": screen_id, "size": [width, height]}, "ai_view": ai_view(width, height, aw, ah)}
    if a.size:
        w, h = a.size
        outside_region(a.x, a.y, w, h, width, height, aw, ah)
        x0, y0, x1, y1 = hmi_box(a.x, a.y, w, h, width, height, aw, ah)
        rgb = read_png(path, width, height)
        crop = b"".join(rgb[((y0 + r) * width + x0) * 3:((y0 + r) * width + x1) * 3] for r in range(y1 - y0))
        n = len(crop) // 3
        result.update(region=[a.x, a.y, w, h], hmi_region=[x0, y0, x1 - x0, y1 - y0],
                      rgb=[(sum(crop[c::3]) + n // 2) // n for c in range(3)], pixels=n,
                      uniform=crop == crop[:3] * n)
        return result
    outside_point(a.x, a.y, width, height, aw, ah)
    x, y = hmi_point(a.x, a.y, width, height, aw, ah)
    rgb = read_png(path, width, height)
    i = (y * width + x) * 3
    result.update(point=[a.x, a.y], hmi_point=[x, y], rgb=list(rgb[i:i + 3]), pixels=1, uniform=True)
    return result


def report_time(text):
    """記録の時刻（ISO 8601）を、「年-月-日 時:分:秒」にする。"""
    if isinstance(text, str) and len(text) >= 19:
        return text[:19].replace("T", " ")
    return "不明"


def evidence(lines):
    """行の並びの、根拠の画像（_screen.png と _zoom.png）のリンクを、、でつなぐ。なければ「なし」。"""
    links = []
    for line in lines:
        for item in line.get("images") or []:
            if not isinstance(item, str):
                continue
            match = re.fullmatch(r"images/([0-9]{4,})_(screen|zoom)\.png", item)
            if match:
                label = match.group(1) + (" 拡大" if match.group(2) == "zoom" else "")
                links.append("[%s](%s)" % (label, item))
    return "、".join(links) if links else "なし"


def op_report(a, ctx):
    """報告のひな形（report.md）を作る（設計書 7.4、6.12）。"""
    run_dir = ctx["run_dir"]
    try:
        with open(os.path.join(run_dir, PROCEDURE_NAME), "rb") as f:
            procedure = f.read(PROCEDURE_LIMIT + 1)
    except FileNotFoundError:
        raise Stop("bad_procedure", "この実行のフォルダには、試験手順書がありません。報告のひな形は、start に --procedure"
                                    " を付けて始めた実行で作れます。")
    except OSError as e:
        raise Stop("bad_procedure", "試験手順書 %s を読めませんでした（%s）。" % (PROCEDURE_NAME, show(e, 200)))
    try:
        title, rows = parse_procedure(procedure)
    except ValueError as e:
        raise bad_procedure(PROCEDURE_NAME, e)
    path = os.path.join(run_dir, REPORT_NAME)
    if os.path.exists(path):
        raise Stop("report_exists", "報告 %s は、もうあります。上書きしません。" % REPORT_NAME)
    lines = [line for line in ctx["lines"] if isinstance(line, dict)]
    start = ctx["start"]
    source = (start.get("args") or {}).get("procedure")
    sized = [line for line in lines if isinstance(line.get("size"), list) and isinstance(line.get("ai_size"), list)]
    if sized:
        (w, h), (aw, ah) = sized[-1]["size"], sized[-1]["ai_size"]
        screen = "%s×%s（AI に見せた画像：%s×%s）" % (w, h, aw, ah)
    else:
        screen = "画面を撮っていない"
    operations = [line for line in lines if line.get("op") in INPUT_OPS]
    numbers = {row[0] for row in rows}
    out = [
        "# 試験の報告：%s" % title,
        "",
        "- 試験手順書：%s（写した元：%s）" % (PROCEDURE_NAME, clean(str(source), 300) if source else "不明"),
        "- 実施の日時：%s 〜 %s" % (report_time(lines[0].get("time")), report_time(lines[-1].get("time"))),
        "- 接続先：%s" % clean(str(start.get("target")), 40),
        "- 画面の大きさ：%s" % screen,
        "- スクリプトの版：%s" % clean(str(start.get("version")), 40),
        "- 操作の総数：%d" % len(operations),
        "",
        "「見たこと」は、操作した AI が書く。「判定」は、人が書く。",
        "",
        "| No | 操作 | 期待値 | 見たこと | 根拠の画像 | 操作の数 | 判定 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for no, action, expected in rows:
        mine = [line for line in lines if line.get("step") == no and line.get("op") not in ("start", "report")]
        count = len([line for line in mine if line.get("op") in INPUT_OPS])
        out.append("| %s | %s | %s |  | %s | %d |  |" % (no, action, expected, evidence(mine), count))
    unmatched = [line for line in lines
                 if line.get("op") not in ("start", "report") and line.get("step") not in numbers]
    out += ["", "## 試験手順書の行にない操作", ""]
    if unmatched:
        out += ["| 通し番号 | 行の番号 | 操作 | 根拠の画像 |", "| --- | --- | --- | --- |"]
        for line in unmatched:
            step = line.get("step")
            out.append("| %s | %s | %s | %s |" % (line.get("seq"), step if isinstance(step, str) else "なし",
                                                 clean(str(line.get("op")), 20), evidence([line])))
    else:
        out.append("なし。")
    text = "\n".join(out) + "\n"
    calm_begin()  # 書きかけの報告を残さない。残ると、作り直せない（F30。設計書 3.9）
    try:
        with open(path, "xb") as f:
            f.write(text.encode("utf-8"))
    except FileExistsError:
        raise Stop("report_exists", "報告 %s は、もうあります。上書きしません。" % REPORT_NAME)
    except OSError as e:
        raise Stop("write_failed", "実行のフォルダに書けませんでした（%s）。" % show(e, 300))
    finally:
        calm_end()
    return {"ok": True, "message": "報告のひな形を作りました。「見たこと」の列だけを埋めてください。「判定」の列は、人が"
                                   "書きます。", "seq": CALL["seq"], "report": os.path.abspath(path),
            "rows": len(rows), "operations": len(operations), "unmatched": len(unmatched)}


OPS = {"screenshot": op_screenshot, "tap": op_input, "longpress": op_input, "drag": op_input, "type": op_input,
       "key": op_input, "wait": op_wait, "zoom": op_zoom, "color": op_color, "report": op_report}
CONNECTING = ("screenshot", "tap", "longpress", "drag", "type", "key", "wait")


def dispatch(argv):
    """引数を読み、決まった順に確かめて、操作を動かす（設計書 3.2）。成功の結果を返す。"""
    a = build_parser().parse_args(argv)
    check_arguments(a)
    CALL.update(op=a.op, args=log_args(a), step=getattr(a, "step", None))
    if a.op == "check":
        return op_check(a)
    if a.op == "start":
        return op_start(a)
    ctx = open_run(a.run)
    CALL.update(run_dir=ctx["run_dir"], seq=len(ctx["lines"]) + 1, target=ctx["target_name"])
    if a.op in CONNECTING:
        target = find_target(read_config(), ctx["target_name"])
        ctx["target"] = target
        ctx["password"] = target_password(ctx["target_name"], target)
    return OPS[a.op](a, ctx)


def internal_error(e):
    """思わぬ誤り（F34）の失敗と、標準エラー出力に書く文を返す（設計書 3.6）。

    この呼び出しで読んだパスワードの文字が、トレースバックか誤りの文のどこかにあれば、トレースバックを書かず、
    誤りの型の名前だけを書く。パスワードの所だけを伏せると、伏せた場所からパスワードが分かることがあるためである。
    型の名前にもパスワードの文字があれば（パスワードが Error のときの RuntimeError など）、型の名前も書かない。
    """
    name = type(e).__name__
    text = traceback.format_exc()
    detail = str(e)
    message = "スクリプトの中で、思わぬ誤りが起きました（%s: %s）。標準エラー出力を見てください。" % (name, show(detail, 200))
    if has_secret(text, detail, message, name):
        hidden = "パスワードの文字を含むので、詳しくは書きません"
        if has_secret(name):
            return (Stop("internal_error", "スクリプトの中で、思わぬ誤りが起きました（%s）。標準エラー出力を見てください。"
                         % hidden), "（%s）\n" % hidden)
        return (Stop("internal_error", "スクリプトの中で、思わぬ誤りが起きました（%s。%s）。標準エラー出力を見てください。"
                     % (name, hidden)), "%s（%s）\n" % (name, hidden))
    return Stop("internal_error", message), text[-2000:]


def main(argv=None):
    """スクリプトの入り口。結果を標準出力に書き、終了コードを返す（sys.exit は呼ばない）。

    始めに、止める知らせに関数を付け、終わるときに、前の扱いに戻す（設計書 3.9。CLI から動かしたときは、戻さずに
    無視にする。IGNORE_AFTER_MAIN）。KeyboardInterrupt は、どこで出ても、
    押していたものを離して切ったあと（4.5 の finally）、F35 の結果にする。結果は、いつも1つだけ書く。
    """
    CALL.clear()
    saved = {}
    timer = None
    try:
        try:
            catch_signals(saved)
            CALL.update(began=time.monotonic(), time=now_text(), finished=False, run_dir=None, seq=None, target=None,
                        step=None, op=None, args={}, before=None, after=None, size=None, ai_size=None, images=[],
                        secrets=[], before_frame=None, pressed=False, release_failed=False)
            timer = threading.Timer(TIME_LIMIT, watchdog)
            timer.daemon = True
            timer.start()
            result, code = dispatch(list(sys.argv[1:] if argv is None else argv)), 0
        except Stop as stop:
            result, code = failure_result(stop), EXIT_CODES[stop.error]
        except KeyboardInterrupt as e:
            # 外から止められた。途中の finally で、押していたものを離して切ってある（設計書 3.9、4.5）
            result, code = failure_result(interrupted(e)), EXIT_CODES["interrupted"]
        except Exception as e:
            INTERRUPT["quiet"] = True  # F34 の結果を書き始めた。標準エラー出力に書きかけで、F35 に変わらないようにする
            stop, text = internal_error(e)
            try:
                sys.stderr.write(text)
                sys.stderr.flush()
            except Exception:
                pass
            result, code = failure_result(stop), EXIT_CODES["internal_error"]
        return finish(result, code)
    except KeyboardInterrupt as e:
        # 結果を決める途中か、書き始める直前に、最初の知らせを受けた。HMI とは、もう切ってある。
        # 最初の知らせのあとの知らせは無視するので、ここで書く結果は、止められない
        return finish(failure_result(interrupted(e)), EXIT_CODES["interrupted"])
    finally:
        if timer is not None:
            timer.cancel()
        restore_signals(saved)


if __name__ == "__main__":
    # main が終わるとき、止める知らせを無視にする。プロセスが終わるまでに届いた知らせで、終了コードが変わらない
    IGNORE_AFTER_MAIN = True
    try:
        exit_code = main()
    except KeyboardInterrupt:
        # main が知らせの関数を付ける前に、Ctrl+C を受けた（Python の既定の扱い）。標準エラー出力には書かない
        exit_code = CALL.get("code", EXIT_CODES["interrupted"])
    sys.exit(exit_code)
