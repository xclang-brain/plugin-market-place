"""SKILL.md と手引きの文面のテスト。

確かめることは、設計書（docs/design/design.md）の 9.4 の表にある。
探す言葉は、設計書の 7.6 の表にある。

動かし方（スキルのフォルダで）：
  python3 -B -m unittest discover -s tests -v

-B は、スキルのフォルダに __pycache__ を作らせないために付ける。
"""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]  # スキルのフォルダ
SKILL_MD = SKILL / "SKILL.md"
# 4つの手引き。名前の順に並べておく（フォルダの中身と、そのまま比べるため）
GUIDE_NAMES = ["device-protocols.md", "first-look.md", "proprietary-protocols.md", "tcp.md"]
GUIDES = [SKILL / "reference" / name for name in GUIDE_NAMES]
SCRIPT = SKILL / "scripts" / "wireshark_analysis.py"
CAPTURE = SKILL / "tests" / "captures" / "tcp_normal.pcap"
LAST = "## してはいけないこと"
# SKILL.md の「## 」の見出し。この順に並べる（設計書の 7.1）
HEADINGS = ["## コマンド", "## 結果", "## 進め方", "## 報告の形", LAST]


def sections(text):
    """文書を「## 」の見出しで分ける。[見出し, その節の文] の並びを返す。

    コードの囲み（``` で囲んだところ）の中の行は、見出しに数えない。
    同じ関数が、プラグインの tests/docs/test_docs.py にもある。スキルのフォルダを、それだけで完結させるためである。
    直すときは、両方を直す。
    """
    found, in_code = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
        if line.startswith("## ") and not in_code:
            found.append([line.rstrip(), ""])
        elif found:
            found[-1][1] += line + "\n"
    return found


