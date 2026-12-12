"""テストの道具（設計書の 10.3）。テストではない。

テストのファイル（test_*.py）は、`from helpers import ...` で使う。
unittest discover は tests/ を sys.path に入れるので、そのまま読み込める。

主な道具：
- SCRIPT、SKILL、PLUGIN：スクリプト、スキルのフォルダ、プラグインのフォルダの場所（pathlib.Path）
- emulator(**切り替え)：エミュレータを動かし、終わったら止める（with で使う）。clock は、既定で False
- emu_targets(emu)、workdir(targets)：作業フォルダと設定ファイル
- run(cwd, *args, env=None)、run_main(cwd, *args, patch=None)：スクリプトを動かし、(終了コード, 結果, 標準エラー出力) を返す
- read_png(path)：PNG を読み、(幅, 高さ, RGB のバイト) を返す
- FakeServer(steps)：決めた手順のとおりに動く、偽の VNC サーバー
- RawClient(port)：エミュレータのテストで使う、最小の VNC クライアント

どれも、スクリプト（skills/hmi-vnc/scripts/hmi_vnc.py）のコードは使わない（憲章 第28条2項）。
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from pathlib import Path

sys.dont_write_bytecode = True  # スクリプトやエミュレータを読み込んでも、__pycache__ を作らせない

TESTS = Path(__file__).resolve().parent
PLUGIN = TESTS.parent  # プラグインのフォルダ
SKILL = PLUGIN / "skills" / "hmi-vnc"  # スキルのフォルダ
SCRIPT = SKILL / "scripts" / "hmi_vnc.py"  # スクリプト
EMULATOR_DIR = TESTS / "emulator"
FONT_FILE = EMULATOR_DIR / "font_k14.txt"

PASSWORD = "operate1"  # エミュレータの操作用のパスワード（9.2）
VIEW_PASSWORD = "viewonly"  # エミュレータの見るだけ用のパスワード（9.2）
JAPANESE = re.compile("[ぁ-んァ-ヶ一-龠]")  # 日本語の文字（ひらがな、カタカナ、漢字）
RUN_TIMEOUT = 120  # run で、スクリプトのプロセスを待つ上限（秒）。スクリプトの上限は 60 秒

# 画素の形式。check の結果の pixel_format と同じ形の dict である
PF32 = {"bits": 32, "depth": 24, "big_endian": False, "true_colour": True, "max": [255, 255, 255], "shift": [16, 8, 0]}
PF16 = {"bits": 16, "depth": 16, "big_endian": False, "true_colour": True, "max": [31, 63, 31], "shift": [11, 5, 0]}


def sha256(data):
    """バイトの SHA-256 を、16進の小文字で返す（画面の識別子と同じ形。5.4）。"""
    return hashlib.sha256(data).hexdigest()


def wait_for(condition, timeout=5.0, interval=0.01, what="条件"):
    """condition() が真になるまで待ち、その値を返す。timeout 秒で真にならなければ AssertionError。"""
    deadline = time.perf_counter() + timeout
    while True:
        value = condition()
        if value:
            return value
        if time.perf_counter() > deadline:
            raise AssertionError("%s 秒待っても、%s を満たしませんでした" % (timeout, what))
        time.sleep(interval)


# ---- エミュレータ ----

def emulator_module():
    """tests/emulator/hmi_emulator.py を読み込んで返す（tests/emulator を sys.path に足す）。"""
    if str(EMULATOR_DIR) not in sys.path:
        sys.path.insert(0, str(EMULATOR_DIR))
    import hmi_emulator
    return hmi_emulator


@contextlib.contextmanager
def emulator(**switches):
    """エミュレータを動かし、with を出るときに止める。

    引数は Emulator の切り替え（9.1、9.5）である。clock は、書かなければ False にする（10.1 の「既定のエミュレータ」）。
    時計を描くテストは、clock=True を書く。
        with emulator(size="1920x1080") as emu:
            emu.port、emu.events()、emu.state()、emu.rgb()、emu.wait_idle() など
    """
    switches.setdefault("clock", False)
    emu = emulator_module().Emulator(**switches)
    emu.start()
    try:
        yield emu
    finally:
        emu.stop()


def events_of(emu, *names, client=None):
    """エミュレータの記録のうち、event が names のどれかの dict の並び。client を書けば、その接続だけ。"""
    return [e for e in emu.events() if e["event"] in names and (client is None or e["client"] == client)]


def wait_event(emu, name, count=1, timeout=5.0, **fields):
    """event が name で、fields の値を持つ記録が count 個になるまで待ち、その並びを返す。"""
    def found():
        items = [e for e in events_of(emu, name) if all(e.get(k) == v for k, v in fields.items())]
        return items if len(items) >= count else None
    return wait_for(found, timeout, what="エミュレータの記録に %s が %d 個" % (name, count))


# ---- 作業フォルダと設定ファイル ----

def emu_targets(emu, name="emu", password=PASSWORD, **fields):
    """エミュレータを指す接続先の dict（設定ファイルの targets）。password=None なら、パスワードを書かない。

    emu は、port を持つもの（Emulator か FakeServer）。emu_targets(emu) は、10.1 の「既定の設定」の targets である。
    fields に、port、password_env、press_ms などを書けば、足したり変えたりできる。
    """
    target = {"host": "127.0.0.1", "port": emu.port}
    if password is not None:
        target["password"] = password
    target.update(fields)
    return {name: target}


@contextlib.contextmanager
def workdir(targets=None, config=None, name="work"):
    """一時の作業フォルダを作り、.hmi-vnc/config.json を書いて、その場所（Path）を返す。with を出ると消す。

    - targets（dict）を渡すと、{"targets": targets} を書く。
    - config を渡すと、それをそのまま書く（文字列なら UTF-8、bytes ならそのまま、dict なら JSON）。誤りの設定に使う。
    - どちらもなければ、設定ファイルを作らない。
    - name は、作業フォルダの名前（空白や日本語を含めてよい）。
    """
    base = Path(tempfile.mkdtemp(prefix="hmi-vnc-test-"))
    cwd = base / name
    cwd.mkdir()
    try:
        if targets is not None and config is None:
            config = {"targets": targets}
        if config is not None:
            (cwd / ".hmi-vnc").mkdir()
            if isinstance(config, dict):
                config = json.dumps(config, ensure_ascii=False)
            if isinstance(config, str):
                config = config.encode("utf-8")
            (cwd / ".hmi-vnc" / "config.json").write_bytes(config)
        yield cwd
    finally:
        shutil.rmtree(base, ignore_errors=True)


def read_log(cwd, run_folder):
    """実行のフォルダの log.jsonl を読み、行ごとの dict の並びを返す。"""
    text = (Path(cwd) / run_folder / "log.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


# ---- スクリプトを動かす ----

def check_output(stdout, stderr):
    """標準出力を確かめて、結果の dict を返す（REQ-015、3.4）。

    標準出力を ASCII として読み、\\r\\n を \\n に直してから、1行の JSON 1つで、余分な空白がないことを確かめる。
    標準エラー出力が空であることも確かめる（error が internal_error のときを除く。3.6）。
    """
    try:
        text = stdout.decode("ascii")
    except UnicodeDecodeError:
        raise AssertionError("標準出力に、ASCII でない文字があります：%r" % stdout[:500])
    text = text.replace("\r\n", "\n")
    line = text[:-1]
    if not text.endswith("\n") or "\n" in line or "\r" in line:
        raise AssertionError("標準出力が、1行ではありません：%r\n標準エラー出力：%s" % (text[:500], stderr[-2000:]))
    try:
        result = json.loads(line)
    except ValueError:
        raise AssertionError("標準出力が JSON ではありません：%r\n標準エラー出力：%s" % (line[:500], stderr[-2000:]))
    if not isinstance(result, dict):
        raise AssertionError("標準出力の JSON が、オブジェクトではありません：%r" % line[:500])
    if line != json.dumps(result, ensure_ascii=True, separators=(",", ":")):
        raise AssertionError("標準出力の JSON に、余分な空白があります（3.4）：%r" % line[:500])
    if stderr and result.get("error") != "internal_error":
        raise AssertionError("標準エラー出力が空ではありません：%s" % stderr[-2000:])
    return result


def require_script():
    """スクリプトがなければ、分かる文で失敗にする（10.8 の段 1 では、まだない）。"""
    if not SCRIPT.is_file():
        raise AssertionError("スクリプト %s がまだありません（実装の前。10.8 の段 1）" % SCRIPT)


def run(cwd, *args, env=None):
    """スクリプトを、別のプロセスで、cwd で動かす。(終了コード, 結果の dict, 標準エラー出力の文字) を返す。

    動かすのは [sys.executable, SCRIPT, *args] である。args の値は str() で文字にする。
    env は、今の環境変数に足すもの（値が None なら、その環境変数を外す）。
    出力の形は、毎回 check_output で確かめる。
    """
    require_script()
    environ = dict(os.environ)
    for key, value in (env or {}).items():
        if value is None:
            environ.pop(key, None)
        else:
            environ[key] = str(value)
    process = subprocess.run([sys.executable, str(SCRIPT), *[str(a) for a in args]], cwd=str(cwd), env=environ,
                             stdin=subprocess.DEVNULL, capture_output=True, timeout=RUN_TIMEOUT)
    stderr = process.stderr.decode("utf-8", "replace")
    return process.returncode, check_output(process.stdout, stderr), stderr


def load_script():
    """スクリプトを、新しいモジュールとして読み込んで返す（sys.dont_write_bytecode = True）。

    定数や関数を見るテスト（KEYS、vnc_response など）と、run_main で使う。読み込むたびに、新しいモジュールになる。
    """
    require_script()
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("hmi_vnc", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["hmi_vnc"] = module
    spec.loader.exec_module(module)
    return module


def run_main(cwd, *args, patch=None, module=None):
    """スクリプトを同じプロセスに読み込み、cwd に移って main(args) を動かす。返すものは run と同じ。

    差し替えが要るテストで使う（10.2）。
    - patch：{名前: 値} の dict。読み込んだモジュールの、その名前を差し替える（定数、hold、open など）。
      例：run_main(cwd, "screenshot", "--run", run_folder, patch={"NET_LIMIT": 2})
    - module：load_script() で読み込んで、自分で差し替えたモジュールを使うとき。なければ、新しく読み込む。
    - socket.create_connection のように、モジュールの外のものは、テストが mock.patch で差し替える。
    """
    if module is None:
        module = load_script()
    for name, value in (patch or {}).items():
        setattr(module, name, value)
    out, err = io.BytesIO(), io.BytesIO()
    stdout = io.TextIOWrapper(out, encoding="utf-8", newline="\n", write_through=True)
    stderr = io.TextIOWrapper(err, encoding="utf-8", newline="\n", write_through=True)
    here = os.getcwd()
    try:
        os.chdir(str(cwd))
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                code = module.main([str(a) for a in args])
            except SystemExit as e:  # main は sys.exit を呼ばない決まり（10.2）。呼べば、その値を終了コードとして返す
                code = e.code
    finally:
        os.chdir(here)
    stdout.flush()
    stderr.flush()
    text = err.getvalue().decode("utf-8", "replace")
    return code, check_output(out.getvalue(), text), text


def start_run(cwd, *extra, name="t", target="emu"):
    """start --target emu --name t（と extra）を動かし、成功を確かめて、run の値を返す（10.1 の「実行」）。"""
    code, result, _ = run(cwd, "start", "--target", target, "--name", name, *extra)
    if code != 0 or not result.get("ok"):
        raise AssertionError("start が失敗しました：%r" % result)
    return result["run"]


# ---- PNG ----

def read_png(path):
    """PNG を読み、(幅, 高さ, RGB のバイト) を返す。

    8 ビットの、グレー、RGB、パレット、グレーとアルファ、RGBA を読む（アルファは捨てる）。
    どのフィルタでも読む（vncdotool が書く PNG も読む）。インターレースは読まない。
    """
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("PNG ではありません：%s" % path)
    pos, idat, palette, header = 8, [], None, None
    while pos < len(data):
        length, kind = struct.unpack_from(">I4s", data, pos)
        body = data[pos + 8:pos + 8 + length]
        crc = struct.unpack_from(">I", data, pos + 8 + length)[0]
        if zlib.crc32(kind + body) != crc:
            raise ValueError("PNG の CRC が合いません（%r）" % kind)
        pos += 12 + length
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            palette = body
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
    width, height, depth, colour, _compression, _filter, interlace = header
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colour]
    if depth != 8 or interlace != 0:
        raise ValueError("8 ビットでインターレースのない PNG だけを読みます（深さ %d、インターレース %d）" % (depth, interlace))
    pixels = _unfilter(zlib.decompress(b"".join(idat)), width, height, channels)
    if colour == 2:
        rgb = bytes(pixels)
    elif colour == 6:
        out = bytearray(width * height * 3)
        out[0::3], out[1::3], out[2::3] = pixels[0::4], pixels[1::4], pixels[2::4]
        rgb = bytes(out)
    elif colour in (0, 4):
        gray = pixels[0::channels]
        out = bytearray(width * height * 3)
        out[0::3] = out[1::3] = out[2::3] = gray
        rgb = bytes(out)
    else:
        rgb = b"".join(palette[i * 3:i * 3 + 3] for i in pixels)
    return width, height, rgb


def _unfilter(data, width, height, bpp):
    """PNG の行のフィルタ（0〜4）を戻す。"""
    stride = width * bpp
    out = bytearray(stride * height)
    prev = bytearray(stride)
    pos = 0
    for y in range(height):
        kind = data[pos]
        line = bytearray(data[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        if kind == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif kind == 2:
            line = bytearray((a + b) & 0xFF for a, b in zip(line, prev))
        elif kind == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif kind == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 0xFF
        elif kind != 0:
            raise ValueError("PNG のフィルタ %d は、ありません" % kind)
        out[y * stride:(y + 1) * stride] = line
        prev = line
    return out


# ---- 画素の形式（テストの側の変換） ----

def _pack_table(maximum):
    """0〜255 の値を、0〜最大値に詰める表。最大値が 2 の累乗 − 1 なら、上位のビットを残す。"""
    if maximum & (maximum + 1) == 0 and maximum <= 255:
        return [v >> (8 - maximum.bit_length()) for v in range(256)]
    return [v * maximum // 255 for v in range(256)]


def encode_pixels(rgb, pf=PF32):
    """RGB のバイトを、画素の形式 pf（PF32 の形の dict）のバイトに直す。各色は _pack_table で詰める。"""
    if pf == PF32:
        out = bytearray(len(rgb) // 3 * 4)
        out[0::4], out[1::4], out[2::4] = rgb[2::3], rgb[1::3], rgb[0::3]
        return bytes(out)
    size = pf["bits"] // 8
    order = "big" if pf["big_endian"] else "little"
    tables = [_pack_table(m) for m in pf["max"]]
    shifts = pf["shift"]
    out = bytearray()
    for i in range(0, len(rgb), 3):
        value = 0
        for c in range(3):
            value |= tables[c][rgb[i + c]] << shifts[c]
        out += value.to_bytes(size, order)
    return bytes(out)


def decode_pixels(data, pf=PF32):
    """画素の形式 pf のバイトを、RGB のバイトに直す。各色の値 v は v * 255 // 最大値 で広げる（4.3）。"""
    if pf == PF32:
        out = bytearray(len(data) // 4 * 3)
        out[0::3], out[1::3], out[2::3] = data[2::4], data[1::4], data[0::4]
        return bytes(out)
    size = pf["bits"] // 8
    order = "big" if pf["big_endian"] else "little"
    out = bytearray()
    for i in range(0, len(data), size):
        value = int.from_bytes(data[i:i + size], order)
        for m, s in zip(pf["max"], pf["shift"]):
            out.append(((value >> s) & m) * 255 // m)
    return bytes(out)


# ---- RFB のメッセージを作る（偽のサーバーの手順に使う） ----

def u8(n):
    return struct.pack(">B", n)


def u16(n):
    return struct.pack(">H", n)


def u32(n):
    return struct.pack(">I", n)


def rfb_version(major=3, minor=8):
    """版の文字列（12 バイト）。例：rfb_version(3, 8) は b"RFB 003.008\\n"。"""
    return b"RFB %03d.%03d\n" % (major, minor)


def string_block(text):
    """U32 の長さと、その文字（理由の文、名前）。text は str（UTF-8 にする）か bytes。"""
    if isinstance(text, str):
        text = text.encode("utf-8")
    return u32(len(text)) + text


def pixel_format(pf=PF32):
    """画素の形式の 16 バイト（ServerInit と SetPixelFormat の中身）。"""
    return struct.pack(">BBBBHHHBBB3x", pf["bits"], pf["depth"], int(pf["big_endian"]), int(pf["true_colour"]),
                       *pf["max"], *pf["shift"])


def server_init(width, height, pf=PF32, name=b"FAKE-HMI"):
    """ServerInit：幅、高さ、画素の形式、名前。"""
    return u16(width) + u16(height) + pixel_format(pf) + string_block(name)


def rect_header(x, y, w, h, encoding):
    return struct.pack(">HHHHi", x, y, w, h, encoding)


def raw_rect(x, y, w, h, pixels):
    """Raw の四角形。pixels は、その画素の形式のバイト。"""
    return rect_header(x, y, w, h, 0) + pixels


def copy_rect(x, y, w, h, src_x, src_y):
    """CopyRect の四角形。"""
    return rect_header(x, y, w, h, 1) + u16(src_x) + u16(src_y)


def fb_update(*rects, count=None):
    """FramebufferUpdate。rects は raw_rect などで作ったバイト。count で、四角形の数の欄を変えられる。"""
    return struct.pack(">BxH", 0, len(rects) if count is None else count) + b"".join(rects)


def frame(width, height, rgb, pf=PF32):
    """画面全体を、Raw の四角形1つで送る FramebufferUpdate。rgb は RGB のバイト。"""
    return fb_update(raw_rect(0, 0, width, height, encode_pixels(rgb, pf)))


def one_pixel(rgb=b"\x00\x00\x00", pf=PF32):
    """左上の1画素だけの FramebufferUpdate（check の 1×1 の要求への答え。4.1）。"""
    return fb_update(raw_rect(0, 0, 1, 1, encode_pixels(rgb, pf)))


def bell():
    """Bell（種類 2）。"""
    return b"\x02"


def server_cut_text(text):
    """ServerCutText（種類 3）。"""
    if isinstance(text, str):
        text = text.encode("latin-1")
    return b"\x03\x00\x00\x00" + string_block(text)


def colour_map_entries(first, colours):
    """SetColourMapEntries（種類 1）。colours は (赤, 緑, 青) の並び（各 0〜65535）。"""
    return b"\x01\x00" + u16(first) + u16(len(colours)) + b"".join(struct.pack(">HHH", *c) for c in colours)


def handshake(version="3.8", security=1, width=800, height=480, pf=PF32, name=b"FAKE-HMI", types=None):
    """偽のサーバーの、ServerInit までの手順の並び（FakeServer の steps に使う）。

    - version："3.3"、"3.7"、"3.8"、または送る 12 バイト（rfb_version(3, 889) など）。クライアントの返事（12 バイト）を受ける。
      bytes のときは、そのあとの手順を、4.1 の決まりでクライアントが選ぶ版（3.8 以上は 3.8、3.7、ほかは 3.3）で作る。
    - security：選ばせる方式（1 か 2）。3.7 と 3.8 では、types（既定は [security]）を一覧として送り、選択の 1 バイトを受ける。
      3.3 では、U32 の security を送る。2 なら、16 バイトの問いを送り、答えの 16 バイトを受ける（答えは確かめない）。
    - 認証の結果は、3.8 か、方式が 2 のときに、U32 の 0 を送る。
    - そのあと、ClientInit の 1 バイトを受け、server_init(width, height, pf, name) を送る。
    """
    if isinstance(version, bytes):
        # クライアントは、(3, 8) 以上なら 3.8、(3, 7) なら 3.7、ほかは 3.3 で話す（4.1）
        sent = version
        number = (int(version[4:7]), int(version[8:11]))
        version = "3.8" if number >= (3, 8) else "3.7" if number == (3, 7) else "3.3"
    else:
        sent = rfb_version(3, int(version.split(".")[1]))
    steps = [("send", sent), ("recv", 12)]
    if version == "3.3":
        steps.append(("send", u32(security)))
    else:
        offered = [security] if types is None else list(types)
        steps += [("send", u8(len(offered)) + bytes(offered)), ("recv", 1)]
    if security == 2:
        steps += [("send", bytes(range(16))), ("recv", 16)]
    if version == "3.8" or security == 2:
        steps.append(("send", u32(0)))
    steps += [("recv", 1), ("send", server_init(width, height, pf, name))]
    return steps


# ---- クライアントの知らせを読む ----

CLIENT_MESSAGE_LENGTHS = {0: 20, 3: 10, 4: 8, 5: 6}  # 長さの決まった知らせ（種類 2 と 6 は、中身で決まる）


def client_message_length(data):
    """data の先頭のクライアントの知らせの長さ。まだ足りなければ None。知らない種類なら ValueError。"""
    if not data:
        return None
    kind = data[0]
    if kind in CLIENT_MESSAGE_LENGTHS:
        need = CLIENT_MESSAGE_LENGTHS[kind]
    elif kind == 2:
        need = 4 + 4 * struct.unpack_from(">H", data, 2)[0] if len(data) >= 4 else None
    elif kind == 6:
        need = 8 + struct.unpack_from(">I", data, 4)[0] if len(data) >= 8 else None
    else:
        raise ValueError("知らない種類のクライアントの知らせです（%d）" % kind)
    return need if need is not None and len(data) >= need else None


def client_messages(data):
    """クライアントの知らせが並んだバイトを、(種類, その知らせのバイト) の並びに分ける。最後の途中の知らせは捨てる。"""
    messages, pos = [], 0
    while True:
        need = client_message_length(data[pos:])
        if need is None:
            return messages
        messages.append((data[pos], bytes(data[pos:pos + need])))
        pos += need


def pointer_events(messages):
    """知らせの並びから、PointerEvent を (x, y, mask) の並びにして返す。"""
    out = []
    for kind, body in messages:
        if kind == 5:
            mask, x, y = struct.unpack_from(">BHH", body, 1)
            out.append((x, y, mask))
    return out


def update_requests(messages):
    """知らせの並びから、FramebufferUpdateRequest を (incremental, x, y, w, h) の並びにして返す。"""
    return [struct.unpack_from(">BHHHH", body, 1) for kind, body in messages if kind == 3]


# ---- 偽のサーバー ----

class FakeServer:
    """127.0.0.1 で1回だけ接続を受け、決めた手順のとおりに動く偽の VNC サーバー（10.3）。

    手順（steps）は、次の tuple の並びである。
    - ("send", バイト)：バイトを送る。
    - ("recv", n)：n バイトを受ける（ServerInit までの、版の返事、方式の選択、認証の答え、ClientInit に使う）。
    - ("until", 種類)：クライアントの知らせを、種類から長さを決めて1つずつ読み、その種類の知らせが来るまで受ける。
      種類は、整数か、整数の tuple。ServerInit のあとに使う。例：("until", 3) は、画面の要求が来るまで。
    - ("wait", 秒)：待つ。
    - ("close",)：接続を切る（理由の文は送らない）。
    手順を終えて、切っていなければ、クライアントが切るまで（または with を抜けるまで）受け続ける。
    "recv" と "until" で、timeout 秒、何も来なければ、そこで止める（error に TimeoutError）。

    受けたものは、次の属性で見る。
    - received：受け取ったバイトの全部（bytes）。
    - messages：最初の ("until", …) から後に受けた、クライアントの知らせの (種類, バイト) の並び。
    - error：手順の途中で起きた誤り（クライアントが切ったなど）。なければ None。
    with で使う。抜けるときに、接続を切って、スレッドを止める。
        with FakeServer(handshake() + [("until", 3), ("send", frame(...))]) as fake:
            run(cwd, "screenshot", ...)   # 設定の port は fake.port
        fake.received、fake.messages
    """

    def __init__(self, steps, timeout=20.0):
        self.steps = list(steps)
        self.timeout = timeout
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(1)
        self.port = self.listener.getsockname()[1]
        self._received = bytearray()
        self._buffer = bytearray()
        self._message_start = None  # messages を数え始めた、received の位置
        self.conn = None
        self.error = None
        self.connected = threading.Event()
        self.finished = threading.Event()
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._serve, name="fake-vnc-server", daemon=True)
        self.thread.start()

    @property
    def received(self):
        return bytes(self._received)

    @property
    def messages(self):
        if self._message_start is None:
            return []
        return client_messages(bytes(self._received[self._message_start:]))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def wait(self, timeout=10.0):
        """手順を終え、接続が終わるまで待つ。終われば True。"""
        return self.finished.wait(timeout)

    def close(self):
        self._stop.set()
        for sock in (self.conn, self.listener):
            if sock is not None:
                with contextlib.suppress(OSError):
                    sock.close()
        self.thread.join(5)

    def _fill(self, limit=True):
        """受けたバイトを、_buffer と received に足す。切られたら EOFError。

        limit が真なら、timeout 秒、何も来なければ TimeoutError。手順を終えたあとは、limit を偽にして、待ち続ける。
        """
        deadline = time.perf_counter() + self.timeout
        while not self._stop.is_set():
            self.conn.settimeout(0.05)
            try:
                chunk = self.conn.recv(65536)
            except socket.timeout:
                if limit and time.perf_counter() > deadline:
                    raise TimeoutError("クライアントが、%s 秒、何も送りませんでした" % self.timeout)
                continue
            if not chunk:
                raise EOFError("クライアントが接続を切りました")
            self._buffer += chunk
            self._received += chunk
            return
        raise EOFError("偽のサーバーを止めました")

    def _take(self, n):
        while len(self._buffer) < n:
            self._fill()
        data = bytes(self._buffer[:n])
        del self._buffer[:n]
        return data

    def _next_message(self):
        while True:
            need = client_message_length(self._buffer)
            if need is not None:
                return self._buffer[0], self._take(need)
            self._fill()

    def _serve(self):
        try:
            # 短い間隔で accept を繰り返し、close() されたら、すぐに止める（Linux では、close しても accept が起きないため）
            self.listener.settimeout(0.05)
            deadline = time.perf_counter() + self.timeout
            while self.conn is None:
                if self._stop.is_set() or time.perf_counter() > deadline:
                    return
                try:
                    conn, _ = self.listener.accept()
                except socket.timeout:
                    continue
                except OSError:
                    return
                conn.setblocking(True)
                self.conn = conn
                if self._stop.is_set():  # close() と行き違ったとき
                    return
            self.conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.connected.set()
            for step in self.steps:
                kind = step[0]
                if kind == "send":
                    self.conn.settimeout(self.timeout)
                    self.conn.sendall(step[1])
                elif kind == "recv":
                    self._take(step[1])
                elif kind == "until":
                    types = step[1] if isinstance(step[1], tuple) else (step[1],)
                    if self._message_start is None:
                        self._message_start = len(self._received) - len(self._buffer)
                    while self._next_message()[0] not in types:
                        pass
                elif kind == "wait":
                    if self._stop.wait(step[1]):
                        return
                elif kind == "close":
                    self.conn.close()
                    return
                else:
                    raise ValueError("知らない手順です：%r" % (step,))
            with contextlib.suppress(EOFError):  # 手順を終えたら、クライアントが切るまで受け続ける。切るのはふつうのこと
                while not self._stop.is_set():
                    self._fill(limit=False)
        except (EOFError, OSError, TimeoutError, ValueError) as e:
            self.error = e
        finally:
            if self.conn is not None:
                with contextlib.suppress(OSError):
                    self.conn.close()
            self.finished.set()


# ---- 最小の VNC クライアント ----

class RfbRefused(Exception):
    """サーバーが、方式の数 0（3.3 では方式 0）と理由の文を送って、接続を断った。reason に理由の文。"""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class RfbAuthFailed(Exception):
    """認証に失敗した。result に認証の結果（U32）、reason に理由の文（3.8 のときだけ。ほかは None）。"""

    def __init__(self, result, reason):
        super().__init__(result, reason)
        self.result, self.reason = result, reason


class RawClient:
    """エミュレータのテストで使う、最小の VNC クライアント（10.3）。スクリプトのコードは使わない。

        with RawClient(emu.port) as client:
            client.handshake()                 # 操作用のパスワードで、ServerInit まで
            client.tap(150, 130)               # 動かす、押す、0.1 秒、離す
            data = client.full_frame()         # 画面全体を求め、全部の画素を受け取る（クライアントの画素の形式のバイト）
            rgb = client.rgb()                 # 受け取った画面を RGB に直したもの

    handshake のあとは、次の属性がある：server_version（12 バイト）、version（"3.8" など）、security_types
    （3.7、3.8 では一覧。3.3 では [方式]）、security、width、height、pixel_format（PF32 の形の dict）、name（bytes）。
    VNC の認証の答えは、エミュレータの vnc_response で計算する（M17.1 の値で確かめてある）。
    """

    def __init__(self, port, timeout=5.0):
        self.timeout = timeout
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.server_version = self.version = None
        self.security_types, self.security = [], None
        self.width = self.height = 0
        self.pixel_format, self.name = None, None
        self.raw = None  # 受け取った画面（クライアントの画素の形式のバイト）
        self.covered = None  # 受け取った画素の印

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        with contextlib.suppress(OSError):
            self.sock.close()

    def send(self, data):
        self.sock.sendall(data)

    def recv_exact(self, n, timeout=None):
        self.sock.settimeout(self.timeout if timeout is None else timeout)
        data = bytearray()
        while len(data) < n:
            chunk = self.sock.recv(n - len(data))
            if not chunk:
                raise EOFError("サーバーが接続を切りました（%d バイトのうち %d バイトを受けたところ）" % (n, len(data)))
            data += chunk
        return bytes(data)

    def is_closed(self, timeout=2.0):
        """サーバーが、timeout 秒の内に接続を切れば True（来たバイトは読み捨てる）。"""
        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            self.sock.settimeout(max(0.01, deadline - time.perf_counter()))
            try:
                if not self.sock.recv(65536):
                    return True
            except socket.timeout:
                return False
            except OSError:
                return True
        return False

    def _reason(self):
        length = struct.unpack(">I", self.recv_exact(4))[0]
        return self.recv_exact(length).decode("utf-8", "replace")

    def handshake(self, password=PASSWORD, shared=1, version=None):
        """版、認証、ClientInit、ServerInit までを行う。断られたら RfbRefused、認証に失敗したら RfbAuthFailed。

        version は、返事の 12 バイト。None なら、サーバーの版が 3.3、3.7、3.8 ならその版、ほかは 3.8 で返事をする。
        password が None なら、認証なし（1）を選ぶ。
        """
        self.server_version = self.recv_exact(12)
        if version is None:
            version = self.server_version if self.server_version in (
                rfb_version(3, 3), rfb_version(3, 7), rfb_version(3, 8)) else rfb_version(3, 8)
        self.send(version)
        self.version = "3.%d" % int(version[8:11])
        if self.version == "3.3":
            kind = struct.unpack(">I", self.recv_exact(4))[0]
            self.security_types = [kind]
            if kind == 0:
                raise RfbRefused(self._reason())
            self.security = kind
        else:
            count = self.recv_exact(1)[0]
            if count == 0:
                self.security_types = []
                raise RfbRefused(self._reason())
            self.security_types = list(self.recv_exact(count))
            self.security = 2 if password is not None and 2 in self.security_types else 1
            self.send(u8(self.security))
        if self.security == 2:
            challenge = self.recv_exact(16)
            self.send(emulator_module().vnc_response(password, challenge))
        if self.security == 2 or self.version == "3.8":
            result = struct.unpack(">I", self.recv_exact(4))[0]
            if result != 0:
                raise RfbAuthFailed(result, self._reason() if self.version == "3.8" else None)
        self.send(u8(shared))
        head = self.recv_exact(20)
        self.width, self.height = struct.unpack_from(">HH", head)
        bits, depth, big, true_colour, rmax, gmax, bmax, rs, gs, bs = struct.unpack_from(">BBBBHHHBBB", head, 4)
        self.pixel_format = {"bits": bits, "depth": depth, "big_endian": bool(big), "true_colour": bool(true_colour),
                             "max": [rmax, gmax, bmax], "shift": [rs, gs, bs]}
        self.name = self.recv_exact(struct.unpack(">I", self.recv_exact(4))[0])
        self._reset_frame()
        return self

    def _reset_frame(self):
        size = self.pixel_format["bits"] // 8
        self.raw = bytearray(self.width * self.height * size)
        self.covered = bytearray(self.width * self.height)

    def set_pixel_format(self, pf):
        """SetPixelFormat を送る。このあと受ける画素は、この形式で読む。"""
        self.send(b"\x00\x00\x00\x00" + pixel_format(pf))
        self.pixel_format = dict(pf)
        self._reset_frame()

    def set_encodings(self, encodings):
        self.send(struct.pack(">BxH", 2, len(encodings)) + b"".join(struct.pack(">i", e) for e in encodings))

    def request(self, incremental=False, x=0, y=0, w=None, h=None):
        """FramebufferUpdateRequest を送る。w、h がなければ、画面の端まで。"""
        w = self.width - x if w is None else w
        h = self.height - y if h is None else h
        self.send(struct.pack(">BBHHHH", 3, int(incremental), x, y, w, h))

    def pointer(self, x, y, mask=0):
        self.send(struct.pack(">BBHH", 5, mask, x, y))

    def key(self, keysym, down):
        self.send(struct.pack(">BBxxI", 4, int(down), keysym))

    def tap(self, x, y, hold=0.1):
        """(x, y) にボタンなしで動かし、0.05 秒後に押して、hold 秒後に離す。"""
        self.pointer(x, y, 0)
        time.sleep(0.05)
        self.pointer(x, y, 1)
        time.sleep(hold)
        self.pointer(x, y, 0)

    def read_message(self, timeout=None):
        """サーバーの知らせを1つ読み、dict で返す。

        - {"type": "update", "rects": [(x, y, w, h, 符号化の方式, データ), ...]}（Raw のデータは画素のバイト）
        - {"type": "colour_map", "first": 番号, "colours": [...]}、{"type": "bell"}、{"type": "cut", "text": バイト}
        Raw の四角形は、受け取った画面（raw）にも書く。
        """
        kind = self.recv_exact(1, timeout)[0]
        if kind == 0:
            count = struct.unpack(">xH", self.recv_exact(3))[0]
            rects = []
            size = self.pixel_format["bits"] // 8
            for _ in range(count):
                x, y, w, h, encoding = struct.unpack(">HHHHi", self.recv_exact(12))
                if encoding != 0:
                    raise ValueError("Raw でない四角形です（%d）" % encoding)
                data = self.recv_exact(w * h * size)
                rects.append((x, y, w, h, encoding, data))
                for row in range(h):
                    a = ((y + row) * self.width + x) * size
                    self.raw[a:a + w * size] = data[row * w * size:(row + 1) * w * size]
                    b = (y + row) * self.width + x
                    self.covered[b:b + w] = b"\x01" * w
            return {"type": "update", "rects": rects}
        if kind == 1:
            first, n = struct.unpack(">xHH", self.recv_exact(5))
            colours = [struct.unpack(">HHH", self.recv_exact(6)) for _ in range(n)]
            return {"type": "colour_map", "first": first, "colours": colours}
        if kind == 2:
            return {"type": "bell"}
        if kind == 3:
            length = struct.unpack(">3xI", self.recv_exact(7))[0]
            return {"type": "cut", "text": self.recv_exact(length)}
        raise ValueError("知らない種類の知らせです（%d）" % kind)

    def read_update(self, timeout=None):
        """FramebufferUpdate が来るまで読み、その四角形の並びを返す。"""
        while True:
            message = self.read_message(timeout)
            if message["type"] == "update":
                return message["rects"]

    def full_frame(self, timeout=None):
        """画面全体の、全部を求める要求を送り、全部の画素を受け取るまで読む。受け取った画面のバイトを返す。"""
        self.covered = bytearray(self.width * self.height)
        self.request(False)
        while self.covered.count(1) < self.width * self.height:
            self.read_update(timeout)
        return bytes(self.raw)

    def rgb(self):
        """受け取った画面を、RGB のバイトに直して返す（各色は v * 255 // 最大値）。"""
        return decode_pixels(bytes(self.raw), self.pixel_format)
