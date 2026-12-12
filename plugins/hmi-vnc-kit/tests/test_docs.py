"""プラグイン全体の文書のテスト。

版の一致、要件の追跡、マニフェスト、CI を確かめる。
確かめることは、設計書（docs/design/design.md）の 10.4 の「tests/test_docs.py」の表にある。
README の文面は、テストで確かめない（REQ-1103 のただし書き。設計書の 8.3）。

動かし方（プラグインのフォルダで）：
  python -B -m unittest discover -s tests -v

マニフェスト、スクリプト、CI の定義がまだないときは、それを見るテストが「ありません」で失敗する（10.8 の段 1）。
"""
import ast
import json
import re
import unittest

from helpers import PLUGIN, SCRIPT, TESTS, load_script

REPO = PLUGIN.parents[1]  # リポジトリのフォルダ。プラグインは、その plugins/ の下にある
SPEC = PLUGIN / "docs" / "specs" / "requirements.md"
DESIGN = PLUGIN / "docs" / "design" / "design.md"
MANIFESTS = [PLUGIN / "plugin.json", PLUGIN / ".claude-plugin" / "plugin.json"]
MARKETS = [REPO / ".github" / "plugin" / "marketplace.json", REPO / ".claude-plugin" / "marketplace.json"]
REPO_README = REPO / "README.md"
CI = REPO / ".github" / "workflows" / "hmi-vnc-kit.yml"
AI_CASES = TESTS / "ai" / "cases.md"
TRACE = "## 11. 要件の追跡"
# マニフェストに書く項目（設計書の 8.5）
MANIFEST_ITEMS = ["$schema", "name", "version", "description", "author", "repository", "license", "keywords"]
# プラグインに置かないものの名前（コマンド、フック、エージェント、設定、MCP サーバー。設計書の 2章）
NOT_ALLOWED = ["commands", "hooks", "hooks.json", "agents", "settings.json", "settings.local.json", ".mcp.json",
               "mcp.json", "pyproject.toml", "uv.lock"]
# テストで確かめない要件。README だけの要件で、レビューで確かめる（REQ-1103 のただし書き。設計書の 8.3）
REVIEW_ONLY = ["REQ-902"]
# CI の定義にあるはずの言葉（設計書の 10.6）
CI_WORDS = ["windows-latest", "ubuntu-24.04", "unittest discover -s tests"]
# IP アドレスの形（4つの数を . でつないだもの）
IP_ADDRESS = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])")


def fences(text):
    """文書の行ごとに、コードの囲み（``` か ~~~ で囲んだところ）の中か外かを返す。囲みの始めと終わりの行は、中とする。"""
    inside, fence = [], None
    for line in text.splitlines():
        mark = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence is None:
            if mark:
                fence = mark.group(1)
            inside.append(fence is not None)
        else:
            inside.append(True)
            if mark and mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence) \
                    and not line.strip().strip(fence[0]):
                fence = None
    return inside


def sections(text):
    """文書を「## 」の見出しで分ける。[(見出し, その節の文)] の並びを返す。コードの囲みの中の行は、見出しに数えない。"""
    found = []
    for line, in_code in zip(text.splitlines(), fences(text)):
        if line.startswith("## ") and not in_code:
            found.append([line.rstrip(), ""])
        elif found:
            found[-1][1] += line + "\n"
    return [(heading, body) for heading, body in found]