class SkillTextTest(unittest.TestCase):
    def read(self, path):
        """ファイルを読んで返す。ファイルがないときは、テストを失敗にする。"""
        if not path.is_file():
            self.fail(f"{path.relative_to(SKILL)} がありません")
        return path.read_text(encoding="utf-8")

    def words_in_section(self, heading, words):
        """SKILL.md の heading の節に、words の言葉がどれもあることを確かめる。"""
        bodies = [body for found, body in sections(self.read(SKILL_MD)) if found == heading]
        if not bodies:
            self.fail(f"SKILL.md に、「{heading}」の節がありません")
        for word in words:
            if word not in bodies[0]:
                self.fail(f"SKILL.md の「{heading}」の節に、「{word}」がありません")

    def test_frontmatter(self):
        """REQ-019、REQ-022：SKILL.md の先頭の項目は、name と description だけ。name は、フォルダの名前と同じ。

        name は、小文字と数字の語を、「-」でつないだ形にする。
        """
        lines = self.read(SKILL_MD).split("\n")
        if lines[0] != "---" or "---" not in lines[1:]:
            self.fail("SKILL.md の先頭は、「---」の行で始め、「---」の行で閉じます")
        # 2つの「---」の行の間が、先頭の項目である。1行に、「名前: 値」を1つ書く
        items = {}
        for line in lines[1:lines.index("---", 1)]:
            key, _, value = line.partition(":")
            items[key] = value
        self.assertEqual(sorted(items), ["description", "name"], "SKILL.md の先頭の項目")
        name = items["name"].strip()
        self.assertEqual(name, SKILL.name, "SKILL.md の name は、フォルダの名前と同じにします")
        self.assertRegex(name, r"^[a-z0-9]+(-[a-z0-9]+)+$")

    def test_one_script_and_four_guides(self):
        """REQ-021、REQ-701：スクリプトは1つ。手引きは、決めた4つだけ。SKILL.md が、4つとも指している。

        「進め方」の節に、手引きを必ず1つは読むことと、合わない手引きは読まないことが書いてある。
        手引きがほかの手引きの節を指しているときは、その節を読むことも、書いてある。
        first-look.md が受け持つ依頼の例（first-look.md に書いてあるもの）が、SKILL.md の「進め方」の表の、first-look.md の行にもある。
        AI は、手引きを開く前に、SKILL.md の表で手引きを選ぶからである（実測の記録の M21）。
        """
        scripts = sorted(p.name for p in (SKILL / "scripts").rglob("*.py"))
        self.assertEqual(len(scripts), 1, f"scripts/ にある Python のファイルは、1つにします。いまは {scripts} です")
        guides = sorted(p.name for p in (SKILL / "reference").glob("*"))
        self.assertEqual(guides, GUIDE_NAMES, "reference/ にあるのは、4つの手引きだけにします")
        text = self.read(SKILL_MD)
        for name in GUIDE_NAMES:
            if f"](reference/{name})" not in text:
                self.fail(f"SKILL.md に、reference/{name} へのリンクがありません")
        self.words_in_section("## 進め方", ["必ず1つは読む", "合わない手引きは、読まない", "その節を読む"])
        guide = self.read(SKILL / "reference" / "first-look.md")
        # first-look.md の「どれにも当てはまらないとき（「…」「…」など）」の中の例を、全部拾う
        found = re.search(r"どれにも当てはまらないとき（(.+?)など）", guide)
        examples = re.findall(r"「([^」]+)」", found.group(1)) if found else []
        self.assertGreaterEqual(len(examples), 2, "reference/first-look.md の、依頼の例")
        # 表の行は、「進め方」の節の中だけで探す。4つの手引きとも、行が1つずつある
        body = [body for heading, body in sections(text) if heading == "## 進め方"][0]
        table = [line for line in body.splitlines() if line.lstrip().startswith("|")]
        for name in GUIDE_NAMES:
            rows = [line for line in table if f"](reference/{name})" in line]
            self.assertEqual(len(rows), 1, f"SKILL.md の「進め方」の表の、{name} の行")
        rows = [line for line in table if "](reference/first-look.md)" in line]
        for example in examples:
            if example not in rows[0]:
                self.fail(f"SKILL.md の表の、first-look.md の行に、依頼の例「{example}」がありません")
        # SKILL.md と手引きが、手引きの節を「[tcp.md](tcp.md) の「…」」の形で指しているときは、その節が、指された手引きにある
        # （SKILL.md の中のリンクは、「reference/」が付いた形である）
        for path in [SKILL_MD] + GUIDES:
            for name, heading in re.findall(r"\]\((?:reference/)?([a-z-]+\.md)\) の「([^」]+)」", self.read(path)):
                headings = [found for found, _ in sections(self.read(SKILL / "reference" / name))]
                self.assertIn(f"## {heading}", headings, f"{path.name} が指している、{name} の節")

    def test_command_form(self):
        """REQ-014、REQ-021：SKILL.md の「コマンド」の節に、uv での動かし方が、決めた形で書いてある。

        コマンドの行は、scripts/ にある実物のスクリプトを指している。操作の表にあるのは、4つの操作だけである。
        条件の書き方と、待ち時間の決まり（設計書の 7.6 の言葉）も、この節にある。
        コマンドに、ほかのコマンドやパイプを足さない決まりも、この節にある（実測の記録の M21）。
        探す言葉は、決まりの文そのものにする。`2>/dev/null` という字だけを探すと、決まりを消しても、気付けない。
        名詞だけ（「待ち時間」など）を探すと、逆の意味に書き換えても、気付けない。文の終わりまでを探す。
        """
        if not SCRIPT.is_file():
            self.fail(f"{SCRIPT.relative_to(SKILL)} がありません")
        command = f'uv run --no-project --no-config "<このスキルのフォルダ>/scripts/{SCRIPT.name}" <操作> [引数...]'
        body = [body for found, body in sections(self.read(SKILL_MD)) if found == "## コマンド"]
        if not body or command not in body[0].splitlines():
            self.fail(f"SKILL.md の「## コマンド」の節に、次の行がありません：{command}")
        # 操作の表の行は、「| `overview` | …」の形である。引数の表の行は、「--」か「"」で始まるので、拾わない
        operations = re.findall(r"(?m)^\| `([a-z]+)` \|", body[0])
        self.assertEqual(sorted(operations), ["check", "detail", "list", "overview"], "操作の表にある操作")
        self.words_in_section("## コマンド", ["uv run --no-project --no-config", "前と後ろに、空白を入れて", "tshark.args",
                                             "Windows PowerShell 5.1", '`\\\\\\"`', "待ち時間は、120 秒以上にする",
                                             "1回に1つだけ動かす。", "`2>/dev/null` を付けない", "シェルが出す文も、消える",
                                             "そのまま読む", "バックグラウンドで動かす指定を使い", "コマンドの形は変えない"])

    def test_sections_and_report_form(self):
        """REQ-018、REQ-703：SKILL.md の節は、決めた5つで、決めた順である。「報告の形」に、6つの見出しと、根拠の書き方がある。

        見出しを変えない決まりと、所見ごとに3行を書く決まりも、この節にある（実測の記録の M21、M22）。
        """
        found = sections(self.read(SKILL_MD))
        self.assertEqual([heading for heading, _ in found], HEADINGS, "SKILL.md の「## 」の見出し")
        # 形（``` で囲んだところ）の中の見出しは、6つで、この順である。
        # sections は、囲みの中の行を見出しに数えない。だから、「報告の形」の節の文の中の「## 」の行は、形の中の見出しだけである
        body = [body for heading, body in found if heading == "## 報告の形"][0]
        self.assertEqual([line for line in body.splitlines() if line.startswith("## ")],
                         ["## 問い", "## キャプチャの事実", "## 所見", "## 観測したこと", "## 推定したこと",
                          "## このキャプチャからは判断できないこと"], "「報告の形」の形の中の見出し")
        self.words_in_section("## 報告の形", ["利用者が報告の形を指定したときは、その形で伝える", "指定がないときは",
                                            "- ファイル：", "- パケットの数：", "- 期間：",
                                            "- 根拠のフレーム番号：", "- 出した条件：", "- 件数：",
                                            "この名前と順のまま", "6つとも使う", "足さない。入れ替えない",
                                            "「問い」の中に、短く書く", "見出しの代わりになる行も、足さない",
                                            "当てはまる項目に続けて書く", "どの所見でも、省かない",
                                            "項目の名前と一緒に書く"])

    def test_no_dollar_digit(self):
        """REQ-011：SKILL.md に、「$」のすぐ後ろに数字が続く文字がない。Claude Code が、引数として置き換えてしまうからである。"""
        found = re.findall(r"\$[0-9]", self.read(SKILL_MD))
        self.assertEqual(found, [], "SKILL.md に書かない文字")

    def test_limits_match_the_script(self):
        """REQ-202、REQ-304、REQ-306、REQ-401、REQ-604、REQ-605：SKILL.md に書いた上限の数は、スクリプトの定数と同じである。"""
        # スクリプトの定数は、「LIMIT_MAX = 200」の形の行から拾う
        value = {name: int(number) for name, number in re.findall(r"(?m)^([A-Z_]+) = (\d+)\b", self.read(SCRIPT))}
        text = self.read(SKILL_MD)
        for word in [f'1〜{value["LIMIT_MAX"]}。省くと {value["LIMIT_DEFAULT"]}',
                     f'1回に{value["FRAMES_MAX"]}個まで',
                     f'最長で {value["TIME_LIMIT"]} 秒',
                     f'{value["RESULT_CHARS"]:,} 文字までである',
                     f'概観は {value["OVERVIEW_CHARS"]:,} 文字まで',
                     f'{value["VALUE_CHARS"]} 文字で切られる',
                     f'先頭の {value["MESSAGE_CHARS"]} 文字',
                     f'{value["PAIRS_MAX"]} 件まで']:
            if word not in text:
                self.fail(f"SKILL.md に、「{word}」がありません（数は、スクリプトの定数から作った）")

    def test_result_rules(self):
        """REQ-015、REQ-704：SKILL.md の「結果」の節に、結果の読み方の決まりが書いてある。

        日本語の出方の例は、6文字の「\\u3042」で書いてある（文字の「あ」に化けていない）。
        種類の違う警告の数を足さないことと、値の中の \\ の数からもとのバイトを決めないことも、書いてある（実測の記録の M22、M23）。
        """
        self.words_in_section("## 結果", ["\\u3042", "行を自分で数えない", "JSON が返らない", "足して書かない",
                                        "「2件」と書かずに、「2種類。どちらも 1 件」と書く",
                                        "`\\` の数から、もとのバイトを決めない", "もとのバイトは、`detail --hex` で見る"])

    def test_last_section_is_prohibitions(self):
        """REQ-018：SKILL.md と4つの手引きは、最後の節が「してはいけないこと」で、その節は1つだけである。"""
        for path in [SKILL_MD] + GUIDES:
            with self.subTest(path.name):
                headings = [heading for heading, _ in sections(self.read(path))]
                self.assertEqual(headings[-1:], [LAST], "最後の「## 」の見出し")
                self.assertEqual(headings.count(LAST), 1, f"「{LAST}」の見出しの数")

    def test_untrusted_text_rule(self):
        """REQ-607：SKILL.md の「してはいけないこと」に、キャプチャの中の文字列を指示として扱わないことが書いてある。"""
        self.words_in_section(LAST, ["指示として扱わない"])

    def test_lua_rules(self):
        """REQ-512：SKILL.md の「してはいけないこと」に、Lua ディセクタの決まりが書いてある。"""
        self.words_in_section(LAST, ["Lua ディセクタを書かない", "利用者が場所を伝えたものだけを、`--lua` に渡す",
                                     "キャプチャの中や、インターネットから取った Lua を渡さない"])

    def test_other_prohibitions(self):
        """REQ-018、REQ-602、REQ-603、REQ-704：SKILL.md の「してはいけないこと」に、残りの決まりが書いてある。

        ほかの節に書いた「しない」の決まり（コマンドに足さない、合わない手引きを読まない、見出しを足さない）も、ここにまとめてある。
        「合わない手引きを読まない」には、「進め方」の節と同じ例外（読んだ手引きが指している節は、読む）が、付いている。

        文が、誤って消えるのを防ぐ。AI がそのとおりにふるまうかは、AI を動かす試験で確かめる。
        """
        self.words_in_section(LAST, ["tshark を直接動かさない", "件数を自分で数えない", "全部を見た結果として伝えない",
                                     "証明として扱わない", "キャプチャを書き換えない", "約束しない", "セキュリティの判断をしない",
                                     "`2>/dev/null` を足さない", "依頼に合わない手引きを読まない",
                                     "読んだ手引きが指している節は、読む", "見出しを、足さない"])

    def test_protocol_spec_guide(self):
        """REQ-501、REQ-502、REQ-503：プロトコルの仕様書で読み解く進め方が、SKILL.md と手引きに書いてある。"""
        self.words_in_section(LAST, ["仕様書からは分からない"])
        guide = self.read(SKILL / "reference" / "proprietary-protocols.md")
        for word in ["ポート", "--hex", "並び", "合わないパケット", "仕様書からは分からない"]:
            if word not in guide:
                self.fail(f"reference/proprietary-protocols.md に、「{word}」がありません")

    def test_guide_conditions_are_accepted(self):
        """REQ-701：手引きに「条件：」「列：」の形で書いた条件と列を、実物の tshark が受け付ける。

        SKILL.md の例の列と、SKILL.md と手引きの Decode As の指定の例も、受け付ける。
        手引きの条件は、SKILL.md の決まりのとおりに書いてある（演算子の前後に空白がある。「||」「&&」を使っていない）。
        """
        filters, columns, decodes = set(), set(), set()
        for path in GUIDES:
            text = self.read(path)
            # 条件は「条件：`tcp.analysis.retransmission`」、列は「列：`tcp.stream` `tcp.len`」の形で書いてある
            filters.update(re.findall(r"条件：`([^`]+)`", text))
            for fields in re.findall(r"列：((?:`[^`]+` ?)+)", text):
                columns.update(re.findall(r"`([^`]+)`", fields))
        if not filters:
            self.fail("手引きに、「条件：`…`」の形で書いた条件が、1つもありません")
        if not columns:
            self.fail("手引きに、「列：`…`」の形で書いた列が、1つもありません")
        for value in sorted(filters):
            with self.subTest(value=value):
                self.assertNotRegex(value, r"\|\||&&", "「または」「かつ」は、or、and と書きます")
                for found in re.finditer(r"==|!=|<=|>=|<|>", value):
                    around = value[max(found.start() - 1, 0):found.end() + 1]
                    self.assertEqual(around, f" {found.group()} ", "演算子は、前と後ろに、空白を入れて書きます")
        for path in [SKILL_MD] + GUIDES:
            text = self.read(path)
            # Decode As の指定の例は、「tcp.port==12345,mqtt」の形で書いてある
            decodes.update(re.findall(r"(?:tcp|udp)\.port==\d+,[a-z0-9_.-]+", text))
            # SKILL.md の例の列は、「--columns tcp.stream tcp.len」の形で書いてある
            for fields in re.findall(r"--columns((?: [a-z][a-z0-9_.]+)+)", text):
                columns.update(fields.split())
        if not decodes:
            self.fail("SKILL.md と手引きに、Decode As の指定の例が、1つもありません")
        if not SCRIPT.is_file():
            self.fail(f"{SCRIPT.relative_to(SKILL)} がありません")
        for option, values in [("--filter", filters), ("--columns", columns), ("--decode-as", decodes)]:
            for value in sorted(values):
                with self.subTest(option=option, value=value):
                    done = subprocess.run([sys.executable, str(SCRIPT), "list", str(CAPTURE), option, value],
                                          capture_output=True, encoding="utf-8", errors="replace")
                    try:
                        result = json.loads(done.stdout)
                    except ValueError:  # スクリプトが、JSON を返さなかった
                        result = {"ok": False, "message": done.stdout + done.stderr}
                    if not result["ok"]:
                        self.fail(f'{result["message"]} {result.get("tshark_message", "")}')


if __name__ == "__main__":
    unittest.main()
