"""既存のプログラムとの確かめ（設計書の 10.5、REQ-1104）。

エミュレータとスクリプトが同じ思い違いをしていても、ほかのテストは通ってしまう（憲章 第28条5項）。
そこで、エミュレータを vncdotool（vncdo）で、スクリプトを TigerVNC の Xvnc で確かめる。

- vncdotool 2.0.0 がないときは、失敗にする。飛ばさない（CI で入れ損ねたときに、合格に見えないように）。
  入れ方：uv tool install vncdotool==2.0.0
- test_script_against_tigervnc は、Linux だけで動かす。Windows には Xvnc がないので、理由を書いて飛ばす。
  Linux で Xvnc、vncpasswd、xev、xsetroot がないときは、失敗にする。
  入れ方（Ubuntu）：tigervnc-standalone-server、tigervnc-tools、x11-utils、x11-xserver-utils
- Xvnc が待ち始めたかは、Xvnc の標準エラー出力の「Listening for VNC connections」の行で知る。
  ポートにつないで確かめない（認証を終えない接続は、締め出しの数に入る。M9.2）。

動かし方（プラグインのフォルダで）：
  python -B -m unittest discover -s tests -v
"""
import contextlib
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from helpers import (PASSWORD, SCRIPT, VIEW_PASSWORD, RawClient, emulator, events_of, read_png, run, start_run,
                     wait_for, workdir)

TOOL_TIMEOUT = 60  # vncdo、xsetroot などを待つ上限（秒）
XVNC_START_TIMEOUT = 15  # Xvnc が待ち始めるまでの上限（秒）
ORANGE = [255, 128, 0]  # #ff8000（24 ビット）
ORANGE16 = [255, 129, 0]  # #ff8000 を 16 ビットにして、v * 255 // 最大値 で広げた値（M2.2）


# ---- このファイルの道具 ----

def require_script():
    """スクリプトがなければ、分かる文で失敗にする（10.8 の段 1 では、まだない）。"""
    if not SCRIPT.is_file():
        raise AssertionError("スクリプトがありません：%s" % SCRIPT)


def find_vncdo():
    """vncdo の場所。PATH になければ、uv tool の置き場（~/.local/bin）を見る。なければ None。"""
    found = shutil.which("vncdo")
    if found:
        return found
    for name in ("vncdo", "vncdo.exe"):
        candidate = Path.home() / ".local" / "bin" / name
        if candidate.is_file():
            return str(candidate)
    return None


def max_difference(a, b):
    """2つの RGB のバイトの、各色の差のいちばん大きいもの。"""
    return max(abs(x - y) for x, y in zip(a, b))


