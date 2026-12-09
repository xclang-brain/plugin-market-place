"""Wireshark のキャプチャファイルを tshark で調べ、結果を JSON 1つで返す。

  wireshark_analysis.py check
  wireshark_analysis.py overview キャプチャ [--decode-as 指定]... [--lua ファイル]...
  wireshark_analysis.py list キャプチャ [--filter 条件] [--columns フィールド...] [--limit 行数] [--start 行]
                             [--decode-as 指定]... [--lua ファイル]...
  wireshark_analysis.py detail キャプチャ --frames 番号... [--layers 層...] [--hex]
                               [--decode-as 指定]... [--lua ファイル]...

check は、tshark の場所と版を確かめる。overview は、キャプチャ全体の統計（概観）を返す。
list は、条件に合うパケットを、1パケット1行で返す。detail は、少数のパケットの、層ごとの中身を返す。
標準出力には、結果の JSON を1つだけ、1行で、ASCII の文字で書く。
終了コード：0 成功、2 利用者が直せる失敗（入力や環境の誤り）、1 それ以外の失敗。
uv run --no-project --no-config で動かす。使うのは、Python の標準ライブラリだけである。
ファイルは作らない。キャプチャは、読むだけである。tshark の引数は、このスクリプトが組み立てる。

決まりは、設計書（docs/design/design.md）の3章〜6章にある。コメントの F1〜F18 は、その 3.9 の、失敗の番号である。
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import traceback

# tshark に、設定のフォルダとホームとして渡す場所。スキルのフォルダの中を指すが、このフォルダは作らない。
# 存在しないので、利用者の Wireshark の設定も、利用者が Wireshark に入れた Lua も、読まれない（REQ-606、REQ-512）
NO_CONFIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "no-wireshark-config")

# tshark が PATH にないときに探す、OS ごとの決まった場所（REQ-102）
if os.name == "nt":
    # ProgramW6432 を先に見る。32 ビットの Python から見ると、ProgramFiles は「Program Files (x86)」を指すからである
    TSHARK_PLACES = [os.path.join(os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles")
                                  or r"C:\Program Files", "Wireshark", "tshark.exe")]
    INSTALL_HINT = ("Windows では、Wireshark の公式サイト（https://www.wireshark.org/download.html）の"
                    "インストーラーで入れます（TShark は、初めから選ばれています）。")
else:
    TSHARK_PLACES = ["/usr/bin/tshark", "/usr/local/bin/tshark"]
    INSTALL_HINT = ("Ubuntu や Debian では、sudo apt install tshark で入れます。"
                    "ほかの Linux では、ディストリビューションのパッケージ（wireshark や tshark）で入れます。")

MIN_VERSION = (4, 2)   # これより古い tshark では、キャプチャを読まない（REQ-020）
TIME_LIMIT = 90        # tshark の呼び出し1回を待つ秒数（REQ-604）
RESULT_CHARS = 8000    # 1回の結果の文字数の上限（REQ-605）
OVERVIEW_CHARS = 4000  # 概観の結果の文字数の上限（REQ-202）
VALUE_CHARS = 120      # 文字列の値1つの文字数の上限（REQ-306）
MESSAGE_CHARS = 500    # 結果に添える、tshark のメッセージの文字数の上限
LIMIT_DEFAULT = 50     # 一覧で返す行数の、既定の値（REQ-304）
LIMIT_MAX = 200        # 一覧で返す行数の、指定できる上限（REQ-304）
FRAMES_MAX = 5         # 詳細で、一度に指定できるフレームの数（REQ-401）
PAIRS_MAX = 10         # 概観で返す、通信相手の組の数（REQ-201）

# 一覧の決まった列（REQ-301）。結果での列の名前と、その値を取る tshark のフィールド
LIST_COLUMNS = {"number": "frame.number", "time": "frame.time_relative", "source": "_ws.col.def_src",
                "destination": "_ws.col.def_dst", "protocol": "_ws.col.protocol", "length": "frame.len",
                "info": "_ws.col.info"}

# キャプチャを読む tshark が、終了コード 1〜4 で終わったときに伝える文（F10〜F13）。
# どれも、利用者が直せる失敗である。誤りは tshark が見つけるので、tshark のメッセージを添えて返す
TSHARK_FAILED = {
    1: "tshark が、列のフィールドの名前か、Decode As の指定を受け付けませんでした。"
       "tshark のメッセージを見て、--columns と --decode-as の書き方を確かめてください。",
    2: "キャプチャを最後まで読めませんでした。途中で切れているか、壊れています。結果は返しません。"
       "キャプチャを取り直すか、Wireshark で開いて保存し直してください。",
    3: "キャプチャを開けませんでした。場所と、.pcap か .pcapng のファイルであることを確かめてください。",
    4: "tshark が、条件（表示フィルタ）を受け付けませんでした。書き方の誤りか、tshark にないフィールドの名前です。"
       "tshark のメッセージを見て、条件を直してください。独自のプロトコルのフィールドは、その Lua ディセクタが Wireshark に入っているか、--lua で渡したときだけ使えます。",
}
TSHARK_FAILED[14] = TSHARK_FAILED[2]  # tshark 4.6 は、キャプチャを最後まで読めなかったときの終了コードを、2 から 14 に変えた

USAGE = "使い方：check ｜ overview キャプチャ ｜ list キャプチャ [--filter 条件] ｜ detail キャプチャ --frames 番号"


class Stop(Exception):
    """失敗して終わるときに起こす。main が受け取り、失敗の結果にして返す。

    code は終了コード、message は利用者に伝える文。
    tshark_message は、tshark が失敗したときだけ渡す。tshark が標準エラー出力に書いたものである。
    """

    def __init__(self, code, message, tshark_message=None):
        super().__init__(message)
        self.code, self.message, self.tshark_message = code, message, tshark_message


def cut(value, limit=VALUE_CHARS):
    """長い文字列を、先頭の limit 文字で切る。切ったことが分かるように、切った文字数を後ろに付ける（REQ-306）。"""
    if len(value) <= limit:
        return value
    return f"{value[:limit]}...[cut {len(value) - limit} chars]"


def dump(result):
    """結果を、1行の JSON にする。

    ASCII の文字だけで書く。日本語は、JSON の決まりの、16進の番号で書いた形になる。
    こうすると、PowerShell と bash のどちらで受けても、文字が化けない（REQ-015）。
    """
    return json.dumps(result, ensure_ascii=True, separators=(",", ":"))


def fit(text, room):
    """text の先頭から、JSON にしたときに room 文字に収まるところまでを返す。

    長さは、JSON にした後の文字数で数える。結果の上限が、その文字数で決まっているからである。
    改行は2文字に、日本語の文字は6文字になるので、text の文字数とは合わない。
    """
    keep = 0  # 残す文字数
    for char in text:
        room -= len(dump(char)) - 2  # この1文字の、JSON での文字数。前後の " は数えない
        if room < 0:
            break
        keep += 1
    return text[:keep]


def failure(message, tshark=None, tshark_message=None):
    """失敗の結果を作る。tshark は、見つけた後の失敗にだけ入れる。tshark_message は、tshark が失敗したときにだけ入れる。"""
    result = {"ok": False, "message": message}
    if tshark:
        result["tshark"] = tshark
    if tshark_message is not None:
        # tshark のメッセージは、とても長いことがある。そのまま返すと、大きさの上限を守れない
        result["tshark_message"] = cut(tshark_message.strip(), MESSAGE_CHARS)
    return result


def find_tshark():
    """tshark の場所を返す。PATH から探し、なければ、OS ごとの決まった場所から探す（REQ-102）。"""
    path = shutil.which("tshark")
    # 作業フォルダにある tshark は、使わない。Windows の shutil.which は、PATH より先に、今いるフォルダを探す。
    # そこには、人から受け取ったキャプチャと一緒に、ほかのファイルが置かれることがある。
    # フォルダは、シンボリックリンクをたどった後の場所で比べる。見つかったファイルそのものは、たどらない
    if path and os.path.realpath(os.path.dirname(path)) != os.path.realpath(os.getcwd()):
        return path
    for path in TSHARK_PLACES:
        if os.path.isfile(path):
            return path
    raise Stop(2, "tshark が見つかりません。Wireshark（tshark）を入れてから、もう一度試してください。" + INSTALL_HINT)  # F4


def run_tshark(tshark, args):
    """tshark を動かして、終わるのを待つ。終了コードと、標準出力と、標準エラー出力を返す。

    tshark を動かすのは、ここだけである。シェルを通さずに、引数の並びで渡す（REQ-601）。
    標準入力は、つながない。tshark が、入力を待って止まらないようにするためである。
    出力は、UTF-8 として読む。読めないバイトは、置き換えの文字にする。
    キャプチャの中にどんなバイトがあっても、スクリプトが落ちないようにするためである。
    """
    tshark["args"] = args  # 結果には、最後に動かした引数を入れる。利用者が、同じことを自分で確かめられる（REQ-608）
    try:
        return subprocess.run([tshark["path"]] + args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, encoding="utf-8", errors="replace", timeout=TIME_LIMIT,
                              env=dict(os.environ, WIRESHARK_CONFIG_DIR=NO_CONFIG, HOME=NO_CONFIG))
    except subprocess.TimeoutExpired:  # F8。tshark は、Python が止めている。途中までの出力は、使わない
        raise Stop(1, f"tshark が {TIME_LIMIT} 秒で終わらなかったので、止めました。結果は返しません。"
                      "キャプチャが大きすぎるようです。調べたいところだけを取り出した、小さいキャプチャで試してください。")


def check_version(tshark):
    """tshark の版を確かめて、tshark["version"] に入れる。古すぎるときは、キャプチャを読まずに止める（REQ-020）。"""
    done = run_tshark(tshark, ["--version"])
    # 版は、出力の1行目から読む。re.match は、出力の先頭からしか探さない。終了コードは、見ない
    found = re.match(r"TShark \(Wireshark\) (\d+)\.(\d+)\.(\d+)", done.stdout)
    if not found:  # F5
        raise Stop(1, "tshark の版を読めませんでした。tshark --version が動くかを確かめてください。", done.stderr)
    tshark["version"] = ".".join(found.groups())
    # 版は、数として比べる。文字として比べると、4.10 が 4.2 より古いことになる
    if (int(found.group(1)), int(found.group(2))) < MIN_VERSION:  # F6
        raise Stop(2, f"tshark の版が {tshark['version']} で、古すぎます。"
                      f"{MIN_VERSION[0]}.{MIN_VERSION[1]} 以上が要ります。Wireshark を更新してください。")


def runs_as_linux_root():
    """Linux で、root のユーザーか root のグループとして動かされているかを返す。

    ユーザーとグループの、実際の番号と実効の番号の、4つを見る。1つでも 0 なら、tshark は Lua ディセクタを読み込まない。
    先に OS を見る。Windows には、この4つの関数がないからである。
    """
    return sys.platform == "linux" and 0 in (os.getuid(), os.geteuid(), os.getgid(), os.getegid())


def installed_lua(folder=None):
    """利用者が Wireshark に入れてある Lua（利用者の Lua のフォルダの中の .lua）の場所を、tshark が読む順に返す（REQ-516）。

    tshark には、利用者の設定を読ませない（run_tshark）。そうすると、tshark は、このフォルダの Lua も読まなくなる。
    だから、スクリプトが、tshark と同じ選び方で探して、渡す。下のフォルダが先で、名前は文字の番号の順である。
    . で始まるファイルと、いちばん上の init.lua は、tshark も読まない。
    """
    top = folder is None
    if top and os.name == "nt":
        if not os.environ.get("APPDATA"):
            return []
        folder = os.path.join(os.environ["APPDATA"], "Wireshark", "plugins")
    elif top:
        folder = os.path.join(os.path.expanduser("~"), ".local", "lib", "wireshark", "plugins")
    try:
        names = sorted(os.listdir(folder))
    except OSError:  # フォルダがない、読めない
        return []
    found = []
    for name in names:
        if os.path.isdir(os.path.join(folder, name)):
            found += installed_lua(os.path.join(folder, name))
    for name in names:
        if (name.lower().endswith(".lua") and not name.startswith(".") and not (top and name == "init.lua")
                and os.path.isfile(os.path.join(folder, name))):
            found.append(os.path.join(folder, name))
    return found


def read_capture(tshark, options, operation_args):
    """キャプチャを読む tshark を動かして、標準出力を返す。失敗したときは、Stop を起こす。

    operation_args は、操作ごとの引数である。どの操作にも共通の引数は、ここで前に付ける。
    利用者の値は、どれも、値を取るオプションのすぐ後ろに置く。値が - で始まっていても、オプションにならない（REQ-602）。
    """
    args = ["-n", "-r", options.capture]  # -n は、名前解決を切る（REQ-606）
    for spec in options.decode_as:
        args += ["-d", spec]
    for path in installed_lua():  # 利用者が Wireshark に入れてある Lua は、指定がなくても使う（REQ-516）
        args += ["-X", "lua_script:" + path]
    for path in options.lua:
        # tshark は、Lua ディセクタのファイルを開けなくても、失敗にしない。独自のプロトコルを読めていない結果が、
        # 成功として返ってしまう。だから、開けることを、先に確かめる。中身は、読まない（REQ-513）。
        # 開くのは、ふつうのファイルだけである。名前付きパイプは、開くだけで、書き手が現れるまで止まり、結果が返らない
        try:
            if not os.path.isfile(path):
                raise OSError("not a regular file")
            open(path, "rb").close()
        except OSError:  # F7
            raise Stop(2, f"Lua ディセクタ {path} を開けません。場所と、読めるファイルであることを確かめてください。")
        # lua_script: は、ここで前に付ける。こうすると、利用者の値で、-X のほかの働きを選べない
        args += ["-X", "lua_script:" + path]
    # root で動かした tshark は、何も知らせずに、Lua ディセクタを読み込まない。これも、先に断る（REQ-515）
    if options.lua and runs_as_linux_root():  # F18
        raise Stop(2, "Linux の管理者（root）として動かしているので、tshark が Lua ディセクタを読み込みません。"
                      "結果は返しません。管理者でないユーザーで、もう一度動かしてください。")
    # -2 は、キャプチャを2回読む指定である。あとのパケットを見ないと決まらない値も出る（REQ-308）
    done = run_tshark(tshark, args + ["-2"] + operation_args)
    # Lua ディセクタの書き方が誤っていても、tshark は成功で終わることがある。終了コードより先に、メッセージで見分ける
    if options.lua and re.search(r"(?m)^tshark: Lua: ", done.stderr):
        # 同じプロトコルの Lua ディセクタが、すでに読み込まれているときは、失敗にしない（REQ-517）。
        # tshark は、後のものを読まずに、先に読み込んだもので、キャプチャを読んでいる
        repeated = re.findall(r"(?m)^(.+?):\d+: .*there cannot be two protocols with the same", done.stderr)
        if len(repeated) < len(re.findall(r"(?m)^tshark: Lua: ", done.stderr)):  # F9
            raise Stop(2, "tshark が、Lua ディセクタを読み込めませんでした。"
                          "tshark のメッセージを、Lua ディセクタを用意した人に伝えてください。", done.stderr)
        tshark["note"] = (f"Lua ディセクタ {'、'.join(repeated)} は、読み込んでいません。"
                          "同じプロトコルの Lua ディセクタが、すでに読み込まれているからです（Wireshark に入れてあるもの、など）。"
                          "先に読み込まれたものを使いました。")
    # 失敗の終了コードのときは、標準出力を使わない。途中で切れたキャプチャでは、途中までの結果が出ているからである
    if done.returncode in TSHARK_FAILED:  # F10〜F13
        raise Stop(2, TSHARK_FAILED[done.returncode], done.stderr)
    if done.returncode != 0:  # F14
        raise Stop(1, f"tshark が、思わぬ終わり方をしました（終了コード {done.returncode}）。"
                      "tshark のメッセージを見てください。", done.stderr)
    return done.stdout


def do_check(tshark, options):
    """check：tshark の場所と版を返す。版は、main が、どの操作でも先に確かめている。"""
    return {"ok": True, "message": "tshark を使えます。", "tshark": tshark}


def do_overview(tshark, options):
    """overview：キャプチャ全体の統計を返す。tshark を1回だけ動かし、統計をまとめて取る。"""
    out = read_capture(tshark, options, ["-q", "-z", "io,stat,0", "-z", "io,phs", "-z", "conv,ip", "-z", "conv,ipv6",
                                         "-z", "expert,note"])
    # tshark の出力は、決まった見出しの行で、統計ごとに分かれている。上から読み、形の合う行だけを拾う
    tables = {"Protocol Hierarchy Statistics": [], "IPv4 Conversations": [], "IPv6 Conversations": []}
    counts = {}     # 警告の (重さ, 文) から、件数への対応。初めに出た順に並ぶ
    duration = 0.0  # 期間の行が見つからなければ、0.0 のまま返す
    section = None  # いま読んでいる統計
    for line in out.split("\n"):
        level = re.fullmatch(r"(Errors|Warns|Notes) \(\d+\)", line)
        if level:
            section = level.group(1)
        elif line in tables:
            section = line
            # 警告の文には、キャプチャの中の文字が、改行ごと入ることがある。見出しと同じ行も、作れる。
            # tshark は、本物の表を、警告より後ろに出す。見出しが出るたびに拾い直せば、本物の表だけが残る
            tables[section] = []
        elif "IO Statistics" in line:
            section = "IO Statistics"
        elif section == "Protocol Hierarchy Statistics":
            row = re.fullmatch(r"( *)(\S+) +frames:(\d+) bytes:\d+", line)
            if row:  # 階層は、空白2個の字下げで表される
                tables[section].append({"depth": len(row.group(1)) // 2, "name": row.group(2),
                                        "packets": int(row.group(3))})
        elif section in tables:  # IPv4 か IPv6 の、通信相手の組
            cells = line.split()
            # 数のところが数字でない行は、組の行ではない。読み飛ばす
            if len(cells) == 14 and cells[1] == "<->" and all(re.fullmatch(r"[0-9]+", cells[i]) for i in (3, 6, 9)):
                tables[section].append({"a": cells[0], "b": cells[2], "packets": int(cells[9]),
                                        "a_to_b": int(cells[6]), "b_to_a": int(cells[3])})
        elif section == "IO Statistics":
            row = re.search(r"Duration: *([0-9]+(\.[0-9]+)?) *secs", line)
            if row:
                duration = float(row.group(1))
        elif section:  # 警告
            row = re.match(r" *(\d+) +(.*\S)", line)
            if row:
                # tshark は、文がまったく同じ警告ごとに数える。Duplicate ACK (#1)、(#2) … は、別の行になる。
                # 単独の数字を N に置き換えて、数字だけが違う警告を、1件にまとめる
                key = (section, cut(re.sub(r"\b\d+\b", "N", " ".join(row.group(2).split()))))
                counts[key] = counts.get(key, 0) + int(row.group(1))
    protocols = tables["Protocol Hierarchy Statistics"]
    # tshark 4.6 は、いちばん外に、どのパケットにもある frame の層を、いつも出す。4.2 は、ふつうは出さないが、
    # frame のフィールドを読む Lua ディセクタを渡したときは、出す（実測の記録の M20）。
    # 版や Lua ディセクタで結果が変わらないように、いちばん外が frame の1つだけのときは、それを外して、深さを1つずつ浅くする
    if [protocol["name"] for protocol in protocols if protocol["depth"] == 0] == ["frame"]:
        protocols = [dict(protocol, depth=protocol["depth"] - 1) for protocol in protocols[1:]]
    outermost = [protocol for protocol in protocols if protocol["depth"] == 0]
    pairs = sorted(tables["IPv4 Conversations"] + tables["IPv6 Conversations"],
                   key=lambda pair: pair["packets"], reverse=True)
    result = {
        "ok": True, "message": "概観です。", "tshark": tshark,
        # パケットの数は、いちばん外の層の数の合計にする。期間の統計は、パケットが1個のとき、数の行を出さない
        "packets": sum(protocol["packets"] for protocol in outermost),
        "duration_seconds": duration,
        "link_types": [protocol["name"] for protocol in outermost],
        "protocols": protocols, "protocols_omitted": 0,
        "pairs": pairs[:PAIRS_MAX], "pairs_omitted": len(pairs[PAIRS_MAX:]),
        "warnings": [{"level": level, "count": count, "summary": summary}
                     for (level, summary), count in counts.items()],
        "warnings_omitted": 0,
        "truncated": len(pairs) > PAIRS_MAX,
    }
    # 下のループは、1件を省くたびに、結果を JSON にし直す。警告が何万種類もあるキャプチャでは、それだけで何十秒もかかる。
    # そこで、先に、入りうる件数までに減らす。1件は、JSON で 30 文字より長い。これより多くは、どのみち入らない
    most = OVERVIEW_CHARS // 30
    for name in ("warnings", "protocols"):
        if len(result[name]) > most:
            result[name + "_omitted"] = len(result[name]) - most
            del result[name][most:]
            result["truncated"] = True
    while len(dump(result)) > OVERVIEW_CHARS:
        # いちばん件数の多いものの、最後の1件を省く。件数が同じなら、この並びで先のものを選ぶ（max は、初めのものを返す）
        name = max(("warnings", "protocols", "pairs"), key=lambda item: len(result[item]))
        if not result[name]:
            break  # 3つとも空にしても、収まらない。main が、収まらないという失敗（F17）にする
        result[name].pop()
        result[name + "_omitted"] += 1
        result["truncated"] = True
    return result


def list_row(cells):
    """一覧の1行を、結果の形にする。フレーム番号と長さは整数に、時刻は小数にする。ほかは文字列のままで、長ければ切る。"""
    row = [cut(cell) for cell in cells]
    row[0], row[1], row[5] = int(cells[0]), float(cells[1]), int(cells[5])
    return row


def do_list(tshark, options):
    """list：条件に合うパケットを、1パケット1行で返す。

    tshark には、合うパケットを全部出させる。総数を数えるのは、このスクリプトである。AI には数えさせない。
    """
    fields = list(LIST_COLUMNS.values())
    extra = []
    for field in options.columns:
        # 決まった列と同じもの、2回目のもの、画面の列を指す名前（_ws.col.…）は、足さない。
        # 足すと、tshark は、後ろの列にだけ値を出し、決まった列を空にする
        if field not in fields + extra and not field.startswith("_ws.col."):
            extra.append(field)
    fields += extra
    args = ["-Y", options.filter] if options.filter else []  # 空の条件は、書かなかったものとして扱う
    args += ["-T", "fields"]
    for field in fields:
        args += ["-e", field]
    # splitlines() は使わない。値の中の制御文字でも、行が分かれてしまう
    lines = read_capture(tshark, options, args).split("\n")
    if lines[-1] == "":
        lines.pop()  # 捨ててよい空の行は、最後の1つだけ
    # 行やセルの前後の空白は、取り除かない。値のないセルは、空の文字列になる
    table = [line.split("\t") for line in lines]
    # Lua ディセクタは、print で標準出力に書ける。その行をパケットとして数えると、総数が狂う。
    # 数にするセル（フレーム番号、時刻、長さ）は、形も確かめる。Python は、nan や 1_0 のような文字も、数として読むからである。
    # 時刻が前に戻るキャプチャでは、時刻が負になる
    shapes = {0: r"[0-9]+", 1: r"-?[0-9]+\.[0-9]+", 5: r"[0-9]+"}
    if any(len(cells) != len(fields) or not all(re.fullmatch(shape, cells[i]) for i, shape in shapes.items())
           for cells in table):  # F15
        raise Stop(2, "tshark の出力に、パケットの行でないものが混ざっています。結果は返しません。"
                      "Lua ディセクタが print で標準出力に書いていないかを確かめてください。")
    total, start = len(table), options.start
    rows = [list_row(cells) for cells in table[start - 1:start - 1 + options.limit]]
    message = "条件に合うパケットの一覧です。"
    if total == 0:
        message = ("条件に合うパケットは、ありませんでした。これだけでは、調べたいことが「起きていない」とは言えません。"
                   "条件の書き方が正しいかと、その通信がこのキャプチャに入っているかを確かめてください。")
    # 件数と、打ち切ったかどうかは、行より前に置く（REQ-303）。下の3つの値は、すぐ後ろのループで決める
    result = {"ok": True, "message": message, "tshark": tshark, "total": total, "start": start,
              "returned": None, "truncated": None, "next_start": None, "columns": list(LIST_COLUMNS) + extra,
              "rows": rows}
    while True:
        more = start - 1 + len(rows) < total  # 返した行より後ろに、まだ行があるか
        result.update(returned=len(rows), truncated=more, next_start=start + len(rows) if more else None)
        # 上限に収まるまで、後ろの行から取り除く。ただし、最後の1行は残す。行を1つも返さずに「続きがある」と答えると、
        # AI は、同じ --start を繰り返すことになる。その1行でも収まらないときは、main が失敗（F17）にする
        if len(rows) <= 1 or len(dump(result)) <= RESULT_CHARS:
            return result
        rows.pop()


def do_detail(tshark, options):
    """detail：指定されたフレームの、層ごとの中身を返す。tshark の文字の出力（-V か -O）を、フレームごとに分ける。"""
    # 条件は、ここで組み立てる。入るのは整数だけで、利用者の文字は入らない
    args = ["-Y", "frame.number in {" + ",".join(str(number) for number in options.frames) + "}"]
    args += ["-O", ",".join(options.layers)] if options.layers else ["-V"]
    if options.hex:
        args.append("-x")
    out = read_capture(tshark, options, args)
    found = []     # 見つかったフレームごとの、(フレーム番号, 残した行の並び)
    lines = None   # いま読んでいるフレームの、残した行の並び
    comment = []   # 次に出る Frame の行の前に入れる、パケットのコメントの行
    hidden = None  # この字下げより深い行を、捨てている。None のときは、捨てていない
    for line in out.split("\n"):
        indent = len(line) - len(line.lstrip(" "))
        head = re.match(r"Frame (\d+): ", line)
        if head:  # ここから、その番号のフレーム
            lines = comment + [line]
            found.append((int(head.group(1)), lines))
            comment = []
            hidden = 0  # Frame の層の中身は、返さない。PC の時間帯での時刻が出るからである（REQ-606）
        elif line == "Packet comments" or (comment and indent):
            # tshark は、パケットのコメントを、そのパケットの Frame の行より前に出す。
            # そのまま読むと、1つ前のフレームのコメントに見える。だから、次のフレームに回す
            comment.append(line)
        elif lines is None:
            pass  # 最初の Frame の行より前の行は、捨てる
        elif re.match(r"[0-9a-f]{4,}  [0-9a-f]{2}( |$)", line):
            if options.hex:  # 16進の表示の行は、--hex のときだけ返す（REQ-403）
                lines.append(line)
        elif not line:
            lines.append(line)  # 空の行は残す。空の行が出ても、捨てている間は終わらない
        elif hidden is None or indent <= hidden:
            # 読み解けなかった中身（Data (N bytes)）の見出しは残す。その下の行は、--hex のときだけ返す（REQ-403）。
            # tshark は、この中身を、-x がなくても16進で出すからである
            data = re.fullmatch(r" *Data \(\d+ bytes?\)", line)
            hidden = indent if data and not options.hex else None
            lines.append(line)
    # 残した行をつなぎ、前後の空の行を取り除いたものが、そのフレームの text である
    frames = [{"number": number, "truncated": False, "text": "\n".join(kept).strip("\n")} for number, kept in found]
    numbers = [frame["number"] for frame in frames]
    result = {"ok": True, "message": "パケットの詳細です。", "tshark": tshark, "returned": len(frames),
              "truncated": False, "omitted": [],
              "not_found": [number for number in options.frames if number not in numbers], "frames": frames}
    while frames:
        over = len(dump(result)) - RESULT_CHARS  # 上限を超えた文字数
        if over <= 0:
            break
        last = frames[-1]
        result["truncated"] = True
        # 最後のフレームの text を、収まる長さまで切る。
        # text に使える文字数は、いまの text の JSON での長さ（前後の " を除く）から、超えた分を引いたものである
        text = fit(last["text"], len(dump(last["text"])) - 2 - over)
        if text:
            last["text"], last["truncated"] = text, True
        elif len(frames) > 1:  # 1文字も残せないので、最後のフレームを外す
            result["omitted"].insert(0, frames.pop()["number"])
            result["returned"] = len(frames)
        else:
            break  # フレームを1つも返せない。収まらないまま返すと、main が失敗（F17）にする
    return result


class Parser(argparse.ArgumentParser):
    """引数の誤りを、失敗の結果（F1）として返すための、argparse の小さな拡張。

    もとの argparse は、標準エラー出力に英語の使い方を書いて、プログラムを終わらせる。
    """

    def error(self, message):
        # message には、利用者の引数が、そのまま入っている。長い引数で、使い方の案内が押し出されないように、切る
        raise Stop(2, f"引数の書き方が違います（{cut(message)}）。{USAGE}")


def read_arguments(argv):
    """引数を読んで返す。受け付けるのは、4つの操作と、ここで決めた引数だけである（REQ-602）。

    引数の誤りは、ここで全部見つける。tshark を探す前なので、tshark がなくても、引数の誤りを伝えられる。
    """
    # --help は持たない。標準出力には、JSON 1つだけを書くからである。使い方は、失敗の文に入れる。
    # 引数の名前を、途中まで書いた形（--lim など）も、受け付けない
    plain = {"add_help": False, "allow_abbrev": False}
    parser = Parser(**plain)
    operations = parser.add_subparsers(dest="operation", required=True)
    operations.add_parser("check", **plain)
    for name in ("overview", "list", "detail"):
        operation = operations.add_parser(name, **plain)
        operation.add_argument("capture")
        operation.add_argument("--decode-as", action="append", default=[])
        operation.add_argument("--lua", action="append", default=[])
        if name == "list":
            operation.add_argument("--filter")
            operation.add_argument("--columns", nargs="+", default=[])
            operation.add_argument("--limit", type=int, default=LIMIT_DEFAULT)
            operation.add_argument("--start", type=int, default=1)
        if name == "detail":
            operation.add_argument("--frames", nargs="+", type=int, required=True)
            operation.add_argument("--layers", nargs="+")
            operation.add_argument("--hex", action="store_true")
    options = parser.parse_args(argv)
    # 範囲の外の値は、上限に丸めずに、失敗にする。丸めると、頼んだ数と、返る数が食い違う
    if options.operation == "list":
        if not 1 <= options.limit <= LIMIT_MAX:  # F2
            raise Stop(2, f"--limit {options.limit} は、範囲の外です。"
                          f"--limit は、1 から {LIMIT_MAX} までの数で書いてください。")
        if options.start < 1:  # F2
            raise Stop(2, f"--start {options.start} は、範囲の外です。--start は、1 以上の数で書いてください。")
    if options.operation == "detail":
        options.frames = sorted(set(options.frames))  # 同じ番号は1つにまとめ、小さい順に並べる
        if options.frames[0] < 1 or len(options.frames) > FRAMES_MAX:  # F3
            raise Stop(2, "--frames の書き方が違います。"
                          f"1 以上のフレーム番号を、1 個から {FRAMES_MAX} 個まで書いてください。")
    return options


def main(argv=None):
    """引数で指定された操作を動かし、結果の JSON を1行、標準出力に書く。終了コードを返す。"""
    tshark = None         # 見つけた tshark の、場所、版、最後に動かした引数。見つけた後は、失敗の結果にも入れる（REQ-608）
    limit = RESULT_CHARS  # この操作の、結果の文字数の上限
    try:
        options = read_arguments(argv)
        if options.operation == "overview":
            limit = OVERVIEW_CHARS
        tshark = {"path": find_tshark(), "version": None, "args": None}
        check_version(tshark)
        operation = {"check": do_check, "overview": do_overview, "list": do_list, "detail": do_detail}
        code, result = 0, operation[options.operation](tshark, options)
    except Stop as stop:
        code, result = stop.code, failure(stop.message, tshark, stop.tshark_message)
    except Exception as error:  # F16
        # 誤りの記録は、最後の 2,000 文字だけを、標準エラー出力に書く。ここでも、大きさの上限を守る
        sys.stderr.write(traceback.format_exc()[-2000:])
        code, result = 1, failure(f"スクリプトの中で思わぬ誤りが起きました（{type(error).__name__}: {cut(str(error))}）。"
                                  "標準エラー出力を見てください。", tshark)
    line = dump(result)
    # 行やフレームを減らしても、収まらないことがある（引数がとても長いとき、など）。そのときは、短い失敗の結果に置き換える。
    # 標準出力は、どんなときも、上限を超えない
    if len(line) > limit:  # F17
        code, line = 2, dump(failure(f"結果が、上限の {limit} 文字に収まりませんでした。引数を短くして、もう一度試してください"
                                     "（キャプチャの場所を短くする、--columns の列を減らす、など）。"))
    sys.stdout.write(line + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
