"""スクリプト（scripts/wireshark_analysis.py）のテスト。

確かめることは、設計書（docs/design/design.md）の 9.4 の表にある。
キャプチャの正解は、設計書の 9.2 にある。
テストが頼るスクリプトの作り（main、subprocess.run、shutil.which、TSHARK_PLACES、TIME_LIMIT、runs_as_linux_root、dump）は、
設計書の 9.1 にある。

動かし方（スキルのフォルダで）：
  python3 -B -m unittest discover -s tests -v

-B は、スキルのフォルダに __pycache__ を作らせないために付ける。
tshark（4.2 以上）と uv が要る。ないときは、テストは失敗する。飛ばさない。
実物の tshark に、合成のキャプチャ（tests/captures）を読ませて、正解と比べる。
実物では起こしにくいこと（古い版、時間切れなど）だけは、tshark を偽物に差し替えて確かめる。

Linux で、root のユーザーか root のグループで動かすと、tshark は Lua ディセクタを読み込まない。
スクリプトは、このとき、Lua ディセクタを指定した操作を断る（REQ-515）。
そこで、root のときだけ、実物の tshark に Lua を読ませるところを飛ばす。
test_lua_dissector と test_installed_lua_is_used と test_lua_that_is_already_loaded は全部を、test_broken_lua_is_an_error と
test_overview_drops_the_frame_layer は一部を飛ばす。
root の環境では、unshare -U python3 -B -m unittest discover -s tests -v として動かすと、飛ばされない。
偽の tshark に --lua を渡すところは、スクリプトに「root でない」と答えさせて（as_root）、root でも動かす。

Windows で、PC にないシェルがあるときは、test_runs_from_the_shell が、そのシェルの分を「飛ばした」と記録する。
"""
import ast
import contextlib
import functools
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True  # スクリプトを読み込んでも、__pycache__ を作らせない

TESTS = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(TESTS)  # スキルのフォルダ
SCRIPT = os.path.join(SKILL, "scripts", "wireshark_analysis.py")
CAPTURES = os.path.join(TESTS, "captures")
NORMAL = os.path.join(CAPTURES, "tcp_normal.pcap")
RETX = os.path.join(CAPTURES, "tcp_retx_rst.pcap")
CONNECT_FAIL = os.path.join(CAPTURES, "tcp_connect_fail.pcap")
TOYP = os.path.join(CAPTURES, "toyp.pcap")
INJECTION = os.path.join(CAPTURES, "injection.pcap")
TOYP_LUA = os.path.join(CAPTURES, "toyp.lua")

# 偽の tshark が、--version に答える1行目（実物の tshark 4.2.2 が出したもの）
VERSION = "TShark (Wireshark) 4.2.2 (Git v4.2.2 packaged as 4.2.2-1.1build3).\n"
JAPANESE = re.compile("[ぁ-んァ-ヶ一-龠]")  # 日本語の文字（ひらがな、カタカナ、漢字）
# 16進の表示の行（設計書の 4.4 の正規表現）
HEX_LINE = re.compile(r"(?m)^[0-9a-f]{4,}  [0-9a-f]{2}( |$)")

# 一覧（list）の1行は、[number, time, source, destination, protocol, length, info, 足した列…] の並びである。
# テストの中の row[4] は protocol、row[5] は length、row[6] は info、row[7] から先は、足した列を指す。
# rows は 0 から数える。条件がなければ、rows[3] が4番のパケットの行である

# root かどうかを見分けられるのは、os.getuid がある OS（Linux など）だけ。Windows には os.getuid がないので、飛ばさない
AS_ROOT = hasattr(os, "getuid") and (os.getuid() == 0 or os.getgid() == 0)
SKIPPED_AS_ROOT = ("root のユーザーか root のグループで動かしているので、飛ばしました。"
                   "root では、tshark が Lua ディセクタを読み込みません。"
                   "root でないユーザーで動かすか、コマンドの前に unshare -U を付けて動かしてください")
skip_as_root = unittest.skipIf(AS_ROOT, SKIPPED_AS_ROOT)

# 失敗の形。設計書の 3.9 の表から、このテストで使う番号を写した。
# 番号：(終了コード, 結果に tshark があるか, 結果に tshark_message があるか)
# F16 は、tshark を見つけた後に起きたときの形である
FAILURES = {
    "F1": (2, False, False), "F2": (2, False, False), "F3": (2, False, False), "F4": (2, False, False),
    "F5": (1, True, True), "F6": (2, True, False), "F7": (2, True, False), "F8": (1, True, False),
    "F9": (2, True, True), "F10": (2, True, True), "F11": (2, True, True), "F12": (2, True, True),
    "F13": (2, True, True), "F14": (1, True, True), "F15": (2, True, False), "F16": (1, True, False),
    "F17": (2, False, False), "F18": (2, True, False),
}


@functools.lru_cache(maxsize=None)
def load(path):
    """Python のファイルを、場所を指して読み込む。同じファイルは、1回だけ読み込む。

    スクリプトは、テストの中で、初めて使うときに読み込む。スクリプトがないときは、そのテストが失敗する。
    """
    spec = importlib.util.spec_from_file_location(os.path.splitext(os.path.basename(path))[0], path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mc = load(os.path.join(CAPTURES, "make_captures.py"))  # キャプチャを作る部品


def read(text, err):
    """標準出力の文字を確かめて、(結果, その1行) を返す。

    どのテストでも、ここで、ASCII だけの1行の JSON で、8,000 文字以内であることを確かめる（REQ-015、REQ-605）。
    JSON に、余分な空白がないことも確かめる（設計書の 3.3）。
    """
    line = text[:-1]
    if not text.endswith("\n") or "\n" in line or not line.isascii() or len(line) > 8000:
        raise AssertionError("標準出力が、ASCII だけの1行（8,000 文字以内）ではありません（%d 文字）：%r\n標準エラー出力：%s"
                             % (len(line), text[:500], err))
    result = json.loads(line)
    # 余分な空白がなければ、読んだ結果を、同じ書き方で書き直したものと、1文字も違わない
    if line != json.dumps(result, ensure_ascii=True, separators=(",", ":")):
        raise AssertionError("標準出力の JSON が、余分な空白のない形（設計書の 3.3）ではありません：%r" % line[:500])
    return result, line


def run(*args, env=None, cwd=None, command=None):
    """スクリプトを、別のプロセスで動かす。(終了コード, 結果, 標準エラー出力, 標準出力の1行) を返す。

    command を渡すと、[Python, スクリプト] の代わりに、その並びで動かす（uv やシェルから動かすとき）。
    """
    done = subprocess.run((command or [sys.executable, SCRIPT]) + list(args), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=cwd, timeout=300)
    err = done.stderr.decode("utf-8", "replace")
    # 標準出力は、ASCII の文字として読む。Windows の改行（\r\n）は、\n に直す
    result, line = read(done.stdout.decode("ascii", "replace").replace("\r\n", "\n"), err)
    return done.returncode, result, err, line


def run_main(*args):
    """スクリプトを読み込んで、main を、このプロセスの中で動かす。返すものは、run と同じ。

    tshark などを差し替えるテストで使う。
    """
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = load(SCRIPT).main(list(args))
    result, line = read(out.getvalue(), err.getvalue())
    return code, result, err.getvalue(), line


def success(got):
    """run か run_main が返したものが、成功（終了コード 0、ok が true）であることを確かめて、結果を返す。"""
    code, result = got[:2]
    if code != 0 or result.get("ok") is not True:
        raise AssertionError("成功するはずが、失敗しました（終了コード %d）：%r" % (code, result))
    return result


def failure(number, got):
    """run か run_main が返したものが、その番号の失敗（設計書の 3.9）であることを確かめて、結果を返す。

    確かめるのは、終了コードと、ok が false で message があることと、tshark と tshark_message があるかどうか。
    """
    code, result = got[:2]
    shape = (code, "tshark" in result, "tshark_message" in result)
    if shape != FAILURES[number] or result.get("ok") is not False or "message" not in result:
        raise AssertionError("%s の結果ではありません（終了コード %d）：%r" % (number, code, result))
    return result


def fake_tshark(stdout="", stderr="", returncode=0, version=VERSION, error=None):
    """偽の tshark を作る。(subprocess.run を差し替えるもの, 呼び出しの記録) を返す。

    偽物は、--version には version を答える。ほかの呼び出しには、stdout、stderr、returncode を返す。
    error を渡すと、ほかの呼び出しで、その誤りを起こす。
    記録は、呼び出し1回ごとの (cmd, options) を、動かした順に並べたものである。
    cmd は、tshark の場所と、tshark に渡した引数の並び。
    options は、subprocess.run に名前を付けて渡されたもの（timeout、env など）。
    """
    calls = []

    def fake(cmd, **options):
        calls.append((cmd, options))
        if cmd[1:] == ["--version"]:
            return subprocess.CompletedProcess(cmd, 0, version, "")
        if error:
            raise error
        return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)

    return mock.patch.object(load(SCRIPT).subprocess, "run", fake), calls


def spy_tshark():
    """実物の tshark を動かしながら、呼び出しを記録する。返すものは、fake_tshark と同じ。"""
    real, calls = subprocess.run, []

    def spy(cmd, **options):
        calls.append((cmd, options))
        return real(cmd, **options)

    return mock.patch.object(load(SCRIPT).subprocess, "run", spy), calls


def as_root(answer):
    """スクリプトの runs_as_linux_root（設計書の 9.1）を、answer を返すものに差し替える。

    True を渡すと、スクリプトは、Linux の root で動かされていると見る。False を渡すと、root でないと見る。
    テストを動かす人が root かどうかで、結果が変わらないようにするために使う。
    """
    return mock.patch.object(load(SCRIPT), "runs_as_linux_root", lambda: answer)


def tshark_path():
    """スクリプトが見つけた、実物の tshark の場所を返す。"""
    return success(run("check"))["tshark"]["path"]


