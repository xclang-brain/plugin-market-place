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
        """REQ-021、REQ-701：スクリプトは1つ。手引きは、決めた4つだけ。SKILL.md が、4つとも指している。"""
        scripts = sorted(p.name for p in (SKILL / "scripts").rglob("*.py"))
        self.assertEqual(len(scripts), 1, f"scripts/ にある Python のファイルは、1つにします。いまは {scripts} です")
        guides = sorted(p.name for p in (SKILL / "reference").glob("*"))
        self.assertEqual(guides, GUIDE_NAMES, "reference/ にあるのは、4つの手引きだけにします")
        text = self.read(SKILL_MD)
        for name in GUIDE_NAMES:
            if f"](reference/{name})" not in text:
                self.fail(f"SKILL.md に、reference/{name} へのリンクがありません")

    def test_command_form(self):
        """REQ-014：SKILL.md の「コマンド」の節に、uv での動かし方がある。"""
        self.words_in_section("## コマンド", ["uv run --no-project --no-config"])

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
        self.words_in_section(LAST, ["Lua ディセクタを書かない", "利用者が場所を伝えたものだけ"])

    def test_protocol_spec_guide(self):
        """REQ-501、REQ-502、REQ-503：プロトコルの仕様書で読み解く進め方が、SKILL.md と手引きに書いてある。"""
        self.words_in_section(LAST, ["仕様書からは分からない"])
        guide = self.read(SKILL / "reference" / "proprietary-protocols.md")
        for word in ["ポート", "--hex", "並び", "合わないパケット", "仕様書からは分からない"]:
            if word not in guide:
                self.fail(f"reference/proprietary-protocols.md に、「{word}」がありません")

    def test_guide_conditions_are_accepted(self):
        """REQ-701：手引きに「条件：」「列：」の形で書いた条件と列を、実物の tshark が受け付ける。"""
        filters, columns = set(), set()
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
        if not SCRIPT.is_file():
            self.fail(f"{SCRIPT.relative_to(SKILL)} がありません")
        for option, values in [("--filter", filters), ("--columns", columns)]:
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