def docstring_requirements(path):
    """Python のファイルの、test_ で始まる関数の説明の文（docstring）の先頭に書いた、要件の番号の集まり。

    先頭は、説明の文の1行目の、最初の「：」の前である（設計書の 10.1 の例：「REQ-401：…」）。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            doc = ast.get_docstring(node) or ""
            head = doc.splitlines()[0].split("：")[0] if doc else ""
            found.update(re.findall(r"REQ-\d+", head))
    return found


class DocsTest(unittest.TestCase):
    def read(self, path):
        """ファイルを読んで返す。ないときは、テストを失敗にする。"""
        if not path.is_file():
            self.fail("%s がありません" % path)
        return path.read_text(encoding="utf-8")

    def json(self, path):
        """JSON のファイルを読んで返す。"""
        return json.loads(self.read(path))

    def requirements(self):
        """仕様書の要件の番号を、書いてある順に返す。要件は、「- REQ-」＋数＋「：」で始まる行である。"""
        found = re.findall(r"(?m)^- (REQ-\d{3,4})：", self.read(SPEC))
        if not found:
            self.fail("仕様書に、要件の行がありません")
        return found

    def doc_versions(self):
        """仕様書、設計書、2つのマニフェスト、スクリプトの VERSION の版。{ファイル: [版, …]} を返す。"""
        found = {}
        for path in [SPEC, DESIGN]:
            found[path] = re.findall(r"(?m)^- バージョン：(\S+)$", self.read(path))
        for path in MANIFESTS:
            found[path] = [self.json(path).get("version")]
        if not SCRIPT.is_file():
            self.fail("スクリプトがありません：%s" % SCRIPT)
        found[SCRIPT] = [load_script().VERSION]
        return found

    def assert_same_version(self, found):
        """found のどのファイルの版も、仕様書の版と同じであることを確かめる。"""
        version = found[SPEC]
        self.assertEqual(len(version), 1, "仕様書の「- バージョン：」の行は、1つにします")
        for path, versions in found.items():
            self.assertEqual(versions, version, "%s に書いてある、%s の版" % (path, PLUGIN.name))

    # ---- テスト ----

    def test_versions_match(self):
        """REQ-011：2つのマニフェスト、仕様書、設計書、2つの一覧、リポジトリの README の表、スクリプトの VERSION が、同じ版。"""
        name = PLUGIN.name
        found = self.doc_versions()
        for path in MARKETS:
            found[path] = [p.get("version") for p in self.json(path).get("plugins", []) if p.get("name") == name]
        # README の表では、このプラグインの行の、最後の列が版である
        rows = [line for line in self.read(REPO_README).splitlines() if line.startswith("| [%s]" % name)]
        found[REPO_README] = [row.rstrip().split("|")[-2].strip() for row in rows]
        self.assert_same_version(found)

    def test_versions_match_inside_the_plugin(self):
        """REQ-011：プラグインの中の5つ（仕様書、設計書、2つのマニフェスト、VERSION）が、同じ版。

        test_versions_match は、プラグインの外のファイルも見る。こちらは、プラグインの中だけで、版のずれに気付く。
        """
        self.assert_same_version(self.doc_versions())

    def test_manifests(self):
        """REQ-011、REQ-021：2つのマニフェストは、$schema のほかは同じで、8.5 の8つの項目だけを持つ。

        name は、プラグインのフォルダの名前と同じである。
        コマンド、フック、エージェント、設定、MCP サーバー、pyproject.toml、uv.lock を、プラグインに置いていない。
        """
        copilot, claude = [self.json(path) for path in MANIFESTS]
        self.assertEqual(sorted(copilot), sorted(MANIFEST_ITEMS), "plugin.json の項目（8.5）")
        self.assertEqual(copilot["name"], PLUGIN.name, "マニフェストの name は、プラグインのフォルダの名前にします")
        del copilot["$schema"]
        self.assertEqual(claude, copilot, ".claude-plugin/plugin.json は、plugin.json から $schema を除いたものにします")
        found = sorted(str(p.relative_to(PLUGIN)) for p in PLUGIN.rglob("*") if p.name in NOT_ALLOWED)
        self.assertEqual(found, [], "プラグインに置かない名前のものがあります")

    def test_references_exist_in_the_spec(self):
        """REQ-1103：設計書と、プラグインの中の Python のファイルに出てくる要件の番号が、どれも仕様書にある。"""
        known = set(self.requirements())
        unknown = []
        for path in [DESIGN] + sorted(PLUGIN.rglob("*.py")):
            numbers = set(re.findall(r"REQ-\d+", self.read(path)))
            unknown += ["%s：%s" % (path.relative_to(PLUGIN), n) for n in sorted(numbers - known)]
        self.assertEqual(unknown, [], "仕様書にない要件の番号があります")

    def test_every_requirement_is_traced(self):
        """REQ-1103：仕様書のどの要件も、設計書の「11. 要件の追跡」の章にある。"""
        chapters = [body for heading, body in sections(self.read(DESIGN)) if heading == TRACE]
        self.assertEqual(len(chapters), 1, "設計書の「%s」の章は、1つにします" % TRACE)
        traced = set(re.findall(r"REQ-\d+", chapters[0]))
        missing = [number for number in self.requirements() if number not in traced]
        self.assertEqual(missing, [], "設計書の「%s」の章にない要件があります" % TRACE)

    def test_every_requirement_has_a_test(self):
        """REQ-1103：仕様書の5章〜16章のどの要件の番号も、test_ で始まる Python のファイルのテストにある。

        番号は、テストの説明の文の先頭から読む（設計書の 10.1）。REQ-011 から後ろの要件を見る。
        README だけの要件は除く（REQ-1103 のただし書き）。
        """
        traced = set()
        for path in sorted(PLUGIN.rglob("test_*.py")):
            traced |= docstring_requirements(path)
        # 仕様書の5章〜16章の要件は、番号が 011 から後ろのものである（4章は 001〜005）
        missing = [number for number in self.requirements()
                   if int(number[4:]) >= 11 and number not in REVIEW_ONLY and number not in traced]
        self.assertEqual(missing, [], "テストの説明の文の先頭に、番号がない要件があります")

    def test_ci_runs_on_windows_and_linux(self):
        """REQ-1102：CI の定義に、windows-latest と ubuntu-24.04 と、unittest discover -s tests がある。"""
        text = self.read(CI)
        missing = [word for word in CI_WORDS if word not in text]
        self.assertEqual(missing, [], "%s にない言葉（設計書の 10.6）" % CI.name)

    def test_tests_use_only_local_servers(self):
        """REQ-1101：tests/ の Python のファイルに出てくる IP アドレスが、127.0.0.1 だけ。"""
        found = []
        for path in sorted(TESTS.rglob("*.py")):
            found += ["%s：%s" % (path.relative_to(PLUGIN), a) for a in IP_ADDRESS.findall(self.read(path))
                      if a != "127.0.0.1"]
        self.assertEqual(found, [], "テストが、127.0.0.1 のほかの IP アドレスを使っています")

    def test_ai_cases_are_manual(self):
        """REQ-1105：tests/ai/cases.md がある。CI の定義に tests/ai がない（AI を動かす試験は手で動かす）。"""
        self.assertTrue(AI_CASES.is_file(), "%s がありません" % AI_CASES)
        self.assertNotIn("tests/ai", self.read(CI), "CI で、AI を動かす試験を動かさないこと（設計書の 10.6）")


if __name__ == "__main__":
    unittest.main()