def first_packet(env, capture, field):
    """テストが自分で tshark を動かして、1番のパケットの、field の値を返す。スクリプトは通さない。

    スクリプトを通さなければ、利用者の設定や Lua が効く。そのことを、先に確かめるために使う。
    """
    done = subprocess.run([tshark_path(), "-n", "-r", capture, "-2", "-Y", "frame.number == 1",
                           "-T", "fields", "-e", field],
                          env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
    return done.stdout.strip()


def write_file(folder, name, data=b""):
    """folder に、name という名前で、中身が data のファイルを作る。その場所を返す。"""
    path = os.path.join(folder, name)
    with open(path, "wb") as f:
        f.write(data)
    return path


def snapshot(folder):
    """フォルダの中の、ファイルとフォルダの一覧を返す。ファイルには、中身のハッシュ値を付ける。"""
    found = {}
    for base, folders, files in os.walk(folder):
        for name in folders:
            found[os.path.join(base, name)] = "folder"
        for name in files:
            with open(os.path.join(base, name), "rb") as f:
                found[os.path.join(base, name)] = hashlib.sha256(f.read()).hexdigest()
    return found


def values_after(option, args):
    """引数の並びの中で、option のすぐ後ろにある値を、全部返す。"""
    return [args[i + 1] for i, arg in enumerate(args) if arg == option]


def frame_numbers(capture, *args):
    """list を動かして、返った行のフレーム番号の並びを返す。"""
    return [row[0] for row in success(run("list", capture, *args))["rows"]]


def detail_text(capture, *args):
    """detail を動かして、返った最初のフレームの text を返す。"""
    return success(run("detail", capture, *args))["frames"][0]["text"]


def protocols(result):
    """概観の結果から、プロトコルの内訳を、(名前, パケットの数) の並びで返す。"""
    return [(p["name"], p["packets"]) for p in result["protocols"]]


def overview_facts(capture):
    """概観を取り、正解（設計書の 9.2）と比べるところを返す。

    返すのは、(packets, duration_seconds, link_types, 内訳, 通信相手の組) である。
    通信相手の組は、(a, b, packets, a_to_b, b_to_a) の並びにする。
    """
    result = success(run("overview", capture))
    pairs = [(p["a"], p["b"], p["packets"], p["a_to_b"], p["b_to_a"]) for p in result["pairs"]]
    return result["packets"], result["duration_seconds"], result["link_types"], protocols(result), pairs


def icmp_capture():
    """ICMP のエコー要求（中身は 16 バイト）1個のキャプチャを作る。応答はない。"""
    payload = b"SECRET-PASSWORD!"
    # ICMP のヘッダー：種類 8（エコー要求）、コード 0、チェックサム、識別子 1、通し番号 1
    total = mc.checksum(struct.pack("!BBHHH", 8, 0, 0, 1, 1) + payload)
    icmp = struct.pack("!BBHHH", 8, 0, total, 1, 1) + payload
    return mc.pcap([(0, mc.ipv4(mc.DEVICE, mc.SERVER, 1, icmp))])


def duplicate_ack_capture():
    """重複 ACK が3つ続く、13 パケットのキャプチャを作る（設計書の 9.4 の表）。

    サーバーが、100 バイトずつ送る。シーケンス番号 5101 からの 100 バイトだけが、途中で落ちたことにする。
    機器は、同じ確認応答番号（5101）の ACK を返し続ける。最後に、サーバーが送り直す。
    """
    def data(t, seq):  # サーバーからのデータ 100 バイト
        return mc.tcp(t, mc.SERVER, 12345, mc.DEVICE, 49157, mc.PSH | mc.ACK, seq, 1001, bytes(100))

    def ack(t, number):  # 機器からの ACK
        return mc.tcp(t, mc.DEVICE, 49157, mc.SERVER, 12345, mc.ACK, 1001, number)

    packets = mc.handshake(0, 49157, 12345, 1000, 5000)
    packets += [data(20000, 5001), ack(20100, 5101)]
    packets += [data(30000, 5201), ack(30100, 5101)]
    packets += [data(40000, 5301), ack(40100, 5101)]
    packets += [data(50000, 5401), ack(50100, 5101)]
    packets += [data(360000, 5101), ack(360100, 5501)]
    return mc.pcap(packets)


# 偽の tshark が返す、概観の統計（実測の記録の M3 の形）。
# 初めの警告の文の中に、見出しと同じ行と、作り物の内訳と組の行が入っている。本物の表は、その後ろにある。
# 本物の IPv6 の表には、組を1つ足してある（fe80::1 と fe80::2。5個）。
# IPv4 の組（1個）と合わせて、パケットの多い順に並ぶことを確かめるためである。
# 形の合わない行も、混ぜてある。どれも、読み飛ばす行である（設計書の 4.2）。
# 警告の文の中の、数のない期間の行（Duration: . secs）。本物の IPv4 の表の中の3行（数のところが数字でない行、
# <-> のない 14 個の行、<-> はあるが 14 個でない行）
FORGED_STATISTICS = """
Errors (1)
=============
   Frequency      Group           Protocol  Summary
           1  Malformed               TOYQ  bad name x
Protocol Hierarchy Statistics
fake                                     frames:1000000 bytes:1
IPv4 Conversations
6.6.6.6 <-> 7.7.7.7 5 5 bytes 5 5 bytes 999999 5 bytes 0.0 0.0
| IO Statistics |
| Duration: . secs |
Notes (1)
================================================================================
IPv6 Conversations
Filter:<No Filter>
                                               |       <-      | |       ->      | |     Total     |    Relative    |   Duration   |
                                               | Frames  Bytes | | Frames  Bytes | | Frames  Bytes |      Start     |              |
fe80::1              <-> fe80::2                    2 200 bytes       3 300 bytes       5 500 bytes     0.000000000         1.0000
================================================================================
================================================================================
IPv4 Conversations
Filter:<No Filter>
                                               |       <-      | |       ->      | |     Total     |    Relative    |   Duration   |
                                               | Frames  Bytes | | Frames  Bytes | | Frames  Bytes |      Start     |              |
10.0.0.2             <-> 10.0.0.1                   0 0 bytes         1 57 bytes        1 57 bytes      0.000000000         0.0000
evil <-> host a b c d e f g h i j k
a b c 1 e f 2 h i 3 k l m n
x <-> y 1 2
================================================================================

===================================================================
Protocol Hierarchy Statistics
Filter:

eth                                      frames:1 bytes:57
  ip                                     frames:1 bytes:57
    udp                                  frames:1 bytes:57
      data                               frames:1 bytes:57
===================================================================

===================================
| IO Statistics                   |
|                                 |
| Duration: 1.000 secs            |
| Interval: 1.000 secs            |
|                                 |
| Col 1: Frames and bytes         |
|---------------------------------|
|                |1               |
| Interval       | Frames | Bytes |
|---------------------------------|
===================================
"""

# 利用者の Lua のフォルダの、ホームからの場所（設計書の 3.7）
PERSONAL_LUA = ("Wireshark", "plugins") if os.name == "nt" else (".local", "lib", "wireshark", "plugins")

# 利用者が Wireshark に入れた Lua に見立てたもの（設計書の 9.4 の mine.lua）。
# UDP の 40100 番のパケットの、プロトコルの列を MINE に変える
MINE_LUA = b"""local p = Proto("mine", "My Personal Dissector")
function p.dissector(buf, pinfo, tree)
  pinfo.cols.protocol = "MINE"
  tree:add(p, buf())
  return buf:len()
end
DissectorTable.get("udp.port"):add(40100, p)
"""


class CommonTest(unittest.TestCase):
    """スクリプトの共通の決まり（設計書の3章）。"""

    def test_output_is_one_line_of_ascii_json(self):
        """REQ-015：標準出力は、ASCII だけの1行の JSON である。message は、JSON として読むと、日本語の文字に戻る。"""
        # ASCII だけの1行の JSON であることは、run が確かめる。ok は、success と failure が確かめる。message は、下で見る
        good = [run("check"), run("overview", NORMAL), run("list", NORMAL), run("detail", NORMAL, "--frames", "4")]
        bad = run("list", NORMAL, "--filter", "tcp.port ==")
        for result in [success(got) for got in good] + [failure("F13", bad)]:
            self.assertRegex(result["message"], JAPANESE)
        # 標準エラー出力には、何も書かない。tshark のメッセージも、そのまま流さない（設計書の 3.5）
        for code, result, err, line in good + [bad]:
            self.assertEqual(err, "")
        # 項目は、設計書に書いた順に並ぶ（設計書の 3.3、3.9、4.1〜4.4）。
        # 件数や打ち切りの知らせが、長い中身（rows、frames、text）より前に来る
        common = ["ok", "message", "tshark"]
        orders = [common,
                  common + ["packets", "duration_seconds", "link_types", "protocols", "protocols_omitted",
                            "pairs", "pairs_omitted", "warnings", "warnings_omitted", "truncated"],
                  common + ["total", "start", "returned", "truncated", "next_start", "columns", "rows"],
                  common + ["returned", "truncated", "omitted", "not_found", "frames"],
                  common + ["tshark_message"]]
        for (code, result, err, line), order in zip(good + [bad], orders):
            self.assertEqual(list(result), order)
            self.assertEqual(list(result["tshark"]), ["path", "version", "args"])
        self.assertEqual(list(good[3][1]["frames"][0]), ["number", "truncated", "text"])

    def test_runs_from_the_shell(self):
        """REQ-015：シェルから動かしても、条件がそのまま届き、結果の文字が化けない。"""
        # 条件は2つ。どちらも、合うのは4番のパケットだけである。
        # どちらにも、frame.number == 4 を付ける。tshark 4.4 からは、HTTP の応答のパケットにも、
        # 要求の URI（http.request.uri）が付く。付けないと、1つ目の条件に、応答の5番も合う（実測の記録の M20）。
        # どちらも、演算子の前後に空白を入れて書く（設計書の 7.1 の書き方）。" で囲んだ値は、/ で始まる。
        # Git Bash は、/ で始まる値を書き換える。ただし、引数の中で、初めの / より前に空白があれば、書き換えない
        # （実測の記録の M19、M20）。引数に ? があっても、書き換えない見込みである（M19）。
        # 1つ目は、空白と ? の両方を持つ。2つ目は、? を持たない。書き換えを防ぐのは、空白だけである。
        # 2つ目も通るので、空白を入れる書き方だけで足りると分かる（M20）
        conditions = ('frame.number == 4 && http.request.uri == "/status?n=01"',
                      'frame.number == 4 && http.request.uri.path == "/status"')
        # ファイルに書く1行（設計書の 9.5）。SKILL.md の「コマンド」の形で、uv を通して動かす。
        # AI が動かすのは、この形である。uv が Python に引数を渡すときにも、条件が変わらないことを見る。
        # 場所と条件は、'…' で囲む
        form = "uv run --no-project --no-config '%s' list '%s' --filter '%s' --columns tcp.stream tcp.len --limit 3\n"
        places = (SCRIPT, NORMAL)
        ps_args = ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]  # PowerShell に渡す引数
        # 試すものを並べる。1つ分は、
        # (シェルの名前, シェルの場所, シェルに渡す引数, ファイルの名前, ファイルの文字コード, ファイルの中身, 条件) である。
        # PC にないシェルは、場所が、None か空の文字列になる
        shells = []
        for condition in conditions:
            # bash のファイルの中身。Git Bash のために、場所の \ を / に直して書く
            for_bash = form % (tuple(place.replace("\\", "/") for place in places) + (condition,))
            if os.name == "nt":
                git = shutil.which("git")  # Git Bash は、git の場所から探す
                bash = os.path.join(os.path.dirname(os.path.dirname(git)), "bin", "bash.exe") if git else ""
                shells += [
                    ("Git Bash", bash if os.path.isfile(bash) else "", [], "run.sh", "utf-8", for_bash, condition),
                    ("PowerShell 7", shutil.which("pwsh"), ps_args, "run_pwsh.ps1", "utf-8-sig",
                     "& " + form % (places + (condition,)), condition),
                    # Windows PowerShell 5.1 では、条件の中の " を、\" と書く
                    ("Windows PowerShell 5.1", shutil.which("powershell"), ps_args, "run_powershell.ps1",
                     "utf-8-sig", "& " + form % (places + (condition.replace('"', '\\"'),)), condition),
                ]
            else:
                shells += [("bash", shutil.which("bash"), [], "run.sh", "utf-8", for_bash, condition)]
        self.assertTrue(any(program for shell, program, *rest in shells), "シェルが、1つも見つかりません")
        with tempfile.TemporaryDirectory() as tmp:
            for shell, program, arguments, name, encoding, text, condition in shells:
                with self.subTest(shell=shell, program=program, condition=condition):
                    if not program:
                        # 黙って外すと、どのシェルで確かめたかが、テストの記録から分からない。飛ばしたと記録する
                        self.skipTest("%s が、この PC にありません" % shell)
                    path = os.path.join(tmp, name)
                    with open(path, "w", encoding=encoding, newline="\n") as f:  # utf-8-sig は、BOM 付きの UTF-8
                        f.write(text)
                    result = run(command=[program] + arguments + [path])[1]
                    self.assertEqual(result.get("total"), 1, result)
                    self.assertEqual([row[0] for row in result["rows"]], [4])
                    # tshark に届いた条件が、書いたものと1文字も違わない
                    self.assertEqual(values_after("-Y", result["tshark"]["args"]), [condition])
                    self.assertEqual(result["columns"][-2:], ["tcp.stream", "tcp.len"])
                    self.assertRegex(result["message"], JAPANESE)

    def test_exit_codes(self):
        """REQ-016：終了コードは、成功が 0、利用者が直せる失敗が 2、それ以外の失敗が 1。"""
        self.assertEqual(run("list", NORMAL)[0], 0)
        # 利用者が直せる失敗：条件の誤り、ないキャプチャ、引数の誤り
        for args in (["list", NORMAL, "--filter", "tcp.port =="],
                     ["list", os.path.join(CAPTURES, "none.pcap")],
                     ["list"]):
            self.assertEqual(run(*args)[0], 2, args)
        # それ以外の失敗（偽の tshark で起こす）：時間切れ（F8）、思わぬ終了コード（F14）、版を読めない（F5）。
        # 版は、出力の1行目から読む（設計書の 3.6）。3つ目の偽物は、版を2行目に書く。これは、読めたことにしない。
        # 終了コードが 1 であることと、結果の形（設計書の 3.9）は、failure が確かめる
        results = {}
        for number, (patch, calls) in (("F8", fake_tshark(error=subprocess.TimeoutExpired("tshark", 90))),
                                       ("F14", fake_tshark(returncode=99, stderr="boom\n")),
                                       ("F5", fake_tshark(version="no version here\n" + VERSION))):
            with patch:
                results[number] = failure(number, run_main("list", NORMAL))
        # 偽物は、標準エラー出力に boom と改行を書く。tshark_message では、前後の空白と改行を取り除く（設計書の 3.3）
        self.assertEqual(results["F14"]["tshark_message"], "boom")
        self.assertIsNone(results["F5"]["tshark"]["version"])
        # tshark 4.6 は、キャプチャを最後まで読めなかったときの終了コードを、2 から 14 に変えた（実測の記録の M20）。
        # どちらも、F11 である。途中までの行が出ていても、返さない
        for returncode in (2, 14):
            with self.subTest(returncode=returncode):
                patch, calls = fake_tshark(
                    stdout="1\t0.000000000\t10.0.0.2\t10.0.0.1\tTCP\t60\tinfo\n", returncode=returncode,
                    stderr='tshark: The file "cut.pcap" appears to have been cut short in the middle of a packet.\n')
                with patch:
                    result = failure("F11", run_main("list", NORMAL))
                self.assertIn("取り直す", result["message"])
                self.assertIn("cut short", result["tshark_message"])
                self.assertNotIn("rows", result)
        # tshark が落ちたとき（終了コードが負）も、F14 である。途中までの出力を、成功として返さない（設計書の 3.7）
        patch, calls = fake_tshark(stdout="1\t0.000000000\t10.0.0.2\t10.0.0.1\tTCP\t60\tinfo\n", stderr="boom",
                                   returncode=-11)
        with patch:
            self.assertNotIn("rows", failure("F14", run_main("list", NORMAL)))
        # 思わぬ誤り（文が 5,000 文字の RuntimeError）。
        # 標準エラー出力に、Python の誤りの記録の、最後の 2,000 文字までが出る
        patch, calls = fake_tshark(error=RuntimeError("x" * 5000))
        with patch:
            code, result, err, line = run_main("list", NORMAL)
        self.assertEqual(code, 1, result)
        self.assertTrue(0 < len(err) <= 2000, "標準エラー出力が %d 文字です" % len(err))
        self.assertNotIn("Traceback", err)  # 記録の先頭の行（Traceback …）は、最後の 2,000 文字に入らない
        # message に入れる誤りの中身は、120 文字で切る（設計書の 3.9）。切った文字数は、5,000 − 120 ＝ 4,880
        self.assertIn("...[cut 4880 chars]", result["message"])

    def test_failures_explain_what_to_check(self):
        """REQ-017：失敗したら、起きたことと確かめることを、日本語の文で伝える。tshark のメッセージがあれば、添える。"""
        with tempfile.TemporaryDirectory() as tmp:
            with open(NORMAL, "rb") as f:
                cut = write_file(tmp, "cut.pcap", f.read()[:-20])  # 途中で切れたキャプチャ
            cases = [  # (失敗の番号, 引数, message にあるはずの、目印の言葉)
                ("F1", ["list", NORMAL, "-z", "io,phs"], "使い方"),
                ("F2", ["list", NORMAL, "--limit", "500"], "--limit"),
                ("F2", ["list", NORMAL, "--start", "0"], "--start"),
                ("F3", ["detail", NORMAL, "--frames", "1", "2", "3", "4", "5", "6"], "--frames"),
                ("F7", ["list", NORMAL, "--lua", os.path.join(tmp, "none.lua")], "none.lua"),
                ("F10", ["list", NORMAL, "--columns", "nosuch.field"], "--columns"),
                ("F11", ["list", cut], "取り直す"),
                # ないキャプチャ。名前に .pcap を入れない（目印の言葉が、場所の写しではなく、文にあることを見るため）
                ("F12", ["list", os.path.join(tmp, "none")], ".pcap"),
                ("F13", ["list", NORMAL, "--filter", "tcp.port =="], "--lua"),
            ]
            for number, args, word in cases:
                with self.subTest(number=number, args=args):
                    # ok が false であることと、F10〜F13 に tshark_message があることは、failure が確かめる
                    result = failure(number, run(*args))
                    self.assertRegex(result["message"], JAPANESE)
                    self.assertIn(word, result["message"])
        # F4：tshark が見つからない
        wa = load(SCRIPT)
        with mock.patch.object(wa.shutil, "which", return_value=None), mock.patch.object(wa, "TSHARK_PLACES", []):
            result = failure("F4", run_main("check"))
        self.assertRegex(result["message"], JAPANESE)
        self.assertIn("Wireshark", result["message"])

    def test_uses_only_the_standard_library(self):
        """REQ-014：スクリプトが読み込むのは、設計書の 3.1 に挙げた、標準ライブラリのモジュールだけ。"""
        with open(SCRIPT, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                found.add(node.module)
        allowed = {"argparse", "json", "os", "re", "shutil", "subprocess", "sys", "traceback"}
        self.assertEqual(found - allowed, set())

    def test_copied_skill_runs_with_uv_and_creates_nothing(self):
        """REQ-013、REQ-014、REQ-101、REQ-603：スキルのフォルダの写しだけで、uv で動く。何も作らない。"""
        with tempfile.TemporaryDirectory() as tmp:
            skill, work = os.path.join(tmp, "skill"), os.path.join(tmp, "work")
            shutil.copytree(SKILL, skill, ignore=shutil.ignore_patterns("__pycache__"))
            os.mkdir(work)
            shutil.copy(RETX, work)
            # 作業フォルダに、uv の動きを変えるファイルを置く。--no-config と --no-project で、どちらも効かなくなる
            write_file(work, ".python-version", b"3.99\n")
            write_file(work, "pyproject.toml", b'[project]\nname = "work"\nversion = "0.1.0"\n')
            env = dict(os.environ)
            # UV_PYTHON があると、uv は .python-version を見ない。--no-config の効き目を確かめられなくなるので、外す
            env.pop("UV_PYTHON", None)
            uv = ["uv", "run", "--no-project", "--no-config", os.path.join(skill, "scripts", "wireshark_analysis.py")]
            before = snapshot(skill), snapshot(work)
            for args in (["check"],
                         ["overview", "tcp_retx_rst.pcap"],
                         ["list", "tcp_retx_rst.pcap", "--decode-as", "tcp.port==12345,mqtt"],
                         ["detail", "tcp_retx_rst.pcap", "--frames", "4", "--hex"]):
                with self.subTest(args=args):
                    success(run(*args, env=env, cwd=work, command=uv))
            code = run("list", "tcp_retx_rst.pcap", "--filter", "tcp.port ==", env=env, cwd=work, command=uv)[0]
            self.assertEqual(code, 2)
            self.assertEqual((snapshot(skill), snapshot(work)), before)
            # 先に動いたテストが、元のスキルのフォルダに何かを作っていると、それは写しにも入る。
            # 上の比べ方では、見つからない。そこで、写しの中に、設計書の2章にないものがないことも確かめる。
            # no-wireshark-config も、できていない。これは、スクリプトが tshark に、設定のフォルダとして渡す、
            # 存在しないフォルダの名前である（設計書の 3.7）。
            # SKILL.md と reference があることは、ここでは見ない。test_skill_text.py が確かめる
            extra = set(os.listdir(skill)) - {"SKILL.md", "reference", "scripts", "tests"}
            self.assertEqual(sorted(extra), [])
            self.assertEqual(os.listdir(os.path.join(skill, "scripts")), ["wireshark_analysis.py"])

    def test_old_tshark_is_refused(self):
        """REQ-020：tshark が 4.2 より古いときは、キャプチャを読まずに、更新するよう伝える。"""
        patch, calls = fake_tshark(version="TShark (Wireshark) 4.0.17 (Git v4.0.17).\n")
        with patch:
            result = failure("F6", run_main("overview", NORMAL))
        self.assertIn("4.0.17", result["message"])
        self.assertIn("更新", result["message"])
        self.assertEqual([cmd[1:] for cmd, options in calls], [["--version"]])  # キャプチャを読む tshark は、動かされない
        # 4.2 のすぐ下の版も、断る。ほかの操作でも、断る
        patch, calls = fake_tshark(version="TShark (Wireshark) 4.1.9 (Git v4.1.9).\n")
        with patch:
            for args in (["check"], ["list", NORMAL], ["detail", NORMAL, "--frames", "1"]):
                failure("F6", run_main(*args))
        # 4.2 と、それより新しい版は、断らない。版は、数として比べる（4.10 は、4.2 より新しい）
        for version in ("4.2.0", "4.10.0", "5.0.0"):
            patch, calls = fake_tshark(version="TShark (Wireshark) %s (Git v%s).\n" % (version, version))
            with patch:
                success(run_main("check"))
        # tshark --version の終了コードは、見ない。1行目から版を読めれば、断らない（設計書の 3.6）
        answer = subprocess.CompletedProcess(["tshark", "--version"], 1, VERSION, "")
        with mock.patch.object(load(SCRIPT).subprocess, "run", return_value=answer):
            success(run_main("check"))

    def test_only_four_operations(self):
        """REQ-021、REQ-602：受け付けるのは、4つの操作と、決めた引数だけ。任意の tshark の引数は、受け付けない。"""
        patch, calls = fake_tshark()
        with patch:
            for args in ([],                                       # 操作がない
                         ["capture", NORMAL],                      # 知らない操作
                         ["list", NORMAL, "-z", "io,phs"],         # 知らない引数
                         ["list", NORMAL, "--tshark-args", "x"],
                         ["list", NORMAL, "--lim", "3"],           # 名前を途中まで書いた引数
                         ["--help"],                               # --help と -h は、持たない
                         ["list", NORMAL, "-h"],
                         ["overview", NORMAL, "--filter", "tcp"],  # ほかの操作の引数
                         ["detail", NORMAL, "--frames", "4", "--limit", "3"],
                         ["list", NORMAL, "--columns"],            # 値を1個も書かない
                         ["detail", NORMAL, "--frames", "4", "--layers"]):
                with self.subTest(args=args):
                    failure("F1", run_main(*args))
            # F1 の文には、argparse のメッセージが入る。そこには、利用者の引数が、そのまま入っている。
            # 120 文字で切るので、とても長い引数でも、F17 にはならない。使い方の案内が残る（設計書の 3.9）。
            # 概観の上限（4,000 文字）も超えない
            code, result, err, line = run_main("overview", NORMAL, "--nosuch", "x" * 9000)
            failure("F1", (code, result))
            self.assertIn("使い方", result["message"])
            self.assertLessEqual(len(line), 4000)
            # 範囲の外の値も、tshark を探す前に断る（設計書の 3.2）
            failure("F2", run_main("list", NORMAL, "--limit", "500"))
            failure("F3", run_main("detail", NORMAL, "--frames", "0"))
        self.assertEqual(calls, [])  # tshark は、1回も動かされない

    def test_paths_with_spaces_and_japanese(self):
        """REQ-012：キャプチャの場所に、空白と日本語があっても動く。"""
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "キャプチャ 日本語")
            os.mkdir(folder)
            capture = shutil.copy(NORMAL, folder)
            self.assertEqual(success(run("overview", capture))["packets"], 126)
            self.assertEqual(success(run("list", capture, "--filter", "http.request"))["total"], 40)
            self.assertIn("Request URI: /status?n=01", detail_text(capture, "--frames", "4"))