def free_port():
    """OS に空いたポートを選ばせて、その番号を返す（Xvnc の -rfbport に渡す）。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextlib.contextmanager
def xvnc(folder, *options, password=True):
    """Xvnc を動かし、(ポート, 環境変数) を返す。with を出ると止める。Linux だけで使う。

    - options は、Xvnc に足す引数（-geometry、-depth、-SecurityTypes など）。
    - password が真なら、vncpasswd -f で PASSWORD のファイルを作り、-PasswordFile で渡す。
    - 画面の番号は、-displayfd で Xvnc に選ばせる。環境変数の DISPLAY に入れて返す（xsetroot と xev のため）。
    """
    port = free_port()
    args = ["Xvnc", "-rfbport", str(port), "-localhost", *options]
    if password:
        passwd = Path(folder) / ("passwd-%d" % port)
        made = subprocess.run(["vncpasswd", "-f"], input=(PASSWORD + "\n").encode("ascii"), capture_output=True,
                              timeout=TOOL_TIMEOUT)
        if made.returncode != 0 or not made.stdout:
            raise AssertionError("vncpasswd -f が失敗しました：%s" % made.stderr.decode("utf-8", "replace"))
        passwd.write_bytes(made.stdout)
        args += ["-PasswordFile", str(passwd)]
    read_fd, write_fd = os.pipe()
    args += ["-displayfd", str(write_fd)]
    try:
        process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   pass_fds=(write_fd,))
    except BaseException:
        os.close(read_fd)  # 動かせなかったときも、パイプを残さない
        raise
    finally:
        os.close(write_fd)
    lines = []

    def read_stderr():
        for line in process.stderr:
            lines.append(line.decode("utf-8", "replace"))

    reader = threading.Thread(target=read_stderr, daemon=True)
    reader.start()
    try:
        wait_for(lambda: any("Listening for VNC connections" in line for line in lines) or process.poll() is not None,
                 timeout=XVNC_START_TIMEOUT, what="Xvnc が待ち始めること")
        if process.poll() is not None:
            raise AssertionError("Xvnc が止まりました（%s）：\n%s" % (" ".join(args), "".join(lines[-30:])))
        display = os.read(read_fd, 64).decode("ascii").strip()
        if not display.isdigit():
            raise AssertionError("Xvnc の画面の番号を読めません：%r" % display)
        env = dict(os.environ, DISPLAY=":" + display)
        yield port, env
    finally:
        process.terminate()
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(10)
        os.close(read_fd)
        reader.join(5)
        # 標準エラー出力のパイプも閉じる（閉じないと ResourceWarning が出る）。読むスレッドが、まだ読んでいる
        # ときは閉じない。読んでいる途中で閉じると、読み終えるまで待たされることがあるため
        if not reader.is_alive():
            process.stderr.close()


@contextlib.contextmanager
def xev(env, port):
    """xev -root -event mouse -event keyboard を動かし、出力をためる bytearray を返す。Linux だけで使う。

    xev の出力は、パイプではためられて届かないので、擬似端末（pty）で受ける。
    xev が受け始めたことは、RawClient でポインターを動かし、MotionNotify が出ることで知る。
    """
    import pty  # Linux だけにあるモジュールなので、ここで読み込む
    master, slave = pty.openpty()
    process = subprocess.Popen(["xev", "-root", "-event", "mouse", "-event", "keyboard"], stdin=subprocess.DEVNULL,
                               stdout=slave, stderr=subprocess.DEVNULL, env=env)
    os.close(slave)
    output = bytearray()

    def read_output():
        while True:
            try:
                chunk = os.read(master, 65536)
            except OSError:
                return
            if not chunk:
                return
            output.extend(chunk)

    reader = threading.Thread(target=read_output, daemon=True)
    reader.start()
    try:
        with RawClient(port) as client:
            client.handshake(PASSWORD)
            step = [0]

            def moved():
                step[0] += 1
                client.pointer(1 + step[0] % 2, 1)  # 押さずに、左上の隅で動かす
                return b"MotionNotify" in output
            wait_for(moved, timeout=10, interval=0.05, what="xev が MotionNotify を出すこと")
        yield output
    finally:
        process.terminate()
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(10)
        os.close(master)
        reader.join(5)


def xev_events(raw):
    """xev の出力を、{"type", "time", "x", "y", "keysym"} の並びにする。"""
    text = bytes(raw).decode("utf-8", "replace").replace("\r\n", "\n")
    events = []
    for block in re.split(r"\n\s*\n", text):
        head = re.match(r"\s*(\w+) event,", block)
        if not head:
            continue
        event = {"type": head.group(1), "time": None, "x": None, "y": None, "keysym": None}
        found = re.search(r"\btime (\d+)", block)
        if found:
            event["time"] = int(found.group(1))
        found = re.search(r"root:\((-?\d+),(-?\d+)\)", block)
        if found:
            event["x"], event["y"] = int(found.group(1)), int(found.group(2))
        found = re.search(r"keysym 0x([0-9a-f]+)", block)
        if found:
            event["keysym"] = int(found.group(1), 16)
        events.append(event)
    return events


def of_type(events, *names):
    return [e for e in events if e["type"] in names]


# ---- テスト ----

class InteropTests(unittest.TestCase):
    """既存のプログラムとの確かめ（10.5）。"""

    def vncdo(self, program, port, password, *commands):
        """vncdo -s 127.0.0.1::<port> -p <password> <commands> を動かし、成功を確かめる。"""
        args = [program, "-s", "127.0.0.1::%d" % port, "-p", password, *commands]
        done = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=TOOL_TIMEOUT)
        self.assertEqual(done.returncode, 0, "vncdo が失敗しました（%s）：\n%s" % (
            " ".join(args), done.stderr.decode("utf-8", "replace")[-2000:]))

    def test_vncdotool_against_emulator(self):
        """REQ-1104、REQ-1003：vncdotool 2.0.0 で、エミュレータにつなぎ、押す、文字を入れる、画面を撮る。"""
        program = find_vncdo()
        if program is None:
            self.fail("vncdo がありません。uv tool install vncdotool==2.0.0 で入れてください（10.5。飛ばさない）")
        with tempfile.TemporaryDirectory(prefix="hmi-vnc-interop-") as tmp:
            tmp = Path(tmp)

            with self.subTest(case="操作用で押して、画面を撮る"):
                with emulator() as emu:
                    a_png = tmp / "a.png"
                    self.vncdo(program, emu.port, PASSWORD, "move", "150", "130", "click", "1", "pause", "1",
                               "capture", str(a_png))
                    emu.wait_idle()
                    touches = events_of(emu, "touch")
                    self.assertEqual(len(touches), 1, touches)
                    self.assertEqual((touches[0]["x"], touches[0]["y"]), (150, 130), touches)
                    self.assertEqual(touches[0]["target"], "to_pump", touches)
                    self.assertEqual(emu.state()["screen"], "pump")
                    width, height, rgb = read_png(a_png)
                    self.assertEqual((width, height), (800, 480))
                    self.assertTrue(rgb == emu.rgb(), "a.png が、エミュレータの画面と違います")

            with self.subTest(case="数値の設定の画面で、文字とキーを入れる"):
                with emulator(screen="setting") as emu:
                    self.vncdo(program, emu.port, PASSWORD, "type", "45.5", "key", "enter")
                    emu.wait_idle()
                    self.assertEqual(emu.state()["setpoint"], "45.5", emu.events())

            with self.subTest(case="見るだけ用で押す"):
                with emulator() as emu:
                    self.vncdo(program, emu.port, VIEW_PASSWORD, "move", "150", "130", "click", "1")
                    emu.wait_idle()
                    self.assertEqual([e["auth"] for e in events_of(emu, "connect")], ["view"])
                    touches = events_of(emu, "touch")
                    self.assertEqual(len(touches), 1, touches)
                    self.assertEqual(touches[0]["ignored"], "view_only", touches)
                    self.assertEqual(emu.state()["screen"], "main")

            with self.subTest(case="3.3、16 ビット、分けて送る癖"):
                with emulator(rfb33=True, pixel16=True, split=True) as emu:
                    b_png = tmp / "b.png"
                    self.vncdo(program, emu.port, PASSWORD, "capture", str(b_png))
                    emu.wait_idle()
                    self.assertEqual([e["rfb"] for e in events_of(emu, "connect")], ["3.3"])
                    width, height, rgb = read_png(b_png)
                    self.assertEqual((width, height), (800, 480))
                    self.assertLessEqual(max_difference(rgb, emu.rgb()), 8)

    def test_script_against_tigervnc(self):
        """REQ-1104、REQ-202、REQ-203、REQ-305、REQ-401、REQ-403、REQ-404、REQ-406：スクリプトを TigerVNC の Xvnc につなぐ。"""
        if sys.platform.startswith("win"):
            self.skipTest("Windows には Xvnc がないので、飛ばします（10.5）")
        if not sys.platform.startswith("linux"):
            self.skipTest("Xvnc との確かめは、Linux だけで動かします（10.5）")
        missing = [name for name in ("Xvnc", "vncpasswd", "xev", "xsetroot") if shutil.which(name) is None]
        if missing:
            self.fail("次のプログラムがありません：%s。tigervnc-standalone-server、tigervnc-tools、x11-utils、"
                      "x11-xserver-utils を入れてください（10.5。飛ばさない）" % "、".join(missing))
        require_script()

        def targets(port, password=PASSWORD):
            target = {"host": "127.0.0.1", "port": port}
            if password is not None:
                target["password"] = password
            return {"xvnc": target}

        def ok(code, result):
            self.assertEqual(code, 0, result)
            self.assertIs(result.get("ok"), True, result)
            return result

        def solid(env, colour):
            done = subprocess.run(["xsetroot", "-solid", colour], env=env, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=TOOL_TIMEOUT)
            self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))

        with tempfile.TemporaryDirectory(prefix="hmi-vnc-xvnc-") as tmp:
            with self.subTest(case="24 ビット：画面、タップ、長押し、ドラッグ、文字"):
                with xvnc(tmp, "-geometry", "800x480", "-depth", "24", "-SecurityTypes", "VncAuth") as (port, env), \
                        workdir(targets(port)) as cwd:
                    run_folder = start_run(cwd, target="xvnc")
                    solid(env, "#ff8000")
                    result = ok(*run(cwd, "screenshot", "--run", run_folder)[:2])
                    self.assertIs(result["screen"]["uniform"], True, result)
                    result = ok(*run(cwd, "color", "10", "10", "--run", run_folder)[:2])
                    self.assertEqual(result["rgb"], ORANGE, result)

                    with xev(env, port) as output:
                        mark = len(xev_events(output))

                        def after():
                            return xev_events(output)[mark:]

                        def released(count):
                            return wait_for(lambda: len(of_type(after(), "ButtonRelease")) >= count,
                                            timeout=5, what="xev の ButtonRelease が %d 個" % count)

                        ok(*run(cwd, "tap", "150", "120", "--run", run_folder)[:2])
                        released(1)
                        ok(*run(cwd, "longpress", "150", "120", "--seconds", "2", "--run", run_folder)[:2])
                        released(2)
                        ok(*run(cwd, "drag", "100", "100", "300", "100", "--run", run_folder)[:2])
                        released(3)
                        ok(*run(cwd, "type", "--text", "a", "--run", run_folder)[:2])
                        wait_for(lambda: of_type(after(), "KeyPress"), timeout=5, what="xev の KeyPress")
                        events = after()

                    press_at = [i for i, e in enumerate(events) if e["type"] == "ButtonPress"]
                    release_at = [i for i, e in enumerate(events) if e["type"] == "ButtonRelease"]
                    presses = [events[i] for i in press_at]
                    releases = [events[i] for i in release_at]
                    self.assertEqual(len(presses), 3, events)
                    self.assertEqual(len(releases), 3, events)
                    # tap：(150, 120) で押して離す。押していた時間は 80〜250 ms
                    self.assertEqual((presses[0]["x"], presses[0]["y"]), (150, 120), presses)
                    self.assertEqual((releases[0]["x"], releases[0]["y"]), (150, 120), releases)
                    self.assertTrue(80 <= releases[0]["time"] - presses[0]["time"] <= 250, (presses, releases))
                    # longpress：押していた時間は 1900〜2300 ms
                    self.assertTrue(1900 <= releases[1]["time"] - presses[1]["time"] <= 2300, (presses, releases))
                    # drag：押している間の MotionNotify が5つ以上。(300, 100) で離す
                    start, end = press_at[2], release_at[2]
                    motions = of_type(events[start:end], "MotionNotify")
                    self.assertGreaterEqual(len(motions), 5, events[start:end])
                    self.assertEqual((releases[2]["x"], releases[2]["y"]), (300, 100), releases)
                    # type：KeyPress の keysym が 0x61
                    keys = [e["keysym"] for e in of_type(events[end:], "KeyPress")]
                    self.assertIn(0x61, keys, events[end:])

            with self.subTest(case="16 ビット"):
                with xvnc(tmp, "-geometry", "800x480", "-depth", "16", "-SecurityTypes", "VncAuth") as (port, env), \
                        workdir(targets(port)) as cwd:
                    run_folder = start_run(cwd, target="xvnc")
                    solid(env, "#ff8000")
                    ok(*run(cwd, "screenshot", "--run", run_folder)[:2])
                    result = ok(*run(cwd, "color", "10", "10", "--run", run_folder)[:2])
                    self.assertEqual(result["rgb"], ORANGE16, result)

            with self.subTest(case="1920×1080"):
                with xvnc(tmp, "-geometry", "1920x1080", "-depth", "24", "-SecurityTypes", "VncAuth") as (port, env), \
                        workdir(targets(port)) as cwd:
                    run_folder = start_run(cwd, target="xvnc")
                    result = ok(*run(cwd, "screenshot", "--run", run_folder)[:2])
                    self.assertEqual(result["ai_view"]["size"], [1456, 819], result)

            with self.subTest(case="3.3"):
                with xvnc(tmp, "-geometry", "800x480", "-depth", "24", "-SecurityTypes", "VncAuth",
                          "-Protocol3.3") as (port, env), workdir(targets(port)) as cwd:
                    result = ok(*run(cwd, "check", "--target", "xvnc")[:2])
                    self.assertEqual(result["hmi"]["rfb"], "3.3", result)

            with self.subTest(case="認証なし"):
                with xvnc(tmp, "-geometry", "800x480", "-depth", "24", "-SecurityTypes", "None",
                          password=False) as (port, env), workdir(targets(port, password=None)) as cwd:
                    result = ok(*run(cwd, "check", "--target", "xvnc")[:2])
                    self.assertEqual(result["hmi"]["security"], 1, result)


if __name__ == "__main__":
    unittest.main()
