"""プラグイン全体の文書のテスト。

版の一致、要件の追跡、マニフェスト、README を確かめる。
確かめることは、設計書（docs/design/design.md）の 9.4 の表にある。

動かし方（プラグインのフォルダで）：
  python3 -B -m unittest discover -s tests/docs -v

-B は、プラグインのフォルダに __pycache__ を作らせないために付ける。
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # プラグインのフォルダ
REPO = ROOT.parents[1]  # リポジトリのフォルダ。プラグインは、その plugins/ の下にある
SPEC = ROOT / "docs" / "specs" / "requirements.md"
DESIGN = ROOT / "docs" / "design" / "design.md"
README = ROOT / "README.md"
MANIFESTS = [ROOT / "plugin.json", ROOT / ".claude-plugin" / "plugin.json"]
MARKETS = [REPO / ".github" / "plugin" / "marketplace.json", REPO / ".claude-plugin" / "marketplace.json"]
REPO_README = REPO / "README.md"
TRACE = "## 10. 要件の追跡"
# plugin.json に書く項目（設計書の 8.1）
MANIFEST_ITEMS = ["$schema", "name", "version", "description", "author", "repository", "license", "keywords"]
# プラグインに置かないものの名前（コマンド、フック、エージェント、設定、MCP サーバー。設計書の 11章が作らないと決めたもの）
NOT_ALLOWED = ["commands", "hooks", "agents", "settings.json", "settings.local.json", ".mcp.json", "mcp.json",
               "evals", "pyproject.toml", "uv.lock"]


def sections(text):
    """文書を「## 」の見出しで分ける。[見出し, その節の文] の並びを返す。

    コードの囲み（``` で囲んだところ）の中の行は、見出しに数えない。
    同じ関数が、skills/wireshark-analysis/tests/test_skill_text.py にもある。スキルのフォルダを、それだけで完結させるためである。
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


class DocsTest(unittest.TestCase):
    def read(self, path):
        """ファイルを読んで返す。ファイルがないときは、テストを失敗にする。"""
        if not path.is_file():
            self.fail(f"{path.relative_to(REPO)} がありません")
        return path.read_text(encoding="utf-8")

    def requirements(self):
        """仕様書の要件の番号を、書いてある順に返す。要件は、「- REQ-」＋3けたの数＋「：」で始まる行である。"""
        found = re.findall(r"(?m)^- (REQ-\d{3})：", self.read(SPEC))
        if not found:
            self.fail("仕様書に、要件の行がありません")
        return found

    def test_versions_match(self):
        """REQ-011：2つのマニフェスト、仕様書、設計書、2つのマーケットプレイスの一覧、リポジトリの README の表が、同じ版である。"""
        name = ROOT.name
        found = {}  # ファイルごとの、そこに書いてある版
        for path in [SPEC, DESIGN]:
            found[path] = re.findall(r"(?m)^- バージョン：(\S+)$", self.read(path))
        for path in MANIFESTS:
            found[path] = [json.loads(self.read(path)).get("version")]
        for path in MARKETS:
            found[path] = [p.get("version") for p in json.loads(self.read(path))["plugins"] if p.get("name") == name]
        # README の表では、このプラグインの行の、最後の列が版である
        rows = [line for line in self.read(REPO_README).splitlines() if line.startswith(f"| [{name}]")]
        found[REPO_README] = [row.split("|")[-2].strip() for row in rows]
        version = found[SPEC]
        self.assertEqual(len(version), 1, "仕様書の「- バージョン：」の行は、1つにします")
        for path, versions in found.items():
            self.assertEqual(versions, version, f"{path.relative_to(REPO)} に書いてある、{name} の版")

    def test_versions_match_inside_the_plugin(self):
        """REQ-011：プラグインの中の4つ（仕様書、設計書、2つのマニフェスト）が、同じ版である。

        test_versions_match は、プラグインの外のファイルも見る。こちらは、プラグインの中だけで、版のずれに気付く。
        """
        found = {}  # ファイルごとの、そこに書いてある版
        for path in [SPEC, DESIGN]:
            found[path] = re.findall(r"(?m)^- バージョン：(\S+)$", self.read(path))
        for path in MANIFESTS:
            found[path] = [json.loads(self.read(path)).get("version")]
        version = found[SPEC]
        self.assertEqual(len(version), 1, "仕様書の「- バージョン：」の行は、1つにします")
        for path, versions in found.items():
            self.assertEqual(versions, version, f"{path.relative_to(REPO)} に書いてある版")

    def test_references_exist_in_the_spec(self):
        """REQ-804：設計書と、プラグインの中の Python のファイルに出てくる要件の番号は、どれも仕様書にある。"""
        known = self.requirements()
        unknown = []
        for path in [DESIGN] + sorted(ROOT.rglob("*.py")):
            numbers = set(re.findall(r"REQ-\d+", self.read(path)))
            unknown += [f"{path.relative_to(ROOT)}：{number}" for number in sorted(numbers - set(known))]
        self.assertEqual(unknown, [], "仕様書にない要件の番号があります")

    def test_every_requirement_is_traced(self):
        """REQ-804：仕様書のどの要件も、設計書の「10. 要件の追跡」の章にある。"""
        chapters = [body for heading, body in sections(self.read(DESIGN)) if heading == TRACE]
        self.assertEqual(len(chapters), 1, f"設計書の「{TRACE}」の章は、1つにします")
        missing = [number for number in self.requirements() if number not in chapters[0]]
        self.assertEqual(missing, [], f"設計書の「{TRACE}」の章にない要件があります")

    def test_every_requirement_has_a_test(self):
        """REQ-804：仕様書の5章〜11章のどの要件の番号も、test_ で始まる Python のファイルのどれかにある。"""
        tests = "".join(self.read(path) for path in sorted(ROOT.rglob("test_*.py")))
        # 仕様書の5章〜11章の要件は、番号が 011 から 699 までのものである（11章の要件は、6xx）
        missing = [number for number in self.requirements()
                   if 11 <= int(number[4:]) <= 699 and number not in tests]
        self.assertEqual(missing, [], "番号がどのテストのファイルにもない要件があります")

    def test_manifests(self):
        """REQ-011、REQ-022：2つのマニフェストは、$schema のほかは同じで、決めた項目だけを持つ。

        name は、プラグインのフォルダの名前と同じである。
        コマンド、フック、エージェント、設定、MCP サーバーのファイルやフォルダを、プラグインに置いていない。
        """
        copilot, claude = [json.loads(self.read(path)) for path in MANIFESTS]
        self.assertEqual(sorted(copilot), sorted(MANIFEST_ITEMS), "plugin.json の項目")
        self.assertEqual(copilot["name"], ROOT.name, "マニフェストの name は、プラグインのフォルダの名前と同じにします")
        del copilot["$schema"]
        self.assertEqual(claude, copilot, ".claude-plugin/plugin.json は、plugin.json から $schema を除いたものにします")
        found = sorted(str(p.relative_to(ROOT)) for p in ROOT.rglob("*") if p.name in NOT_ALLOWED)
        self.assertEqual(found, [], "プラグインに置かない名前のものがあります")

    def test_readme(self):
        """REQ-012、REQ-018：README.md に、macOS では確かめていないことが書いてある。最後の節は「してはいけないこと」である。

        日本語の出方の例は、6文字の「\\u3042」で書いてある（文字の「あ」に化けていない）。
        「匿名化」という言葉は、書いていない（憲章 第32条3項。約束する書き方をしない）。
        """
        text = self.read(README)
        for word in ["macOS", "確かめていません", "\\u3042"]:
            if word not in text:
                self.fail(f"README.md に、「{word}」がありません")
        self.assertNotIn("匿名化", text, "README.md に書かない言葉")
        headings = [heading for heading, _ in sections(text)]
        self.assertEqual(headings[-1:], ["## してはいけないこと"], "README.md の最後の「## 」の見出し")

    def test_readme_notes(self):
        """REQ-705：README.md の「知っておくこと」の節に、仕様書が求める4つのことが書いてある。"""
        bodies = [body for heading, body in sections(self.read(README)) if heading == "## 知っておくこと"]
        if not bodies:
            self.fail("README.md に、「## 知っておくこと」の節がありません")
        for word in ["AI の事業者に送られます", "認証情報や個人の情報", "出所の分からないキャプチャや Lua ディセクタ", "CLI の設定"]:
            if word not in bodies[0]:
                self.fail(f"README.md の「## 知っておくこと」の節に、「{word}」がありません")


if __name__ == "__main__":
    unittest.main()