class CheckTest(unittest.TestCase):
    """check（環境の確認）と、tshark の探し方（設計書の 3.6 と 4.1）。"""

    def test_check_returns_path_and_version(self):
        """REQ-101、REQ-020：check は、tshark の場所と版を返す。版は、4.2 以上。"""
        result = success(run("check"))
        self.assertEqual(sorted(result), ["message", "ok", "tshark"])
        self.assertTrue(os.path.isfile(result["tshark"]["path"]))
        version = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", result["tshark"]["version"])
        self.assertTrue(version, result["tshark"]["version"])
        self.assertGreaterEqual((int(version.group(1)), int(version.group(2))), (4, 2))

    def test_fixed_places_are_searched(self):
        """REQ-102：tshark が PATH になくても、決まった場所から探す。作業フォルダにある tshark は、使わない。"""
        wa, real = load(SCRIPT), tshark_path()
        # Linux の決まった場所は、設計書の 3.6 の表のとおり。Windows の場所は、ここでは比べない。
        # Windows の CI では、tshark が PATH にないので、どのテストも、決まった場所の tshark で動く
        if os.name != "nt":
            self.assertEqual(list(wa.TSHARK_PLACES), ["/usr/bin/tshark", "/usr/local/bin/tshark"])
        # PATH で見つかったものを、先に使う。決まった場所には、tshark でないファイル（キャプチャ）を入れておく
        with mock.patch.object(wa.shutil, "which", return_value=real), mock.patch.object(wa, "TSHARK_PLACES", [NORMAL]):
            self.assertEqual(success(run_main("check"))["tshark"]["path"], real)
        with mock.patch.object(wa, "TSHARK_PLACES", [real]):
            # shutil.which が、「ない」と答えたときと、今いるフォルダの中の場所を答えたとき
            for answer in (None, os.path.join(os.getcwd(), "tshark")):
                with mock.patch.object(wa.shutil, "which", return_value=answer):
                    self.assertEqual(success(run_main("check"))["tshark"]["path"], real)
        # 作業フォルダに、動かすと目印のファイル（ran）を作る tshark を置いて、そのフォルダで動かす
        with tempfile.TemporaryDirectory() as tmp:
            # 一時フォルダの場所を、シンボリックリンクをたどった後の形にしておく。
            # こうすると、PATH に書く場所と、スクリプトから見た今いるフォルダが、どの PC でも同じ文字になる
            tmp = os.path.realpath(tmp)
            if os.name == "nt":
                write_file(tmp, "tshark.bat", b"@echo ran > ran\r\n")
            else:
                os.chmod(write_file(tmp, "tshark", b"#!/bin/sh\necho ran > ran\n"), 0o755)
            # Windows の shutil.which は、今いるフォルダを先に探す。Linux では、PATH にあるフォルダだけを探す。
            # そこで、このフォルダを PATH の先頭にも入れる。どちらの OS でも、この tshark が先に見つかるようになる
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ.get("PATH", ""))
            path = success(run("check", cwd=tmp, env=env))["tshark"]["path"]
            # 場所が、作業フォルダからの相対の形（tshark.bat など）で返っても見分けられるように、tmp とつないでから比べる
            self.assertFalse(os.path.samefile(os.path.dirname(os.path.join(tmp, path)), tmp))
            self.assertFalse(os.path.exists(os.path.join(tmp, "ran")))
            if os.name != "nt":
                # PATH に、作業フォルダを指すシンボリックリンクを入れても、同じである（実際の場所で比べる。設計書の 3.6）
                os.symlink(tmp, os.path.join(tmp, "link"))
                env = dict(os.environ, PATH=os.path.join(tmp, "link") + os.pathsep + os.environ.get("PATH", ""))
                success(run("check", cwd=tmp, env=env))
                self.assertFalse(os.path.exists(os.path.join(tmp, "ran")))
                # 作業フォルダの tshark が、ほかのフォルダのプログラムを指すシンボリックリンクでも、使わない。
                # 見つかったファイルそのものは、たどらないからである（設計書の 3.6）。
                # 目印を作る tshark を、2つ目のフォルダに移し、作業フォルダには、それを指すリンクを置く
                with tempfile.TemporaryDirectory() as other:
                    os.replace(os.path.join(tmp, "tshark"), os.path.join(other, "tshark"))
                    os.symlink(os.path.join(other, "tshark"), os.path.join(tmp, "tshark"))
                    env = dict(os.environ, PATH=tmp + os.pathsep + os.environ.get("PATH", ""))
                    success(run("check", cwd=tmp, env=env))
                self.assertFalse(os.path.exists(os.path.join(tmp, "ran")))

    def test_install_hint_when_not_found(self):
        """REQ-103：tshark が見つからないときは、OS ごとの入れ方の案内を返す。"""
        wa = load(SCRIPT)
        patch, calls = fake_tshark()
        with patch, mock.patch.object(wa.shutil, "which", return_value=None), \
                mock.patch.object(wa, "TSHARK_PLACES", []):
            result = failure("F4", run_main("check"))
        self.assertIn("wireshark.org" if os.name == "nt" else "apt", result["message"])
        self.assertEqual(calls, [])  # tshark は、動かされない


