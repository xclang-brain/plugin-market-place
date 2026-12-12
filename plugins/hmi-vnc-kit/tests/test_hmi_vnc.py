"""スクリプト（skills/hmi-vnc/scripts/hmi_vnc.py）のテスト。相手は、エミュレータと偽のサーバーである。

確かめることは、設計書（docs/design/design.md）の 10.4 の「tests/test_hmi_vnc.py」の表にある。
正解は、エミュレータの記録と状態、偽のサーバーが受け取ったバイト、テストが自分で計算した値である（憲章 第28条4項）。
失敗の名前、終了コード、目印の言葉は、設計書の 3.8 の表を、このファイルに写して使う。

動かし方（プラグインのフォルダで）：
  python -B -m unittest discover -s tests -v

スクリプトがまだないときは、スクリプトを動かすところで失敗する（10.8 の段 1）。
"""
import ast
import builtins
import contextlib
import datetime
import errno
import hashlib
import json
import os
import random
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unittest
from pathlib import Path
from unittest import mock

from helpers import (JAPANESE, PASSWORD, PF16, PF32, PLUGIN, SCRIPT, SKILL, VIEW_PASSWORD, FakeServer, RawClient,
                     bell, check_output, copy_rect, decode_pixels, emu_targets, emulator, encode_pixels, events_of,
                     fb_update, frame, handshake, load_script, one_pixel, pixel_format, pointer_events, raw_rect,
                     read_log, read_png, rect_header, require_script, rfb_version, run, run_main, sha256, start_run, string_block, u8,
                     u32, update_requests, wait_event, wait_for, workdir)

# ---- 設計書から写した値 ----

# 3.8 の失敗の一覧：番号 → (error の名前, 終了コード, 目印の言葉)
FAILURES = {
    "F1": ("bad_arguments", 2, ["使い方"]),
    "F2": ("out_of_range", 2, ["範囲"]),
    "F3": ("config_missing", 2, [".hmi-vnc/config.json", "README"]),
    "F4": ("config_invalid", 2, [".hmi-vnc/config.json"]),
    "F5": ("unknown_target", 2, ["接続先"]),
    "F6": ("password_env_missing", 2, ["環境変数"]),
    "F7": ("bad_run", 2, ["start"]),
    "F8": ("bad_procedure", 2, ["試験手順書"]),
    "F9": ("connect_refused", 2, ["ポート", "VNC サーバーの機能"]),
    "F10": ("connect_failed", 2, ["IP アドレス", "ネットワーク"]),
    "F11": ("network_blocked", 2, ["サンドボックス"]),
    "F12": ("not_vnc", 2, ["ポート"]),
    "F13": ("refused", 2, ["接続を断りました", "理由"]),
    "F14": ("closed", 2, ["ほかの VNC ビューアー"]),
    "F15": ("unsupported_security", 2, ["対応していません"]),
    "F16": ("password_required", 2, ["password_env"]),
    "F17": ("auth_failed", 2, ["8文字", "やり直していません"]),
    "F18": ("screen_too_large", 2, ["1920×1080", "1080×1920"]),
    "F19": ("unsupported_pixel_format", 1, ["画素の形式"]),
    "F20": ("protocol_error", 1, ["決まりに合わない"]),
    "F21": ("unknown_message", 1, ["知らない種類"]),
    "F22": ("no_response", 1, ["10 秒"]),
    "F23": ("incomplete_frame", 1, ["一部しか"]),
    "F24": ("outside_screen", 2, ["画面の外", "何も送っていません"]),
    "F25": ("not_ascii", 2, ["画面に出るキーボード", "何も送っていません"]),
    "F26": ("unknown_key", 2, ["使える名前"]),
    "F27": ("wait_timeout", 1, ["条件を満たしていません"]),
    "F28": ("time_limit", 1, ["60 秒"]),
    "F29": ("no_image", 2, ["screenshot"]),
    "F30": ("report_exists", 2, ["上書きしません"]),
    "F31": ("file_exists", 1, ["上書きしない"]),
    "F32": ("connection_lost", 1, ["切れました"]),
    "F33": ("write_failed", 1, ["書けませんでした"]),
    "F34": ("internal_error", 1, ["標準エラー出力"]),
    "F35": ("interrupted", 1, ["止められました"]),
}

# 3.1 の、スクリプトが読み込んでよいモジュール
STANDARD_MODULES = {"argparse", "datetime", "errno", "hashlib", "json", "math", "os", "re", "signal", "socket",
                    "struct", "sys", "threading", "time", "traceback", "unicodedata", "zlib"}

# 6章の、結果の項目の並び
COMMON_KEYS = ["ok", "message", "seq", "step", "screen", "ai_view", "images"]
AFTER_INPUT_KEYS = ["before", "changed", "changed_box", "settled"]
WAIT_KEYS = COMMON_KEYS + ["mode", "met", "waited", "region", "before", "changed", "changed_box"]
RESULT_KEYS = {
    "check": ["ok", "message", "version", "config", "warnings"],
    "start": ["ok", "message", "seq", "run", "target", "procedure", "test_name"],
    "screenshot": COMMON_KEYS,
    "tap": COMMON_KEYS + ["hmi_point"] + AFTER_INPUT_KEYS,
    "longpress": COMMON_KEYS + ["hmi_point", "seconds"] + AFTER_INPUT_KEYS,
    "drag": COMMON_KEYS + ["seconds", "hmi_from", "hmi_to"] + AFTER_INPUT_KEYS,
    "type": COMMON_KEYS + ["text"] + AFTER_INPUT_KEYS,
    "key": COMMON_KEYS + ["key"] + AFTER_INPUT_KEYS,
    "wait": WAIT_KEYS,
    "zoom": ["ok", "message", "seq", "step", "source", "screen", "ai_view", "region", "hmi_region", "factor", "size",
             "image"],
    "color": ["ok", "message", "seq", "step", "source", "screen", "ai_view", "point", "hmi_point", "rgb", "pixels",
              "uniform"],
    "report": ["ok", "message", "seq", "report", "rows", "operations", "unmatched"],
}

# 7.3 の試験手順書の形の見本
PROCEDURE = """# T-012 ポンプ1の手動運転

## 対象

HMI の画面 1.4.2、PLC のプログラム 3.0.1

## 前提

メインの画面が出ている。ポンプ1は止まっている。

## 手順

| No | 操作 | 期待値 |
| --- | --- | --- |
| 1 | 「ポンプ」ボタンを押す | 画面のタイトルが「ポンプ操作」になる |
| 2 | 「運転」を押す | 表示灯が緑になる。状態に「運転中」と出る |
""".encode("utf-8")

# M17.1 の、VNC の認証の答えの例：(パスワード, 問い, 答え)
VNC_RESPONSES = [
    ("password", "000102030405060708090a0b0c0d0e0f", "b866924125c8eebb9debc1db61c538e2"),
    ("secret", "00000000000000000000000000000000", "9613a23f1dcac5419613a23f1dcac541"),
    ("12345678", "00112233445566778899aabbccddeeff", "8b9603ea1b649430d595c4247bd2bb95"),
    ("longpassword", "00112233445566778899aabbccddeeff", "1dd2c4ffbc6e6d89537b582804b2446d"),
    ("", "00000000000000000000000000000000", "8ca64de9c1b123a78ca64de9c1b123a7"),
]

# 画素の形式（偽のサーバーが知らせるもの）
BGR233 = {"bits": 8, "depth": 8, "big_endian": False, "true_colour": True, "max": [7, 7, 3], "shift": [0, 3, 6]}
BE32 = {"bits": 32, "depth": 24, "big_endian": True, "true_colour": True, "max": [255, 255, 255], "shift": [16, 8, 0]}
COLOUR_MAP8 = {"bits": 8, "depth": 8, "big_endian": False, "true_colour": False, "max": [0, 0, 0], "shift": [0, 0, 0]}
PF24 = {"bits": 24, "depth": 24, "big_endian": False, "true_colour": True, "max": [255, 255, 255], "shift": [16, 8, 0]}
RED_MAX0 = {"bits": 32, "depth": 24, "big_endian": False, "true_colour": True, "max": [0, 255, 255], "shift": [16, 8, 0]}


# ---- このファイルの道具 ----

def script_module():
    """スクリプトを読み込んで返す。なければ失敗にする。"""
    require_script()
    return load_script()


def main_run(cwd, *args, patch=None):
    """run_main と同じ。スクリプトがなければ、分かる文で失敗にする。"""
    require_script()
    return run_main(cwd, *args, patch=patch)


def run_emu(emu, cwd, *args, env=None):
    """スクリプトを動かし、エミュレータが切れたことを記録し終えるまで待つ（10.1）。(終了コード, 結果) を返す。"""
    code, result, _ = run(cwd, *args, env=env)
    emu.wait_idle()
    return code, result


@contextlib.contextmanager
def emu_work(password=PASSWORD, start=True, fields=None, name="work", **switches):
    """エミュレータと、それを指す設定（10.1 の「既定の設定」）の作業フォルダ。start なら「実行」も作る。

    (emu, cwd, run_folder) を返す。switches は、エミュレータの切り替え（9.5）。
    """
    with emulator(**switches) as emu, \
            workdir(emu_targets(emu, password=password, **(fields or {})), name=name) as cwd:
        yield emu, cwd, (start_run(cwd) if start else None)


@contextlib.contextmanager
def fake_work(steps, password=None, start=True, **fields):
    """偽のサーバーと、それを指す設定の作業フォルダ。(fake, cwd, run_folder) を返す。"""
    require_script()  # スクリプトがなければ、偽のサーバーを作る前に失敗にする
    with FakeServer(steps) as fake, workdir(emu_targets(fake, password=password, **fields)) as cwd:
        yield fake, cwd, (start_run(cwd) if start else None)


def assert_success(test, code, result):
    """成功の結果（終了コード 0、ok が true、message に日本語）であることを確かめる。"""
    test.assertEqual(code, 0, result)
    test.assertIs(result.get("ok"), True, result)
    test.assertRegex(result.get("message", ""), JAPANESE, result)


def assert_failure(test, code, result, number, *words, marks=True):
    """3.8 の失敗（番号）の結果であることを確かめる。words は、message に足して探す言葉。

    marks が偽なら、3.8 の目印の言葉は探さない。目印の言葉に秒の数がある失敗（F22 の「10 秒」、F28 の「60 秒」）で、
    テストがその定数を差し替えたときに使う。文が定数から作られていれば、数が変わるためである。
    """
    error, exit_code, marks = FAILURES[number][0], FAILURES[number][1], (FAILURES[number][2] if marks else [])
    test.assertIs(result.get("ok"), False, result)
    test.assertEqual(result.get("error"), error, result)
    test.assertEqual(code, exit_code, result)
    message = result.get("message", "")
    test.assertRegex(message, JAPANESE, result)
    for word in list(marks) + list(words):
        test.assertIn(word, message, result)


def stdout_text(result):
    """結果を、標準出力の1行と同じ形の文字に戻す（check_output で、同じであることを確かめてある）。"""
    return json.dumps(result, ensure_ascii=True, separators=(",", ":"))


def tree(root):
    """root の下のファイルとフォルダの、root から見た場所の集まり。"""
    root = Path(root)
    return {p.relative_to(root).as_posix() for p in root.rglob("*")}


def png_files(folder):
    folder = Path(folder)
    return sorted(p.name for p in folder.glob("*.png")) if folder.is_dir() else []


def ai_size(width, height):
    """5.1 の式で、AI に見せる画像の大きさを計算する。"""
    bw, bh = (1456, 819) if width >= height else (819, 1456)
    if width <= bw and height <= bh:
        return width, height
    if width * bh >= height * bw:
        return bw, (2 * height * bw + width) // (2 * width)
    return (2 * width * bh + height) // (2 * height), bh