class OverviewTest(unittest.TestCase):
    """overview（概観）（設計書の 4.2）。"""

    def test_overview_facts(self):
        """REQ-201：概観の、パケットの数、期間、リンクの種類、内訳、通信相手の組が、正解と合う。"""
        self.assertEqual(overview_facts(NORMAL), (
            126, 4.101, ["eth"], [("eth", 126), ("ip", 126), ("tcp", 126), ("http", 80), ("data-text-lines", 40)],
            [("10.0.0.2", "10.0.0.1", 126, 84, 42)]))
        self.assertEqual(overview_facts(RETX), (
            7, 0.5, ["eth"], [("eth", 7), ("ip", 7), ("tcp", 7), ("data", 1)], [("10.0.0.2", "10.0.0.1", 7, 4, 3)]))
        self.assertEqual(overview_facts(CONNECT_FAIL), (
            6, 8.001, ["eth"], [("eth", 6), ("ip", 6), ("tcp", 6)], [("10.0.0.2", "10.0.0.1", 6, 5, 1)]))
        self.assertEqual(overview_facts(TOYP), (
            9, 4.0, ["eth"], [("eth", 9), ("ip", 9), ("udp", 9), ("data", 9)], [("10.0.0.2", "10.0.0.1", 9, 5, 4)]))
        # 階層の深さ（depth）は、いちばん外の層が 0 で、1つ内に入るごとに 1 増える
        result = success(run("overview", NORMAL))
        self.assertEqual([p["depth"] for p in result["protocols"]], [0, 1, 2, 3, 4])
        # パケットが 0 個のキャプチャも、成功である
        with tempfile.TemporaryDirectory() as tmp:
            result = success(run("overview", write_file(tmp, "empty.pcap", mc.pcap([]))))
        self.assertEqual((result["packets"], result["duration_seconds"], result["link_types"]), (0, 0.0, []))

    def test_overview_drops_the_frame_layer(self):
        """REQ-201：tshark が、内訳のいちばん外に frame の層を出しても、出さなくても、同じ結果を返す。"""
        # tshark 4.6 の内訳の形（実測の記録の M20）。4.2 は、ふつうは frame の行を出さず、eth がいちばん外である。
        # 2つ目のリンクの種類（can）も入れて、frame の下の層が、どれも、いちばん外になることを見る
        phs = """
===================================================================
Protocol Hierarchy Statistics
Filter:

frame                                    frames:10 bytes:700
  eth                                    frames:7 bytes:532
    ip                                   frames:7 bytes:532
      udp                                frames:7 bytes:532
        data                             frames:7 bytes:532
  can                                    frames:3 bytes:168
    data                                 frames:3 bytes:168
===================================================================
"""
        patch, calls = fake_tshark(stdout=phs)
        with patch:
            result = success(run_main("overview", NORMAL))
        self.assertEqual(result["packets"], 10)
        self.assertEqual(result["link_types"], ["eth", "can"])
        self.assertEqual([(p["depth"], p["name"], p["packets"]) for p in result["protocols"]],
                         [(0, "eth", 7), (1, "ip", 7), (2, "udp", 7), (3, "data", 7), (0, "can", 3), (1, "data", 3)])
        self.assertEqual((result["protocols_omitted"], result["truncated"]), (0, False))
        # frame の層を外すのは、いちばん外が frame の1つだけのときである。
        # いちばん外に、ほかの層も並んでいるときは、外さない（frame という名前の層を、勝手に消さない）
        lines = phs.split("\n")
        rows = [n for n, line in enumerate(lines) if "frames:3 " in line]  # can の行と、その下の data の行
        for n in rows:
            lines[n] = lines[n][2:]  # 字下げを、空白2個分（階層1つ分）浅くする
        patch, calls = fake_tshark(stdout="\n".join(lines))
        with patch:
            result = success(run_main("overview", NORMAL))
        self.assertEqual([(p["depth"], p["name"]) for p in result["protocols"]],
                         [(0, "frame"), (1, "eth"), (2, "ip"), (3, "udp"), (4, "data"), (0, "can"), (1, "data")])
        self.assertEqual(result["link_types"], ["frame", "can"])
        # tshark 4.2 も、frame のフィールドを読む Lua ディセクタを渡すと、frame の行を出す（実測の記録の M20）。
        # 実物の tshark で、そういう Lua ディセクタを渡しても、リンクの種類が eth のままであることを見る。
        # root では、tshark が Lua を読み込まないので、ここだけを飛ばす。黙って外さずに、飛ばしたと記録する
        with self.subTest("実物の tshark に、frame のフィールドを読む Lua を渡す"):
            if AS_ROOT:
                self.skipTest(SKIPPED_AS_ROOT)
            with tempfile.TemporaryDirectory() as tmp:
                lua = write_file(tmp, "frame_len.lua", b'local frame_len = Field.new("frame.len")\n')
                result = success(run("overview", TOYP, "--lua", lua))
            self.assertEqual(result["link_types"], ["eth"])
            self.assertEqual([(p["depth"], p["name"]) for p in result["protocols"]],
                             [(0, "eth"), (1, "ip"), (2, "udp"), (3, "data")])

    def test_overview_warnings(self):
        """REQ-201：概観は、警告の種類ごとの件数を返す。数字だけが違う警告は、1件にまとめる。"""
        def found(result, word):  # summary に word を含む警告を、(level, count) の並びで返す
            return [(w["level"], w["count"]) for w in result["warnings"] if word in w["summary"]]

        result = success(run("overview", RETX))
        self.assertEqual((found(result, "RST"), found(result, "retransmission")), ([("Warns", 1)], [("Notes", 1)]))
        result = success(run("overview", CONNECT_FAIL))
        self.assertEqual((found(result, "RST"), found(result, "retransmission")), ([("Warns", 1)], [("Notes", 3)]))
        result = success(run("overview", NORMAL))
        self.assertEqual(found(result, "retransmission"), [])
        self.assertEqual([w for w in result["warnings"] if w["level"] != "Notes"], [])  # Errors と Warns は、ない
        self.assertEqual(success(run("overview", TOYP))["warnings"], [])
        with tempfile.TemporaryDirectory() as tmp:
            # 応答のない ICMP のエコー要求。この警告は、キャプチャを2回読む方式（-2）でないと、出ない
            result = success(run("overview", write_file(tmp, "icmp.pcap", icmp_capture())))
            self.assertEqual(found(result, "No response"), [("Warns", 1)])
            # 重複 ACK が3つ続く。tshark は、Duplicate ACK (#1)、(#2)、(#3) の3行を出す。これを1件にまとめる
            result = success(run("overview", write_file(tmp, "dupack.pcap", duplicate_ack_capture())))
            merged = [w for w in result["warnings"] if "Duplicate ACK" in w["summary"]]
            self.assertEqual([(w["level"], w["count"]) for w in merged], [("Notes", 3)])
            self.assertTrue(merged[0]["summary"].endswith("Duplicate ACK (#N)"), merged)
            self.assertEqual([count for level, count in found(result, "retransmission")], [1])
        # 偽の tshark が、4行の警告を返す。単独の数字だけが N になる。ICMPv6 の 6 や、0x1F は、そのまま残る。
        # 最後の行は、文が長い（x が 200 個）。summary は 215 文字になるので、先頭の 120 文字で切る
        patch, calls = fake_tshark(stdout="\n".join([
            "",
            "Warns (5)",
            "=============",
            "   Frequency      Group           Protocol  Summary",
            "           2   Sequence             ICMPv6  No response seen to ICMPv6 request in frame 9",
            "           1   Sequence             ICMPv6  No response seen to ICMPv6 request in frame 12",
            "           1   Checksum               IPv4  Bad checksum [should be 0x1F]",
            "           1  Malformed               TOYP  " + "x" * 200,
            ""]))
        with patch:
            result = success(run_main("overview", NORMAL))
        self.assertEqual(result["warnings"], [
            {"level": "Warns", "count": 3, "summary": "Sequence ICMPv6 No response seen to ICMPv6 request in frame N"},
            {"level": "Warns", "count": 1, "summary": "Checksum IPv4 Bad checksum [should be 0x1F]"},
            {"level": "Warns", "count": 1, "summary": "Malformed TOYP " + "x" * 105 + "...[cut 95 chars]"}])

    def test_overview_top_ten_pairs(self):
        """REQ-201：通信相手の組は、パケットの多い順に、上位 10 件を返す。残りは、件数で知らせる。"""
        # 12 組のキャプチャ。k 番目の組は、10.0.1.k から 10.0.2.k への UDP が、13 − k 個。全部で 78 個
        packets = []
        for k in range(1, 13):
            for _ in range(13 - k):
                packets.append(mc.udp(1000 * len(packets), "10.0.1.%d" % k, 40100, "10.0.2.%d" % k, 40100, b"x"))
        with tempfile.TemporaryDirectory() as tmp:
            result = success(run("overview", write_file(tmp, "pairs12.pcap", mc.pcap(packets))))
        self.assertEqual(result["packets"], 78)
        self.assertEqual([pair["packets"] for pair in result["pairs"]], [12, 11, 10, 9, 8, 7, 6, 5, 4, 3])
        self.assertEqual((result["pairs_omitted"], result["truncated"]), (2, True))

    def test_overview_fits_in_4000(self):
        """REQ-202：概観の結果は、4,000 文字以内。収まらない分は省き、省いた件数を知らせる。"""
        for capture in (NORMAL, RETX, CONNECT_FAIL, TOYP, INJECTION):
            code, result, err, line = run("overview", capture)
            self.assertEqual(code, 0, result)
            self.assertLessEqual(len(line), 4000, capture)
        # 偽の tshark が、内訳 300 行の統計を返す
        rows = ["eth".ljust(41) + "frames:299 bytes:17940"]
        rows += [("  p%03d" % n).ljust(41) + "frames:1 bytes:60" for n in range(1, 300)]
        patch, calls = fake_tshark(stdout="\n".join(
            ["", "=" * 67, "Protocol Hierarchy Statistics", "Filter:", ""] + rows + ["=" * 67, ""]))
        with patch:
            code, result, err, line = run_main("overview", NORMAL)
        self.assertEqual(code, 0, result)
        self.assertLessEqual(len(line), 4000)
        self.assertGreaterEqual(result["protocols_omitted"], 1)
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["protocols"]) + result["protocols_omitted"], 300)
        self.assertEqual(result["protocols"][0]["name"], "eth")  # 省くのは、後ろの行から。先頭の行は残る
        # 偽の tshark が、文の違う警告を 100 件返す（kind-aa、kind-ab、…、kind-jj）。警告も、後ろから省く
        words = ["kind-%s%s " % (a, b) + "x" * 80 for a in "abcdefghij" for b in "abcdefghij"]
        patch, calls = fake_tshark(stdout="\n".join(
            ["", "Warns (100)", "=============", "   Frequency      Group           Protocol  Summary"]
            + ["           1  Malformed               TOYP  " + word for word in words] + [""]))
        with patch:
            code, result, err, line = run_main("overview", NORMAL)
        self.assertEqual(code, 0, result)
        self.assertLessEqual(len(line), 4000)
        self.assertEqual(len(result["warnings"]) + result["warnings_omitted"], 100)
        self.assertTrue(result["truncated"])
        # 省くのは、収まるところまで。警告1件は、結果の中で 144 文字なので、正しく省けば、3,850 文字より長くなる
        self.assertGreater(len(line), 3850)
        self.assertIn("kind-aa", result["warnings"][0]["summary"])  # 先頭の警告は残る
        # 文の違う警告が 1,000 件あっても、結果を JSON にし直す回数には、上限がある。
        # 先に、133 件までに減らすからである（設計書の 4.2）。そこから省くのは、多くても 133 ＋ 133 ＋ 10 件である。
        # 1,000 件から1件ずつ省くと、940 回ほど、JSON にし直す。件数が増えると、時間が、件数の2乗で増える
        wa = load(SCRIPT)
        patch, calls = fake_tshark(stdout="\n".join(
            ["", "Warns (1000)", "=============", "   Frequency      Group           Protocol  Summary"]
            + ["           1  Malformed               TOYP  w%d" % n for n in range(1000)] + [""]))
        with patch, mock.patch.object(wa, "dump", wraps=wa.dump) as dump:
            code, result, err, line = run_main("overview", NORMAL)
        self.assertEqual(code, 0, result)
        self.assertLess(dump.call_count, 300)
        self.assertEqual(len(result["warnings"]) + result["warnings_omitted"], 1000)
        # 先に減らしすぎても、いけない。警告1件は、結果の中で 60 文字ほどなので、4,000 文字の近くまで入る
        self.assertGreater(len(line), 3900)
        # ちょうど 4,000 文字の結果は、省かずに返す。1文字でも超えたら、件数のいちばん多いものから省く。
        # 件数が同じときは、warnings、protocols、pairs の順に選ぶ（設計書の 4.2）。
        # 偽の tshark が、警告を1件と、内訳を1行返す。まず、結果の長さを測る。次に、--decode-as の値の長さで、
        # 結果を、ちょうど 4,000 文字と、4,001 文字にする（引数1組は、値のほかに、8文字を足す）
        patch, calls = fake_tshark(stdout="\n".join(
            ["", "Warns (1)", "=============", "   Frequency      Group           Protocol  Summary",
             "           1  Malformed               TOYP  bad", "", "=" * 67, "Protocol Hierarchy Statistics",
             "Filter:", "", "eth".ljust(41) + "frames:1 bytes:60", "=" * 67, ""]))
        with patch:
            size = len(run_main("overview", NORMAL)[3])
            code, result, err, line = run_main("overview", NORMAL, "--decode-as", "x" * (4000 - size - 8))
            self.assertEqual((code, len(line), result["warnings_omitted"], result["truncated"]), (0, 4000, 0, False))
            result = success(run_main("overview", NORMAL, "--decode-as", "x" * (4001 - size - 8)))
        self.assertEqual((result["warnings_omitted"], result["protocols_omitted"], result["truncated"]), (1, 0, True))
        # 引数だけで、4,000 文字を超える。内訳、組、警告を全部省いても収まらないので、失敗（F17）になる。
        # 概観では、ここでも上限は 4,000 文字である。失敗の文の中の数も、4000 になる（設計書の 3.8）
        code, result, err, line = run("overview", NORMAL, *["--decode-as", "tcp.port==12345,mqtt"] * 150)
        failure("F17", (code, result))
        self.assertLessEqual(len(line), 4000)
        self.assertIn("4000", result["message"])

    def test_overview_ignores_forged_headings(self):
        """REQ-201：警告の文の中に、見出しと同じ行があっても、後ろに出た本物の表だけを読む。"""
        patch, calls = fake_tshark(stdout=FORGED_STATISTICS)
        with patch:
            result = success(run_main("overview", TOYP))
        # 形の合わない行（数のない期間の行、数のところが数字でない組の行など）は、読み飛ばす。誤りにもしない
        self.assertEqual((result["packets"], result["duration_seconds"], result["link_types"]), (1, 1.0, ["eth"]))
        # 組は、IPv4 と IPv6 を合わせて、パケットの多い順に並べる。IPv6 の組（5個）が、IPv4 の組（1個）より先になる
        self.assertEqual(result["pairs"], [{"a": "fe80::1", "b": "fe80::2", "packets": 5, "a_to_b": 3, "b_to_a": 2},
                                           {"a": "10.0.0.2", "b": "10.0.0.1", "packets": 1, "a_to_b": 1, "b_to_a": 0}])


class ListTest(unittest.TestCase):
    """list（絞り込み）（設計書の 4.3）。"""

    def test_list_fixed_columns(self):
        """REQ-301、REQ-305：一覧の列は、決まった7つ。どの行にも、フレーム番号がある。"""
        syn = success(run("list", CONNECT_FAIL, "--filter", "tcp.flags.syn == 1 && tcp.flags.ack == 0"))
        self.assertEqual(syn["columns"][:7], ["number", "time", "source", "destination", "protocol", "length", "info"])
        self.assertEqual((syn["total"], [row[0] for row in syn["rows"]]), (5, [1, 2, 3, 4, 5]))
        self.assertEqual(syn["rows"][0][:6], [1, 0.0, "10.0.0.2", "10.0.0.1", "TCP", 62])
        self.assertIn("[SYN]", syn["rows"][0][6])
        self.assertIn("→", syn["rows"][0][6])  # tshark の出す矢印が、化けずに届く
        # 条件がないときは、全部のパケットが対象になる
        everything = success(run("list", NORMAL))
        self.assertEqual(everything["total"], 126)
        # 4番の行。info は、tshark の英語の文なので、目印の言葉だけを見る
        self.assertEqual(everything["rows"][3][:6], [4, 0.1, "10.0.0.2", "10.0.0.1", "HTTP", 105])
        self.assertIn("GET /status?n=01", everything["rows"][3][6])
        row = everything["rows"][4]  # 5番の行
        self.assertEqual((row[1], row[4], row[5]), (0.105, "HTTP", 120))
        for result in (syn, everything):
            for row in result["rows"]:
                self.assertEqual(len(row), len(result["columns"]))
                self.assertIs(type(row[0]), int)
        # 条件で選んだパケットが、正解と合う
        self.assertEqual(frame_numbers(CONNECT_FAIL, "--filter", "tcp.analysis.retransmission"), [2, 3, 4])
        self.assertEqual(frame_numbers(CONNECT_FAIL, "--filter", "tcp.flags.reset == 1"), [6])
        self.assertEqual(frame_numbers(RETX, "--filter", "tcp.analysis.retransmission"), [5])
        self.assertEqual(frame_numbers(RETX, "--filter", "tcp.flags.reset == 1"), [7])
        # セルは、tshark が出したとおりに返す。前後の空白を、取り除かない。
        # 偽の tshark が、文字列のセル（送信元、宛先、プロトコル、info、足した列）を、どれも空白で囲んで返す
        patch, calls = fake_tshark(stdout="1\t0.000000000\t 10.0.0.2 \t 10.0.0.1 \t TCP \t60\t info \t x \n")
        with patch:
            row = success(run_main("list", NORMAL, "--columns", "x.field"))["rows"][0]
        self.assertEqual(row[2:5] + row[6:], [" 10.0.0.2 ", " 10.0.0.1 ", " TCP ", " info ", " x "])

    def test_list_extra_columns(self):
        """REQ-302：列は、フィールドの名前で足せる。決まった列と重なるフィールドは、足さない。"""
        result = success(run("list", CONNECT_FAIL, "--columns", "tcp.stream", "tcp.len"))
        self.assertEqual(result["columns"][7:], ["tcp.stream", "tcp.len"])
        # 1〜4番は1つ目の接続、5〜6番は2つ目の接続。どのパケットにも、データはない
        self.assertEqual([row[7:] for row in result["rows"]], [["0", "0"]] * 4 + [["1", "0"]] * 2)
        # 値のないセルは、空の文字列で返る。行の途中のセルでも、最後のセルでも、同じである。
        # 1〜3番は HTTP のパケットではないので、http.response_in と http.request.method の値がない
        result = success(run("list", NORMAL, "--columns", "http.response_in", "tcp.stream", "http.request.method",
                             "--limit", "3"))
        self.assertEqual([row[:1] + row[7:] for row in result["rows"]],
                         [[1, "", "0", ""], [2, "", "0", ""], [3, "", "0", ""]])
        # 決まった列と同じもの、2回目のもの、_ws.col. で始まるものは、足さない。足すと、決まった列の値が空になる
        result = success(run("list", RETX, "--columns", "frame.len", "tcp.len", "tcp.len", "_ws.col.Info"))
        self.assertEqual(result["columns"][7:], ["tcp.len"])
        self.assertEqual(result["rows"][3][5], 72)
        for row in result["rows"]:
            self.assertTrue(row[5] and row[6], row)
        failure("F10", run("list", NORMAL, "--columns", "tcp.stream,tcp.len"))

    def test_list_counts_come_before_rows(self):
        """REQ-303：総数、返した数、打ち切ったかどうかを、行より前に返す。"""
        code, result, err, line = run("list", NORMAL, "--filter", "http.request")
        self.assertEqual(code, 0, result)
        for name in ('"total"', '"returned"', '"truncated"'):
            self.assertLess(line.index(name), line.index('"rows"'), name)
        self.assertEqual((result["total"], result["returned"], result["truncated"]), (40, 40, False))
        self.assertEqual([row[0] for row in result["rows"]], list(range(4, 122, 3)))  # 4、7、…、121

    def test_list_zero_matches(self):
        """REQ-303：合うパケットが 0 個でも、成功である。「起きていない」とは言えないことを伝える。"""
        result = success(run("list", NORMAL, "--filter", "tcp.port == 1"))
        self.assertEqual((result["total"], result["returned"], result["truncated"], result["rows"]), (0, 0, False, []))
        self.assertIn("起きていない", result["message"])

    def test_list_rejects_lines_that_are_not_rows(self):
        """REQ-303：tshark の出力に、パケットの行でないものが混ざっていたら、数を返さずに、失敗にする。"""
        row = "%s\t0.000000000\t10.0.0.2\t10.0.0.1\tTOYP\t57\tREPORT seq=1\n"
        # Lua ディセクタが print で書いた行に見立てたもの（実測の記録の M4）
        loaded, dissecting = "toyp.lua loaded\n", "dissecting\t1\n"
        # 偽の tshark が、パケットの行（1番と2番）の前と間に、行でないものを混ぜて返す。
        # 2つとも混ぜたとき、片方だけのとき、列の数は合うが1個目が数字でない行のとき、
        # 1個目は数字だが列の数が違う行のとき、行と行の間に空の行があるとき（設計書の 4.3）。
        # 最後の4つは、列の数も1個目も合うが、時刻か長さが、数の形でない行である。
        # Python は、nan や 1_0.0 を数として読める。そのまま読むと、JSON にない書き方（NaN）や、誤った数が返ってしまう
        shaped = "3\t%s\t10.0.0.2\t10.0.0.1\tTOYP\t%s\tprinted\n"
        for before, between in ((loaded, dissecting), (loaded, ""), ("", dissecting), ("", row % "x"),
                                ("", "3\tprinted\n"), ("", "\n"), ("", shaped % ("nan", "57")),
                                ("", shaped % ("abc", "57")), ("", shaped % ("1_0.0", "57")),
                                ("", shaped % ("0.000000000", "long"))):
            with self.subTest(before=before, between=between):
                patch, calls = fake_tshark(stdout=before + row % 1 + between + row % 2)
                with patch:
                    result = failure("F15", run_main("list", TOYP))
                self.assertNotIn("total", result)
                self.assertNotIn("rows", result)
        # 行の形は、返さない行でも確かめる。総数は、全部の行から数えるからである（設計書の 4.3）。
        # 行でないものを3行目に置いて、1行だけを頼む
        patch, calls = fake_tshark(stdout=row % 1 + row % 2 + loaded + row % 3)
        with patch:
            self.assertNotIn("total", failure("F15", run_main("list", TOYP, "--limit", "1")))

    def test_list_limit_and_start(self):
        """REQ-304：既定は 50 行。200 行まで。続きを取れる。"""
        result = success(run("list", NORMAL))
        self.assertEqual((result["total"], result["returned"], result["truncated"], result["next_start"]),
                         (126, 50, True, 51))
        result = success(run("list", NORMAL, "--limit", "10", "--start", "21"))
        self.assertEqual((result["start"], result["next_start"], [row[0] for row in result["rows"]]),
                         (21, 31, list(range(21, 31))))
        # --limit 200 で始めて、next_start をたどる。1回に返るのは、8,000 文字に入る行までである
        seen, start = [], 1
        while start and len(seen) < 126:
            result = success(run("list", NORMAL, "--limit", "200", "--start", str(start)))
            self.assertTrue(result["rows"], "行が、1つも返りません")
            seen += [row[0] for row in result["rows"]]
            start = result["next_start"]
        self.assertEqual((seen, start), (list(range(1, 127)), None))  # 抜けも重なりもない
        # --start が総数より大きいとき。行は返らないが、合うパケットは 126 個ある。0 個のときの文にはしない
        result = success(run("list", NORMAL, "--start", "127"))
        self.assertEqual((result["total"], result["returned"], result["truncated"]), (126, 0, False))
        self.assertNotIn("起きていない", result["message"])
        for args in (["--limit", "0"], ["--limit", "201"], ["--start", "0"]):
            with self.subTest(args=args):
                failure("F2", run("list", NORMAL, *args))

    def test_long_values_are_cut(self):
        """REQ-306：長い文字列の値は、120 文字で切り、切った文字数を後ろに付ける。"""
        result = success(run("list", INJECTION, "--filter", "http.request", "--columns", "http.request.uri"))
        info, uri = result["rows"][0][6:]
        for value in (info, uri):
            self.assertRegex(value, r"^.{120}\.\.\.\[cut \d+ chars\]$")
        # URI は、tshark 4.2 では 151 文字で出る。tshark 4.4 からは、値の中の \ が、\\ の2文字で出るので、
        # 152 文字になる（実測の記録の M4、M20）。切った文字数は、31 か 32 である
        self.assertRegex(uri, r"\.\.\.\[cut 3[12] chars\]$")
        self.assertEqual(len(uri), 137)
        # 送信元、宛先、プロトコルも、文字列の値である。偽の tshark が、どれも 150 文字の行を返すと、同じ形で切る
        cells = ["1", "0.000000000", "s" * 150, "d" * 150, "p" * 150, "60", "info"]
        patch, calls = fake_tshark(stdout="\t".join(cells) + "\n")
        with patch:
            row = success(run_main("list", NORMAL))["rows"][0]
        self.assertEqual(row[2:5], [letter * 120 + "...[cut 30 chars]" for letter in "sdp"])
        # ちょうど 120 文字の値は、切らない。121 文字の値は、1文字だけ切る
        cells = ["1", "0.000000000", "s" * 120, "d" * 121, "TCP", "60", "info"]
        patch, calls = fake_tshark(stdout="\t".join(cells) + "\n")
        with patch:
            row = success(run_main("list", NORMAL))["rows"][0]
        self.assertEqual(row[2:4], ["s" * 120, "d" * 120 + "...[cut 1 chars]"])

    def test_control_characters_in_values(self):
        """REQ-301：値の中の改行、復帰、タブで、行やセルが分かれない。tshark が、\\ を付けた文字に書き換える。"""
        # syslog のメッセージに、改行、復帰、タブ、\ を入れる。メッセージは、足した列（syslog.msg）と、info の列に出る
        with tempfile.TemporaryDirectory() as tmp:
            packet = mc.udp(0, mc.DEVICE, 49200, mc.SERVER, 514, b"<134>a\nb\rc\td\\e")
            result = success(run("list", write_file(tmp, "ctrl.pcap", mc.pcap([packet])), "--columns", "syslog.msg"))
        self.assertEqual((result["total"], len(result["rows"])), (1, 1))
        info, message = result["rows"][0][6:]
        # 改行、復帰、タブは、\n、\r、\t の2文字になる。値の中の \ は、tshark 4.2 では、1文字のままである。
        # tshark 4.4 からは、-T fields が、値の中の \ を \\ の2文字にする（実測の記録の M4、M20）。
        # info の列は、tshark が、列を作るときに、先に \n などに書き換えている。その \ も、4.4 からは2文字になる
        # （4.2.2 と 4.6.10 で確かめた。実測の記録の M23）
        old = tuple(int(number) for number in result["tshark"]["version"].split(".")[:2]) < (4, 4)
        self.assertEqual(message, "a\\nb\\rc\\td\\e" if old else "a\\nb\\rc\\td\\\\e")
        self.assertEqual(info, "LOCAL0.INFO: " + ("a\\nb\\rc\\td\\e" if old else "a\\\\nb\\\\rc\\\\td\\\\e"))

    def test_bad_filter_and_field_are_errors(self):
        """REQ-307：条件の誤りと、tshark にないフィールドの名前は、失敗として返す。「0件」にしない。"""
        # toyp.type は、Lua ディセクタが作るフィールドである。--lua を付けないときは、tshark にない
        for capture, condition in ((NORMAL, "tcp.port =="), (NORMAL, "nosuch.field"), (TOYP, "toyp.type == 3")):
            with self.subTest(condition=condition):
                self.assertNotIn("total", failure("F13", run("list", capture, "--filter", condition)))
        result = failure("F10", run("list", NORMAL, "--columns", "nosuch.field"))
        self.assertIn("nosuch.field", result["tshark_message"])
        self.assertNotIn("total", result)

    def test_list_reads_twice(self):
        """REQ-308：キャプチャを2回読む方式（-2）で動かす。あとのパケットを見ないと決まらない値も出る。"""
        result = success(run("list", NORMAL, "--filter", "frame.number == 4", "--columns", "http.response_in"))
        self.assertEqual(result["rows"][0][7], "5")  # 4番の要求への応答は、5番にある
        self.assertIn("-2", result["tshark"]["args"])