def shrunk_pixel(rgb, width, height, aw, ah, i, j):
    """5.1 の4点の平均で、縮めた画像の画素 (i, j) を計算する。"""
    xs = ((4 * i + 1) * width // (4 * aw), (4 * i + 3) * width // (4 * aw))
    ys = ((4 * j + 1) * height // (4 * ah), (4 * j + 3) * height // (4 * ah))
    return tuple((sum(rgb[(y * width + x) * 3 + c] for x in xs for y in ys) + 2) // 4 for c in range(3))


def hmi_region(x, y, w, h, width, height, aw, ah):
    """5.2 の式で、AI の座標の範囲を HMI の範囲 [X, Y, 幅, 高さ] に直す。"""
    x0, y0 = x * width // aw, y * height // ah
    x1, y1 = ((x + w) * width + aw - 1) // aw, ((y + h) * height + ah - 1) // ah
    return [x0, y0, x1 - x0, y1 - y0]


def pixel_at(rgb, width, x, y):
    i = (y * width + x) * 3
    return tuple(rgb[i:i + 3])


def pattern(width, height):
    """画素ごとに色の違う模様の RGB。番号に奇数を掛けて 24 ビットに収めるので、色はどれも違う。"""
    return b"".join(((i * 0x9E3779) & 0xFFFFFF).to_bytes(3, "big") for i in range(width * height))


def uniform(width, height, colour=(10, 20, 30)):
    return bytes(colour) * (width * height)


def git_bash():
    """Windows の Git Bash の bash.exe を、git の場所から探す（PATH の bash は WSL のものでありうる）。"""
    git = shutil.which("git")
    if git is None:
        return None
    for parent in Path(git).resolve().parents:
        candidate = parent / "bin" / "bash.exe"
        if candidate.is_file():
            return candidate
    return None


# ---- 出力の形と失敗 ----

class AOutputTests(unittest.TestCase):
    """結果の形（3.4）、終了コード（3.5）、失敗の文（3.8）。"""

    def check_result(self, op, code, result):
        with self.subTest(op=op):
            assert_success(self, code, result)
            self.assertEqual(list(result), RESULT_KEYS[op], result)
            if RESULT_KEYS[op] in (COMMON_KEYS, WAIT_KEYS) or "settled" in RESULT_KEYS[op]:
                self.assertEqual(list(result["screen"]), ["id", "size", "uniform"], result)
                self.assertEqual(list(result["ai_view"]), ["size", "scale"], result)
                self.assertEqual(list(result["images"]), ["original", "ai"], result)

    def test_output_is_one_line_of_ascii_json(self):
        """REQ-015：12 の操作と失敗が、どれも、ASCII だけの1行の JSON 1つを、6章の並びで返す。

        1行の ASCII の JSON で、余分な空白がなく、標準エラー出力が空であることは、run が毎回確かめる。
        """
        with emu_work(start=False) as (emu, cwd, _):
            (cwd / "T-012.md").write_bytes(PROCEDURE)
            code, result = run_emu(emu, cwd, "check")
            self.check_result("check", code, result)
            code, result = run_emu(emu, cwd, "start", "--target", "emu", "--name", "t", "--procedure", "T-012.md")
            self.check_result("start", code, result)
            self.assertIn("run", result, result)
            run_folder = result["run"]
            operations = [
                ("screenshot", []),
                ("tap", ["400", "300"]),
                ("longpress", ["400", "300", "--seconds", "0.5"]),
                ("drag", ["400", "300", "410", "300"]),
                ("type", ["--text", "1"]),
                ("key", ["Tab"]),
                ("wait", ["time", "--seconds", "0.2"]),
                ("zoom", ["0", "0", "10", "10"]),
                ("color", ["0", "0"]),
            ]
            for op, args in operations:
                code, result = run_emu(emu, cwd, op, *args, "--run", run_folder)
                self.check_result(op, code, result)
            code, result = run_emu(emu, cwd, "report", "--run", run_folder)
            self.check_result("report", code, result)
            # 失敗1つ。実行のフォルダを作る前の誤りなので、seq はない（3.8）
            code, result = run_emu(emu, cwd, "start", "--target", "nosuch", "--name", "t")
            with self.subTest(op="failure"):
                assert_failure(self, code, result, "F5")
                self.assertEqual(list(result), ["ok", "error", "message"], result)

    def test_runs_from_the_shell(self):
        """REQ-015、REQ-012：bash、PowerShell、Git Bash のファイルから uv で動かしても、JSON が読め、場所が化けない。"""
        require_script()
        shells = []  # (名前, コマンドの先頭, ファイルの拡張子)
        if sys.platform == "win32":
            for name in ("pwsh", "powershell"):
                exe = shutil.which(name)
                shells.append((name, exe and [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                              "-File"], ".ps1"))
            bash = git_bash()
            shells.append(("Git Bash", bash and [str(bash)], ".sh"))
        else:
            bash = shutil.which("bash")
            shells.append(("bash", bash and [bash], ".sh"))
        with emu_work(name="作業 フォルダ") as (emu, cwd, run_folder):
            command = "uv run --no-project --no-config '%s' screenshot --run '%s'" % (SCRIPT, run_folder)
            for name, prefix, suffix in shells:
                with self.subTest(shell=name):
                    if prefix is None:
                        print("\n%s がないので、飛ばしました。" % name, file=sys.stderr)
                        self.skipTest("%s がありません" % name)
                    path = cwd.parent / ("call-%s%s" % (name.replace(" ", "-"), suffix))
                    if suffix == ".ps1":
                        # Windows PowerShell 5.1 は、BOM のないファイルを UTF-8 として読まない
                        path.write_bytes(("%s\r\nexit $LASTEXITCODE\r\n" % command).encode("utf-8-sig"))
                    else:
                        path.write_bytes(("%s\n" % command).encode("utf-8"))
                    process = subprocess.run(prefix + [str(path)], cwd=str(cwd), stdin=subprocess.DEVNULL,
                                             capture_output=True, timeout=120)
                    emu.wait_idle()
                    stderr = process.stderr.decode("utf-8", "replace")
                    self.assertEqual(process.returncode, 0, stderr)
                    result = check_output(process.stdout, "")
                    assert_success(self, 0, result)
                    self.assertIn("作業 フォルダ", result["images"]["original"], result)
                    self.assertTrue(Path(result["images"]["original"]).is_file(), result)

    def test_exit_codes(self):
        """REQ-016：成功は 0、利用者が直せる失敗は 2、それ以外の失敗は 1。"""
        with emu_work() as (emu, cwd, run_folder):
            code, result = run_emu(emu, cwd, "screenshot", "--run", run_folder)
            self.assertEqual(code, 0, result)
            code, result = run_emu(emu, cwd, "start", "--target", "nosuch", "--name", "t")
            self.assertEqual(code, 2, result)
            with workdir(emu_targets(emu, password="wrongpw1")) as other:
                code, result = run_emu(emu, other, "check", "--target", "emu")
                self.assertEqual(code, 2, result)
            # 画面の答えの代わりに、知らない種類 150 の知らせ
            with fake_work(handshake() + [("until", 3), ("send", u8(150))]) as (fake, fake_cwd, fake_run):
                code, result, _ = run(fake_cwd, "screenshot", "--run", fake_run)
                self.assertEqual(code, 1, result)
            code, result = run_emu(emu, cwd, "wait", "change", "--timeout", "0.5", "--run", run_folder)
            self.assertEqual(code, 1, result)

    def test_argument_forms(self):
        """REQ-016、REQ-017：inf、nan、全角の数字、+、wait で使わない引数、引数の名前を途中まで書いた形は、どれも F1。

        引数だけで分かる誤りなので、HMI につながず、操作の記録にも書かない（3.2、7.2）。
        """
        cases = [
            ("longpress", "140", "140", "--seconds", "inf"),
            ("longpress", "140", "140", "--seconds", "nan"),
            ("tap", "１４０", "140"),  # 全角の数字
            ("tap", "+140", "140"),
            ("wait", "time", "--seconds", "1", "--timeout", "5"),
            ("wait", "time", "--seconds", "1", "--still", "1"),
            ("wait", "change", "--seconds", "1"),
            ("wait", "still", "--seconds", "1"),
            ("wait", "change", "--still", "1"),
            ("longpress", "140", "140", "--sec", "1"),  # 引数の名前を途中まで書いた形
        ]
        with emu_work() as (emu, cwd, run_folder):
            emu.wait_idle()
            after_start = len(events_of(emu, "connect"))
            for args in cases:
                with self.subTest(args=" ".join(args)):
                    connects = len(events_of(emu, "connect"))
                    lines = len(read_log(cwd, run_folder))
                    code, result = run_emu(emu, cwd, *args, "--run", run_folder)
                    assert_failure(self, code, result, "F1")
                    self.assertEqual(events_of(emu, "connect")[connects:], [])
                    self.assertEqual(read_log(cwd, run_folder)[lines:], [])
            # start のあとに connect がなく、操作の記録は start の1行のまま
            self.assertEqual(events_of(emu, "connect")[after_start:], [])
            self.assertEqual([line["op"] for line in read_log(cwd, run_folder)], ["start"])

    def test_failures_explain_what_to_check(self):
        """REQ-017：F1〜F35 のどれも、error の名前、終了コード、日本語の message と目印の言葉を返す。"""
        seen = set()

        def check(number, code, result, *words, fields=()):
            seen.add(number)
            with self.subTest(failure=number):
                assert_failure(self, code, result, number, *words)
                for field in fields:
                    self.assertIn(field, result, result)

        self._failures_with_emulator(check)
        self._failures_with_jog(check)
        self._failures_with_config(check)
        self._failures_with_fake_server(check)
        self.assertEqual(seen, set(FAILURES))

    def _failures_with_emulator(self, check):
        with emu_work() as (emu, cwd, run_folder):
            # F29：まだ画面を撮っていない
            code, result = run_emu(emu, cwd, "zoom", "0", "0", "10", "10", "--run", run_folder)
            check("F29", code, result)
            code, result = run_emu(emu, cwd, "click", "1", "1", "--run", "x")
            check("F1", code, result)
            code, result = run_emu(emu, cwd, "longpress", "1", "1", "--seconds", "30.1", "--run", run_folder)
            check("F2", code, result)
            code, result = run_emu(emu, cwd, "check", "--target", "nosuch")
            check("F5", code, result, "emu")
            code, result = run_emu(emu, cwd, "screenshot", "--run", "hmi-vnc-runs/none")
            check("F7", code, result)
            code, result = run_emu(emu, cwd, "tap", "800", "10", "--run", run_folder)
            check("F24", code, result, fields=["ai_view"])
            code, result = run_emu(emu, cwd, "type", "--text", "4あ", "--run", run_folder)
            check("F25", code, result)
            code, result = run_emu(emu, cwd, "key", "enter", "--run", run_folder)
            check("F26", code, result)
            code, result = run_emu(emu, cwd, "wait", "change", "--timeout", "0.5", "--run", run_folder)
            check("F27", code, result, fields=WAIT_KEYS)
            # F31：次の通し番号の画像を、先に作っておく
            seq = len(read_log(cwd, run_folder)) + 1
            images = cwd / run_folder / "images"
            images.mkdir(exist_ok=True)
            (images / ("%04d_screen.png" % seq)).write_bytes(b"test")
            code, result = run_emu(emu, cwd, "screenshot", "--run", run_folder)
            check("F31", code, result)
            # F8：`# ` の行がない試験手順書（PROCEDURE は bytes なので、置き換える文字も bytes で書く）
            bad = PROCEDURE.replace(b"# T-012", b"T-012", 1)
            self.assertFalse([line for line in bad.decode("utf-8").splitlines() if line.startswith("# ")], bad)
            (cwd / "bad.md").write_bytes(bad)
            code, result = run_emu(emu, cwd, "start", "--target", "emu", "--name", "bad", "--procedure", "bad.md")
            check("F8", code, result)
            # F30：report を2回
            (cwd / "T-012.md").write_bytes(PROCEDURE)
            with_procedure = start_run(cwd, "--procedure", "T-012.md", name="p")
            code, result = run_emu(emu, cwd, "report", "--run", with_procedure)
            assert_success(self, code, result)
            code, result = run_emu(emu, cwd, "report", "--run", with_procedure)
            check("F30", code, result)
            # F17：違うパスワード
            with workdir(emu_targets(emu, password="wrongpw1")) as other:
                code, result = run_emu(emu, other, "check", "--target", "emu")
                check("F17", code, result, fields=["reason"])
            # F6：password_env の環境変数がない
            with workdir(emu_targets(emu, password=None, password_env="T_PW")) as other:
                other_run = start_run(other)
                code, result = run_emu(emu, other, "screenshot", "--run", other_run, env={"T_PW": None})
                check("F6", code, result, "T_PW")
            # F33：images の中のファイルを開くと、ディスクがいっぱい
            real_open = builtins.open

            def full_disk_open(file, *args, **kwargs):
                if isinstance(file, (str, os.PathLike)) and "images" in Path(os.fspath(file)).parts:
                    raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
                return real_open(file, *args, **kwargs)

            code, result, _ = main_run(cwd, "screenshot", "--run", run_folder, patch={"open": full_disk_open})
            emu.wait_idle()
            check("F33", code, result)
            # F10、F11：つなぐときの誤り
            for number, error in (("F11", OSError(errno.ENETUNREACH, "Network is unreachable")),
                                  ("F10", socket.gaierror(11001, "getaddrinfo failed"))):
                with mock.patch("socket.create_connection", side_effect=error):
                    code, result, _ = main_run(cwd, "check", "--target", "emu")
                check(number, code, result)

    def _failures_with_jog(self, check):
        # F34：押している途中で、思わぬ誤り（test_release_even_on_failure と同じ起こし方）
        calls = []

        def failing_hold(seconds):
            calls.append(seconds)
            if len(calls) == 2:
                raise RuntimeError("failure made by the test")
            time.sleep(seconds)

        with emu_work(screen="jog") as (emu, cwd, run_folder):
            code, result, _ = main_run(cwd, "longpress", "140", "140", "--run", run_folder,
                                       patch={"hold": failing_hold})
            emu.wait_idle()
            check("F34", code, result)

        # F35：押している途中で、外から止められた（10.4 のとおり、hold が KeyboardInterrupt を出す。3.9）。
        # 1回目の hold は押す前の 0.05 秒の待ち（4.5）なので、F34 と同じく2回目で出す
        interrupted_calls = []

        def interrupted_hold(seconds):
            interrupted_calls.append(seconds)
            if len(interrupted_calls) == 2:  # 押したあとの待ちで、外から止められる
                raise KeyboardInterrupt
            time.sleep(seconds)

        with emu_work(screen="jog") as (emu, cwd, run_folder):
            timers = {t for t in threading.enumerate() if isinstance(t, threading.Timer)}
            try:
                code, result, _ = main_run(cwd, "longpress", "140", "140", "--run", run_folder,
                                           patch={"hold": interrupted_hold})
            except KeyboardInterrupt:
                # main() の外に出た。unittest の全体が止まらないよう、ここで受けて、F35 の失敗にする。
                # main() が監視タイマー（3.7）を止めずに出ていれば、60 秒後にテストのプロセスを終えるので、止めておく
                for thread in threading.enumerate():
                    if isinstance(thread, threading.Timer) and thread not in timers:
                        thread.cancel()
                code, result = None, {"note": "KeyboardInterrupt が main() の外に出ました（3.9 では F35 の結果を返す）"}
            emu.wait_idle()
            check("F35", code, result)

    def _failures_with_config(self, check):
        with workdir() as cwd:
            code, result, _ = run(cwd, "check")
            check("F3", code, result)
        with workdir(config='{"targets": {') as cwd:
            code, result, _ = run(cwd, "check")
            check("F4", code, result, "行")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with workdir({"emu": {"host": "127.0.0.1", "port": port, "password": PASSWORD}}) as cwd:
            code, result, _ = run(cwd, "check", "--target", "emu")
            check("F9", code, result)

    def _failures_with_fake_server(self, check):
        def fake_check(steps, password=None):
            with fake_work(steps, password=password, start=False) as (fake, cwd, _):
                code, result, _ = run(cwd, "check", "--target", "emu")
            return code, result

        def fake_screenshot(steps, patch=None, op=("screenshot",)):
            with fake_work(steps) as (fake, cwd, run_folder):
                if patch is None:
                    code, result, _ = run(cwd, *op, "--run", run_folder)
                else:
                    code, result, _ = main_run(cwd, *op, "--run", run_folder, patch=patch)
            return fake, code, result

        check("F12", *fake_check([("send", b"HELLO WORLD\n")]))
        check("F13", *fake_check([("send", rfb_version(3, 3)), ("recv", 12),
                                  ("send", u32(0) + string_block("Too many security failures"))]), fields=["reason"])
        check("F14", *fake_check(handshake() + [("close",)]))
        check("F15", *fake_check([("send", rfb_version(3, 8)), ("recv", 12), ("send", u8(2) + bytes([19, 16]))]),
              "19", "16", fields=["offered"])
        check("F16", *fake_check([("send", rfb_version(3, 8)), ("recv", 12), ("send", u8(1) + bytes([2]))]))
        # F22：受け付けてから、何も送らない。目印の言葉が「10 秒」なので、READ_TIMEOUT は差し替えない
        check("F22", *fake_check([]))
        _, code, result = fake_screenshot(handshake(width=1921, height=1080))
        check("F18", code, result, fields=["size"])
        _, code, result = fake_screenshot(handshake(pf=PF24))
        check("F19", code, result)
        zrle = fb_update(rect_header(0, 0, 800, 480, 16) + bytes(4))
        _, code, result = fake_screenshot(handshake() + [("until", 3), ("send", zrle)])
        check("F20", code, result)
        _, code, result = fake_screenshot(handshake() + [("until", 3), ("send", u8(150))])
        check("F21", code, result)
        half = fb_update(raw_rect(0, 0, 800, 240, encode_pixels(uniform(800, 240))))
        _, code, result = fake_screenshot(handshake() + [("until", 3), ("send", half)], patch={"READ_TIMEOUT": 1})
        check("F23", code, result, fields=["covered"])
        bells = handshake() + [("until", 3)] + [("send", bell()), ("wait", 0.5)] * 20
        _, code, result = fake_screenshot(bells, patch={"NET_LIMIT": 2})
        check("F28", code, result)
        # F32：最初の画面を全部送り、tap の変わった所を求める要求を受けてから切る
        steps = handshake() + [("until", 3), ("send", frame(800, 480, uniform(800, 480))), ("until", 3), ("close",)]
        fake, code, result = fake_screenshot(steps, op=("tap", "400", "300"))
        check("F32", code, result)
        with self.subTest(failure="F32 の離す知らせ"):
            pointers = pointer_events(fake.messages)
            self.assertTrue(pointers, fake.messages)
            self.assertEqual(pointers[-1][2], 0, pointers)


# ---- スキルとスクリプトの形 ----

class APackagingTests(unittest.TestCase):
    """標準ライブラリだけ、写しても動く、スキルとスクリプトは1つ。"""

    def test_uses_only_the_standard_library(self):
        """REQ-014：スクリプトが読み込むモジュールは、3.1 の並びの中だけ。"""
        require_script()
        tree_ = ast.parse(SCRIPT.read_text(encoding="utf-8"), filename=str(SCRIPT))
        modules = set()
        for node in ast.walk(tree_):
            if isinstance(node, ast.Import):
                modules.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0, "相対の読み込みがあります")
                modules.add(node.module.split(".")[0])
        self.assertLessEqual(modules, STANDARD_MODULES, sorted(modules - STANDARD_MODULES))

    def test_copied_skill_runs_with_uv_and_creates_nothing(self):
        """REQ-013、REQ-014：スキルのフォルダだけを写しても uv で動き、写しと作業フォルダに何も作らない。"""
        require_script()
        uv = shutil.which("uv")
        self.assertIsNotNone(uv, "uv がありません")
        base = Path(tempfile.mkdtemp(prefix="hmi-vnc-copy-"))
        try:
            copied = base / "hmi-vnc"
            shutil.copytree(str(SKILL), str(copied))
            copied_before = tree(copied)
            environ = dict(os.environ)
            environ.pop("UV_PYTHON", None)
            with emu_work(start=False) as (emu, cwd, _):
                (cwd / ".python-version").write_bytes(b"3.99\n")
                (cwd / "pyproject.toml").write_bytes(
                    b'[project]\nname = "work"\nversion = "0.0.0"\nrequires-python = ">=3.99"\n')
                work_before = tree(cwd)

                def call(*args):
                    process = subprocess.run([uv, "run", "--no-project", "--no-config",
                                              str(copied / "scripts" / "hmi_vnc.py"), *args],
                                             cwd=str(cwd), env=environ, stdin=subprocess.DEVNULL,
                                             capture_output=True, timeout=120)
                    emu.wait_idle()
                    stderr = process.stderr.decode("utf-8", "replace")
                    self.assertEqual(process.returncode, 0, stderr)
                    # uv が標準エラー出力に書くものは、ここでは見ない。見るのは、スクリプトの標準出力
                    result = check_output(process.stdout, "")
                    assert_success(self, process.returncode, result)
                    return result

                call("check", "--target", "emu")
                run_folder = call("start", "--target", "emu", "--name", "t")["run"]
                call("screenshot", "--run", run_folder)
                added = tree(cwd) - work_before
                self.assertIn("hmi-vnc-runs", added)
                self.assertEqual([p for p in added if p.split("/")[0] != "hmi-vnc-runs"], [])
                self.assertLessEqual(work_before, tree(cwd))
            self.assertEqual(tree(copied), copied_before)
        finally:
            shutil.rmtree(str(base), ignore_errors=True)

    def test_one_skill_one_script(self):
        """REQ-018：スキルは hmi-vnc だけ、スクリプトは hmi_vnc.py だけ。知らない操作は F1。"""
        skills = PLUGIN / "skills"
        self.assertTrue(skills.is_dir(), "skills/ がありません：%s" % skills)
        self.assertEqual(sorted(p.name for p in skills.iterdir()), ["hmi-vnc"])
        scripts = SKILL / "scripts"
        self.assertTrue(scripts.is_dir(), "scripts/ がありません：%s" % scripts)
        self.assertEqual(sorted(p.name for p in scripts.iterdir()), ["hmi_vnc.py"])
        with workdir() as cwd:
            code, result, _ = run(cwd, "click", "1", "1", "--run", "x")
            assert_failure(self, code, result, "F1")


# ---- 接続と時間の上限 ----

class AConnectionTests(unittest.TestCase):
    """呼び出しごとにつないで切る（REQ-019）。時間の上限（REQ-020）。"""

    def test_connects_per_call_and_disconnects(self):
        """REQ-019：呼び出しごとに、connect と disconnect が1つずつ、この順にある。終わったら接続は 0。"""
        with emu_work() as (emu, cwd, run_folder):
            code, result = run_emu(emu, cwd, "screenshot", "--run", run_folder)
            assert_success(self, code, result)
            code, result = run_emu(emu, cwd, "tap", "400", "300", "--run", run_folder)
            assert_success(self, code, result)
            items = events_of(emu, "connect", "disconnect")
            self.assertEqual([e["event"] for e in items], ["connect", "disconnect", "connect", "disconnect"], items)
            self.assertEqual(items[0]["client"], items[1]["client"], items)
            self.assertEqual(items[2]["client"], items[3]["client"], items)
            self.assertNotEqual(items[0]["client"], items[2]["client"], items)
            self.assertGreater(items[2]["seq"], items[1]["seq"], items)
            self.assertEqual(emu.state()["clients"], 0)

    def test_time_limit(self):
        """REQ-020、REQ-405、REQ-603：通信の上限で F28 にする。押す前に見積もる。監視タイマーで 60 秒に止める。

        知らせを読んでいる途中で通信の上限に達したら、待つ操作でも F28 にし、画面を撮らない（3.7）。
        四角形が 0 の FramebufferUpdate を続けて送られても、通信の上限で止まる（3.7、4.4）。
        """
        module = script_module()
        self.assertEqual(module.TIME_LIMIT, 60)
        self.assertEqual(module.NET_LIMIT, 55)
        # (a) ServerInit のあと、画面の要求に答えず、Bell だけを送り続ける
        bells = handshake() + [("until", 3)] + [("send", bell()), ("wait", 0.5)] * 20
        with fake_work(bells) as (fake, cwd, run_folder):
            began = time.perf_counter()
            code, result, _ = main_run(cwd, "screenshot", "--run", run_folder, patch={"NET_LIMIT": 2})
            elapsed = time.perf_counter() - began
        with self.subTest(case="a"):
            assert_failure(self, code, result, "F28")
            self.assertTrue(1.95 <= elapsed <= 5, elapsed)  # 下の端は 0.05 秒の幅を引いた（10.1）
        # (b) 押す前に見積もると、上限を超える。何も送らない
        with emu_work(screen="jog") as (emu, cwd, run_folder):
            code, result, _ = main_run(cwd, "longpress", "140", "140", "--seconds", "5", "--run", run_folder,
                                       patch={"NET_LIMIT": 3})
            emu.wait_idle()
            with self.subTest(case="b"):
                assert_failure(self, code, result, "F28")
                self.assertEqual(events_of(emu, "pointer"), [])
                self.assertEqual(read_log(cwd, run_folder)[-1]["error"], "time_limit")
        # (c) 名前解決のように、ソケットの上限が効かないところで止まっても、監視タイマーで止まる
        code_text = (
            "import importlib.util, socket, sys, time\n"
            "spec = importlib.util.spec_from_file_location('hmi_vnc', sys.argv[1])\n"
            "module = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(module)\n"
            "module.TIME_LIMIT = 1\n"
            "def slow(*args, **kwargs):\n"
            "    time.sleep(5)\n"
            "    raise OSError('slow')\n"
            "socket.create_connection = slow\n"
            "sys.exit(module.main(['check', '--target', 'emu']))\n")
        with workdir({"emu": {"host": "127.0.0.1", "port": 5900, "password": PASSWORD}}) as cwd:
            began = time.perf_counter()
            process = subprocess.run([sys.executable, "-B", "-c", code_text, str(SCRIPT)], cwd=str(cwd),
                                     stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
            elapsed = time.perf_counter() - began
        with self.subTest(case="c"):
            stderr = process.stderr.decode("utf-8", "replace")
            self.assertTrue(0.95 <= elapsed <= 3, (elapsed, stderr))  # 下の端は 0.05 秒の幅を引いた（10.1）
            self.assertEqual(process.returncode, 1, stderr)
            # TIME_LIMIT を 1 にしたので、目印の言葉「60 秒」は探さない（文が定数から作られれば「1 秒」になる）
            assert_failure(self, 1, check_output(process.stdout, stderr), "F28", "秒", marks=False)
        # (d) 待つ操作の、知らせの途中で上限に達する。偽のサーバー（3.8、方式 1、8×8）は、最初の画面を全部送り、
        # 最初の変わった所を求める要求に、FramebufferUpdate の始め（四角形 1 つ、8×8 の Raw の頭と、画素の 10 バイト
        # だけ）を送ってから、10 秒何も送らない。知らせと知らせの間ではないので、F27 でなく F28（3.7）
        width, height = 8, 8
        first = pattern(width, height)
        changed = bytes(255 - v for v in first)
        partial = fb_update(count=1) + rect_header(0, 0, width, height, 0) + encode_pixels(changed)[:10]
        steps = handshake(version="3.8", security=1, width=width, height=height) + [
            ("until", 3), ("send", frame(width, height, first)),
            ("until", 3), ("send", partial), ("wait", 10)]
        with fake_work(steps) as (fake, cwd, run_folder):
            began = time.perf_counter()
            code, result, _ = main_run(cwd, "wait", "change", "--timeout", "50", "--run", run_folder,
                                       patch={"NET_LIMIT": 3})
            elapsed = time.perf_counter() - began
            line = read_log(cwd, run_folder)[-1]
        with self.subTest(case="d"):
            assert_failure(self, code, result, "F28")
            self.assertTrue(2.95 <= elapsed <= 5, elapsed)  # 下の端は 0.05 秒の幅を引いた（10.1）
            self.assertEqual(line["error"], "time_limit", line)
            self.assertEqual(line["images"], [], line)  # 画面を撮らない（3.7）
        # (e) 四角形が 0 の FramebufferUpdate を続けて送られても、通信の上限で止まる（3.7、4.4）。偽のサーバー（3.8、
        # 方式 1、1920×1080）は、全部を求める要求を受けたら、四角形が 0 の FramebufferUpdate（00 00 00 00）を
        # 1,000,000 続けて（4 MB を1回で）送り、そのあとは何も送らず、切らない。
        # スクリプトが、送っている途中で切っても、偽のサーバーの送る手順は、送れない誤り（OSError）で終わる
        # （FakeServer は、それを error に入れて止まる）ので、テストは止まらない
        empty = fb_update()
        self.assertEqual(empty, b"\x00\x00\x00\x00")
        empties = empty * 1_000_000
        steps = handshake(version="3.8", security=1, width=1920, height=1080) + [("until", 3), ("send", empties)]
        with fake_work(steps) as (fake, cwd, run_folder):
            began = time.perf_counter()
            code, result, _ = main_run(cwd, "screenshot", "--run", run_folder, patch={"NET_LIMIT": 3})
            elapsed = time.perf_counter() - began
        with self.subTest(case="e"):
            assert_failure(self, code, result, "F28")
            self.assertTrue(2.95 <= elapsed <= 5, elapsed)  # 下の端は 0.05 秒の幅を引いた（10.1）


# ---- 設定ファイルと check ----

class AConfigTests(unittest.TestCase):
    """設定ファイル（3.3）と check（6.1）。"""

    def test_check_without_target(self):
        """REQ-201、REQ-103、REQ-101：check は、作業フォルダの設定ファイルの中身を書いた順に返す。パスワードは出どころだけ。"""
        targets = {
            "a": {"host": "127.0.0.1", "port": 5901, "password": "longpass10"},
            "b": {"host": "127.0.0.1", "port": 5902, "password_env": "T_PW"},
            "c": {"host": "127.0.0.1", "press_ms": 300},
        }
        with workdir(targets) as cwd:
            code, result, _ = run(cwd, "check", env={"T_PW": "secret12"})
        assert_success(self, code, result)
        self.assertEqual(result["config"]["targets"], [
            {"name": "a", "host": "127.0.0.1", "port": 5901, "password": {"from": "config"}, "press_ms": 100},
            {"name": "b", "host": "127.0.0.1", "port": 5902, "password": {"from": "env", "name": "T_PW", "set": True},
             "press_ms": 100},
            {"name": "c", "host": "127.0.0.1", "port": 5900, "password": {"from": "none"}, "press_ms": 300},
        ])
        self.assertEqual(len(result["warnings"]), 1, result)
        self.assertIn("a", result["warnings"][0])
        self.assertIn("8文字", result["warnings"][0])
        text = stdout_text(result)
        self.assertNotIn("longpass10", text)
        self.assertNotIn("secret12", text)
        self.assertNotIn("hmi", result)

    def test_check_with_target(self):
        """REQ-201：check --target は、HMI の版、方式、大きさ、名前を返す。入力を送らず、記録もしない。"""
        with emu_work(start=False) as (emu, cwd, _):
            code, result = run_emu(emu, cwd, "check", "--target", "emu")
            assert_success(self, code, result)
            self.assertEqual(result["hmi"], {
                "target": "emu", "rfb": "3.8", "server_version": "RFB 003.008", "security_types": [2], "security": 2,
                "size": [800, 480], "pixel_format": PF32, "name": "HMI-EMU"})
            self.assertEqual(result["ai_view"], {"size": [800, 480], "scale": 1.0})
            self.assertEqual(events_of(emu, "pointer", "key"), [])
            self.assertFalse((cwd / "hmi-vnc-runs").exists())
            # start のあとの check も、記録しない
            run_folder = start_run(cwd)
            code, result = run_emu(emu, cwd, "check", "--target", "emu")
            assert_success(self, code, result)
            self.assertEqual([p.name for p in (cwd / "hmi-vnc-runs").iterdir()], [Path(run_folder).name])
            self.assertEqual([line["op"] for line in read_log(cwd, run_folder)], ["start"])
            # check は --run を受け付けない
            code, result = run_emu(emu, cwd, "check", "--target", "emu", "--run", run_folder)
            assert_failure(self, code, result, "F1")
            self.assertEqual(len(read_log(cwd, run_folder)), 1)

    def test_config_errors(self):
        """REQ-106、REQ-101：設定ファイル（.hmi-vnc/config.json）の誤りは、どこをどう直すかを返す（F3、F4、F5。終了コード 2）。"""
        # (名前, 設定, 引数, 失敗, message にある言葉[, message にない言葉])
        cases = [
            ("なし", None, ("check",), "F3", []),
            ("JSON の誤り", '{"targets": {', ("check",), "F4", ["行"]),
            ("知らない項目", {"targets": {"emu": {"host": "h", "prot": 5900}}}, ("check",), "F4", ["prot"]),
            ("port の範囲", {"targets": {"emu": {"host": "127.0.0.1", "port": 70000}}}, ("check",), "F4", ["port"]),
            ("password が2つ", {"targets": {"emu": {"host": "127.0.0.1", "password": PASSWORD, "password_env": "T_PW"}}},
             ("check",), "F4", ["password_env"]),
            ("targets が空", {"targets": {}}, ("check",), "F4", ["targets"]),
            ("ない接続先", {"targets": {"emu": {"host": "127.0.0.1", "port": 5900, "password": PASSWORD}}},
             ("check", "--target", "nosuch"), "F5", ["emu"]),
            # 同じ項目を2回。dict では書けないので、文字で書く。message に、その項目の場所を書く（3.3）
            ("同じ項目を2回", '{"targets": {"emu": {"host": "127.0.0.1", "port": 5900, "port": 5901}}}', ("check",),
             "F4", ["targets.emu.port"]),
            # 同じ項目を2回と、最後の } がない。JSON の誤りを先に知らせるので、同じ項目のことは書かない（3.3）
            ("同じ項目を2回と JSON の誤り", '{"targets": {"emu": {"host": "h", "host": "i"}}', ("check",), "F4", ["行"],
             ["targets.emu.host"]),
        ]
        for name, config, args, number, words, *rest in cases:
            absent = rest[0] if rest else []
            with self.subTest(case=name), workdir(config=config) as cwd:
                code, result, _ = run(cwd, *args)
                assert_failure(self, code, result, number, *words)
                self.assertEqual(code, 2)
                for word in absent:
                    self.assertNotIn(word, result["message"], result)

    def test_only_configured_targets(self):
        """REQ-102：設定に書いた名前の接続先にだけつなぐ。ホストを引数で渡せない。"""
        with emu_work() as (emu, cwd, run_folder):
            code, result = run_emu(emu, cwd, "start", "--target", "127.0.0.1", "--name", "t")
            assert_failure(self, code, result, "F5")
            code, result = run_emu(emu, cwd, "check", "--host", "127.0.0.1")
            assert_failure(self, code, result, "F1")
            code, result = run_emu(emu, cwd, "screenshot", "--target", "emu", "--run", run_folder)
            assert_failure(self, code, result, "F1")
            self.assertEqual(events_of(emu, "connect"), [])

    def test_password_sources(self):
        """REQ-103、REQ-603：パスワードは、設定、環境変数、なし。環境変数の値が決まりに合わなければ F6。どこにもパスワードを書かない。"""
        texts = []
        with emu_work() as (emu, cwd, run_folder):
            # (a) 設定ファイルのパスワード
            code, result = run_emu(emu, cwd, "screenshot", "--run", run_folder)
            with self.subTest(case="a"):
                assert_success(self, code, result)
                self.assertEqual(events_of(emu, "connect")[-1]["auth"], "operate")
            texts.append(stdout_text(result))
            texts.append((cwd / run_folder / "log.jsonl").read_text(encoding="utf-8"))
            with workdir(emu_targets(emu, password=None, password_env="T_PW")) as other:
                other_run = start_run(other)
                # (b) 環境変数のパスワード
                code, result = run_emu(emu, other, "screenshot", "--run", other_run, env={"T_PW": PASSWORD})
                with self.subTest(case="b"):
                    assert_success(self, code, result)
                    self.assertEqual(events_of(emu, "connect")[-1]["auth"], "operate")
                texts.append(stdout_text(result))
                # (c) 環境変数がない。つながない
                connects = len(events_of(emu, "connect"))
                code, result = run_emu(emu, other, "screenshot", "--run", other_run, env={"T_PW": None})
                with self.subTest(case="c"):
                    assert_failure(self, code, result, "F6")
                    self.assertEqual(len(events_of(emu, "connect")), connects)
                    self.assertEqual(read_log(other, other_run)[-1]["error"], "password_env_missing")
                texts.append(stdout_text(result))
                # (e) 65 文字、(f) ASCII でない文字。パスワードの決まり（1〜64 文字の ASCII の表示できる文字）に合わない。
                # つながない。message に、値と長さを書かない（3.3）
                for case, value in (("e", "a" * 65), ("f", "パスワード12")):
                    connects = len(events_of(emu, "connect"))
                    lines = len(read_log(other, other_run))
                    code, result = run_emu(emu, other, "screenshot", "--run", other_run, env={"T_PW": value})
                    with self.subTest(case=case):
                        assert_failure(self, code, result, "F6", "T_PW")
                        self.assertEqual(len(events_of(emu, "connect")), connects)
                        # 最後の行は、前の F6 の行でもありうる。この呼び出しで1行増えたかも見る（F6 も記録する。7.2）
                        log = read_log(other, other_run)
                        self.assertEqual(len(log), lines + 1, "この呼び出しの行が、log.jsonl にありません")
                        self.assertEqual(log[-1]["error"], "password_env_missing")
                        self.assertNotIn(value, result["message"])
                        self.assertNotIn("65", result["message"])
                    texts.append(stdout_text(result))
                texts.append((other / other_run / "log.jsonl").read_text(encoding="utf-8"))
        # (d) 認証なしのエミュレータと、パスワードのない設定
        with emu_work(password=None, auth=False) as (emu, cwd, run_folder):
            code, result = run_emu(emu, cwd, "screenshot", "--run", run_folder)
            with self.subTest(case="d"):
                assert_success(self, code, result)
                self.assertEqual(events_of(emu, "connect")[-1]["auth"], "none")
            texts.append(stdout_text(result))
            texts.append((cwd / run_folder / "log.jsonl").read_text(encoding="utf-8"))
        for text in texts:
            self.assertNotIn(PASSWORD, text)

    def test_press_time_from_config(self):
        """REQ-105：タップで押している時間は、既定で 100 ミリ秒。設定の press_ms で変えられる。"""
        with emu_work() as (emu, cwd, run_folder):
            code, result = run_emu(emu, cwd, "tap", "400", "300", "--run", run_folder)
            assert_success(self, code, result)
            held = events_of(emu, "touch")[-1]["held_ms"]
            self.assertTrue(80 <= held <= 250, held)
            with workdir(emu_targets(emu, press_ms=300)) as other:
                other_run = start_run(other)
                code, result = run_emu(emu, other, "tap", "400", "300", "--run", other_run)
                assert_success(self, code, result)
            held = events_of(emu, "touch")[-1]["held_ms"]
            self.assertTrue(280 <= held <= 450, held)


# ---- つなぐまで（4.1） ----

class AHandshakeTests(unittest.TestCase):
    """版、認証、共有、断られたとき、つながらないとき、時間の上限。"""

    def test_versions(self):
        """REQ-202：3.3、3.7、3.8 で話す。新しい版は 3.8、知らない版は 3.3 として話す。"""
        with emu_work(rfb33=True, start=False) as (emu, cwd, _):
            code, result = run_emu(emu, cwd, "check", "--target", "emu")
            assert_success(self, code, result)
            self.assertEqual(result["hmi"]["rfb"], "3.3")
            self.assertEqual(events_of(emu, "connect")[-1]["rfb"], "3.3")
        for sent, reply in (((3, 889), (3, 8)), ((4, 1), (3, 8)), ((3, 5), (3, 3)), ((3, 7), (3, 7))):
            with self.subTest(version=sent):
                steps = handshake(rfb_version(*sent)) + [("until", 3), ("send", one_pixel())]
                with fake_work(steps, start=False) as (fake, cwd, _):
                    code, result, _ = run(cwd, "check", "--target", "emu")
                self.assertEqual(fake.received[:12], rfb_version(*reply))
                assert_success(self, code, result)

    def test_security_types(self):
        """REQ-203：方式は 1 と 2 に対応する。ほかの方式だけなら、出された一覧を添えて F15。"""
        def check(steps, password=None):
            with fake_work(steps, password=password, start=False) as (fake, cwd, _):
                code, result, _ = run(cwd, "check", "--target", "emu")
            return fake, code, result

        with self.subTest(types=[19, 16]):
            _, code, result = check([("send", rfb_version(3, 8)), ("recv", 12), ("send", u8(2) + bytes([19, 16]))])
            assert_failure(self, code, result, "F15")
            self.assertEqual(result["offered"], [19, 16])
        with self.subTest(types=[1]):
            _, code, result = check(handshake(types=[1]) + [("until", 3), ("send", one_pixel())])
            assert_success(self, code, result)
            self.assertEqual(result["hmi"]["security"], 1)
        with self.subTest(types=[2]):
            _, code, result = check([("send", rfb_version(3, 8)), ("recv", 12), ("send", u8(1) + bytes([2]))])
            assert_failure(self, code, result, "F16")
        with self.subTest(types="3.3 の 30"):
            _, code, result = check([("send", rfb_version(3, 3)), ("recv", 12), ("send", u32(30))])
            assert_failure(self, code, result, "F15")
            self.assertEqual(result["offered"], [30])
        with self.subTest(types=[1, 2]):
            fake, code, result = check(handshake(security=2, types=[1, 2]) + [("until", 3), ("send", one_pixel())],
                                       password=PASSWORD)
            assert_success(self, code, result)
            self.assertEqual(result["hmi"]["security"], 2)
            self.assertEqual(fake.received[12], 2)  # 版の返事の 12 バイトの次が、選んだ方式

    def test_vnc_response(self):
        """REQ-203：VNC の認証の答えが、M17.1 の表と同じ。"""
        module = script_module()
        for password, challenge, answer in VNC_RESPONSES:
            with self.subTest(password=password):
                self.assertEqual(module.vnc_response(password, bytes.fromhex(challenge)), bytes.fromhex(answer))

    def test_wrong_password_is_not_retried(self):
        """REQ-204：認証に失敗したら、やり直さない。8文字より長いパスワードは、check で知らせる。"""
        with emulator() as emu:
            with workdir(emu_targets(emu, password="wrongpw1")) as cwd:
                code, result = run_emu(emu, cwd, "check", "--target", "emu")
            assert_failure(self, code, result, "F17")
            self.assertEqual(result.get("reason"), "Authentication failed")
            connects = events_of(emu, "connect")
            self.assertEqual(len(connects), 1, connects)
            self.assertEqual(connects[0]["auth"], "failed")
            # VNC のパスワードは、最初の8文字しか使われない
            with workdir(emu_targets(emu, password="operate1XYZ")) as cwd:
                code, result = run_emu(emu, cwd, "check", "--target", "emu")
            assert_success(self, code, result)
            self.assertTrue(any("8文字" in w for w in result["warnings"]), result["warnings"])

    def test_shared_flag(self):
        """REQ-205：ClientInit で、共有する（1）を送る。"""
        with emu_work() as (emu, cwd, run_folder):
            code, result = run_emu(emu, cwd, "screenshot", "--run", run_folder)
            assert_success(self, code, result)
            self.assertEqual(events_of(emu, "connect")[-1]["shared"], 1)
        steps = handshake() + [("until", 3), ("send", one_pixel())]
        with fake_work(steps, start=False) as (fake, cwd, _):
            code, result, _ = run(cwd, "check", "--target", "emu")
        assert_success(self, code, result)
        # 版の返事（12）、方式の選択（1）の次が ClientInit
        self.assertEqual(fake.received[13:14], b"\x01")

    def test_refused_or_closed(self):
        """REQ-206、REQ-803：理由の文を付けて断られたら F13、理由なしで切られたら F14。認証の失敗とは分ける。"""
        with emu_work(start=False) as (emu, cwd, _):
            with RawClient(emu.port) as client:
                client.handshake()
                code, result, _ = run(cwd, "check", "--target", "emu")
            emu.wait_idle()
            with self.subTest(case="エミュレータ"):
                assert_failure(self, code, result, "F13")
                self.assertEqual(result.get("reason"), "Another client is connected")
                self.assertTrue(events_of(emu, "refused"))
                self.assertNotEqual(result.get("error"), "auth_failed")
        steps = [("send", rfb_version(3, 3)), ("recv", 12),
                 ("send", u32(0) + string_block("Too many\x07 security failures"))]
        with fake_work(steps, start=False) as (fake, cwd, _):
            code, result, _ = run(cwd, "check", "--target", "emu")
        with self.subTest(case="3.3 の理由の文"):
            assert_failure(self, code, result, "F13")
            self.assertEqual(result.get("reason"), "Too many security failures")
            self.assertNotEqual(result.get("error"), "auth_failed")
        with fake_work(handshake() + [("close",)], start=False) as (fake, cwd, _):
            code, result, _ = run(cwd, "check", "--target", "emu")
        with self.subTest(case="ServerInit のあとで切る"):
            assert_failure(self, code, result, "F14")
            self.assertNotEqual(result.get("error"), "auth_failed")

    def test_cannot_connect(self):
        """REQ-207：断られた（F9）、ネットワークに出られない（F11）、名前解決できない（F10）を分ける。"""
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with workdir({"emu": {"host": "127.0.0.1", "port": port, "password": PASSWORD}}) as cwd:
            code, result, _ = run(cwd, "check", "--target", "emu")
            with self.subTest(case="閉じたポート"):
                assert_failure(self, code, result, "F9")
            cases = [
                ("ENETUNREACH", OSError(errno.ENETUNREACH, "Network is unreachable"), "F11"),
                ("EACCES", PermissionError(errno.EACCES, "Permission denied"), "F11"),
                ("gaierror", socket.gaierror(11001, "getaddrinfo failed"), "F10"),
            ]
            for name, error, number in cases:
                with mock.patch("socket.create_connection", side_effect=error):
                    code, result, _ = main_run(cwd, "check", "--target", "emu")
                with self.subTest(case=name):
                    assert_failure(self, code, result, number)

    def test_timeouts(self):
        """REQ-208、REQ-503：つなぐことと返事を待つことの上限は 10 秒。待つ操作の間は、返事がなくても誤りにしない。"""
        module = script_module()
        self.assertEqual(module.CONNECT_TIMEOUT, 10)
        self.assertEqual(module.READ_TIMEOUT, 10)
        # 受け付けてから、何も送らない
        with fake_work([], start=False) as (fake, cwd, _):
            began = time.perf_counter()
            code, result, _ = main_run(cwd, "check", "--target", "emu", patch={"READ_TIMEOUT": 1})
            elapsed = time.perf_counter() - began
        with self.subTest(case="返事がない"):
            # READ_TIMEOUT を 1 にしたので、目印の言葉「10 秒」は探さない（文が定数から作られれば「1 秒」になる）
            assert_failure(self, code, result, "F22", "秒", marks=False)
            self.assertTrue(0.95 <= elapsed <= 3, elapsed)  # 下の端は 0.05 秒の幅を引いた（10.1）
        # つなぐときの時間切れ。差し替えた CONNECT_TIMEOUT を、socket.create_connection を呼ぶときに読む（10.2）
        connect_calls = []

        def timed_out(*args, **kwargs):
            connect_calls.append((args, kwargs))
            raise socket.timeout("timed out")

        with workdir({"emu": {"host": "127.0.0.1", "port": 5900, "password": PASSWORD}}) as cwd:
            with mock.patch("socket.create_connection", side_effect=timed_out):
                code, result, _ = main_run(cwd, "check", "--target", "emu", patch={"CONNECT_TIMEOUT": 7})
        with self.subTest(case="つなぐときの時間切れ"):
            assert_failure(self, code, result, "F10")
            self.assertTrue(connect_calls, "socket.create_connection が呼ばれていません")
            for args, kwargs in connect_calls:
                # 時間の上限は、timeout の引数（名前で渡しても、2つ目の位置で渡してもよい）
                timeout = kwargs["timeout"] if "timeout" in kwargs else args[1] if len(args) > 1 else None
                self.assertEqual(timeout, 7, "socket.create_connection が受け取った時間の上限：%r %r" % (args, kwargs))
        # 何も変わらない画面で待つ。READ_TIMEOUT より長く待っても、F22 にしない
        with emu_work() as (emu, cwd, run_folder):
            code, result, _ = main_run(cwd, "wait", "still", "--still", "2", "--timeout", "3", "--run", run_folder,
                                       patch={"READ_TIMEOUT": 1})
            emu.wait_idle()
            with self.subTest(case="wait still"):
                assert_success(self, code, result)
                self.assertIs(result["met"], True)
                self.assertTrue(1.95 <= result["waited"] <= 2.6, result["waited"])
            code, result, _ = main_run(cwd, "wait", "change", "--timeout", "3", "--run", run_folder,
                                       patch={"READ_TIMEOUT": 1})
            emu.wait_idle()
            with self.subTest(case="wait change"):
                assert_failure(self, code, result, "F27")
                self.assertTrue(2.95 <= result["waited"] <= 3.6, result["waited"])


# ---- 画面を撮る ----

class AScreenTests(unittest.TestCase):
    """PNG、縮めた画像、全部の画素、画素の形式。"""

    def test_screenshot_saves_png(self):
        """REQ-301、REQ-302：画面を PNG で保存し、場所、大きさ、識別子を返す。800×480 は縮めない。"""
        with emu_work() as (emu, cwd, run_folder):
            code, result = run_emu(emu, cwd, "screenshot", "--run", run_folder)
            assert_success(self, code, result)
            original = Path(result["images"]["original"])
            self.assertTrue(original.is_absolute(), original)
            self.assertEqual(read_png(original), (800, 480, emu.rgb()))
            self.assertEqual(result["images"]["ai"], result["images"]["original"])
            self.assertEqual([name for name in png_files(original.parent) if name.endswith("_ai.png")], [])
            self.assertEqual(result["screen"]["id"], sha256(emu.rgb()))
            self.assertEqual(result["ai_view"], {"size": [800, 480], "scale": 1.0})

    def assert_downscaled(self, result, original, width, height, corners):
        """元の画像が original と同じで、AI に見せる画像が 5.1 の式で縮めたものと同じであることを確かめる。"""
        self.assertEqual(read_png(result["images"]["original"]), (width, height, original))
        aw, ah = ai_size(width, height)
        self.assertEqual(result["ai_view"]["size"], [aw, ah])
        self.assertNotEqual(result["images"]["ai"], result["images"]["original"])
        ai_width, ai_height, ai_rgb = read_png(result["images"]["ai"])
        self.assertEqual((ai_width, ai_height), (aw, ah))
        rnd = random.Random(1)
        points = list(corners) + [(rnd.randrange(aw), rnd.randrange(ah)) for _ in range(20)]
        for i, j in points:
            self.assertEqual(pixel_at(ai_rgb, aw, i, j), shrunk_pixel(original, width, height, aw, ah, i, j),
                             "AI に見せる画像の (%d, %d)" % (i, j))

    def fake_screen(self, width, height, rgb=None):
        """偽のサーバーが width×height の画面を送り、screenshot を動かす。(終了コード, 結果) を返す。

        rgb がなければ、ServerInit までを送る（F18 のため）。
        """
        steps = handshake(width=width, height=height)
        if rgb is not None:
            steps = steps + [("until", 3), ("send", frame(width, height, rgb))]
        with fake_work(steps) as (fake, cwd, run_folder):
            code, result, _ = run(cwd, "screenshot", "--run", run_folder)
        return code, result

    def fake_downscaled(self, width, height, rgb, corners, zoom=None):
        """偽のサーバーで撮り、縮めた画像を確かめる。zoom があれば、そのあとの zoom の結果を返す。"""
        steps = handshake(width=width, height=height) + [("until", 3), ("send", frame(width, height, rgb))]
        with fake_work(steps) as (fake, cwd, run_folder):
            code, result, _ = run(cwd, "screenshot", "--run", run_folder)
            assert_success(self, code, result)
            self.assert_downscaled(result, rgb, width, height, corners)
            if zoom is None:
                return result, None
            code, zoomed, _ = run(cwd, "zoom", *[str(v) for v in zoom], "--run", run_folder)
            assert_success(self, code, zoomed)
            return result, zoomed

    def test_large_screen_is_downscaled(self):
        """REQ-302、REQ-303、REQ-309：枠を超える画面は、縮めた画像を別に作る。1920×1080 と 1080×1920 までを扱う。"""
        # 1つ目：1920×1080 のエミュレータ
        with emu_work(size="1920x1080") as (emu, cwd, run_folder):
            code, result = run_emu(emu, cwd, "screenshot", "--run", run_folder)
            with self.subTest(case="1920x1080"):
                assert_success(self, code, result)
                self.assertEqual(result["ai_view"], {"size": [1456, 819], "scale": 0.758333})
                self.assert_downscaled(result, emu.rgb(), 1920, 1080, [(0, 0), (728, 409), (1455, 818)])
        # 2つ目、3つ目、7つ目、8つ目：大きすぎる画面
        for width, height in ((1921, 1080), (1920, 1081), (1081, 1920), (1080, 1921)):
            with self.subTest(case="%dx%d" % (width, height)):
                code, result = self.fake_screen(width, height)
                assert_failure(self, code, result, "F18")
                self.assertIn("size", result)
        # 4つ目、9つ目、10番目：枠に収まる画面は、縮めない
        for width, height in ((1280, 800), (768, 1024), (800, 1280)):
            with self.subTest(case="%dx%d" % (width, height)):
                code, result = self.fake_screen(width, height, uniform(width, height))
                assert_success(self, code, result)
                self.assertEqual(result["ai_view"], {"size": [width, height], "scale": 1.0})
                self.assertEqual(result["images"]["ai"], result["images"]["original"])
        # 5つ目：1280×1024（高さで決まる側の式）
        with self.subTest(case="1280x1024"):
            rgb = pattern(1280, 1024)
            result, zoomed = self.fake_downscaled(1280, 1024, rgb, [(0, 0), (512, 409), (1023, 818)],
                                                  zoom=(100, 100, 50, 40))
            self.assertEqual(result["ai_view"], {"size": [1024, 819], "scale": 0.8})
            self.assertEqual(zoomed["hmi_region"], hmi_region(100, 100, 50, 40, 1280, 1024, 1024, 819))
        # 6つ目：縦長の 1080×1920 のエミュレータ
        with emu_work(size="1080x1920") as (emu, cwd, run_folder):
            code, result = run_emu(emu, cwd, "screenshot", "--run", run_folder)
            with self.subTest(case="1080x1920"):
                assert_success(self, code, result)
                self.assertEqual(result["ai_view"], {"size": [819, 1456], "scale": 0.758333})
                self.assert_downscaled(result, emu.rgb(), 1080, 1920, [(0, 0), (409, 728), (818, 1455)])
        # 11番目：1024×1280（幅で決まる側の式）
        with self.subTest(case="1024x1280"):
            rgb = pattern(1024, 1280)
            result, zoomed = self.fake_downscaled(1024, 1280, rgb, [(0, 0), (409, 512), (818, 1023)],
                                                  zoom=(100, 100, 50, 40))
            self.assertEqual(result["ai_view"], {"size": [819, 1024], "scale": 0.799805})
            self.assertEqual(zoomed["hmi_region"], hmi_region(100, 100, 50, 40, 1024, 1280, 819, 1024))
            self.assertEqual(zoomed["hmi_region"], [125, 125, 63, 50])

    def test_full_frame_only(self):
        """REQ-304：全部の画素を受け取ってから保存する。一部だけなら F23。全部が同じ色なら uniform。"""
        top_half = fb_update(raw_rect(0, 0, 800, 240, encode_pixels(uniform(800, 240))))
        with fake_work(handshake() + [("until", 3), ("send", top_half)]) as (fake, cwd, run_folder):
            began = time.perf_counter()
            code, result, _ = main_run(cwd, "screenshot", "--run", run_folder, patch={"READ_TIMEOUT": 1})
            elapsed = time.perf_counter() - began
            with self.subTest(case="上半分だけ"):
                assert_failure(self, code, result, "F23")
                self.assertEqual(result.get("covered"), 50)
                self.assertTrue(0.95 <= elapsed <= 3, elapsed)  # 下の端は 0.05 秒の幅を引いた（10.1）
                self.assertEqual(png_files(cwd / run_folder / "images"), [])
        with emu_work(split=True) as (emu, cwd, run_folder):
            code, result = run_emu(emu, cwd, "screenshot", "--run", run_folder)
            with self.subTest(case="split"):
                assert_success(self, code, result)
                self.assertEqual(read_png(result["images"]["original"]), (800, 480, emu.rgb()))
                self.assertIs(result["screen"]["uniform"], False)
        steps = handshake() + [("until", 3), ("send", frame(800, 480, uniform(800, 480)))]
        with fake_work(steps) as (fake, cwd, run_folder):
            code, result, _ = run(cwd, "screenshot", "--run", run_folder)
            with self.subTest(case="全部が (10, 20, 30)"):
                assert_success(self, code, result)
                self.assertIs(result["screen"]["uniform"], True)
        with emu_work() as (emu, cwd, run_folder):
            code, result = run_emu(emu, cwd, "screenshot", "--run", run_folder)
            with self.subTest(case="既定のエミュレータ"):
                assert_success(self, code, result)
                self.assertIs(result["screen"]["uniform"], False)

    def fake_pixels(self, pf, width, height, data):
        """偽のサーバーが、形式 pf で知らせ、data（その形式のバイト）の画面を送る。(fake, 終了コード, 結果, 画像) を返す。"""
        steps = handshake(width=width, height=height, pf=pf) + [
            ("until", 3), ("send", fb_update(raw_rect(0, 0, width, height, data)))]
        with fake_work(steps) as (fake, cwd, run_folder):
            code, result, _ = run(cwd, "screenshot", "--run", run_folder)
            image = read_png(result["images"]["original"]) if code == 0 else None
        return fake, code, result, image

    def test_pixel_formats(self):
        """REQ-305：8、16、32 ビットのどれでも読む。カラーマップなら 32 ビットを求める。ほかは F19。"""
        # 1つ目：16 ビットのエミュレータ。各色を詰めて、v * 255 // 最大値 で広げた値
        with emu_work(pixel16=True) as (emu, cwd, run_folder):
            code, result = run_emu(emu, cwd, "screenshot", "--run", run_folder)
            with self.subTest(case="16 ビット"):
                assert_success(self, code, result)
                rgb = emu.rgb()
                expected = bytearray(len(rgb))
                for c, maximum in enumerate(PF16["max"]):
                    bits = maximum.bit_length()
                    table = bytes((v >> (8 - bits)) * 255 // maximum for v in range(256))
                    expected[c::3] = rgb[c::3].translate(table)
                self.assertEqual(read_png(result["images"]["original"]), (800, 480, bytes(expected)))
        # 2つ目：8 ビットの BGR233
        data = bytes([0x00, 0xFF, 0x07, 0x38, 0xC0, 0x5A, 0xA5, 0x3F])
        _, code, result, image = self.fake_pixels(BGR233, 4, 2, data)
        with self.subTest(case="BGR233"):
            assert_success(self, code, result)
            self.assertEqual(image, (4, 2, decode_pixels(data, BGR233)))
        # 3つ目：32 ビット、ビッグエンディアン
        rgb = random.Random(1).randbytes(16 * 8 * 3)
        _, code, result, image = self.fake_pixels(BE32, 16, 8, encode_pixels(rgb, BE32))
        with self.subTest(case="32 ビット、ビッグエンディアン"):
            assert_success(self, code, result)
            self.assertEqual(image, (16, 8, rgb))
        # 4つ目：トゥルーカラーでない 8 ビット。SetPixelFormat で 32 ビットを求めてから、画面を受け取る
        rgb = random.Random(2).randbytes(16 * 8 * 3)
        steps = handshake(width=16, height=8, pf=COLOUR_MAP8) + [("until", 3), ("send", frame(16, 8, rgb))]
        with fake_work(steps) as (fake, cwd, run_folder):
            code, result, _ = run(cwd, "screenshot", "--run", run_folder)
            image = read_png(result["images"]["original"]) if code == 0 else None
        with self.subTest(case="カラーマップ"):
            assert_success(self, code, result)
            set_pixel_formats = [body for kind, body in fake.messages if kind == 0]
            self.assertEqual(set_pixel_formats, [b"\x00\x00\x00\x00" + pixel_format(PF32)])
            self.assertEqual(image, (16, 8, rgb))
        # 5つ目と6つ目：読めない形式
        for name, pf in (("24 ビット", PF24), ("赤の最大値が 0", RED_MAX0)):
            with self.subTest(case=name):
                fake = FakeServer(handshake(pf=pf))
                with fake, workdir(emu_targets(fake, password=None)) as cwd:
                    run_folder = start_run(cwd)
                    code, result, _ = run(cwd, "screenshot", "--run", run_folder)
                assert_failure(self, code, result, "F19")


# ---- 後半（10.4 の表の test_encodings から後ろ）の道具 ----

GUIDE = SKILL / "reference" / "test-procedure.md"  # 手引き（8.2）。試験手順書の見本がある

# 失敗の一覧（3.8）を、error の名前から引く形にしたもの：error の名前 → (終了コード, 目印の言葉)
FAILURES_BY_ERROR = {error: (code, marks) for error, code, marks in FAILURES.values()}

# 操作の記録（log.jsonl）の行の項目と、その順（7.2）
LOG_KEYS = ["seq", "time", "version", "target", "step", "op", "args", "ok", "error", "message",
            "before", "after", "size", "ai_size", "images"]

# 4.5 のキーの表（23 個）
KEY_TABLE = {"Enter": 0xFF0D, "Tab": 0xFF09, "BackSpace": 0xFF08, "Escape": 0xFF1B, "Delete": 0xFFFF,
             "Left": 0xFF51, "Up": 0xFF52, "Right": 0xFF53, "Down": 0xFF54, "Home": 0xFF50, "End": 0xFF57}
KEY_TABLE.update({"F%d" % n: 0xFFBE + n - 1 for n in range(1, 13)})

CLOCK_AREA = (712, 8, 80, 32)  # エミュレータの時計の範囲（9.3）
VIEW_800 = {"size": [800, 480], "scale": 1.0}
VIEW_1920 = {"size": [1456, 819], "scale": 0.758333}
VIEW_PORTRAIT = {"size": [819, 1456], "scale": 0.758333}

# 3行の試験手順書（7.3 の形）。報告のテストと、試験手順書の形のテストで使う
REPORT_PROCEDURE = """# T-900 ポンプの報告のテスト

## 対象

エミュレータ 1.0.0

## 前提

メインの画面が出ている。

## 手順

| No | 操作 | 期待値 |
| --- | --- | --- |
| 1 | 「ポンプ」を押す | ポンプ操作の画面になる |
| 2 | 「運転」を押す | 表示灯が緑になる |
| 3 | 待つ | 運転中のまま |
"""


def call(cwd, *args, emu=None, env=None):
    """スクリプトを別のプロセスで動かす。emu があれば、エミュレータが切れたことを記録し終えるまで待つ（10.1）。"""
    result = run(cwd, *args, env=env)
    if emu is not None:
        emu.wait_idle()
    return result


def last_client(emu):
    """エミュレータの記録の、最後の connect の接続の番号。"""
    connects = events_of(emu, "connect")
    if not connects:
        raise AssertionError("エミュレータの記録に connect がありません")
    return connects[-1]["client"]


def crop(rgb, width, x, y, w, h):
    """RGB のバイトから、(x, y, w, h) の範囲を切り抜く。"""
    return b"".join(rgb[((y + r) * width + x) * 3:((y + r) * width + x + w) * 3] for r in range(h))


def enlarge(data, w, h, factor):
    """各画素を factor × factor にくり返して広げる（5.5）。"""
    out = bytearray()
    for r in range(h):
        row = data[r * w * 3:(r + 1) * w * 3]
        wide = b"".join(row[i:i + 3] * factor for i in range(0, len(row), 3))
        out += wide * factor
    return bytes(out)


def average(data):
    """範囲の色ごとの平均（5.6）。(和 + 画素の数 // 2) // 画素の数。"""
    n = len(data) // 3
    return [(sum(data[c::3]) + n // 2) // n for c in range(3)]


def xy_pattern(width, height):
    """x と y から作る模様の RGB のバイト。"""
    out = bytearray()
    for y in range(height):
        out += bytes(v for x in range(width) for v in (x & 0xFF, y & 0xFF, (x * 7 + y * 3) & 0xFF))
    return bytes(out)


def guide_sample():
    """手引き（reference/test-procedure.md）の ```markdown の囲みの中身（8.2 の見本）を返す。"""
    if not GUIDE.is_file():
        raise AssertionError("手引き %s がまだありません（実装の前）" % GUIDE)
    text = GUIDE.read_text(encoding="utf-8")
    found = re.findall(r"^```markdown\n(.*?)^```", text, re.S | re.M)
    if not found:
        raise AssertionError("手引きに ```markdown の囲みがありません")
    return found[0]


def title_of(procedure):
    """試験手順書の、最初の「# 」の行の残り（試験の名前。7.3）。"""
    for line in procedure.splitlines():
        if line.startswith("# "):
            return line[2:]
    raise AssertionError("見本に「# 」の行がありません")


def table_rows(text, header):
    """Markdown の text から、見出しの行が header の表の、区切りの行のあとの各行のセルの並びを返す。"""
    lines = text.splitlines()
    start = lines.index(header)
    rows = []
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        rows.append([cell.strip() for cell in line.strip()[1:-1].split("|")])
    return rows


class BCase(unittest.TestCase):
    """このファイルのテストの共通の部分。"""

    def setUp(self):
        if not SCRIPT.is_file():
            self.fail("スクリプト %s がまだありません（実装の前。10.8 の段 1）" % SCRIPT)

    def assert_ok(self, code, result):
        self.assertEqual(code, 0, result)
        self.assertIs(result["ok"], True, result)

    def assert_failure(self, code, result, error, *words):
        """失敗の結果が、3.8 のとおりか（error、終了コード、日本語の message、目印の言葉）。"""
        exit_code, marks = FAILURES_BY_ERROR[error]
        self.assertIs(result["ok"], False, result)
        self.assertEqual(result["error"], error, result)
        self.assertEqual(code, exit_code, result)
        self.assertRegex(result["message"], JAPANESE)
        for word in marks + list(words):
            self.assertIn(word, result["message"], result)

    def assert_no_input(self, emu):
        """エミュレータの記録に、ポインターとキーの知らせがない。"""
        self.assertEqual(events_of(emu, "pointer", "key"), [])


# ---- 画面（REQ-306〜REQ-309） ----

class BScreenTest(BCase):

    def test_encodings(self):
        """REQ-306：読める送り方として Raw と CopyRect だけを伝え、CopyRect を読み、ほかの送り方は F20 にする。"""
        with emulator() as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "screenshot", "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            encodings = events_of(emu, "set_encodings")
            self.assertTrue(encodings)
            self.assertEqual([e["encodings"] for e in encodings], [[1, 0]] * len(encodings))

        # 偽のサーバーが、Raw で画面全体を送り、tap のあとの変わった所を求める要求に CopyRect を送る
        base = xy_pattern(800, 480)
        steps = handshake() + [("until", 3), ("send", frame(800, 480, base)),
                               ("until", 3), ("send", fb_update(copy_rect(300, 200, 100, 50, 0, 0)))]
        expected = bytearray(base)
        for r in range(50):
            a, b = ((200 + r) * 800 + 300) * 3, (r * 800) * 3
            expected[a:a + 300] = base[b:b + 300]
        with FakeServer(steps) as fake, workdir(emu_targets(fake, password=None)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "tap", 400, 300, "--run", run_folder)
            self.assert_ok(code, result)
            self.assertIs(result["changed"], True)
            width, height, rgb = read_png(result["images"]["original"])
            self.assertEqual((width, height), (800, 480))
            self.assertTrue(rgb == bytes(expected), "CopyRect を当てた画素と違います")

        # 符号化 16（ZRLE）の四角形は F20
        steps = handshake() + [("until", 3), ("send", fb_update(rect_header(0, 0, 800, 480, 16) + bytes(64)))]
        with FakeServer(steps) as fake, workdir(emu_targets(fake, password=None)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "screenshot", "--run", run_folder)
            self.assert_failure(code, result, "protocol_error")

    def test_zoom(self):
        """REQ-307、REQ-309：保存した画面の一部を、2〜4倍に拡大して、別の PNG にする。HMI にはつながない。"""
        with emulator() as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "screenshot", "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            connects = len(events_of(emu, "connect"))
            truth = emu.rgb()

            code, result, _ = call(cwd, "zoom", 40, 80, 220, 100, "--factor", 3, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            width, height, rgb = read_png(result["image"])
            self.assertEqual((width, height), (660, 300))
            self.assertTrue(rgb == enlarge(crop(truth, 800, 40, 80, 220, 100), 220, 100, 3),
                            "元の画像の (40, 80, 220, 100) を3倍にしたものと違います")

            # 1600×960 は、1456×819 にも 819×1456 にも収まらない
            code, result, _ = call(cwd, "zoom", 0, 0, 800, 480, "--run", run_folder, emu=emu)
            self.assert_failure(code, result, "out_of_range")

            # 800×960 は 819×1456 に収まる（5.5）
            code, result, _ = call(cwd, "zoom", 0, 0, 400, 480, "--factor", 2, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            self.assertEqual(result["size"], [800, 960])

            # 820×960 は、どちらにも収まらない
            code, result, _ = call(cwd, "zoom", 0, 0, 410, 480, "--factor", 2, "--run", run_folder, emu=emu)
            self.assert_failure(code, result, "out_of_range")

            # 倍率 5 は範囲の外
            code, result, _ = call(cwd, "zoom", 0, 0, 10, 10, "--factor", 5, "--run", run_folder, emu=emu)
            self.assert_failure(code, result, "out_of_range")

            # 画面を撮る前の zoom は F29
            other = start_run(cwd, name="t2")
            code, result, _ = call(cwd, "zoom", 0, 0, 10, 10, "--run", other, emu=emu)
            self.assert_failure(code, result, "no_image")
            self.assertEqual(len(events_of(emu, "connect")), connects, "zoom が HMI につなぎました")

        with emulator(size="1920x1080") as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "screenshot", "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            connects = len(events_of(emu, "connect"))
            code, result, _ = call(cwd, "zoom", 100, 100, 50, 40, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            self.assertEqual(result["hmi_region"], [131, 131, 67, 54])  # 5.2 の式の値
            self.assertEqual(result["size"], [134, 108])
            self.assertEqual(result["ai_view"], VIEW_1920)
            self.assertEqual(result["screen"]["size"], [1920, 1080])
            width, height, rgb = read_png(result["image"])
            self.assertEqual((width, height), (134, 108))
            self.assertTrue(rgb == enlarge(crop(emu.rgb(), 1920, 131, 131, 67, 54), 67, 54, 2))
            self.assertEqual(len(events_of(emu, "connect")), connects, "zoom が HMI につなぎました")

    def test_color(self):
        """REQ-308、REQ-309：保存した画面の、1点か範囲の色を数値で返す。HMI にはつながない。"""
        with emulator(screen="pump") as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "tap", 120, 180, "--run", run_folder, emu=emu)  # 運転
            self.assert_ok(code, result)
            self.assertEqual(emu.state()["pump"], "running")
            connects = len(events_of(emu, "connect"))
            truth = emu.rgb()

            code, result, _ = call(cwd, "color", 220, 86, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            self.assertEqual(result["rgb"], [0, 200, 0])
            self.assertEqual(result["pixels"], 1)
            self.assertEqual(result["ai_view"], VIEW_800)
            self.assertEqual(result["screen"]["size"], [800, 480])

            code, result, _ = call(cwd, "color", 205, 71, 30, 30, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            self.assertEqual(result["rgb"], [0, 200, 0])
            self.assertIs(result["uniform"], True)
            self.assertEqual(result["pixels"], 900)

            code, result, _ = call(cwd, "color", 190, 70, 30, 30, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            self.assertIs(result["uniform"], False)
            self.assertEqual(result["rgb"], average(crop(truth, 800, 190, 70, 30, 30)))
            self.assertEqual(len(events_of(emu, "connect")), connects, "color が HMI につなぎました")

        with emulator(screen="pump") as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "screenshot", "--run", run_folder, emu=emu)  # 停止のまま
            self.assert_ok(code, result)
            code, result, _ = call(cwd, "color", 220, 86, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            self.assertEqual(result["rgb"], [96, 96, 96])

    def test_coordinates_are_ai_view(self):
        """REQ-309、REQ-303：座標は AI に見せた画像の座標で、スクリプトが HMI の座標に直して送る。"""
        cases = [
            ({"size": "1920x1080"}, (349, 243), (460, 321), VIEW_1920, [1920, 1080]),
            ({}, (150, 130), (150, 130), VIEW_800, [800, 480]),
            ({"size": "1080x1920"}, (220, 645), (290, 851), VIEW_PORTRAIT, [1080, 1920]),
        ]
        for switches, point, hmi, view, size in cases:
            with self.subTest(switches=switches), emulator(screen="main", **switches) as emu, \
                    workdir(emu_targets(emu)) as cwd:
                run_folder = start_run(cwd)
                code, result, _ = call(cwd, "tap", *point, "--run", run_folder, emu=emu)
                self.assert_ok(code, result)
                touches = events_of(emu, "touch")
                self.assertEqual(len(touches), 1)
                self.assertEqual((touches[0]["x"], touches[0]["y"]), hmi)
                self.assertEqual(touches[0]["target"], "to_pump")
                self.assertEqual(result["hmi_point"], list(hmi))
                self.assertEqual(result["ai_view"], view)
                self.assertEqual(result["screen"]["size"], size)


# ---- 操作（REQ-401〜REQ-410） ----

class BOperationTest(BCase):

    def test_tap(self):
        """REQ-401：位置の移動、押す、離すを、1回の接続の中で送り、離してから切る。"""
        with emulator() as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "tap", 150, 130, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            client = last_client(emu)
            pointers = [(e["x"], e["y"], e["mask"]) for e in events_of(emu, "pointer", client=client)]
            self.assertEqual(pointers, [(150, 130, 0), (150, 130, 1), (150, 130, 0)])
            touches = events_of(emu, "touch", client=client)
            self.assertEqual([t["target"] for t in touches], ["to_pump"])
            self.assertEqual(emu.state()["screen"], "pump")
            disconnects = events_of(emu, "disconnect", client=client)
            self.assertEqual([d["pressed_at_close"] for d in disconnects], [False])

    def test_outside_screen(self):
        """REQ-402：画面の外の座標は、何も送らずに F24 にする。"""
        cases = [
            ({}, [("tap", 800, 10), ("tap", -1, 5), ("drag", 10, 10, 10, 480), ("color", 799, 479, 2, 1),
                  ("zoom", 0, 0, 801, 1), ("wait", "still", "--region", 0, 0, 801, 10)]),
            ({"size": "1920x1080"}, [("tap", 1456, 0)]),
            ({"size": "1080x1920"}, [("tap", 819, 0), ("tap", 0, 1456)]),
        ]
        for switches, commands in cases:
            with emulator(**switches) as emu, workdir(emu_targets(emu)) as cwd:
                run_folder = start_run(cwd)
                code, result, _ = call(cwd, "screenshot", "--run", run_folder, emu=emu)  # color と zoom のための画面
                self.assert_ok(code, result)
                for command in commands:
                    with self.subTest(switches=switches, command=command):
                        code, result, _ = call(cwd, *command, "--run", run_folder, emu=emu)
                        self.assert_failure(code, result, "outside_screen")
                        self.assertIn("ai_view", result)
                self.assert_no_input(emu)

    def test_longpress(self):
        """REQ-403：指定の秒数（既定 2 秒、30 秒まで）押し続けてから離す。"""
        with emulator(screen="jog") as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "longpress", 140, 140, "--seconds", 2, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            client = last_client(emu)
            touch = events_of(emu, "touch", client=client)[-1]
            self.assertEqual(touch["target"], "jog")
            self.assertTrue(1900 <= touch["held_ms"] <= 2300, touch)
            # 押している間に moving、離したあと stopped
            pointers = events_of(emu, "pointer", client=client)
            press = next(e for e in pointers if e["mask"] & 1)
            release = next(e for e in pointers if e["seq"] > press["seq"] and not e["mask"] & 1)
            states = events_of(emu, "state")
            self.assertTrue([s for s in states if press["seq"] < s["seq"] < release["seq"] and s["jog"] == "moving"],
                            "押している間に jog が moving になっていません")
            after = [s for s in states if s["seq"] > release["seq"]]
            self.assertTrue(after and after[-1]["jog"] == "stopped", "離したあとに jog が stopped になっていません")

            code, result, _ = call(cwd, "longpress", 140, 140, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            touch = events_of(emu, "touch", client=last_client(emu))[-1]
            self.assertTrue(1900 <= touch["held_ms"] <= 2300, touch)

            for seconds in ("30.1", "0"):
                code, result, _ = call(cwd, "longpress", 1, 1, "--seconds", seconds, "--run", run_folder, emu=emu)
                self.assert_failure(code, result, "out_of_range")

    def test_drag(self):
        """REQ-404：始めの位置で押し、終わりの位置まで少しずつ動かしてから離す（既定 0.5 秒、10 秒まで）。"""
        with emulator(screen="jog") as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "drag", 40, 308, 460, 308, "--seconds", 0.5, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            touch = events_of(emu, "touch", client=last_client(emu))[-1]
            path = touch["path"]
            self.assertGreaterEqual(len(path), 10, path)
            xs = [p[0] for p in path]
            self.assertTrue(all(a < b for a, b in zip(xs, xs[1:])), "x が増えるだけになっていません：%r" % path)
            self.assertEqual(path[0], [40, 308])
            self.assertEqual(path[-1], [460, 308])
            self.assertTrue(450 <= touch["held_ms"] <= 900, touch)
            self.assertEqual(emu.state()["slider"], 70)

            code, result, _ = call(cwd, "drag", 40, 308, 100, 308, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            touch = events_of(emu, "touch", client=last_client(emu))[-1]
            self.assertTrue(450 <= touch["held_ms"] <= 900, touch)

            code, result, _ = call(cwd, "drag", 1, 1, 2, 2, "--seconds", 10.1, "--run", run_folder, emu=emu)
            self.assert_failure(code, result, "out_of_range")

    def test_release_even_on_failure(self):
        """REQ-405：押している途中で失敗しても、ボタンは最後に送った位置で離し、キーも離してから切る。

        エミュレータは、切られたときに、押したままのボタンを離して、最後に disconnect を記録する（9.2）。
        だから、pointer と disconnect の seq の順と、state()["jog"] が stopped であることは、スクリプトが
        離さなくても、そうなる。この2つは確かめない（10.4）。エミュレータは、ボタンを離しても pointer を記録しない。
        キーは、切られても離さない。
        """
        def broken_hold(raise_at, calls):
            """raise_at 回目の呼び出しで、思わぬ誤り（RuntimeError）を出す hold。呼んだ秒数を calls に足す。"""
            def hold(seconds):
                calls.append(seconds)
                if len(calls) == raise_at:
                    raise RuntimeError("テストが起こした誤り")
                time.sleep(seconds)
            return hold

        # (名前, エミュレータの始めの画面, 誤りを出す hold の回, 操作と引数)
        cases = [
            ("a", "jog", 2, ("longpress", 140, 140)),  # 2回目は、押したあとの待ち
            ("b", "jog", 5, ("drag", 40, 308, 460, 308, "--seconds", 1)),  # 5回目は、押して何回か動かしたあとの待ち
            ("c", "setting", 1, ("key", "Enter")),  # 1回目は、キーを押したあとの待ち（4.5）
        ]
        for name, screen, raise_at, command in cases:
            with self.subTest(case=name), emulator(screen=screen) as emu, workdir(emu_targets(emu)) as cwd:
                run_folder = start_run(cwd)
                calls = []
                code, result, _ = run_main(cwd, *command, "--run", run_folder,
                                           patch={"hold": broken_hold(raise_at, calls)})
                emu.wait_idle()
                self.assert_failure(code, result, "internal_error")
                self.assertGreaterEqual(len(calls), raise_at, "hold が %d 回呼ばれていません" % raise_at)
                client = last_client(emu)
                if name in ("a", "b"):
                    pointers = events_of(emu, "pointer", client=client)
                    disconnects = events_of(emu, "disconnect", client=client)
                    self.assertTrue(pointers and disconnects)
                    self.assertEqual(pointers[-1]["mask"], 0, "最後のポインターの知らせが、離したものではありません")
                    self.assertIs(disconnects[-1]["pressed_at_close"], False)
                if name == "b":
                    # 最後に送った位置で離す（4.5）
                    pressed = [e for e in pointers[:-1] if e["mask"] & 1]
                    self.assertTrue(pressed, "押した pointer がありません：%r" % pointers)
                    self.assertEqual((pointers[-1]["x"], pointers[-1]["y"]), (pressed[-1]["x"], pressed[-1]["y"]),
                                     "離した位置が、最後に押したまま送った位置と違います")
                if name == "c":
                    keys = events_of(emu, "key", client=client)
                    self.assertTrue(keys, "key の知らせがありません")
                    self.assertEqual((keys[-1]["keysym"], keys[-1]["down"]), (KEY_TABLE["Enter"], False),
                                     "最後のキーの知らせが、Enter を離したものではありません")

    def test_internal_error_hides_password(self):
        """REQ-104、REQ-603：思わぬ誤り（F34）の文とトレースバックに、パスワードの文字があれば、詳しく書かない。

        パスワードの所だけを *** に置き換えると、置き換えた場所から、パスワードが分かることがある（3.6）。
        エスケープした形（repr、JSON）も、ほかの接続先のパスワードも、隠す。型の名前にパスワードの文字があれば、型の名前も書かない。
        """
        def broken_hold(error):
            """1回目の呼び出しで error を出す hold。2回目からは、ふつうに眠る。"""
            calls = []

            def hold(seconds):
                calls.append(seconds)
                if len(calls) == 1:
                    raise error
                time.sleep(seconds)
            return hold

        def strings_in(value):
            """JSON を読んだ値の中の、文字の値の全部（dict と list の中も）。"""
            if isinstance(value, str):
                return [value]
            if isinstance(value, dict):
                return [s for v in value.values() for s in strings_in(v)]
            if isinstance(value, list):
                return [s for v in value for s in strings_in(v)]
            return []

        def tap_without_auth(targets, error):
            """認証なしのエミュレータで tap 400 300 を動かす。hold は、1回目の呼び出しで error を出す。

            targets は、エミュレータから設定の targets を作る関数。(終了コード, 結果, 標準エラー出力, log.jsonl の値) を返す。
            設定ファイルは workdir が json.dumps で書くので、\\ と " を含むパスワードも、そのまま読まれる。
            """
            with emulator(auth=False) as emu, workdir(targets(emu)) as cwd:
                run_folder = start_run(cwd)
                code, result, stderr = run_main(cwd, "tap", 400, 300, "--run", run_folder,
                                                patch={"hold": broken_hold(error)})
                emu.wait_idle()
                values = [s for line in read_log(cwd, run_folder) for s in strings_in(line)]
            return code, result, stderr, values

        # 1つ目：設定のパスワードは operate1（既定のエミュレータのとおり）。誤りの文に、パスワードがある
        with emulator() as emu, workdir(emu_targets(emu, password=PASSWORD)) as cwd:
            run_folder = start_run(cwd)
            code, result, stderr = run_main(cwd, "tap", 400, 300, "--run", run_folder,
                                            patch={"hold": broken_hold(RuntimeError("x %s y" % PASSWORD))})
            emu.wait_idle()
            log_text = (cwd / run_folder / "log.jsonl").read_text(encoding="utf-8")
        with self.subTest(case="誤りの文にパスワード"):
            self.assert_failure(code, result, "internal_error", "RuntimeError", "詳しくは書きません")
            self.assertNotIn(PASSWORD, stdout_text(result))
            self.assertNotIn(PASSWORD, json.dumps(result, ensure_ascii=False))
            self.assertNotIn(PASSWORD, stderr)
            self.assertNotIn(PASSWORD, log_text)
            self.assertIn("RuntimeError", stderr)
            self.assertIn("詳しくは書きません", stderr)
            # パスワードの所だけを *** に置き換えた文も、書かない（3.6。型の名前と「…」だけを書く）。
            # 標準出力、標準エラー出力、log.jsonl のどこにもない
            self.assertNotIn("***", stdout_text(result))
            self.assertNotIn("***", stderr)
            self.assertNotIn("***", log_text)

        # 2つ目：認証なしのエミュレータ（パスワードは使われない）。設定のパスワードは line。
        # Python のトレースバックには、どの行にも line があるので、パスワードの文字を含む（3.6）
        with emulator(auth=False) as emu, workdir(emu_targets(emu, password="line")) as cwd:
            run_folder = start_run(cwd)
            code, result, stderr = run_main(cwd, "tap", 400, 300, "--run", run_folder,
                                            patch={"hold": broken_hold(RuntimeError("boom"))})
            emu.wait_idle()
        with self.subTest(case="トレースバックにパスワードの文字"):
            self.assert_failure(code, result, "internal_error", "RuntimeError", "詳しくは書きません")
            self.assertNotIn("line", stderr)
            self.assertNotIn("***", stderr)
            # 型の名前と「…」だけを書く（3.6）
            self.assertIn("RuntimeError", stderr)
            self.assertIn("詳しくは書きません", stderr)

        # 3つ目から7つ目と9つ目：誤りの文に、パスワードの、そのままの形かエスケープした形（repr、JSON）がある。
        # 7つ目は、使わない接続先 b のパスワード（設定ファイルのどの接続先の password も隠す。3.6）。
        # 9つ目は、JSON だけが " の前に \ を付ける形（repr の形とは違う）
        backslash = "ab\\cd123"  # ab\cd123（repr と JSON では、\ が \\ になる）
        quotes = "it's\"ok1"  # it's"ok1（repr では ' の前に、JSON では " の前に \ が付く）
        other = "zz9secret"
        # 9つ目の誤りの文（JSON の形）には、そのままの形も repr の形もない
        self.assertNotIn(quotes, json.dumps(quotes))
        self.assertNotIn(repr(quotes), json.dumps(quotes))
        cases = [
            # (名前, 設定の targets を作る関数, 隠すパスワード, hold が出す誤り)
            ("3", lambda emu: emu_targets(emu, password=backslash), backslash, KeyError(backslash)),
            ("4", lambda emu: emu_targets(emu, password=backslash), backslash, RuntimeError("%r" % backslash)),
            ("5", lambda emu: emu_targets(emu, password=backslash), backslash,
             RuntimeError("%r" % backslash.encode("ascii"))),
            ("6", lambda emu: emu_targets(emu, password=quotes), quotes, KeyError(quotes)),
            ("7", lambda emu: {**emu_targets(emu, password=None), **emu_targets(emu, name="b", password=other)},
             other, RuntimeError("x %s y" % other)),
            ("9", lambda emu: emu_targets(emu, password=quotes), quotes, RuntimeError(json.dumps(quotes))),
        ]
        for name, targets, password, error in cases:
            with self.subTest(case=name, password=password, error=repr(error)):
                code, result, stderr, values = tap_without_auth(targets, error)
                self.assert_failure(code, result, "internal_error", "詳しくは書きません")
                self.assertIn("詳しくは書きません", stderr)
                # 標準出力（JSON を読んだ message）、標準エラー出力、log.jsonl（JSON を読んだ値）のどの文にも、
                # パスワードの文字そのものがない。また、どの文も、\ を除くと、\ を除いたパスワードを含まない
                # （エスケープした形を、引用符のあるなしにかかわらず見つけるため。3.6）
                bare = password.replace("\\", "")
                texts = [("標準出力の message", result["message"]), ("標準エラー出力", stderr)] + \
                        [("log.jsonl の値", value) for value in values]
                for where, text in texts:
                    self.assertNotIn(password, text, "%s に、パスワードの文字そのものがあります" % where)
                    self.assertNotIn(bare, text.replace("\\", ""),
                                     "%s に、\\ を除くと、\\ を除いたパスワードになる所があります" % where)

        # 8つ目：パスワードが Error。型の名前（RuntimeError）にもパスワードの文字があるので、型の名前も書かない（3.6）
        with self.subTest(case="8"):
            code, result, stderr, _ = tap_without_auth(lambda emu: emu_targets(emu, password="Error"),
                                                       RuntimeError("boom"))
            self.assert_failure(code, result, "internal_error", "詳しくは書きません")
            self.assertIn("詳しくは書きません", stderr)
            self.assertNotIn("Error", result["message"])
            self.assertNotIn("Error", stderr)

    def test_release_when_stopped_from_outside(self):
        """REQ-405：長押しの途中で外から止められても（SIGTERM、SIGINT、SIGHUP。Windows では CTRL_BREAK）、離してから切り、F35 を返す。"""
        if sys.platform == "win32":
            signals = [("CTRL_BREAK_EVENT", signal.CTRL_BREAK_EVENT)]
            options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        else:
            signals = [(name, getattr(signal, name)) for name in ("SIGTERM", "SIGINT", "SIGHUP")]
            options = {}
        for name, number in signals:
            with self.subTest(signal=name), emulator(screen="jog") as emu, workdir(emu_targets(emu)) as cwd:
                run_folder = start_run(cwd)
                args = [sys.executable, str(SCRIPT), "longpress", "140", "140", "--seconds", "5", "--run", run_folder]
                # 利用者の Ctrl+C は、SIGINT を無視していないプロセスに届く（3.9）。テストのプロセスが、SIGINT を
                # 無視するように起動されたとき（シェルの背景のジョブなど）も、子は無視せずに始まるようにする。
                # 無視は子に受け継がれるが、関数の扱いは、子では既定の扱いに戻る。替えるのは、子を起動するあいだだけ
                sigint_ignored = name == "SIGINT" and signal.getsignal(signal.SIGINT) == signal.SIG_IGN
                if sigint_ignored:
                    signal.signal(signal.SIGINT, signal.default_int_handler)
                try:
                    process = subprocess.Popen(args, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                               stderr=subprocess.PIPE, **options)
                finally:
                    if sigint_ignored:
                        signal.signal(signal.SIGINT, signal.SIG_IGN)
                old_break = None  # Windows で、このテストのプロセスの SIGBREAK の扱いを替えたときの、前の扱い
                try:
                    # 押した（mask 1）ことが、エミュレータの記録に出てから、知らせを送る（10.1）
                    def pressed_or_ended():
                        return [e for e in events_of(emu, "pointer") if e["mask"] & 1] or process.poll() is not None

                    wait_for(pressed_or_ended, timeout=30, what="エミュレータの記録に、押した pointer が出ること")
                    ended_early = process.poll() is not None
                    began = time.perf_counter()
                    if not ended_early:
                        if sys.platform == "win32":
                            # 子がもう終わっていると、CTRL_BREAK が、このテストのプロセスにも届くことがある。
                            # テストの全体が止まらないよう、終わるまで受けて捨てる。前の扱いが Python の外で
                            # 付けたもの（None）なら、既定の扱いに戻す
                            old_break = signal.signal(signal.SIGBREAK, lambda *args: None) or signal.SIG_DFL
                        os.kill(process.pid, number)
                    try:
                        stdout, stderr = process.communicate(timeout=15)
                    except subprocess.TimeoutExpired:
                        self.fail("知らせを送ってから 15 秒たっても、スクリプトが終わりません")
                    elapsed = time.perf_counter() - began
                finally:
                    if process.poll() is None:  # 終わらないときは、テストが止まらないよう、強く止める
                        process.kill()
                        process.communicate()
                    if old_break is not None:
                        signal.signal(signal.SIGBREAK, old_break)
                emu.wait_idle()
                stderr = stderr.decode("utf-8", "replace")
                self.assertFalse(ended_early, "知らせを送る前に、スクリプトが終わりました：%r\n%s" % (stdout[:500], stderr))
                # 3 秒の確かめは、ほかと分ける。遅いだけのときも、ほかの結果が見えるようにする
                with self.subTest(check="3 秒以内"):
                    self.assertLessEqual(elapsed, 3, "知らせから終わるまで、%.2f 秒かかりました" % elapsed)
                with self.subTest(check="結果と記録"):
                    self.assertEqual(process.returncode, 1, "標準出力：%r\n標準エラー出力：%s" % (stdout[:500], stderr))
                    result = check_output(stdout, stderr)  # run と同じく、ASCII の1行の JSON 1つか
                    self.assert_failure(process.returncode, result, "interrupted")
                    self.assertEqual(stderr, "", "外から止められたときは、標準エラー出力に何も書かない（3.6）")
                    self.assertEqual(read_log(cwd, run_folder)[-1]["error"], "interrupted")
                with self.subTest(check="離してから切る"):
                    # seq の順と state()["jog"] は、test_release_even_on_failure と同じ理由で、確かめない（10.4）
                    client = last_client(emu)
                    pointers = events_of(emu, "pointer", client=client)
                    disconnects = events_of(emu, "disconnect", client=client)
                    self.assertTrue(pointers and disconnects)
                    self.assertEqual(pointers[-1]["mask"], 0, "最後のポインターの知らせが、離したものではありません")
                    self.assertIs(disconnects[-1]["pressed_at_close"], False)

    def test_stop_message_says_what_was_done(self):
        """REQ-017、REQ-405：F35 の文は、押したかどうかで変わる。main() は、終わるときに、止める知らせの扱いを戻す。"""
        # 確かめるのは、この3つ（10.4）
        names = [name for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)]
        # 戻す後始末は、main() が付けるもの全部（Windows の SIGBREAK も。3.9）
        cleanup = [name for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK") if hasattr(signal, name)]

        def handlers():
            return {name: signal.getsignal(getattr(signal, name)) for name in cleanup}

        def interrupted_longpress(cwd, run_folder, raise_at):
            """hold を、raise_at 回目の呼び出しで KeyboardInterrupt を出すものに差し替えて、longpress 140 140。

            (終了コード, 結果, hold を呼んだ回数, 動かす前の扱い, 動かした後の扱い) を返す。
            KeyboardInterrupt が main() の外に出たときは、終了コードと結果を None にする。
            """
            calls = []

            def interrupted_hold(seconds):
                calls.append(seconds)
                if len(calls) == raise_at:
                    raise KeyboardInterrupt
                time.sleep(seconds)

            code, result = None, None
            before = handlers()
            timers = {t for t in threading.enumerate() if isinstance(t, threading.Timer)}
            try:
                code, result, _ = run_main(cwd, "longpress", 140, 140, "--run", run_folder,
                                           patch={"hold": interrupted_hold})
            except KeyboardInterrupt:
                pass  # main() の外に出た。unittest の全体が止まらないよう、ここで受けて、呼んだ側で失敗にする
            finally:
                # 監視タイマー（3.7）が残っていれば、60 秒後にテストのプロセスを終えるので、止めておく
                for thread in threading.enumerate():
                    if isinstance(thread, threading.Timer) and thread not in timers:
                        thread.cancel()
                after = handlers()
                # 扱いが戻っていなければ、ほかのテストに響かないよう、ここで戻す（戻っていたかは、呼んだ側で確かめる）。
                # 前の扱いが Python の外で付けたもの（None）なら、戻せない
                for name in cleanup:
                    if after[name] is not before[name] and before[name] is not None:
                        signal.signal(getattr(signal, name), before[name])
            return code, result, len(calls), before, after

        def assert_restored(case, before, after):
            for name in names:
                with self.subTest(case=case, signal=name):
                    self.assertTrue(after[name] is before[name] or after[name] == before[name],
                                    "%s の扱いが、動かす前と違います（前：%r、後：%r）" % (name, before[name], after[name]))

        escaped = "KeyboardInterrupt が main() の外に出ました（3.9 では F35 の結果を返す）"
        with emulator(screen="jog") as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            # (a) 1回目の hold（押す前の 0.05 秒の待ち。4.5）で止められる。まだ何も押していない
            code, result, calls, before, after = interrupted_longpress(cwd, run_folder, 1)
            emu.wait_idle()
            with self.subTest(case="a"):
                if result is None:
                    self.fail(escaped)
                self.assertGreaterEqual(calls, 1, "hold が呼ばれていません")
                self.assert_failure(code, result, "interrupted", "押していません", "screenshot")
                self.assertEqual([e for e in events_of(emu, "pointer") if e["mask"] & 1], [])
            assert_restored("a", before, after)
            # (b) 2回目の hold（押したあとの待ち）で止められる。離してから切る
            code, result, calls, before, after = interrupted_longpress(cwd, run_folder, 2)
            emu.wait_idle()
            with self.subTest(case="b"):
                if result is None:
                    self.fail(escaped)
                self.assertGreaterEqual(calls, 2, "hold が2回呼ばれていません")
                self.assert_failure(code, result, "interrupted", "離してから切りました")
                # その接続の pointer の最後が mask 0。seq の順は、確かめない（test_release_even_on_failure と同じ理由。10.4）
                pointers = events_of(emu, "pointer", client=last_client(emu))
                self.assertTrue(pointers)
                self.assertEqual(pointers[-1]["mask"], 0, "最後のポインターの知らせが、離したものではありません")
            assert_restored("b", before, after)

    def test_type_ascii_only(self):
        """REQ-406：入れられるのは ASCII の表示できる文字だけ。ほかの文字があれば、何も送らずに F25 にする。"""
        with emulator(screen="setting") as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "type", "--text", "45.5", "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            keys = [(e["keysym"], e["down"]) for e in events_of(emu, "key", client=last_client(emu))]
            expected = []
            for keysym in (0x34, 0x35, 0x2E, 0x35):
                expected += [(keysym, True), (keysym, False)]
            self.assertEqual(keys, expected)
            self.assertEqual(emu.state()["entry"], "45.5")

            connects = len(events_of(emu, "connect"))
            code, result, _ = call(cwd, "type", "--text", "4あ", "--run", run_folder, emu=emu)
            self.assert_failure(code, result, "not_ascii", "あ")
            self.assertEqual(len(events_of(emu, "connect")), connects, "F25 のときに HMI につなぎました")

            for text in ("", "1" * 201):
                code, result, _ = call(cwd, "type", "--text", text, "--run", run_folder, emu=emu)
                self.assert_failure(code, result, "out_of_range")

            code, result, _ = call(cwd, "type", "--text=-1", "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            keys = events_of(emu, "key", client=last_client(emu))
            self.assertEqual(keys[0]["keysym"], 0x2D)

    def test_keys(self):
        """REQ-407：決まった名前のキー（4.5 の表）を押して離す。"""
        self.assertEqual(load_script().KEYS, KEY_TABLE)
        self.assertEqual(len(KEY_TABLE), 23)
        with emulator(screen="setting") as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "type", "--text", "45.5", "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            for name in ("Enter", "BackSpace", "F1"):
                code, result, _ = call(cwd, "key", name, "--run", run_folder, emu=emu)
                self.assert_ok(code, result)
                self.assertEqual(result["key"], name)
                keys = [(e["keysym"], e["down"]) for e in events_of(emu, "key", client=last_client(emu))]
                self.assertEqual(keys, [(KEY_TABLE[name], True), (KEY_TABLE[name], False)], name)
                if name == "Enter":
                    self.assertEqual(emu.state()["setpoint"], "45.5")
            code, result, _ = call(cwd, "key", "enter", "--run", run_folder, emu=emu)
            self.assert_failure(code, result, "unknown_key")

    def test_operations_return_after_screen(self):
        """REQ-408：操作のあと、画面が落ち着くのを待ってから撮り、操作の前から変わったかと一緒に返す。"""
        with emulator() as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "screenshot", "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            main_id = sha256(emu.rgb())
            code, result, _ = call(cwd, "tap", 150, 130, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            self.assertEqual(emu.state()["screen"], "pump")
            self.assertEqual(result["before"], main_id)
            self.assertEqual(result["screen"]["id"], sha256(emu.rgb()))
            self.assertIs(result["changed"], True)
            self.assertIs(result["settled"], True)
            self.assertTrue(Path(result["images"]["original"]).is_file())

        # 反応の遅い HMI（離してから 0.8 秒で変わる）でも、変わったあとの画面を撮る。
        # 変わった時刻から SETTLE_STILL（0.5 秒）待ってから切る。touch は離したときに記録される（9.6）ので、
        # disconnect との差は 0.8 + 0.5 秒ほど。下の端は 0.05 秒の幅を引いた（10.1）
        with emulator(delay=0.8) as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "tap", 150, 130, "--run", run_folder, emu=emu)
            with self.subTest(case="反応の遅い HMI"):
                self.assert_ok(code, result)
                self.assertEqual(emu.state()["screen"], "pump")  # emu.rgb() がポンプの画面であること
                self.assertEqual(result["screen"]["id"], sha256(emu.rgb()), "撮った画面が、ポンプの画面ではありません")
                self.assertIs(result["changed"], True)
                self.assertIs(result["settled"], True)
                client = last_client(emu)
                touches = events_of(emu, "touch", client=client)
                disconnects = events_of(emu, "disconnect", client=client)
                self.assertTrue(touches and disconnects)
                gap = disconnects[-1]["t"] - touches[-1]["t"]
                self.assertTrue(1.25 <= gap <= 2.5, "disconnect と touch の時刻の差 %.3f 秒が 1.25〜2.5 の外です" % gap)

        # 時計が 1 秒ごとに変わるので、1.5 秒変わらないことがない。SETTLE_MAX の 3 秒で、落ち着かないまま撮る。
        # 失敗ではない（4.6）
        with emulator(clock=True) as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = run_main(cwd, "tap", 400, 300, "--run", run_folder,
                                       patch={"SETTLE_STILL": 1.5, "SETTLE_MAX": 3})
            emu.wait_idle()
            with self.subTest(case="落ち着かない画面"):
                self.assertEqual(code, 0, result)
                self.assertIs(result["ok"], True, result)
                self.assertIs(result["settled"], False, result)
                self.assertIn("落ち着きませんでした", result["message"])
                self.assertIn("3 秒", result["message"])

    def test_unchanged_screen_has_reasons(self):
        """REQ-409：操作の前後で画面が変わらなかったときは、そのことと、考えられる理由を返す。"""
        reasons = ["見るだけ", "操作の権利", "ボタンのない所"]
        with emulator() as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "tap", 400, 300, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            self.assertIs(result["changed"], False)
            self.assertIsNone(result["changed_box"])
            for word in reasons:
                self.assertIn(word, result["message"])

        with emulator() as emu, workdir(emu_targets(emu, password=VIEW_PASSWORD)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "tap", 150, 130, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            self.assertIs(result["changed"], False)
            self.assertIsNone(result["changed_box"])
            for word in reasons:
                self.assertIn(word, result["message"])
            touches = events_of(emu, "touch")
            self.assertEqual([t["ignored"] for t in touches], ["view_only"])
            self.assertEqual(emu.state()["screen"], "main")

        with emulator(clock=True) as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "tap", 400, 300, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            self.assertIs(result["changed"], True)
            x, y, w, h = result["changed_box"]
            cx, cy, cw, ch = CLOCK_AREA
            self.assertTrue(cx <= x and cy <= y and x + w <= cx + cw and y + h <= cy + ch,
                            "changed_box %r が時計の範囲 %r の中にありません" % (result["changed_box"], CLOCK_AREA))

    def test_step_number(self):
        """REQ-410：操作に、試験手順書の行の番号（--step）を付けられる。"""
        with emulator() as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            for step, expected in (("3", "3"), ("2-1", "2-1"), (None, None)):
                extra = [] if step is None else ["--step", step]
                code, result, _ = call(cwd, "tap", 400, 300, *extra, "--run", run_folder, emu=emu)
                self.assert_ok(code, result)
                self.assertEqual(result["step"], expected)
                self.assertEqual(read_log(cwd, run_folder)[-1]["step"], expected)
            code, result, _ = call(cwd, "tap", 400, 300, "--step", "a b", "--run", run_folder, emu=emu)
            self.assert_failure(code, result, "out_of_range")


# ---- 待つこと（REQ-501〜REQ-504） ----

class BWaitTest(BCase):

    def assert_waited(self, result, low, high):
        self.assertTrue(low <= result["waited"] <= high, "waited %r が %s〜%s の外です" % (result["waited"], low, high))

    def test_wait_change(self):
        """REQ-501：画面が変わるまで待ち、変わった画面を撮る。"""
        with emulator() as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            errors = []

            def alarm_later():
                # スクリプトがつないだ（connect）あとに、警報の窓を出す（10.1）
                try:
                    wait_event(emu, "connect", count=1, timeout=30)
                    time.sleep(0.5)
                    emu.show_alarm()
                except Exception as e:  # スレッドの誤りは、あとでテストの失敗にする
                    errors.append(e)

            thread = threading.Thread(target=alarm_later, daemon=True)
            thread.start()
            code, result, _ = call(cwd, "wait", "change", "--run", run_folder, emu=emu)
            thread.join(5)
            self.assertEqual(errors, [])
            self.assert_ok(code, result)
            self.assertIs(result["met"], True)
            self.assert_waited(result, 0.3, 3)
            self.assertEqual(emu.state()["popup"], "alarm")
            _, _, rgb = read_png(result["images"]["original"])
            self.assertTrue(rgb == emu.rgb(), "撮った画面が、警報の窓の出た画面ではありません")

    def test_wait_still(self):
        """REQ-501、REQ-503：画面が決めた時間（既定 1 秒）変わらなくなるまで待つ。"""
        with emulator() as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "wait", "still", "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            self.assertIs(result["met"], True)
            self.assert_waited(result, 0.95, 2.0)

        with emulator(clock=True) as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "wait", "still", "--still", 1.5, "--timeout", 3, "--run", run_folder, emu=emu)
            self.assert_failure(code, result, "wait_timeout")
            code, result, _ = call(cwd, "wait", "still", "--still", 1.5, "--timeout", 5, "--region", 0, 48, 800, 432,
                                   "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            self.assertIs(result["met"], True)
            self.assert_waited(result, 1.45, 2.5)

    def test_wait_time(self):
        """REQ-501：決めた秒数だけ待ってから、画面を撮る。"""
        with emulator() as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "wait", "time", "--seconds", 1, "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            self.assertIs(result["met"], True)
            self.assert_waited(result, 0.95, 1.6)
            self.assertTrue(Path(result["images"]["original"]).is_file())

            code, result, _ = call(cwd, "wait", "time", "--run", run_folder, emu=emu)
            self.assert_failure(code, result, "bad_arguments")
            code, result, _ = call(cwd, "wait", "time", "--seconds", 1, "--region", 0, 0, 10, 10, "--run", run_folder,
                                   emu=emu)
            self.assert_failure(code, result, "bad_arguments")

    def test_wait_region(self):
        """REQ-502：見る範囲を指定できる。範囲の外の変化（時計）では、変わったとしない。"""
        with emulator(clock=True) as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "wait", "change", "--region", 0, 48, 800, 432, "--timeout", 2,
                                   "--run", run_folder, emu=emu)
            self.assert_failure(code, result, "wait_timeout")

            code, result, _ = call(cwd, "wait", "change", "--region", 700, 0, 100, 48, "--timeout", 3,
                                   "--run", run_folder, emu=emu)
            self.assert_ok(code, result)
            self.assertIs(result["met"], True)
            self.assertLessEqual(result["waited"], 2)
            self.assertEqual(result["region"], [700, 0, 100, 48])

    def test_wait_limits(self):
        """REQ-503：待つ時間の上限（既定 30 秒、50 秒まで）と、落ち着いたと見なす時間（既定 1 秒）。操作のあとの落ち着き待ちの定数も見る。"""
        module = load_script()
        constants = [module.WAIT_DEFAULT, module.WAIT_MAX, module.STILL_DEFAULT,
                     module.SETTLE_MIN, module.SETTLE_STILL, module.SETTLE_MAX]
        self.assertEqual(constants, [30, 50, 1, 1.0, 0.5, 5.0])
        with emulator() as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            for args in (("change", "--timeout", "50.1"), ("still", "--still", "2", "--timeout", "1"),
                         ("time", "--seconds", "51"), ("change", "--timeout", "0")):
                with self.subTest(args=args):
                    code, result, _ = call(cwd, "wait", *args, "--run", run_folder, emu=emu)
                    self.assert_failure(code, result, "out_of_range")
            self.assertEqual(events_of(emu, "connect"), [], "範囲の外の値で、HMI につなぎました")

    def test_wait_not_met_is_not_success(self):
        """REQ-504：上限までに条件を満たさなかったときは、成功と区別して返す。そのときも画面は撮る。"""
        with emulator() as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            code, result, _ = call(cwd, "wait", "change", "--timeout", 1, "--run", run_folder, emu=emu)
            self.assert_failure(code, result, "wait_timeout")
            self.assertIs(result["met"], False)
            self.assertTrue(Path(result["images"]["original"]).is_file())
            line = read_log(cwd, run_folder)[-1]
            self.assertIs(line["ok"], False)
            self.assertEqual(line["error"], "wait_timeout")
            self.assertTrue(line["images"], "操作の記録の行に、画像がありません")
            for name in line["images"]:
                self.assertTrue((cwd / run_folder / name).is_file(), name)

    def test_request_pace(self):
        """REQ-801、REQ-501：変わらない画面にすぐ答える HMI にも、変わった所を求める要求を、休みなく送り続けない。止めもしない。

        画素の変わらない答えのあとは、前の要求から REQUEST_GAP（0.05 秒）たつまで、次の要求を送らない（4.6、4.7）。
        待つ操作（wait change）にも、操作のあとの落ち着き待ち（tap）にも、かかる。
        どちらも、1 秒ほど待つ。要求は、1 秒に 20 ほどになる（Windows の時計の刻みでも 16 ほど）。
        偽のサーバーは、変わった所を求める要求に 40 回まで、すぐに答える。
        間を空けないスクリプトは、40 回の答えを受けて、41 の要求を送る（上の数 30 で分かる）。
        変わらない答えのあとに、要求を止めてしまうスクリプトは、要求が 1 つになる（下の数 5 で分かる）。
        """
        width, height = 8, 8
        rgb = pattern(width, height)
        low, high = 5, 30  # 変わった所を求める要求の数の、下と上（10.4）
        answer_count = 40  # 偽のサーバーが、すぐに答える回数。上の数より多い
        self.assertGreater(answer_count, high)
        empty = fb_update()  # 四角形が 0 の FramebufferUpdate
        same = fb_update(raw_rect(0, 0, 1, 1, encode_pixels(rgb[:3])))  # 前と同じ画素の、1×1 の Raw の四角形
        cases = [
            # (名前, 変わった所を求める要求への答え, 操作と引数)
            ("a", empty, ("wait", "change", "--timeout", 1)),
            ("b", same, ("wait", "change", "--timeout", 1)),
            ("c", empty, ("tap", 4, 4)),  # (a) と同じ偽のサーバー。落ち着き待ちにも REQUEST_GAP がかかる（4.6）
        ]
        for name, answer, command in cases:
            # 最初の画面の要求に画面全体を送り、そのあとの要求には、来るたびにすぐ答える
            steps = handshake(version="3.8", security=1, width=width, height=height) + [
                ("until", 3), ("send", frame(width, height, rgb))] + [("until", 3), ("send", answer)] * answer_count
            with self.subTest(case=name), FakeServer(steps) as fake, workdir(emu_targets(fake, password=None)) as cwd:
                run_folder = start_run(cwd)
                code, result, _ = call(cwd, *command, "--run", run_folder)
                fake.wait(5)
                if name == "c":
                    # 画面は変わらないので、離してから SETTLE_MIN（1 秒）で落ち着く（4.6）
                    self.assert_ok(code, result)
                    self.assertIs(result["changed"], False, result)
                    self.assertIs(result["settled"], True, result)
                else:
                    self.assert_failure(code, result, "wait_timeout")
                incremental = [r for r in update_requests(fake.messages) if r[0] == 1]
                self.assertLessEqual(len(incremental), high,
                                     "変わった所を求める要求を、1 秒ほどの間に %d 送りました（間を空けていません）"
                                     % len(incremental))
                self.assertGreaterEqual(len(incremental), low,
                                        "変わった所を求める要求が、%d しかありません（変わらない答えのあとに、"
                                        "要求を止めています）" % len(incremental))


# ---- 記録（REQ-601〜REQ-604） ----

class BRecordTest(BCase):

    def test_run_folder(self):
        """REQ-601、REQ-602、REQ-752：実行のフォルダを hmi-vnc-runs/ の下に、日時と名前を付けて作り、その場所を返す。"""
        with emulator() as emu, workdir(emu_targets(emu)) as cwd:
            code, result, _ = call(cwd, "start", "--target", "emu", "--name", "pump-test")
            self.assert_ok(code, result)
            self.assertRegex(result["run"], r"^hmi-vnc-runs/\d{8}-\d{6}_pump-test$")
            folder = cwd / result["run"]
            self.assertEqual(len(read_log(cwd, result["run"])), 1)
            self.assertTrue((folder / "images").is_dir())

            # 同じ名前のフォルダがあれば、-2 を付ける。先に作ったフォルダは変えない
            now = datetime.datetime.now()
            made = []
            for delta in (0, 1, 2):
                stamp = (now + datetime.timedelta(seconds=delta)).strftime("%Y%m%d-%H%M%S")
                path = cwd / "hmi-vnc-runs" / (stamp + "_t")
                path.mkdir(parents=True, exist_ok=True)
                (path / "marker.txt").write_bytes(b"test")
                made.append(path)
            code, result, _ = call(cwd, "start", "--target", "emu", "--name", "t")
            self.assert_ok(code, result)
            self.assertTrue(result["run"].endswith("-2"), result["run"])
            for path in made:
                self.assertEqual(sorted(p.name for p in path.iterdir()), ["marker.txt"], path)
                self.assertEqual((path / "marker.txt").read_bytes(), b"test")

            code, result, _ = call(cwd, "start", "--target", "emu", "--name", "ポンプ")
            self.assert_failure(code, result, "out_of_range")

            sample = guide_sample()
            source = cwd / "sample.md"
            source.write_bytes(sample.encode("utf-8"))
            code, result, _ = call(cwd, "start", "--target", "emu", "--name", "t", "--procedure", "sample.md")
            self.assert_ok(code, result)
            self.assertEqual((cwd / result["procedure"]).read_bytes(), source.read_bytes())
            self.assertEqual(result["test_name"], title_of(sample))

            for bad in ("..", "hmi-vnc-runs/none"):
                code, result, _ = call(cwd, "screenshot", "--run", bad)
                self.assert_failure(code, result, "bad_run")
            emu.wait_idle()
            self.assertEqual(events_of(emu, "connect"), [], "start か、誤りの実行のフォルダで、HMI につなぎました")

    def test_log_lines(self):
        """REQ-603：操作ごとに1行、決まった項目を記録する。パスワードは入れない。"""
        env = {"T_PW": PASSWORD}
        with emulator() as emu, workdir(emu_targets(emu, password=None, password_env="T_PW")) as cwd:
            run_folder = start_run(cwd)
            results = []
            for args in (("screenshot", "--step", "1"), ("tap", 150, 130, "--step", "2"), ("type", "--text", "1"),
                         ("wait", "time", "--seconds", 0.2), ("zoom", 0, 0, 10, 10), ("color", 0, 0),
                         ("tap", 800, 0)):
                code, result, _ = call(cwd, *args, "--run", run_folder, emu=emu, env=env)
                results.append(result)
                if args[1:3] != (800, 0):
                    self.assert_ok(code, result)
            self.assert_failure(code, result, "outside_screen")

            lines = read_log(cwd, run_folder)
            self.assertEqual(len(lines), 8)
            time_form = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}[+-]\d{2}:\d{2}$")
            for number, line in enumerate(lines, 1):
                self.assertEqual(list(line), LOG_KEYS, line)
                self.assertEqual(line["seq"], number)
                self.assertRegex(line["time"], time_form)
                self.assertEqual(line["target"], "emu")
            self.assertEqual([line["op"] for line in lines],
                             ["start", "screenshot", "tap", "type", "wait", "zoom", "color", "tap"])
            self.assertEqual([line["step"] for line in lines], [None, "1", "2", None, None, None, None, None])
            self.assertEqual([line["args"] for line in lines], [
                {"name": "t", "procedure": None, "procedure_sha256": None},
                {},
                {"x": 150, "y": 130},
                {"text": "1"},
                {"mode": "time", "timeout": None, "still": None, "seconds": 0.2, "region": None},
                {"x": 0, "y": 0, "w": 10, "h": 10, "factor": 2, "image": None},
                {"x": 0, "y": 0, "w": None, "h": None, "image": None},
                {"x": 800, "y": 0},
            ])
            tap = lines[2]
            self.assertEqual(tap["before"], results[1]["before"])
            self.assertEqual(tap["after"], results[1]["screen"]["id"])
            self.assertIs(lines[-1]["ok"], False)
            self.assertEqual(lines[-1]["error"], "outside_screen")
            text = (cwd / run_folder / "log.jsonl").read_text(encoding="utf-8")
            self.assertNotIn(PASSWORD, text)

    def test_images_are_never_overwritten(self):
        """REQ-604：画像は通し番号の付いた名前で保存し、上書きしない。"""
        with emulator() as emu, workdir(emu_targets(emu)) as cwd:
            run_folder = start_run(cwd)
            names = []
            for _ in range(3):
                code, result, _ = call(cwd, "screenshot", "--run", run_folder, emu=emu)
                self.assert_ok(code, result)
                names.append(Path(result["images"]["original"]).name)
            self.assertEqual(names, ["0002_screen.png", "0003_screen.png", "0004_screen.png"])
            taken = cwd / run_folder / "images" / "0005_screen.png"
            taken.write_bytes(b"made by the test")
            code, result, _ = call(cwd, "screenshot", "--run", run_folder, emu=emu)
            self.assert_failure(code, result, "file_exists")
            self.assertEqual(taken.read_bytes(), b"made by the test")


# ---- 試験手順書と報告（REQ-701〜REQ-725） ----

class BProcedureTest(BCase):

    def test_procedure_format(self):
        """REQ-701、REQ-702：試験手順書は、見出しと「No ／ 操作 ／ 期待値」の表からなる。形が違えば F8 にする。"""
        table = "| No | 操作 | 期待値 |\n| --- | --- | --- |\n| 1 | 「ポンプ」を押す | ポンプ操作の画面になる |\n" \
                "| 2 | 「運転」を押す | 表示灯が緑になる |\n| 3 | 待つ | 運転中のまま |\n"
        head = "# T-900 ポンプの報告のテスト\n\n## 対象\n\nエミュレータ 1.0.0\n\n## 前提\n\nメインの画面が出ている。\n\n## 手順\n\n"
        bad = [
            ("no-title", REPORT_PROCEDURE.replace("# T-900 ポンプの報告のテスト\n", ""), "# "),
            ("no-premise", REPORT_PROCEDURE.replace("## 前提\n\nメインの画面が出ている。\n\n", ""), "前提"),
            ("no-table", head, "期待値"),
            ("two-columns", head + "| No | 操作 |\n| --- | --- |\n| 1 | 「ポンプ」を押す |\n", "期待値"),
            ("same-no", REPORT_PROCEDURE.replace("| 2 | 「運転」", "| 1 | 「運転」"), "No"),
            ("bad-no", REPORT_PROCEDURE.replace("| 2 | 「運転」", "| 1 a | 「運転」"), "No"),
        ]
        self.assertEqual(REPORT_PROCEDURE, head + table)  # 変える前の形を確かめる
        with emulator() as emu, workdir(emu_targets(emu)) as cwd:
            sample = guide_sample().encode("utf-8")
            good = [("sample", sample), ("sample-bom", b"\xef\xbb\xbf" + sample), ("ours", REPORT_PROCEDURE.encode("utf-8"))]
            for name, data in good:
                with self.subTest(name=name):
                    (cwd / (name + ".md")).write_bytes(data)
                    code, result, _ = call(cwd, "start", "--target", "emu", "--name", "t", "--procedure", name + ".md")
                    self.assert_ok(code, result)
            for name, text, word in bad:
                with self.subTest(name=name):
                    self.assertNotEqual(text, REPORT_PROCEDURE)
                    (cwd / (name + ".md")).write_bytes(text.encode("utf-8"))
                    code, result, _ = call(cwd, "start", "--target", "emu", "--name", "t", "--procedure", name + ".md")
                    self.assert_failure(code, result, "bad_procedure", word)


class BReportTest(BCase):
    """報告のテスト。試験を1回だけ動かし、3つのテストで、その結果を見る（10.4 の「上の report.md」）。"""

    _scenario = None  # 試験の結果の dict。失敗したときは、その例外を文にしたもの（str）

    @classmethod
    def tearDownClass(cls):
        if isinstance(cls._scenario, dict):
            cls._scenario["stack"].close()
        cls._scenario = None

    def scenario(self):
        cls = type(self)
        if cls._scenario is None:
            try:
                cls._scenario = self._run_scenario()
            except Exception:
                # どの例外でも覚えておき、試験を2回は動かさない（待ちが長いため）
                cls._scenario = traceback.format_exc()
        if isinstance(cls._scenario, str):
            raise AssertionError("報告の試験を動かせませんでした：\n%s" % cls._scenario)
        return cls._scenario

    def _run_scenario(self):
        stack = contextlib.ExitStack()
        try:
            emu = stack.enter_context(emulator())
            cwd = stack.enter_context(workdir(emu_targets(emu)))
            source = cwd / "T-900.md"
            source.write_bytes(REPORT_PROCEDURE.encode("utf-8"))
            source_before = hashlib.sha256(source.read_bytes()).hexdigest()
            run_folder = start_run(cwd, "--procedure", "T-900.md")
            for args, good in ((("tap", 150, 130, "--step", "1"), True), (("tap", 120, 180, "--step", "2"), True),
                               (("tap", 120, 180, "--step", "2"), True), (("zoom", 0, 0, 10, 10, "--step", "2"), True),
                               (("wait", "time", "--seconds", 0.2, "--step", "3"), True), (("screenshot",), True),
                               (("tap", 800, 0, "--step", "3"), False)):
                code, result, _ = call(cwd, *args, "--run", run_folder, emu=emu)
                if bool(result.get("ok")) != good:
                    raise AssertionError("%r の結果が違います：%r" % (args, result))
            code, report_result, _ = call(cwd, "report", "--run", run_folder, emu=emu)
            if code != 0 or not report_result.get("ok"):
                raise AssertionError("report が失敗しました：%r" % report_result)
            report_path = cwd / run_folder / "report.md"
            report_bytes = report_path.read_bytes()
            code, again, _ = call(cwd, "report", "--run", run_folder, emu=emu)
            return {"stack": stack, "cwd": cwd, "run": run_folder, "source": source, "source_before": source_before,
                    "report_result": report_result, "report_bytes": report_bytes, "report_path": report_path,
                    "again": (code, again)}
        except BaseException:
            stack.close()
            raise

    def test_report_skeleton(self):
        """REQ-721、REQ-722、REQ-725、REQ-712：報告のひな形を、試験手順書と操作の記録から作る。数はスクリプトが出す。"""
        s = self.scenario()
        result = s["report_result"]
        self.assertEqual((result["rows"], result["operations"], result["unmatched"]), (3, 4, 1))
        # 3.4 は「絶対の場所」とだけ書く。Windows の短い名前などで書き方が違っても、同じファイルなら良い
        self.assertTrue(Path(result["report"]).is_absolute(), result["report"])
        self.assertTrue(os.path.samefile(result["report"], s["report_path"]), result["report"])
        text = s["report_bytes"].decode("utf-8")
        lines = text.splitlines()
        self.assertEqual(lines[0], "# 試験の報告：T-900 ポンプの報告のテスト")
        for start in ("- 試験手順書：", "- 実施の日時："):
            self.assertTrue([line for line in lines if line.startswith(start)], start)
        for line in ("- 接続先：emu", "- 画面の大きさ：800×480（AI に見せた画像：800×480）", "- スクリプトの版：0.1.0",
                     "- 操作の総数：4"):
            self.assertIn(line, lines)

        header = "| No | 操作 | 期待値 | 見たこと | 根拠の画像 | 操作の数 | 判定 |"
        self.assertIn(header, lines)
        rows = table_rows(text, header)
        self.assertEqual([row[:3] for row in rows], [["1", "「ポンプ」を押す", "ポンプ操作の画面になる"],
                                                     ["2", "「運転」を押す", "表示灯が緑になる"],
                                                     ["3", "待つ", "運転中のまま"]])
        self.assertEqual([row[5] for row in rows], ["1", "2", "1"])  # 3行目は、失敗した tap も数える
        self.assertRegex(rows[1][4], r"\[\d+ 拡大\]\(images/\d{4,}_zoom\.png\)")

        links = re.findall(r"\]\((images/[^)]+)\)", text)
        self.assertTrue(links)
        for link in links:
            self.assertTrue((s["cwd"] / s["run"] / link).is_file(), link)

        self.assertIn("## 試験手順書の行にない操作", lines)
        unmatched = table_rows(text, "| 通し番号 | 行の番号 | 操作 | 根拠の画像 |")
        self.assertEqual([row[2] for row in unmatched], ["screenshot"])

        code, again = s["again"]
        self.assert_failure(code, again, "report_exists")
        self.assertEqual(s["report_path"].read_bytes(), s["report_bytes"])

    def test_report_leaves_judgement_empty(self):
        """REQ-723、REQ-724：報告の「見たこと」と「判定」は空にする。合否の言葉を書かない。"""
        s = self.scenario()
        text = s["report_bytes"].decode("utf-8")
        rows = table_rows(text, "| No | 操作 | 期待値 | 見たこと | 根拠の画像 | 操作の数 | 判定 |")
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertEqual(len(row), 7, row)
            self.assertEqual((row[3], row[6]), ("", ""), row)
        self.assertNotIn("合格", text)  # 「不合格」も、これで見つかる

    def test_procedure_is_not_changed(self):
        """REQ-703：試験の前と後で、写した元の試験手順書と procedure.md が変わっていない。"""
        s = self.scenario()
        after = hashlib.sha256(s["source"].read_bytes()).hexdigest()
        copied = hashlib.sha256((s["cwd"] / s["run"] / "procedure.md").read_bytes()).hexdigest()
        self.assertEqual(after, s["source_before"])
        self.assertEqual(copied, s["source_before"])


if __name__ == "__main__":
    unittest.main()