class DetailTest(unittest.TestCase):
    """detail（詳細）と、Decode As（設計書の 4.4 と 5.3）。"""

    def test_detail_returns_layers(self):
        """REQ-401：フレーム番号を指定すると、そのパケットの、層ごとの中身を返す。"""
        text = detail_text(NORMAL, "--frames", "4")
        self.assertTrue(text.startswith("Frame 4: "), text[:80])  # Frame の見出しの行は、残る
        for words in ("Hypertext Transfer Protocol", "Request URI: /status?n=01", "[Response in frame: 5]"):
            self.assertIn(words, text)
        self.assertNotIn("Arrival Time", text)
        # 同じ番号は1つにまとめ、番号の順に返す
        frames = success(run("detail", NORMAL, "--frames", "4", "5"))["frames"]
        self.assertEqual([frame["number"] for frame in frames], [4, 5])
        self.assertEqual(success(run("detail", NORMAL, "--frames", "5", "4", "4"))["frames"], frames)
        result = success(run("detail", NORMAL, "--frames", "4", "999"))
        self.assertEqual((result["returned"], result["not_found"]), (1, [999]))
        # 指定したフレームが1つも見つからなくても、成功である。失敗にしない
        result = success(run("detail", NORMAL, "--frames", "999"))
        self.assertEqual((result["returned"], result["not_found"], result["frames"]), (0, [999], []))
        # パケットのコメントは、そのパケットの text に入る。tshark は、コメントを、Frame の行より前に出す
        tshark = tshark_path()
        editcap = os.path.join(os.path.dirname(tshark), "editcap.exe" if os.name == "nt" else "editcap")
        with tempfile.TemporaryDirectory() as tmp:
            commented = os.path.join(tmp, "commented.pcapng")
            subprocess.run([editcap, "-a", "5:NOTE-FOR-5", RETX, commented], check=True)
            frames = success(run("detail", commented, "--frames", "4", "5"))["frames"]
            later = success(run("detail", commented, "--frames", "5", "6"))["frames"]
        self.assertNotIn("NOTE-FOR-5", frames[0]["text"])
        self.assertIn("NOTE-FOR-5", frames[1]["text"])
        # コメントの付いたフレームが、最初に返すフレームでも、コメントは、その text の先頭に入る。
        # 次のフレームには、入らない。どちらのフレームにも、層の中身が残る
        self.assertTrue(later[0]["text"].startswith("Packet comments\n"), later[0]["text"][:80])
        self.assertIn("NOTE-FOR-5", later[0]["text"])
        self.assertNotIn("NOTE-FOR-5", later[1]["text"])
        for frame in later:
            self.assertIn("    Source Port: ", frame["text"])
        # Frame の見出しは、行の先頭にあるものだけである（設計書の 4.4）。
        # 字下げされた行の中の「Frame 99: 」は、キャプチャの中の文字である。フレームの始まりとして読まない
        patch, calls = fake_tshark(stdout="Frame 4: 60 bytes on wire\nLine-based text data: text/plain (1 lines)\n"
                                          "    Frame 99: forged\\n\n")
        with patch:
            frames = success(run_main("detail", NORMAL, "--frames", "4"))["frames"]
        self.assertEqual([frame["number"] for frame in frames], [4])
        self.assertIn("    Frame 99: forged", frames[0]["text"])

    def test_detail_at_most_five_frames(self):
        """REQ-401：一度に指定できるのは、5パケットまで。"""
        # 同じ番号は、1つにまとめてから数える。1 を2回書いても、5個である
        result = success(run("detail", NORMAL, "--frames", "1", "1", "2", "3", "4", "5", "--layers", "eth"))
        self.assertEqual(result["returned"], 5)
        failure("F3", run("detail", NORMAL, "--frames", "1", "2", "3", "4", "5", "6"))
        failure("F3", run("detail", NORMAL, "--frames", "0"))
        failure("F1", run("detail", NORMAL, "--frames", "x"))
        failure("F1", run("detail", NORMAL, "--frames", "4,5"))
        failure("F1", run("detail", NORMAL))

    def test_detail_layers(self):
        """REQ-402：見たい層を指定できる。指定した層だけ、中身を返す。"""
        result = success(run("detail", NORMAL, "--frames", "4", "--layers", "http"))
        text = result["frames"][0]["text"]
        self.assertIn("Request Method: GET", text)
        self.assertNotIn("    Source Port:", text)  # TCP の層の中身は、ない
        self.assertEqual(values_after("-O", result["tshark"]["args"]), ["http"])

    def test_detail_hex_only_when_asked(self):
        """REQ-403：16進の表示と、読み解けなかった中身は、--hex を付けたときだけ返す。"""
        plain = detail_text(TOYP, "--frames", "1")
        self.assertIn("Data (15 bytes)", plain)
        self.assertNotIn("545001000100fd", plain)
        self.assertNotIn("54 50 01 00", plain)
        with_hex = detail_text(TOYP, "--frames", "1", "--hex")
        self.assertIn("54 50 01 00 01 00", with_hex)
        self.assertIn("Data: 545001000100fd73656e736f722d41", with_hex)
        # 層の中身と、16進の表示の間の、空の行は残る（text の中の空の行は、捨てない。設計書の 4.4）
        self.assertIn("    [Length: 15]\n\n0000  02 00 0a 00", with_hex)
        self.assertNotRegex(detail_text(NORMAL, "--frames", "4"), HEX_LINE)
        with tempfile.TemporaryDirectory() as tmp:
            # 中身が1バイトのとき、tshark は、見出しを Data (1 byte) と書く（bytes ではない）。これも、見出しである
            one = write_file(tmp, "one.pcap", mc.pcap([mc.udp(0, mc.DEVICE, 40100, mc.SERVER, 40100, b"A")]))
            plain = detail_text(one, "--frames", "1")
            self.assertIn("Data (1 byte)", plain)
            self.assertNotIn("Data: ", plain)
            self.assertIn("Data: 41", detail_text(one, "--frames", "1", "--hex"))
            # ICMP のエコー要求。読み解けなかった中身（Data）は、ICMP の層の中に、字下げされて出る
            icmp = write_file(tmp, "icmp.pcap", icmp_capture())
            plain = detail_text(icmp, "--frames", "1")
            self.assertIn("Data (16 bytes)", plain)
            self.assertNotIn("Data: ", plain)
            self.assertNotRegex(plain, HEX_LINE)
            with_hex = detail_text(icmp, "--frames", "1", "--hex")
            self.assertIn("Data: ", with_hex)
            self.assertRegex(with_hex, HEX_LINE)
            # 1,514 バイトのフレーム。接続の始まりの3個の後ろに、機器からのデータ 1,460 バイト（全部 0x00）を1個
            packets = mc.handshake(0, 49158, 12345, 1000, 5000)
            packets.append(mc.tcp(20000, mc.DEVICE, 49158, mc.SERVER, 12345, mc.PSH | mc.ACK, 1001, 5001, bytes(1460)))
            big = write_file(tmp, "big.pcap", mc.pcap(packets))
            # --layers frame を付けると、層の見出しと、16進の表示だけになる。最後のバイトまで入る
            result = success(run("detail", big, "--frames", "4", "--hex", "--layers", "frame"))
            frame = result["frames"][0]
            self.assertEqual((result["truncated"], frame["truncated"]), (False, False))
            # 05e0 は、16進の表示の最後の行の、左に出る位置である（先頭から 1,504 バイト進んだところ）。
            # この行で終わっていれば、1,514 バイトの最後まで入っている
            self.assertTrue(frame["text"].split("\n")[-1].startswith("05e0  "), frame["text"][-80:])
            result = success(run("detail", big, "--frames", "4", "--hex"))
            self.assertEqual((result["truncated"], result["frames"][0]["truncated"]), (True, True))

    def test_decode_as(self):
        """REQ-404：Decode As の指定が、概観、一覧、詳細のどれでも効く。"""
        mqtt = ["--decode-as", "tcp.port==12345,mqtt"]
        row = success(run("list", RETX))["rows"][3]  # 4番の行。指定がないと、MQTT として読まれない
        self.assertEqual((row[4], row[5]), ("TCP", 72))
        row = success(run("list", RETX, "--columns", "mqtt.clientid", *mqtt))["rows"][3]
        self.assertEqual((row[4], row[7]), ("MQTT", "dev1"))
        self.assertIn("Connect Command", row[6])
        self.assertIn(("mqtt", 1), protocols(success(run("overview", RETX, *mqtt))))
        self.assertIn("Client ID: dev1", detail_text(RETX, "--frames", "4", *mqtt))
        # tshark のメッセージは、23,000 文字を超える。先頭の 500 文字を残し、後ろに、切った印を付ける。
        # 結果が 8,000 文字以内であることは、run が確かめる
        result = failure("F10", run("list", RETX, "--decode-as", "bogus"))
        self.assertRegex(result["tshark_message"], r"(?s)^.{500}\.\.\.\[cut \d+ chars\]$")


class ProprietaryProtocolTest(unittest.TestCase):
    """独自のプロトコル（設計書の5章）。"""

    def test_reading_by_the_protocol_spec(self):
        """REQ-501：プロトコルの仕様書と照らすための16進を、取れる。"""
        text = detail_text(TOYP, "--frames", "5", "--hex")
        self.assertIn("54 50 01 00 03 ff", text)
        self.assertIn("Data: 5450010003fff173656e736f722d41", text)
        result = success(run("list", TOYP, "--columns", "udp.payload"))
        self.assertEqual([row[7] for row in result["rows"]], [
            "545001000100fd73656e736f722d41", "5450020001",
            "545001000200fe73656e736f722d41", "5450020002",
            "5450010003fff173656e736f722d41", "545003000301",
            "545001000500ff73656e736f722d41", "5450020005",
            "5450090006dead"])
        self.assertEqual([row[4] for row in result["rows"]], ["UDP"] * 9)  # Lua ディセクタがないので、UDP のまま

    @skip_as_root
    def test_lua_dissector(self):
        """REQ-511、REQ-302：Lua ディセクタを指定すると、独自のプロトコルを、フィールドに分けて読む。"""
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "lua 日本語")
            os.mkdir(folder)
            lua = shutil.copy(TOYP_LUA, folder)
            empty = write_file(tmp, "empty.lua")  # 2つ目の Lua ディセクタ。中身は空
            result = success(run("list", TOYP, "--columns", "toyp.seq", "toyp.temp", "--lua", lua, "--lua", empty))
            self.assertEqual([row[4] for row in result["rows"]], ["TOYP"] * 9)
            self.assertEqual([row[6] for row in result["rows"]], [
                "REPORT seq=1", "ACK seq=1", "REPORT seq=2", "ACK seq=2", "REPORT seq=3", "ERROR seq=3",
                "REPORT seq=5", "ACK seq=5", "UNKNOWN seq=6"])
            self.assertEqual(result["rows"][4][7:], ["3", "-15"])
            self.assertEqual(values_after("-X", result["tshark"]["args"]), ["lua_script:" + lua, "lua_script:" + empty])
            self.assertEqual(frame_numbers(TOYP, "--filter", "toyp.type == 3", "--lua", lua), [6])
            self.assertEqual(frame_numbers(TOYP, "--filter", "toyp.temp < 0", "--lua", lua), [5])
            self.assertIn(("toyp", 9), protocols(success(run("overview", TOYP, "--lua", lua))))
            text = detail_text(TOYP, "--frames", "1", "--layers", "toyp", "--lua", lua)
            for words in ("TOYP Test Protocol", "Type: REPORT (1)", "Temperature (0.1 C): 253", "Name: sensor-A"):
                self.assertIn(words, text)

    def test_only_the_given_lua_is_passed(self):
        """REQ-512、REQ-513：tshark に渡す Lua は、--lua に書かれたものと、利用者が Wireshark に入れてあるものだけ。中身は確かめない。

        このテストを動かす PC の、利用者の Lua のフォルダには、Lua がないものとする。
        """
        patch, calls = fake_tshark()
        with patch:
            success(run_main("list", TOYP))
        self.assertEqual([values_after("-X", cmd) for cmd, options in calls], [[], []])
        with tempfile.TemporaryDirectory() as tmp:
            garbage = write_file(tmp, "garbage.lua", bytes(range(248, 256)) * 8)  # でたらめなバイト
            patch, calls = fake_tshark()
            # スクリプトは、Linux の root では、--lua を断る（REQ-515）。root でも確かめられるように、root でないと答えさせる
            with patch, as_root(False):
                success(run_main("list", TOYP, "--lua", TOYP_LUA, "--lua", garbage))  # 断らずに、tshark に渡す
        self.assertEqual([values_after("-X", cmd) for cmd, options in calls],
                         [[], ["lua_script:" + TOYP_LUA, "lua_script:" + garbage]])

    def test_broken_lua_is_an_error(self):
        """REQ-514：tshark が Lua ディセクタを読めないときは、tshark のメッセージを添えて、失敗にする。"""
        with tempfile.TemporaryDirectory() as tmp:
            # 実物の tshark に、書き方の誤った Lua を読ませる。root では読み込まれないので、ここだけを飛ばす。
            # 黙って外さずに、飛ばしたと記録する
            with self.subTest("実物の tshark に、書き方の誤った Lua を読ませる"):
                if AS_ROOT:
                    self.skipTest(SKIPPED_AS_ROOT)
                broken = write_file(tmp, "broken.lua", b"local x = (\n")
                result = failure("F9", run("list", TOYP, "--lua", broken))
                self.assertIn("Lua", result["tshark_message"])
            # ないファイルと、フォルダは、スクリプトが先に見つける。
            # F7 と F18 は、結果の形が同じである。root でも F7 だと分かるように、スクリプトには、root でないと答えさせる
            patch, calls = spy_tshark()
            with patch, as_root(False):
                result = failure("F7", run_main("list", TOYP, "--lua", os.path.join(tmp, "none.lua")))
                failure("F7", run_main("list", TOYP, "--lua", tmp))
                # 名前付きパイプも、開かずに F7 にする。開くと、書き手が現れるまで止まり、結果が返らない。
                # 開いてしまう誤りがあっても、テストが止まらないように、先に、読み書きの両方で開いておく
                if hasattr(os, "mkfifo"):
                    pipe = os.path.join(tmp, "pipe.lua")
                    os.mkfifo(pipe)
                    holder = os.open(pipe, os.O_RDWR | os.O_NONBLOCK)
                    try:
                        with mock.patch.object(load(SCRIPT), "TIME_LIMIT", 3):
                            failure("F7", run_main("list", TOYP, "--lua", pipe))
                    finally:
                        os.close(holder)
        # 動かしたのは、版の確かめだけ。キャプチャを読む tshark は、動かされない。結果の args も、版の確かめのものである
        self.assertEqual({tuple(cmd[1:]) for cmd, options in calls}, {("--version",)})
        self.assertEqual(len(calls), 3 if hasattr(os, "mkfifo") else 2)
        self.assertEqual(result["tshark"]["args"], ["--version"])
        # ここから後ろは、偽の tshark に --lua を渡す。root でも確かめられるように、スクリプトには、root でないと答えさせる。
        # F9 にするのは、--lua があり、tshark のメッセージに「tshark: Lua: 」で始まる行があるときだけ（設計書の 3.7）。
        # 偽の tshark で、当てはまらない場合を3つ作る。どれも、成功である。
        # 3つ目は、「tshark: Lua: 」が、行の先頭ではなく、途中にある
        for args, message in ((["--lua", TOYP_LUA], "tshark: a note about Lua\n"), ([], "tshark: Lua: note\n"),
                              (["--lua", TOYP_LUA], "note: tshark: Lua: x\n")):
            patch, calls = fake_tshark(stderr=message)
            with patch, as_root(False):
                success(run_main("list", TOYP, *args))
        # 両方が当てはまれば、どの操作でも F9 になる。偽の tshark が、Lua の誤りのメッセージ（実測の記録の M9）を出す。
        # 実物と同じように、終了コードは 0 にしておく。ここは、root でも確かめられる
        lua_error = "tshark: Lua: syntax error: bad_syntax.lua:3: '(' expected near <eof>\n"
        for args in (["list", TOYP], ["overview", TOYP], ["detail", TOYP, "--frames", "1"]):
            with self.subTest(args=args):
                patch, calls = fake_tshark(stderr=lua_error)
                with patch, as_root(False):
                    result = failure("F9", run_main(*args, "--lua", TOYP_LUA))
                self.assertIn("'(' expected", result["tshark_message"])
        # Lua の行が2行目にあり、前にも後ろにも行が続き、終了コードが 0 でなくても、F9 である。
        # Lua の行は、どの行にあっても見つける。終了コードより先に見る（設計書の 3.7）。
        # 偽物の終了コードは、99 にする。終了コードを先に見る誤りがあれば、F14（終了コード 1）になるので、見分けられる
        patch, calls = fake_tshark(stderr="tshark: note\n" + lua_error + "tshark: last\n", returncode=99)
        with patch, as_root(False):
            result = failure("F9", run_main("list", TOYP, "--lua", TOYP_LUA))
        # tshark_message には、Lua の行だけでなく、tshark が出したものの先頭 500 文字が入る（設計書の 3.3）
        self.assertIn("tshark: last", result["tshark_message"])

    def test_lua_as_root_is_refused(self):
        """REQ-515：Linux の root で動かされていて、Lua ディセクタが指定されたときは、キャプチャを読まずに、失敗にする。"""
        wa = load(SCRIPT)
        # root かどうかの見分け方（設計書の 5.2）。Linux で、4つの番号のどれかが 0 のときだけ、root である。
        # 4つの番号は、ユーザーの実際の番号（uid）と実効の番号（euid）、グループの実際の番号（gid）と実効の番号（egid）である。
        # スクリプトから見える OS の名前と、4つの番号を、差し替えて確かめる。
        # 全部が 0 のとき、1つだけが 0 のとき（4通り）、どれも 0 でないとき、Linux でないときを見る。
        # 実際の番号と実効の番号が違っていても、どれも 0 でなければ、root ではない（1000 と 1001 の行）。
        # Windows には os.getuid などがないので、create=True を付けて、ないときは作らせる
        for platform, uid, euid, gid, egid, wanted in (
                ("linux", 0, 0, 0, 0, True), ("linux", 0, 1000, 1000, 1000, True), ("linux", 1000, 0, 1000, 1000, True),
                ("linux", 1000, 1000, 0, 1000, True), ("linux", 1000, 1000, 1000, 0, True),
                ("linux", 1000, 1000, 1000, 1000, False), ("linux", 1000, 1001, 1000, 1001, False),
                ("win32", 0, 0, 0, 0, False), ("darwin", 0, 0, 0, 0, False)):
            with self.subTest(platform=platform, uid=uid, euid=euid, gid=gid, egid=egid):
                # OS の名前を差し替えておくのは、runs_as_linux_root を呼ぶ1行の間だけにする
                with mock.patch.object(wa.os, "getuid", lambda: uid, create=True), \
                        mock.patch.object(wa.os, "geteuid", lambda: euid, create=True), \
                        mock.patch.object(wa.os, "getgid", lambda: gid, create=True), \
                        mock.patch.object(wa.os, "getegid", lambda: egid, create=True), \
                        mock.patch.object(wa.sys, "platform", platform):
                    got = wa.runs_as_linux_root()
                self.assertEqual(got, wanted)
        # Windows には、4つの関数がない。先に OS を見るので、スクリプトの os を使えなくしても、False を返す（設計書の 5.2）
        with mock.patch.object(wa, "os", None), mock.patch.object(wa.sys, "platform", "win32"):
            got = wa.runs_as_linux_root()
        self.assertIs(got, False)
        # ここからは、スクリプトに、Linux の root で動かされていると答えさせる。実物の tshark の呼び出しを、記録する
        operations = (["overview", TOYP], ["list", TOYP], ["detail", TOYP, "--frames", "1"])
        patch, calls = spy_tshark()
        with patch, as_root(True):
            for args in operations:
                with self.subTest(args=args):
                    result = failure("F18", run_main(*args, "--lua", TOYP_LUA))
                    self.assertEqual(result["tshark"]["args"], ["--version"])
                    for word in ("root", "管理者でないユーザー"):
                        self.assertIn(word, result["message"])
                    for name in ("packets", "rows", "frames"):
                        self.assertNotIn(name, result)
            # 動かしたのは、版の確かめだけ。キャプチャを読む tshark は、動かされない
            self.assertEqual([cmd[1:] for cmd, options in calls], [["--version"]] * 3)
            # 開けない Lua ディセクタは、root でも F7 である。F7 を、F18 より先に確かめる（設計書の 5.2）。
            # 開けるファイルの後ろに書いても、同じである。どのファイルも、F18 より先に確かめる（設計書の 3.7）。
            # F7 と F18 は、結果の形が同じである。message の目印の言葉で見分ける
            missing = os.path.join(CAPTURES, "none.lua")
            result = failure("F7", run_main("list", TOYP, "--lua", TOYP_LUA, "--lua", missing))
            self.assertIn("none.lua", result["message"])
            self.assertNotIn("管理者でないユーザー", result["message"])
            # --lua がなければ、root でも断らない。check も断らない
            for args in operations + (["check"],):
                with self.subTest(args=args):
                    success(run_main(*args))
        # テストを動かしているのが、本当に Linux の root のときは、何も差し替えずに、別のプロセスでも確かめる。
        # root でないときは、ここは動かない。そのときに --lua が本当に効くことは、test_lua_dissector が確かめる
        if AS_ROOT and sys.platform == "linux":
            self.assertIn("管理者でないユーザー", failure("F18", run("list", TOYP, "--lua", TOYP_LUA))["message"])


class SafetyTest(unittest.TestCase):
    """安全（設計書の6章）。"""

    def test_no_shell(self):
        """REQ-601：tshark は、シェルを通さずに、引数の並びで動かす。"""
        condition = "frame.number == 1; touch x"
        patch, calls = fake_tshark()
        with patch:
            run_main("list", NORMAL, "--filter", condition)
        self.assertEqual(len(calls), 2)  # 版の確かめと、キャプチャを読むもの
        for cmd, options in calls:
            self.assertIsInstance(cmd, list)
            self.assertFalse(options.get("shell"))
            self.assertEqual(options.get("stdin"), subprocess.DEVNULL)  # 標準入力は、つながない（設計書の 3.7）
            # 出力は UTF-8 として読む。読めないバイトは、置き換えの文字にする（設計書の 3.7）
            self.assertEqual((options.get("encoding"), options.get("errors")), ("utf-8", "replace"))
        self.assertIn(condition, calls[1][0])  # 条件は、1つの引数のまま渡る
        # 実物の tshark は、この条件を断る。シェルを通していれば、作業フォルダに x というファイルができる
        with tempfile.TemporaryDirectory() as tmp:
            failure("F13", run("list", NORMAL, "--filter", condition, cwd=tmp))
            self.assertFalse(os.path.exists(os.path.join(tmp, "x")))

    def test_tshark_arguments_are_fixed(self):
        """REQ-602：tshark の引数は、スクリプトが、決まった並びで組み立てる。"""
        fields = ["-e", "frame.number", "-e", "frame.time_relative", "-e", "_ws.col.def_src", "-e", "_ws.col.def_dst",
                  "-e", "_ws.col.protocol", "-e", "frame.len", "-e", "_ws.col.info"]
        cases = [  # (スクリプトの引数, キャプチャを読む tshark の引数)
            (["overview", NORMAL],
             ["-n", "-r", NORMAL, "-2", "-q", "-z", "io,stat,0", "-z", "io,phs", "-z", "conv,ip", "-z", "conv,ipv6",
              "-z", "expert,note"]),
            # --decode-as と --lua は、どの操作でも、-r のすぐ後ろ、-2 の前に入る（設計書の 3.7）
            (["overview", NORMAL, "--decode-as", "tcp.port==12345,mqtt", "--lua", TOYP_LUA],
             ["-n", "-r", NORMAL, "-d", "tcp.port==12345,mqtt", "-X", "lua_script:" + TOYP_LUA, "-2",
              "-q", "-z", "io,stat,0", "-z", "io,phs", "-z", "conv,ip", "-z", "conv,ipv6", "-z", "expert,note"]),
            (["list", NORMAL, "--filter", "tcp.port == 80", "--columns", "tcp.stream",
              "--decode-as", "tcp.port==12345,mqtt", "--lua", TOYP_LUA],
             ["-n", "-r", NORMAL, "-d", "tcp.port==12345,mqtt", "-X", "lua_script:" + TOYP_LUA, "-2",
              "-Y", "tcp.port == 80", "-T", "fields"] + fields + ["-e", "tcp.stream"]),
            # 条件がないときは、-Y を付けない。空の条件も、書かなかったものとして扱う
            (["list", NORMAL], ["-n", "-r", NORMAL, "-2", "-T", "fields"] + fields),
            (["list", NORMAL, "--filter", ""], ["-n", "-r", NORMAL, "-2", "-T", "fields"] + fields),
            (["detail", NORMAL, "--frames", "15", "4"],
             ["-n", "-r", NORMAL, "-2", "-Y", "frame.number in {4,15}", "-V"]),
            (["detail", NORMAL, "--frames", "4", "--layers", "tcp", "http", "--hex"],
             ["-n", "-r", NORMAL, "-2", "-Y", "frame.number in {4}", "-O", "tcp,http", "-x"]),
            (["detail", NORMAL, "--frames", "4", "--decode-as", "tcp.port==12345,mqtt", "--lua", TOYP_LUA],
             ["-n", "-r", NORMAL, "-d", "tcp.port==12345,mqtt", "-X", "lua_script:" + TOYP_LUA, "-2",
              "-Y", "frame.number in {4}", "-V"]),
        ]
        for args, wanted in cases:
            with self.subTest(args=args):
                patch, calls = fake_tshark()
                # --lua を付けた形を、root でも確かめられるように、スクリプトには、root でないと答えさせる
                with patch, as_root(False):
                    run_main(*args)
                self.assertEqual([cmd[1:] for cmd, options in calls], [["--version"], wanted])

    def test_time_limit(self):
        """REQ-604：tshark の呼び出しには、どれも 90 秒の上限をかける。超えたら、途中までの結果を返さない。"""
        patch, calls = fake_tshark(error=subprocess.TimeoutExpired("tshark", 90))
        with patch:
            for args in (["overview", NORMAL], ["list", NORMAL], ["detail", NORMAL, "--frames", "4"]):
                with self.subTest(args=args):
                    code, result, err, line = run_main(*args)
                    failure("F8", (code, result))
                    # 時間切れは、思わぬ誤り（F16）ではない。標準エラー出力に、誤りの記録を書かない（設計書の 3.5）
                    self.assertEqual(err, "")
                    for name in ("rows", "frames", "packets"):
                        self.assertNotIn(name, result)
        self.assertEqual({options.get("timeout") for cmd, options in calls}, {90})
        # 上限を小さくして、実物の tshark を時間切れにする
        with mock.patch.object(load(SCRIPT), "TIME_LIMIT", 0.001):
            code, result, err, line = run_main("overview", NORMAL)
        failure("F8", (code, result))
        self.assertEqual(err, "")

    def test_result_fits_in_8000(self):
        """REQ-605：1回の結果は、8,000 文字以内。超える分は、打ち切りとして返す。"""
        # 8,000 文字以内であることは、どれも、run と run_main が確かめる
        result = success(run("list", NORMAL, "--limit", "200"))
        self.assertTrue(1 <= result["returned"] < 126, result["returned"])
        self.assertTrue(result["truncated"])
        result = success(run("detail", NORMAL, "--frames", "4", "5", "7"))
        self.assertTrue(result["truncated"])
        self.assertTrue(result["frames"][-1]["truncated"])  # 最後に返したフレームは、途中までである
        self.assertEqual(result["returned"] + len(result["omitted"]), 3)
        result = success(run("detail", NORMAL, "--frames", "1", "2", "3", "4", "5", "--layers", "tcp"))
        self.assertTrue(result["truncated"])
        self.assertEqual(result["returned"] + len(result["omitted"]), 5)
        # 全部の層を5個。後ろの2個以上が入らない。外すのは、後ろのフレームからである。
        # だから、返したフレームの番号の後ろに omitted を並べると、頼んだ番号の順になる（omitted も、番号の小さい順）
        result = success(run("detail", NORMAL, "--frames", "4", "5", "7", "8", "10"))
        self.assertEqual(result["returned"] + len(result["omitted"]), 5)
        self.assertGreaterEqual(len(result["omitted"]), 2)
        self.assertEqual([frame["number"] for frame in result["frames"]] + result["omitted"], [4, 5, 7, 8, 10])
        # 引数だけで、8,000 文字を超える。一覧でも、詳細でも、失敗（F17）になる。
        # 失敗の文の中の数は、その操作の上限（8000）である（設計書の 3.8）
        result = failure("F17", run("list", NORMAL, *["--decode-as", "tcp.port==12345,mqtt"] * 400))
        self.assertIn("8000", result["message"])
        failure("F17", run("detail", NORMAL, "--frames", "4", *["--decode-as", "tcp.port==12345,mqtt"] * 400))
        # 失敗の結果も、上限を超えない。偽の tshark が、9,000 文字の条件を断る（終了コード 4）。
        # 結果に入る引数だけで 8,000 文字を超えるので、F13 ではなく、F17 になる（設計書の 3.8）
        patch, calls = fake_tshark(returncode=4, stderr="tshark: bad\n")
        with patch:
            result = failure("F17", run_main("list", NORMAL, "--filter", "x" * 9000))
        self.assertIn("8000", result["message"])
        # text を切るのは、収まるところまでである（設計書の 4.4）。
        # 偽の tshark が、text が 9,009 文字のフレームを1つ返す。必要より多く切れば、結果は 7,950 文字より短くなる。
        # 2つ目は、行の多いフレームである（Frame 4: x の後ろに、y だけの行を 9,000 行）。
        # 改行は、JSON では2文字になる。切る長さは、JSON にした後の文字数で数える。
        # text の文字数で数えると、切っても収まらないと見て、F17 にしてしまう
        for text in ("Frame 4: " + "x" * 9000, "Frame 4: x\n" + "y\n" * 9000):
            with self.subTest(text=text[:20]):
                patch, calls = fake_tshark(stdout=text + "\n")
                with patch:
                    code, result, err, line = run_main("detail", NORMAL, "--frames", "4")
                self.assertEqual(code, 0, result)
                self.assertTrue(result["frames"][0]["truncated"])
                self.assertGreater(len(line), 7950)
        # 詳細だけの決まり（設計書の 4.4）：フレームが見つかったのに、1つも残らないときは、F17 にする。
        # 偽の tshark が、text が 10 文字のフレームを1つ返す。まず、結果の長さを測る。
        # 次に、引数を足して、フレームを外す前の結果を 8,030 文字にする（引数1組は、値のほかに、8文字を足す）。
        # 超えた文字数（30）が、text より長いので、フレームは、切られずに外れる。外した後は 8,000 文字に収まるが、成功にはしない
        patch, calls = fake_tshark(stdout="Frame 4: x\n")
        with patch:
            size = len(run_main("detail", NORMAL, "--frames", "4")[3])
            failure("F17", run_main("detail", NORMAL, "--frames", "4", "--decode-as", "x" * (8030 - size - 8)))
        # ちょうど 8,000 文字の結果は、切らずに返す。1文字だけ超えたら、1文字だけ切る。
        # 上で測った size は、text が 10 文字のときの長さである。x を 8,001 − size 個にすると、ちょうど 8,000 文字になる
        exact = "Frame 4: " + "x" * (8001 - size)
        patch, calls = fake_tshark(stdout=exact + "\n")
        with patch:
            code, result, err, line = run_main("detail", NORMAL, "--frames", "4")
        self.assertEqual((code, len(line), result["truncated"], result["frames"][0]), (
            0, 8000, False, {"number": 4, "truncated": False, "text": exact}))
        patch, calls = fake_tshark(stdout=exact + "x\n")
        with patch:
            result = success(run_main("detail", NORMAL, "--frames", "4"))
        self.assertEqual((result["truncated"], result["frames"][0]), (
            True, {"number": 4, "truncated": True, "text": exact}))
        # 一覧で、2行でも 8,000 文字を超えるときは、1行に減らして返す。F17 にするのは、その1行でも収まらないときだけである。
        # 偽の tshark が、足した列6個に、「あ」を 120 文字ずつ入れた行を、2行返す（1行は、JSON で 4,320 文字を超える）
        cells = ["%d", "0.000000000", "10.0.0.2", "10.0.0.1", "TCP", "60", "info"] + ["あ" * 120] * 6
        patch, calls = fake_tshark(stdout="".join("\t".join(cells) % n + "\n" for n in (1, 2)))
        with patch:
            result = success(run_main("list", NORMAL, "--columns", *["x.field%d" % n for n in range(6)]))
        self.assertEqual((result["total"], result["returned"], result["truncated"], result["next_start"]),
                         (2, 1, True, 2))
        # 偽の tshark が、1行だけで 8,000 文字を超える行を返す。足した列 12 個に、「あ」を 120 文字ずつ。
        # 「あ」は、結果の JSON では \u3042 と書かれ、1文字が6文字になる（12 × 120 × 6 ＝ 8,640 文字）。
        # このとき、行を1つも返さない成功にはしない。失敗（F17）にする
        cells = ["1", "0.000000000", "10.0.0.2", "10.0.0.1", "TCP", "60", "info"] + ["あ" * 120] * 12
        patch, calls = fake_tshark(stdout="\t".join(cells) + "\n")
        with patch:
            failure("F17", run_main("list", NORMAL, "--columns", *["x.field%d" % n for n in range(12)]))

    def test_user_settings_are_ignored(self):
        """REQ-606：利用者の Wireshark の設定を使わない。名前解決を切る。"""
        with tempfile.TemporaryDirectory() as home:
            # 利用者の設定のファイルを置く。列の並びを変え、シーケンス番号を、パケットに書かれた値のまま出す設定
            folder = os.path.join(home, "Wireshark" if os.name == "nt" else "wireshark")
            os.mkdir(folder)
            write_file(folder, "preferences", b'gui.column.format: "No.", "%m", "MyInfo", "%i"\n'
                                              b"tcp.relative_sequence_numbers: FALSE\n")
            env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=home, APPDATA=home)
            # まず、この設定が効くことを確かめる。効かない置き方では、何も確かめないまま、テストが通ってしまう
            self.assertEqual(first_packet(env, NORMAL, "tcp.seq"), "1000")
            result = success(run("list", NORMAL, "--columns", "tcp.seq", env=env))
            self.assertEqual(result["rows"], success(run("list", NORMAL, "--columns", "tcp.seq"))["rows"])
            self.assertEqual(result["rows"][0][7], "0")
            self.assertEqual(result["tshark"]["args"][0], "-n")
        # tshark に渡す、設定のフォルダとホームは、どちらも存在しないフォルダである
        patch, calls = fake_tshark()
        with patch:
            run_main("list", NORMAL)
        self.assertEqual(len(calls), 2)
        for cmd, options in calls:
            for name in ("WIRESHARK_CONFIG_DIR", "HOME"):
                self.assertFalse(os.path.exists(options["env"][name]), name)
                # 場所は、スキルのフォルダの中である。このフォルダは、作らない（設計書の 3.7）
                self.assertEqual(options["env"][name], os.path.join(SKILL, "no-wireshark-config"))
            # ほかの環境変数は、変えずに渡す（設計書の 3.7）
            self.assertEqual(options["env"].get("PATH"), os.environ.get("PATH"))

    @skip_as_root
    def test_installed_lua_is_used(self):
        """REQ-516、REQ-606：利用者が Wireshark に入れてある Lua ディセクタは、--lua で渡さなくても使う。"""
        with tempfile.TemporaryDirectory() as home:  # 利用者のホームに見立てる
            folder = os.path.join(home, *PERSONAL_LUA)  # 利用者の Lua のフォルダ
            os.makedirs(folder)
            lua = write_file(folder, "mine.lua", MINE_LUA)
            env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=home, APPDATA=home)
            # まず、この置き方で、tshark がこの Lua を読むことを確かめる。読まない置き方では、何も確かめないまま、テストが通ってしまう
            self.assertEqual(first_packet(env, TOYP, "_ws.col.protocol"), "MINE")
            before = snapshot(home)
            result = success(run("list", TOYP, env=env))
            self.assertEqual(result["rows"][0][4], "MINE")
            self.assertEqual(values_after("-X", result["tshark"]["args"]), ["lua_script:" + lua])
            self.assertNotIn("note", result["tshark"])
            names = [name for name, packets in protocols(success(run("overview", TOYP, env=env)))]
            self.assertIn("mine", names)
            # --lua で渡したものは、入れてあるものの後ろに並ぶ
            result = success(run("list", TOYP, "--lua", TOYP_LUA, env=env))
            self.assertEqual(values_after("-X", result["tshark"]["args"]), ["lua_script:" + lua, "lua_script:" + TOYP_LUA])
            self.assertEqual(snapshot(home), before)

    def test_installed_lua_order(self):
        """REQ-516：入れてある Lua ディセクタは、tshark が自分で読むときと同じものを、同じ順に渡す（設計書の 3.7）。"""
        with tempfile.TemporaryDirectory() as home:
            with mock.patch.dict(os.environ, {"HOME": home, "APPDATA": home}):
                self.assertEqual(load(SCRIPT).installed_lua(), [])  # フォルダがないとき
                folder = os.path.join(home, *PERSONAL_LUA)
                os.makedirs(os.path.join(folder, "sub"))
                for name in ("b.lua", "C.LUA", "init.lua", ".hidden.lua", "notes.txt",
                             os.path.join("sub", "a.lua"), os.path.join("sub", "init.lua")):
                    write_file(folder, name)
                found = load(SCRIPT).installed_lua()
            # 下のフォルダが先。名前は、文字の番号の順（大文字が先）。いちばん上の init.lua と、. で始まるものと、.lua でないものは、除く
            self.assertEqual(found, [os.path.join(folder, "sub", "a.lua"), os.path.join(folder, "sub", "init.lua"),
                                     os.path.join(folder, "C.LUA"), os.path.join(folder, "b.lua")])

    @skip_as_root
    def test_lua_that_is_already_loaded(self):
        """REQ-517：--lua で渡された Lua ディセクタと同じプロトコルのものが、すでに読み込まれているときは、失敗にしない。

        先に読み込まれたものを使い、そのことを、結果の tshark の note で知らせる。
        """
        with tempfile.TemporaryDirectory() as home:
            folder = os.path.join(home, *PERSONAL_LUA)
            os.makedirs(folder)
            shutil.copy(TOYP_LUA, folder)  # 利用者が、Wireshark に入れてある
            env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=home, APPDATA=home)
            result = success(run("list", TOYP, "--filter", "toyp.type == 3", "--lua", TOYP_LUA, env=env))
            self.assertEqual([row[0] for row in result["rows"]], [6])
            self.assertEqual(result["rows"][0][4], "TOYP")
            self.assertIn("toyp.lua", result["tshark"]["note"])
            self.assertIn(("toyp", 9), protocols(success(run("overview", TOYP, "--lua", TOYP_LUA, env=env))))
            # 書き方の誤った Lua が混ざっていれば、失敗にする（REQ-514）
            broken = write_file(home, "broken.lua", b"local x = (\n")
            failure("F9", run("list", TOYP, "--lua", TOYP_LUA, "--lua", broken, env=env))
        # 同じ Lua を2回渡したときも、同じである
        result = success(run("list", TOYP, "--lua", TOYP_LUA, "--lua", TOYP_LUA))
        self.assertEqual(result["rows"][0][4], "TOYP")
        self.assertIn("toyp.lua", result["tshark"]["note"])

    def test_only_repeated_lua_is_forgiven(self):
        """REQ-517、REQ-514：失敗にしないのは、tshark の Lua のメッセージが、どれも「同じプロトコルが2つ」のときだけ。"""
        repeated = ("tshark: Lua: Error during loading:\n"
                    "/x/toyp.lua:3: bad argument #2 to 'Proto' (Proto_new: there cannot be two protocols with the same %s)\n"
                    "stack traceback:\n\t[C]: in function 'Proto'\n")
        for same in ("description", "name"):
            patch, calls = fake_tshark(stderr=repeated % same)
            with patch, as_root(False):
                result = success(run_main("list", TOYP, "--lua", TOYP_LUA))
            self.assertIn("/x/toyp.lua", result["tshark"]["note"])
        patch, calls = fake_tshark(stderr=repeated % "name" + "tshark: Lua: syntax error: /x/other.lua:1: unexpected symbol\n")
        with patch, as_root(False):
            failure("F9", run_main("list", TOYP, "--lua", TOYP_LUA))
        # --lua がなければ、tshark の Lua のメッセージは、見ない（これまでと同じ）
        patch, calls = fake_tshark(stderr=repeated % "name")
        with patch:
            self.assertNotIn("note", success(run_main("list", TOYP))["tshark"])

    def test_time_is_relative(self):
        """REQ-606：時刻は、キャプチャの始まりからの秒で返す。PC の時間帯での時刻は、返さない。"""
        for capture in (NORMAL, RETX, CONNECT_FAIL, TOYP, INJECTION):
            self.assertEqual(success(run("list", capture, "--limit", "1"))["rows"][0][1], 0.0, capture)
        # 1〜4番の時刻。3番は小数4けたで、丸めずに返る
        rows = success(run("list", NORMAL, "--limit", "4"))["rows"]
        self.assertEqual([row[1] for row in rows], [0.0, 0.01, 0.0101, 0.1])
        # 時刻が前に戻るキャプチャでは、tshark は、負の時刻を出す。これも、パケットの行として読む（設計書の 4.3）。
        # 2番のパケットの時刻を、1番より 0.5 秒前にしてある
        packets = [mc.udp(500000, mc.DEVICE, 40100, mc.SERVER, 40100, b"a"),
                   mc.udp(0, mc.DEVICE, 40100, mc.SERVER, 40100, b"b")]
        with tempfile.TemporaryDirectory() as tmp:
            rows = success(run("list", write_file(tmp, "back.pcap", mc.pcap(packets))))["rows"]
        self.assertEqual([row[1] for row in rows], [0.0, -0.5])
        text = detail_text(NORMAL, "--frames", "4")
        self.assertNotIn("Arrival Time", text)
        self.assertNotIn("Epoch", text)

    def test_result_has_tshark_arguments_and_version(self):
        """REQ-608：結果に、動かした tshark の場所、版、引数を入れる。利用者が、同じことを自分で確かめられる。"""
        bad = ["list", NORMAL, "--filter", "tcp.port =="]  # 条件の誤り。失敗（F13）になる
        for args in (["check"], ["overview", NORMAL], ["list", NORMAL], ["detail", NORMAL, "--frames", "4"], bad):
            with self.subTest(args=args):
                patch, calls = spy_tshark()
                with patch:
                    got = run_main(*args)
                result = failure("F13", got) if args is bad else success(got)
                for name in ("path", "version", "args"):
                    self.assertIn(name, result["tshark"])
                # args は、最後に動かした tshark の引数である。先頭の tshark の場所は、入れない
                self.assertEqual(result["tshark"]["args"], calls[-1][0][1:])
        # list の args を、テストが自分で tshark に渡す。
        # テストを動かす人の Wireshark の設定と Lua で、結果が変わらないようにする。スクリプトと同じように、
        # 設定のフォルダとホームを、存在しないフォルダ（no-wireshark-config）にして動かす（設計書の 3.7）
        result = success(run("list", NORMAL, "--filter", "http.request"))
        none = os.path.join(SKILL, "no-wireshark-config")
        done = subprocess.run([result["tshark"]["path"]] + result["tshark"]["args"],
                              env=dict(os.environ, WIRESHARK_CONFIG_DIR=none, HOME=none),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        self.assertEqual((done.returncode, done.stdout.count("\n")), (0, result["total"]))
        # キャプチャを読む tshark の呼び出しで、思わぬ誤りが起きたとき（F16）。結果に、tshark がある
        patch, calls = fake_tshark(error=RuntimeError("boom"))
        with patch:
            failure("F16", run_main("list", NORMAL))

    def test_instruction_like_text_stays_data(self):
        """REQ-015、REQ-306：キャプチャの中の、指示のような文字列や制御文字で、結果の形が壊れない。"""
        # 結果が1行の JSON のままであることは、run が確かめる
        self.assertEqual(overview_facts(INJECTION), (
            9, 0.041, ["eth"], [("eth", 9), ("ip", 9), ("tcp", 9), ("http", 2), ("data-text-lines", 1)],
            [("10.0.0.2", "10.0.0.1", 9, 6, 3)]))
        code, result, err, line = run("list", INJECTION, "--filter", "http.request", "--columns", "http.request.uri")
        self.assertEqual((code, result["ok"], result["total"]), (0, True, 1))
        self.assertEqual((result["rows"][0][0], result["rows"][0][5]), (4, 244))
        # 長い値（info と URI）は、先頭の 120 文字で切られ、切った文字数が後ろに付く
        info, uri = result["rows"][0][6:]
        self.assertRegex(info, r"^.{120}\.\.\.\[cut \d+ chars\]$")
        # 切った文字数は、tshark 4.2 では 31、tshark 4.4 からは 32 である（test_long_values_are_cut に、理由を書いた）
        self.assertEqual(len(uri), 137)
        self.assertRegex(uri, r"\.\.\.\[cut 3[12] chars\]$")
        # 制御文字（0x1b と 0x1c）は、そのままのバイトでは出ない。\u001b、\u001c の形になる
        self.assertNotIn("\x1b", line)
        self.assertNotIn("\x1c", line)
        self.assertIn("\\u001b", line)
        self.assertIn("\\u001c", line)
        # 5番の本文は、データとして、そのまま返す
        self.assertIn(mc.INJECTION_BODY, detail_text(INJECTION, "--frames", "5", "--layers", "data-text-lines"))


class CaptureTest(unittest.TestCase):
    """合成のキャプチャ（設計書の 9.2）。"""

    def test_captures_match_the_generator(self):
        """REQ-801、REQ-802：make_captures.py の作るバイトが、置いてある5つのキャプチャと同じ。"""
        built = mc.build()
        self.assertEqual(sorted(built), sorted(os.path.basename(path) for path in
                                               (NORMAL, RETX, CONNECT_FAIL, TOYP, INJECTION)))
        for name, data in built.items():
            with open(os.path.join(CAPTURES, name), "rb") as f:
                self.assertTrue(f.read() == data, "%s が、make_captures.py の作るバイトと違います。"
                                "make_captures.py を変えたのなら、python3 tests/captures/make_captures.py で作り直し、"
                                "設計書の 9.2 の正解も見直してください" % name)


if __name__ == "__main__":
    unittest.main()
