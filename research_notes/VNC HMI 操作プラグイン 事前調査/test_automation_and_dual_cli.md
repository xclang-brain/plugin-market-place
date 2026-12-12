# AI-executed HMI test procedures (format, evidence, AI-judge failure modes, deterministic checks) and dual-CLI constraints for a VNC-operating skill script

Research date: 2026-12-11. Web sources were fetched on 2026-12-11 unless noted. Versions in play that day: Claude Code changelog head 2.1.345 (the wireshark-analysis-kit measurements used 2.1.337 on 2026-12-07, 2.1.339 on 2026-12-08 and 2.1.340 on 2026-12-09); Copilot CLI changelog head 1.0.124 (2026-12-09); Agent Plugins 1.0.0 still "Published", 1.1.0 still "Working Draft".

Scope notes for the report writer:
- The dual-CLI sections (5–8) only add what is new or changed compared with `research_notes/pcap 解析プラグイン 事前調査/dual_use_plugin_and_skill_formats.md` (2026-12-07), plus constraints that matter specifically to a VNC script. Examples: raw TCP under the sandboxes, long waits, writing PNGs, and secrets. They do not repeat that note's findings.
- How each CLI ingests PNGs, image size and token limits, and Japanese text reading are covered in depth in the sibling note `screenshot_grounding_and_cli_images.md` (same folder). This note only cross-references it.
- "Local" means files in this repository: L-design = `plugins/wireshark-analysis-kit/docs/design/design.md`, L-meas = `.../measurements.md`, L-const = `plugins/wireshark-analysis-kit/docs/constitution.md`.

Source abbreviations:
- CC-tools = https://code.claude.com/docs/en/tools-reference
- CC-sandbox = https://code.claude.com/docs/en/sandboxing
- CC-env = https://code.claude.com/docs/en/env-vars
- CC-log = https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md (versions are cited; the file carries no dates)
- GH-log = https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md
- GH-cmd = https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference
- GH-prog = https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference
- GH-sbx = https://docs.github.com/en/copilot/how-tos/cloud-and-local-sandboxes/configuring-local-sandbox-settings
- AP-1.1 = https://raw.githubusercontent.com/agentplugins/agent-plugins-spec/main/spec/1.1.0.md
- OQA-api = https://open.qa/api/testapi/ ; OQA-docs = https://open.qa/docs/
- VNCDO = https://github.com/sibson/vncdotool/blob/main/docs/usage.md (vncdotool 2.0.0 per https://pypi.org/project/vncdotool/)
- FDA-CSA = https://www.fda.gov/media/188844/download ("Computer Software Assurance for Production and Quality Management System Software", issued 2026-02-03)
- IEC61508-1 = https://law.resource.org/pub/in/bis/S05/is.iec.61508.1.1998.pdf (IS/IEC 61508-1:1998, the Indian adoption of IEC 61508-1:1998)
- IEC61508-3 = https://law.resource.org/pub/in/bis/S05/is.iec.61508.3.1998.pdf (IS/IEC 61508-3:1998)
- ISO29119-3 = https://cdn.standards.iteh.ai/samples/79429/27623aa24dba41a2876884c0ec57f5d7/ISO-IEC-IEEE-29119-3-2021.pdf (free preview: table of contents only)

---

## 1. Test procedure format: which format an LLM can execute step by step and humans can write, and how to express screen expectations

### Takeaway
For HMI engineers in Japan, the most natural format is the 試験仕様書 table: one row per step, with "No / 操作 / 期待値", plus a header of 前提条件 (preconditions) and the target version. An LLM also executes this format most directly: each row maps to one script call followed by one check. Borrow two rules from the other formats rather than adopting them wholesale. From Gherkin: "Then" checks only an observable outcome. From AUITestAgent: break every expectation into atomic verification points. Write screen expectations in a small fixed vocabulary: text shown, value within a range, screen title, indicator colour, screen changed or unchanged, and optionally a region matching a reference image.

### Cited Findings

Gherkin (Given-When-Then)
- Example/Scenario uses Given (context), When (event), Then (outcome). The step definition of a Then step "should use an assertion to compare the actual outcome (what the system actually does) to the expected outcome". "You should only verify an outcome that is observable for the user (or external system)." Background holds shared Given steps. Scenario Outline + Examples run one scenario per table row. Data Tables and Doc Strings are step arguments — [Cucumber Gherkin reference](https://cucumber.io/docs/gherkin/reference/)
- Gherkin is localised: a `# language: xx` first line selects the language. The Japanese keywords are: feature `フィーチャ`/`機能`, background `背景`, scenario `シナリオ`, scenario outline `シナリオアウトライン`/`シナリオテンプレート`/`テンプレ`/`シナリオテンプレ`, examples `例`/`サンプル`, given `前提`, when `もし`, then `ならば`, and `かつ`/`且つ`, but `しかし`/`但し`/`ただし`/`然し`, rule `ルール` — [gherkin-languages.json](https://github.com/cucumber/gherkin/blob/main/gherkin-languages.json); [Cucumber Gherkin reference](https://cucumber.io/docs/gherkin/reference/)

Robot Framework (keyword-driven)
- User Guide 7.5.1 describes three test-case styles: keyword-driven, data-driven and behavior-driven (Given/When/Then prefixes are localisable). Supported file formats: space-separated (default), pipe-separated, reStructuredText, JSON, and since 7.5 Markdown (`.robot.md`, `.md`, with test data in fenced code blocks). Test-case settings include `[Setup]`, `[Teardown]`, `[Tags]` and `[Documentation]` — [Robot Framework User Guide 7.5.1](https://robotframework.org/robotframework/latest/RobotFrameworkUserGuide.html)

Japanese 試験仕様書 style
- An @IT article (2010-08-25) gives the column set テスト項目番号 / 確認内容 / 操作手順 / 確認結果 / 確認日 / 確認者. Its rules: write 確認内容 from the customer's viewpoint (what the test confirms), and put normal and abnormal cases in separate items. Write concrete operations in 操作手順. "OK"/"NG" alone is acceptable only internally. For a customer, write the system state observed (screen contents, file output, DB update, notification), with "NG" plus the problem and the fix policy, and put details in attached material — [@IT 誰にでも分かるSEのための文章術(12)](https://atmarkit.itmedia.co.jp/ait/articles/1008/25/news106_2.html)

ISO/IEC/IEEE 29119-3:2021 structure (table of contents of the free preview; clause text not read)
- Test case specification is 8.3 (test coverage items, test cases). Test procedure specification is 8.4, with Unique identifier, Objective, Priority, Start up, Ordered test cases, Relationship to other procedures, and Stop and wrap up. Informative templates are in Annex I (test case specification) and Annex J (test procedure specification) — [ISO29119-3](https://cdn.standards.iteh.ai/samples/79429/27623aa24dba41a2876884c0ec57f5d7/ISO-IEC-IEEE-29119-3-2021.pdf)

Atomic expectations help an LLM judge
- AUITestAgent (Fudan/Meituan, arXiv 2407.09018, 2024-07) breaks test oracles into simple "verification points", each addressing a single question. It extracts GUI-element, page and page-transition information as text for each point before an MLLM judges with JSON output. It reports oracle accuracy 0.95 (correct traces) and 0.85 (anomalous traces), against 0.90 and 0.30 for a GPT-4o multi-turn baseline — [AUITestAgent](https://arxiv.org/html/2407.09018v1) (see §3 for caveats)

Local precedent
- In the wireshark-analysis-kit AI trials, the same 15 run records could be read as 3 or 12 passes depending on interpretation, so the pass line must be written explicitly in the test file — [L-design §9.7], [L-meas M22]

### Inferences
- Recommended user-facing format (Markdown, Japanese, one file per test case or several `##` test cases per file):

  ```markdown
  ## T-012 ポンプ1の手動運転
  - 対象：HMI 画面 1.4.2、PLC プログラム 3.0.1
  - 前提：メイン画面が表示されている。ポンプ1は停止している。
  - 合否の線：すべての行が「合格」なら合格。1行でも「不合格」があれば不合格。

  | No | 操作 | 期待値 |
  | --- | --- | --- |
  | 1 | 「ポンプ」ボタンを押す | 画面のタイトルが「ポンプ操作」になる |
  | 2 | 「ポンプ1 運転」を押す | 「運転しますか？」と表示される |
  | 3 | 「はい」を押す | ポンプ1の表示灯が緑になる。状態の欄に「運転中」と表示される |
  | 4 | 10秒待つ | 吐出圧力の表示が 0.45〜0.55 MPa の範囲にある |
  ```

  Each 期待値 cell should hold atomic checks (step 3 above has two, and they are judged separately). The 操作 column uses plain verbs that map 1:1 to script subcommands (押す→tap, 入力する→type, キー→key, 待つ→wait).
- Screen-expectation vocabulary to document in the skill's reference (each has a natural deterministic counterpart; see §4):
  - text present or absent: 「X と表示される／表示されない」
  - value equals, or is within a range with a unit: 「0.45〜0.55 MPa」. Range plus unit avoids exact-match failures on rounding.
  - screen title or screen ID: 「画面のタイトルが X」
  - indicator colour: 「表示灯が 緑」. Optionally give the lamp position, or a reference colour name defined in the procedure header.
  - change or no change: 「画面が変わらない」, used for interlocks and refused operations
  - region matches a reference image (optional, for experts): 「領域 (x,y,w,h) が ref/run_lamp_on.png と一致」
- Gherkin and Robot Framework both work for an LLM, but they add a layer (step definitions, keyword libraries) that this plugin does not need. Their key value (observable Then, keyword verbs) can be absorbed into the table format. The 試験仕様書 table also maps 1:1 onto the report table (§2), so humans can review it side by side.
- The skill should refuse or flag (as 判定不能) 期待値 cells that are not observable on the screen, such as "the valve opens" when no screen element shows it. This follows Gherkin's "only verify an outcome that is observable".

### Gaps
- No study was found that compares LLM execution accuracy across table, Gherkin and keyword formats. The recommendation rests on mapping simplicity and on AUITestAgent's evidence for atomic verification points, not on a format comparison.
- ISTQB glossary definitions (test procedure, expected result, actual result, test log) were not fetched.
- The clause text of ISO/IEC/IEEE 29119-3 is paywalled; only the clause titles were read.

---

## 2. Evidence and report: what standards expect of test logs and screenshots, and an output-folder layout

### Takeaway
Across FDA CSA (2026), IEC 61508 and ISO/IEC/IEEE 29119-3, the expected record is: a unique test ID; the procedure version; a chronological, timestamped execution log; identification of the item under test, the environment and the tools (with versions); the actual result for each step; any discrepancy between expected and actual, with its analysis and decision; who performed the test and when; a conclusion; and review/approval. FDA explicitly prefers system-generated digital logs over screenshots. So the script-written operation log should be the primary record, and PNGs should be supporting evidence referenced from it with hashes.

### Cited Findings

FDA Computer Software Assurance (guidance issued 2026-02-03; supersedes the 2025-09-24 final)
- The record should include the intended use; the risk-based analysis result; and documentation of assurance activities: "A description of the testing conducted", "Issues found during testing (e.g., deviations, defects, and/or failures)", "A conclusion statement declaring acceptability … If issues were found, FDA recommends including resolution", "Record of who performed testing/assessment and date the testing/assessment was performed", and "Established review and approval when appropriate" — [FDA-CSA](https://www.fda.gov/media/188844/download) §(6)
- "Documentation of assurance activities need not include more evidence than necessary". "FDA recommends incorporating the use of digital records, such as system logs, audit trails, and other data generated and maintained by the software, as opposed to paper documentation, screenshots, or duplicating results already digitally retained". Digital records should consider "accuracy, reliability, integrity, availability, and authenticity" — [FDA-CSA](https://www.fda.gov/media/188844/download)
- Table 1: scripted robust testing records the "Result for each test case", "Details regarding any failures/deviations found", a "Detailed report of testing performed", and who performed it and when. Unscripted testing (scenario, error-guessing, exploratory) records a summary, issues and a conclusion — [FDA-CSA](https://www.fda.gov/media/188844/download)
- Scope caveat: the guidance covers production and quality-management-system software, not device software. It applies to HMI testing only by analogy — [FDA-CSA](https://www.fda.gov/media/188844/download)

IEC 61508 (1998 edition text, via the Indian identical adoption)
- 61508-1 7.14.2.3: information documented during validation shall include "documentation in chronological form of the validation activities", "the version of the specification … being used", "the safety function being validated", "tools and equipment used, along with calibration data", "the results", "configuration identification of the item under test, the procedures applied and the test environment", and "discrepancies between expected and actual results". 7.14.2.4: when discrepancies occur, "the analysis made, and the decisions taken on whether to continue … or issue a change request" shall be documented — [IEC61508-1](https://law.resource.org/pub/in/bis/S05/is.iec.61508.1.1998.pdf)
- 61508-3 7.7.2.4 repeats this for software safety validation (a chronological record, the plan version, the safety function, tools and equipment with calibration data, results, and discrepancies), and 7.7.2.5 repeats the discrepancy-analysis rule. Module and integration test results must state "whether the objectives and criteria of the test have been met", and failure reasons shall be documented — [IEC61508-3](https://law.resource.org/pub/in/bis/S05/is.iec.61508.3.1998.pdf)
- A 61508 Association presentation states that "each new version of off-line support tool shall be qualified" (search snippet only; full text not read) — [61508.org tool qualification slides](https://61508.org/wp-content/uploads/2024/11/09B-IEC-61508-Why-tool-qualification_V2_cut.pdf)

ISO/IEC/IEEE 29119-3:2021 (clause titles only)
- 8.9 Actual results and test result. 8.10 Test execution log: Unique identifier, Date/time, Description, Impact. 8.11 Test incident report: Timing information, Originator, Context, Description of the incident, Originator's assessment of severity, Originator's assessment of priority, Risk, Status of the incident. Informative templates: Annex O (actual results), Annex Q (test execution log), Annexes F and G (status and completion reports) — [ISO29119-3](https://cdn.standards.iteh.ai/samples/79429/27623aa24dba41a2876884c0ec57f5d7/ISO-IEC-IEEE-29119-3-2021.pdf)

GAMP 5 (secondary sources only)
- A review of GAMP 5 Second Edition (2022) says it focuses on value-adding activities rather than documentation for its own sake. It also encourages reducing initials and dates "while still ensuring that the identity of the individual … performing any test is known" — [ECA review of GAMP 5 2nd ed.](https://www.gmp-compliance.org/gmp-news/review-of-gamp5-second-edition). The ISPE "Testing of GxP Systems" guide has dedicated "Test Evidence" sections (TOC only) — [ISPE GxP testing TOC](https://Ispe.org/sites/default/files/publications/guidance-documents/gxp-testing-table-contents.pdf)

Tool precedents for logs and screenshots
- openQA stores a full-screen PNG plus JSON for each reference "needle". Its web UI shows each needle match area as green (matched) or red (not matched) — [OQA-docs](https://open.qa/docs/)
- openQA keeps test variables whose names start with `_SECRET_` or contain `_PASSWORD` (or match `_HIDE_SECRETS_REGEX`) out of the `vars.json` results file — [OQA-api](https://open.qa/api/testapi/)

### Inferences
- Map the standards onto the plugin like this:

  | Required element | Who produces it |
  | --- | --- |
  | Test ID, procedure version | user's Markdown header; the script copies the procedure file into the run folder and logs its SHA-256 |
  | Chronological execution log with timestamps | the script only (`log.jsonl`): one line per operation, with ISO-8601 timestamp (with timezone), sequence number, step No, subcommand, arguments (secrets masked), result, and the PNG file names plus SHA-256 |
  | Item under test, environment | user header (HMI screen and PLC versions); the script logs the VNC server address, desktop name and screen size it saw |
  | Tools and versions | the script logs its own version, Python version and OS. The AI records the CLI name and version and the model name in the report (the script cannot know them) |
  | Actual result per step | AI report: the quoted observation (§3) plus the evidence file, and the script's deterministic result where one exists |
  | Discrepancy + analysis/decision | AI report, per 不合格/判定不能 row; a human decides |
  | Who / when | 実施：AI agent (CLI + model) for the operator name; 確認者 (human reviewer) and date are left blank for a human to fill |
  | Conclusion, review/approval | AI writes a draft conclusion; approval is human |

- Proposed output folder, under the working folder so neither CLI needs extra path grants (§6):

  ```text
  <作業フォルダ>/hmi-runs/20261211-143005_T-012/
    procedure.md        user's procedure as executed (copied by the script)
    log.jsonl           written only by the script, append-only
    shots/0001_s01_before.png
    shots/0002_s01_after.png
    shots/0003_s03_after_crop_lamp.png   (crop/zoom used for judging)
    report.md           written by the AI from log.jsonl + images
  ```

  Use a single writer per file: the script never edits `report.md`, and the AI never edits `log.jsonl`. Then the timestamps and the operation sequence cannot be "remembered" wrongly by the model. Hashes in the log support FDA's integrity and authenticity points.
- Take a "before" screenshot only where the expectation is a change (or no change). Take an "after" screenshot for every step that has a 期待値. This follows FDA's "not more evidence than necessary" and keeps image tokens down (see the sibling note §7 for token cost).
- Report table (Japanese), one row per atomic check: `No | 操作（実行したコマンド） | 期待値 | 観測（画面の文字・値をそのまま） | 根拠（画像・ログの seq） | 判定 | 判定の方法（スクリプト／AI の目視） | 備考`. It ends with: counts by verdict (counted by the script from the log, or at least checked against it, following the local "数えるのはスクリプト" rule [L-const 第29条]), a list of discrepancies with analysis, the conclusion, and empty 確認者/確認日 fields.
- If users work under IEC 61508, the AI agent plus script is test tooling whose errors "can fail to reveal defects". Recording exact tool versions in every run is cheap insurance for any later tool-qualification argument (unverified against the standard's tool-class text; see Gaps).

### Gaps
- IEC 61508 text was read from the 1998 edition. The 2010 edition (current) clause numbers and wording, and its T1/T2/T3 off-line tool classes in 61508-3 7.4.4, were not checked.
- The GAMP 5 guide text and the ISPE testing guide's "Test Evidence" sections are paywalled. Statements about screenshots and exception-based recording come only from secondary summaries and are not cited as GAMP requirements.
- No standard was found that addresses an AI system acting as the "tester" (who performed). The "AI performs, human reviews and signs" split is an inference from FDA's "who performed" plus "review and approval".

---

## 3. AI-as-judge on screenshots: failure modes, measured accuracy (2024–2026 research), and mitigations

### Takeaway
Measured LLM and MLLM judging of GUI outcomes is far from reliable. Precision runs about 46–76% in GUI bug-detection studies, and no LLM judge exceeds 70% precision on AgentRewardBench. Error analyses converge on a few causes:
- screenshots taken before the screen settled (the largest single cause in RippleGUItester: 45.6% of false positives)
- hallucinated or misread UI state, including elements that are not there
- reasoning from actions that never happened, or from the agent's own claims, instead of from pixels
- interaction failures that look like product bugs (for example, the field was never focused)

Mitigations with evidence:
- wait for a stable screen before capturing
- judge only from a fresh post-action screenshot
- break checks into atomic questions with a structured output
- compare against a baseline or reference
- repeat flaky observations
- keep humans on FAIL and "unable to judge"

### Cited Findings

Measured accuracy
- AgentRewardBench (arXiv 2504.08942 v2, 2025-10-06) covers 1,302 web-agent trajectories across 5 benchmarks and 4 agent LLMs, each expert-annotated, with 12 LLM judges evaluated. Best success-judgment precision was 69.8 (GPT-4o, accessibility tree), then 69.4 (Claude 3.7 Sonnet, screenshot). "No judge achieves above 70% precision." The benchmarks' rule-based evaluation had 83.8 precision but 55.9 recall. In a GPT-4o-mini ablation, screenshot-only scored 64.5 precision / 78.3 recall, accessibility tree only 61.5 / 86.1, and both 62.1 / 81.7; the authors conclude "more information distracts rather than assists the judge" — [AgentRewardBench](https://arxiv.org/html/2504.08942v2)
- AgentRewardBench judge-error categories: grounding mismatch (the agent opened the wrong item, its reasoning claimed success, and the judge accepted it); misleading agent reasoning (the agent claimed it applied a filter it had not, and the judge trusted it); missed instruction details (an item added to the cart was judged as purchased); misunderstanding action intents — [AgentRewardBench](https://arxiv.org/html/2504.08942v2)
- AUITestAgent (arXiv 2407.09018 v1, 2024-07): verification accuracy is reported as 94% in the abstract. Table 5 gives oracle accuracy 0.95 (correct traces) / 0.85 (anomaly detection), against GPT-4o multi-turn at 0.90 / 0.30. The baseline "tended to output a 'no anomaly' judgment", which is a false-pass bias. The benchmark is small (20 oracles, 40 verification tasks; 18 of 20 anomalous points found), and the paper's text and table disagree on some baseline numbers. Background motivation cites MLLMs doing poorly on complex GUI screenshots and OCR hallucinations — [AUITestAgent](https://arxiv.org/html/2407.09018v1)
- RippleGUItester (arXiv 2603.03121 v1, March 2026; LLM plus pixel-diff change-aware GUI testing): precision 46.4% (111 true-positive bugs). Its 171 false positives break down as:
  - GUI rendering and temporal instability: 78 (45.6%), of which screenshot timing or rendering delay 39 and unstable layout 39
  - LLM reasoning and hallucination: 47 (27.5%), of which 38 were misinterpreted or hallucinated rendering (including "the LLM reports non-existent GUI elements … that do not appear in either screenshot"), 6 assumed execution of unperformed actions, and 3 unnecessary suggestions
  - GUI interaction and replay instability: 26 (15.2%), for example a field that was "never correctly focused"
  - expected differences flagged as bugs: 17 (9.9%)

  Suggested mitigation: "execute the same UI instructions multiple times and check for consistent GUI states" — [RippleGUItester](https://arxiv.org/abs/2603.03121)
- Automated soap-opera testing (arXiv 2412.08581 v1, 2024-12-11; Firefox, WordPress, AntennaPod). Of 52 incorrectly reported bugs:
  - LLM hallucination: 14 (26.9%), of which 9 were false UI-design bugs (for example, "the save icon is reported as enabled while, in fact, it is disabled") and 5 came from unexecuted plans
  - screenshot-based presentation: 12 (23.1%), from incomplete rendering at capture time or missed dynamic changes
  - element-location errors: 6 (11.5%)
  - unnecessary improvement suggestions: 20 (38.5%)

  Mitigations proposed: adaptive screenshot timing (AdaT), and denser screenshots or video. The executor's element-location accuracy was 70.0% — [Soap opera testing](https://arxiv.org/abs/2412.08581)
- "A Study of Using Multimodal LLMs for Non-Crash Functional Bug Detection in Android Apps" (arXiv 2407.19053, 2024-07-26): 49% detection on 71 documented NCF bugs, with limitations "performance degradation, inherent randomness, and false positives" — [arXiv 2407.19053](https://arxiv.org/abs/2407.19053)
- VisionDroid (arXiv 2407.03037): v1 reports 50–76% precision and 42–64% recall for non-crash functional bugs. v2 (renamed Trident, ICSE 2026 journal-first) reports 50–72% precision and 42–52% recall on 590 bugs. The two versions are not comparable (numbers taken from the abstracts via search, not re-checked against the tables). Its design has the MLLM infer the oracle first, which the authors say reduces hallucination — [VisionDroid v1](https://arxiv.org/abs/2407.03037v1); [Trident v2](https://arxiv.org/html/2407.03037v2)
- GPTDroid (ICSE 2024, arXiv 2310.15780) is an exploration agent (75% activity coverage; 135 bugs on 223 apps, 53 new). It measures navigation, not screenshot verdict accuracy, so it says little about judging — [GPTDroid](https://arxiv.org/abs/2310.15780)
- A search summary of "An Illusion of Progress? Assessing the Current State of Web Agents" (arXiv 2504.01382) reports WebJudge precision on AgentRewardBench of 73.7% (GPT-4o), 75.7% (7B) and 82.0% (o4-mini), using screenshots plus action history, with o4-mini "overly conservative" (low recall). Not verified against the paper's tables — [arXiv 2504.01382](https://arxiv.org/abs/2504.01382)
- A 2026 paper on setting-related UI display bugs reportedly attributes MLLM false positives to judging only the post-change screenshot without a baseline comparison (from a search summary only) — [arXiv 2607.04120](https://arxiv.org/abs/2607.04120)

CLI-side signals
- Copilot CLI 1.0.124 (2026-12-09): "Copilot is less likely to guess what's in an image it couldn't read or process". This implies guessing image content was an observed failure — [GH-log](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md)
- Claude Code's Read tool may give Claude "a downscaled version of a large screenshot"; the docs advise asking Claude to "crop the region you care about … and then read the crop" — [CC-tools](https://code.claude.com/docs/en/tools-reference). Japanese-text reading evidence is in the sibling note §4 (no rigorous benchmark; kanji and small text are the main error sources).

### Inferences
- How the failure modes map onto an HMI over VNC, and the mitigation for each:

  | Failure mode | HMI/VNC form | Mitigation (where it lives) |
  | --- | --- | --- |
  | Stale screen (captured before render/update) | HMI screen transitions and PLC value refresh lag after a tap | Script: `wait` for change after the action, then for stillness (or a region still); only then capture "after". The log records "changed: yes/no" and the wait time (§4) |
  | Judging from intent or the action log | Model writes "pressed 運転, so the pump is running" | SKILL.md rule: the verdict must cite an "after" PNG whose log seq is later than the step's action. The observation column must quote what is visible, never what was done |
  | Interaction failure mistaken for a product bug | A tap missed the button (coordinates off), or text typed into an unfocused field | Script: log whether the screen changed after tap/type. A "no change" after an action that should change the screen produces 判定不能 + retry guidance, never 不合格 directly |
  | Hallucinated or misread element, value or kanji | Reading 0.58 as 0.38, or 運転中 vs 運転準備中 | Quote-then-compare: write the observed string verbatim, then compare it with the expected range in a separate sentence. The script's crop+upscale for small digits and labels (sibling note §3). Deterministic colour check for lamps (§4) |
  | False-pass bias | Baseline judges defaulted to "no anomaly" (AUITestAgent) | Ask per atomic expectation "does the screen show X?", not "is anything wrong?"; require the evidence file for 合格 too |
  | Animated or unstable regions | Blinking alarms, clocks, trend graphs | Region-limited stillness (vncdotool `rstable` idea), and expectations that name regions; repeat the observation when results flap (RippleGUItester mitigation) |
  | Missing the expected-vs-intended distinction | Flagging intended UI behaviour as bugs | The procedure's 期待値 is the only oracle. The report separates "期待値と違う" from "気づいたこと（合否に入れない）" |

- Verdict set: 合格 / 不合格 / 判定不能 / 未実施（中断）. Every 不合格 and 判定不能 must be reviewed by a human before the report is final. Since judges have measured precision of about 70% on "success", a sample of 合格 rows should also be human-checked at first. The local "観測したこと／推定したこと／判断できないこと" split [L-const 第30条] carries over directly.
- After an unexpected screen, the AI should stop the test and mark the remaining steps 未実施 rather than improvise recovery taps on a real machine.

### Gaps
- No published measurement of MLLM accuracy on industrial HMI screens (7-segment-like numerals, small Japanese labels, lamp colours) was found. The plugin's own AI trials (as in L-meas M21–M26) would be the first data. Plan seeded-fault procedures (a wrong expected value on purpose) to measure false-pass rates.
- Most numbers come from mobile, web or desktop apps with GPT-4o-era models. No 2026 study with Claude Opus 5.x or similar was found for screenshot verdicts.

---

## 4. Should the script do deterministic checks (region vs reference, pixel colour, wait-for-change), or leave judgment to the model? What existing tools do

### Takeaway
Existing VNC-driven test tools are built almost entirely on deterministic primitives. openQA uses "needles" (a reference PNG plus a JSON of match areas with a similarity percentage, exclude areas and rarely-used OCR areas), along with wait-for-match, wait-for-change and wait-for-still functions that have explicit timeouts. vncdotool 2.0 has `expect`/`rexpect` (per-pixel bound) and `stable`/`rstable`. Research tools pair pixel diffs with an LLM. Recommendation: the script should do deterministic waits (change, stillness) and simple deterministic checks (point or region colour; optionally region-vs-reference). The model should judge text and semantics with quoting. Disagreement between the two yields 判定不能.

### Cited Findings

openQA (os-autoinst testapi)
- "A needle consists of a full screenshot in PNG format and a json file with the same name". Areas have `xpos`, `ypos`, `width`, `height`, `type` (`match` | `ocr` | `exclude`), `match` ("0-100. similarity percentage") and an optional `click_point`, plus `tags`. "Regular areas … must match with at least the specified similarity percentage". OCR areas use an OCR algorithm, but "such needles are only rarely used". "Exclude areas can be used to ignore parts of the reference picture" — [OQA-docs](https://open.qa/docs/)
- `assert_screen($mustmatch, $timeout)`: "Wait for needle with tag $mustmatch to appear … Default timeout is 30s", and it returns as soon as a match occurs. It is "not very suitable for checking performance expectations". `assert_and_click` waits for the needle and clicks its click point — [OQA-api](https://open.qa/api/testapi/)
- `wait_still_screen`: "Wait until the screen stops changing … Default timeout is 30s, default stilltime is 7s". `wait_screen_change(CODEREF, …)` wraps the action so there is no race: "Default timeout is 10s. Default similarity_level is 50" — [OQA-api](https://open.qa/api/testapi/)

vncdotool 2.0.0
- `expect FILE [FUZZ]` waits until the screen matches the file. "Every pixel has to be within a bound of the target, a whole number from 0 (identical) to 255"; "a fuzz of 16 is a reasonable place to start". Before 2.0 the comparison was a histogram RMS, which only recorded "that colors moved, not where or how far". The command requires Pillow — [VNCDO](https://github.com/sibson/vncdotool/blob/main/docs/usage.md)
- `stable SECONDS [FUZZ]` waits until the screen has not changed for the window. A screen with a clock or blinking cursor "never satisfies it, and gives up `--timeout` seconds after the window, exit 40". `rcapture`/`rexpect`/`rstable` work on a region, and "`rstable` is also the way past a server that never goes quiet: wait on a region that excludes whatever is animating" — [VNCDO](https://github.com/sibson/vncdotool/blob/main/docs/usage.md)

Research hybrids and rule-based evaluation
- RippleGUItester first "applies pixel-based difference detection to identify visual discrepancies" and then has an LLM interpret them. It filters "rendering-timing artifacts" and non-deterministic layout differences — [RippleGUItester](https://arxiv.org/abs/2603.03121)
- Rule-based success evaluation: precision 83.8 and recall 55.9, against roughly 70 precision for LLM judges. Rules miss successes; judges over-accept — [AgentRewardBench](https://arxiv.org/html/2504.08942v2)
- The local constitution puts counting and limits in the script ("AI に数えさせない") and safety mechanisms in the script rather than in AI instructions — [L-const 第29条, 第31条3項]

### Inferences
- Worth it: yes, for a small set of primitives that need no OCR and fit stdlib-only Python (zlib-based PNG encode/decode is feasible in the stdlib; OCR is not):
  1. `wait --change [--region] --timeout N`: wait until the screen (region) differs from the pre-action frame. This answers "did my tap do anything?" (interaction-failure guard).
  2. `wait --still S [--region] --timeout N`: stillness window before the "after" capture (stale-screen guard). openQA's defaults (still 7 s, timeout 30 s) and vncdotool's `stable` show the pattern. HMI screens with clocks or alarms need a region.
  3. `pixel X Y` or a region-average colour in the JSON: lets the AI (or script) check a lamp colour against a declared RGB with tolerance. This is far more reliable than a model naming "green" vs "yellow-green".
  4. Optional `compare --region x,y,w,h --ref ref.png --tolerance T`: openQA-needle-like, with a per-pixel bound like vncdotool 2.0. It needs reference images the user captures once (`screenshot --region` can save them). openQA's experience shows needles need human maintenance when screens change, so make this opt-in, not v1-mandatory.
  5. `screenshot --region … --scale 2|3` (crop plus integer upscale): feeds the model a legible crop of small numbers or kanji (the Claude Code docs recommend cropping; see also sibling note §3).
- Keep judgment of text and values with the model, with quoting (§3). The script has no OCR in the stdlib, and adding Tesseract would break the stdlib-only and no-external-tools constraints.
- Rule: if a deterministic check exists for a row, its result is recorded in the log and the AI must not override a script FAIL into 合格. If the model and the script disagree, the row is 判定不能 and goes to a human.
- KISS sequencing per the repo's "start minimal" rule: v1 could ship screenshot (+region/scale), tap, type, key, `wait --change/--still`, and colour sampling. Reference-image comparison can be a "あとで足す候補" item triggered by observed model misjudgements.

### Gaps
- No comparative measurement was found of pixel/region checks against MLLM verdicts on HMI-like screens. The precision and recall trade-off in AgentRewardBench is for web tasks.
- How VNC encodings or lossy modes (JPEG/Tight) affect per-pixel tolerance on real HMI panels is untested. vncdotool blurs both images when `--jpeg-quality` is used, so lossy encodings need larger bounds. The VNC protocol researcher should confirm which encodings a stdlib client will request (raw/CopyRect avoid the issue).

---

## 5. Dual CLI: long-running script calls (waiting 30–60 s for the screen) and background processes — new or changed since 2026-12-07

### Takeaway
A 30–60 s wait fits comfortably in one foreground call in Claude Code (default 2 min). In Copilot CLI the foreground shell timeout is still undocumented as of 1.0.124. The safe design is unchanged: the script enforces its own short cap (≤ 60 s per call) and always returns one JSON result, including on timeout. Neither CLI kills a timed-out foreground command outright, which matters for a VNC script. Claude Code moves the command to the background, and both CLIs can retry or continue commands. A non-idempotent `tap` must never run twice by accident or overlap a second session.

### Cited Findings
- Claude Code: foreground `BASH_DEFAULT_TIMEOUT_MS` defaults to 2 min and `BASH_MAX_TIMEOUT_MS` ceiling to 10 min. "When a foreground command reaches its timeout without finishing, Claude Code moves it to the background instead of stopping it, unless the command starts with `sleep`". `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` (or bare mode) makes it stop instead — [CC-tools](https://code.claude.com/docs/en/tools-reference)
- Claude Code background time limits apply only to unattended sessions (`-p`, SDK, CI, cloud): 30 min by default or the `timeout` passed, up to 2 h. "A local session you work in from a terminal, the desktop app, or the VS Code extension has no time limit on background commands" — [CC-tools](https://code.claude.com/docs/en/tools-reference)
- Claude Code `Monitor` tool "Runs a command in the background and feeds each output line back to Claude". It uses Bash permission rules. It is Claude-only (no Copilot equivalent documented) — [CC-tools](https://code.claude.com/docs/en/tools-reference)
- Claude Code 2.1.345: "Fixed Stop and Esc not ending a command that the 'Send now' button had moved to the background". 2.1.339: "Fixed Ctrl+B not moving a command to the background when pressed in the command's first seconds" — [CC-log](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md)
- Copilot CLI shell tools: `bash`/`powershell`, `list_*`, `read_*` ("Read output from a shell session"), `stop_*`, `write_*` ("Send input to a shell session"). No foreground shell timeout is documented in the command reference (searched for "timeout" and "seconds"; only MCP timeouts and the variable below appear) — [GH-cmd](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference)
- Copilot `COPILOT_TASK_WAIT_TIMEOUT_SECONDS`: "Maximum seconds `-p` … waits for pending background agents or shell commands to finish before exiting (default: `600`)" — [GH-cmd](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference)
- Copilot detached commands: supported since 0.0.344 (2025-10-17), readable and stoppable since 1.0.66 (2026-06-30). 1.0.123 (2026-12-08): "Copilot reports the recorded exit code when listing completed detached shell commands". 1.0.122 (2026-12-07): "New prompts no longer wait for background subagents' shell commands". 1.0.123: "Steering the main conversation no longer causes sub-agents to stop waiting for their shell commands to finish". 1.0.124: finished background commands are no longer shown as still running — [GH-log](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md)
- Copilot: "A detached (backgrounded) command can't be sandboxed at all … this prompts for approval before the command starts" when sandbox bypass is allowed — [GH-cmd](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference)
- Copilot 1.0.123: "When the sandbox blocks a command partway through, you can add the path and let Copilot continue without re-running the steps that already ran". Claude Code may retry a sandbox-blocked command unsandboxed with `dangerouslyDisableSandbox` — [GH-log](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md); [CC-sandbox](https://code.claude.com/docs/en/sandboxing)

### Inferences
- Each subcommand should finish within about 60 s by itself. `wait` takes `--timeout` with a default of about 30 s and a hard maximum of 60 s, and returns `{"ok":false,"timed_out":true,…}` with exit code 1 rather than hanging. Longer waits are made of several calls driven by the SKILL.md. This stays under Claude Code's 2-min default (so auto-backgrounding never triggers), avoids relying on Copilot's undocumented limit, and works under `-p`.
- Do not tell the agent to use background or detached execution or `Monitor` for this script. Background execution is not portable, and on Copilot it disables the sandbox for that command. It also lets the model take the next screenshot while an earlier operation is still running.
- Guard against double execution: the script takes an exclusive lock file in the run folder for the duration of a call, and refuses (exit 2, "another operation is running") if the lock is held. Every operation gets a monotonically increasing `seq` in `log.jsonl`, so after any timeout or retry the AI can check whether the previous tap was actually sent before repeating it. SKILL.md: "never re-run tap/type/key after a timeout without first reading the last log line".
- Measurement plan item (Copilot): run `wait --timeout 60` under Copilot CLI 1.0.124+ on Windows (PowerShell) and Linux. Check that the shell tool returns the JSON in the same turn, and record any automatic "move to async" behaviour, as wireshark-analysis-kit planned for `overview`.

### Gaps
- Copilot CLI's synchronous shell wait time and output cap remain undocumented (unchanged since the 2026-12-07 note).
- Whether Copilot's model will, on its own, re-issue a command it considers "still running" was not documented.

---

## 6. Dual CLI: script writing files (PNG, log) in the working folder, raw-TCP VNC under each sandbox, and viewing PNGs

### Takeaway
Writing the run folder under the working folder is the only location that needs no extra grant in either CLI, with or without sandboxes. The bigger new constraint is the network. A stdlib Python VNC client opens a raw TCP socket and ignores proxy variables, so it cannot connect from inside Claude Code's sandbox at all; it needs `excludedCommands` or an approved unsandboxed run. Inside Copilot's sandbox it depends on per-OS local and private-network settings. Both sandboxes are off by default, so default installs work. Both CLIs can view PNGs (details are in the sibling note).

### Cited Findings

File writes
- Claude Code sandbox defaults: writes to "The working directory, a per-user temp directory, and directories you've added"; reads to "Most of the machine, except common credential locations"; environment variables are "Inherited from Claude Code, including any secrets in its environment". The sandbox is off by default — [CC-sandbox](https://code.claude.com/docs/en/sandboxing)
- Copilot: "By default, file access is limited to the current working directory and its subdirectories, and the system temporary directory. File edits require `write` permission or explicit approval, except for session workspace files". "The Bash tool identifies executables, file write redirections, and possible URLs in command arguments". 1.0.123: "Path access prompts show the full shell command and what it intends to do before you approve access" — [GH-cmd](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference); [GH-log](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md)
- Copilot local sandbox: off by default unless enterprise-managed. When on, it grants read/write to the working directory (and the repository's `.git`). On Windows it needs Windows 11 25H2 with KB5124010+ or 26H1 with KB5124006+ — [GH-sbx](https://docs.github.com/en/copilot/how-tos/cloud-and-local-sandboxes/configuring-local-sandbox-settings)
- Claude Code 2.1.340: "Changed accept edits mode to ask before every `mv`; headless, background and scheduled runs in that mode now need an allow rule such as `Bash(mv *)`". This is relevant only if the skill tells the agent to move files with shell commands — [CC-log](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md)

Raw TCP (VNC, port 5900+) under the sandboxes
- Claude Code: "No direct route out. Connections go through a proxy". "Tools that ignore the proxy variables: plain `ssh`, most database drivers, and similar tools can't connect, even to an allowed host". On Linux the failure is "`Network is unreachable`". The fix: "run the command that needs it outside the sandbox with `excludedCommands`" (the docs example excludes a `python scripts/… *` command and adds an ask rule). `excludedCommands` matches the command text, and "a redirect to a file, a `cd`, or a command substitution … keeps the whole call sandboxed" — [CC-sandbox](https://code.claude.com/docs/en/sandboxing)
- Claude Code on Linux/WSL2: "a sandboxed command's `localhost` is private to that command … A direct connection to `localhost` or `127.0.0.1` doesn't reach servers on the host". This matters for a local fake VNC server used in tests — [CC-sandbox](https://code.claude.com/docs/en/sandboxing)
- Claude Code may retry a failed sandboxed command with `dangerouslyDisableSandbox`; admins can disable that retry (`allowUnsandboxedCommands: false`) — [CC-sandbox](https://code.claude.com/docs/en/sandboxing)
- Copilot sandbox network: "Allow outbound connections" is on by default and "Allows connections to public and private networks, subject to any host rules". "Allow local network" is "Turned off by default" in the CLI. On Windows, "Turning local access on permits private-network access". On Linux, sandboxed commands "cannot connect directly to servers on your computer's localhost". Host rules accept IPs and CIDR blocks (for example `10.0.0.0/8`) — [GH-sbx](https://docs.github.com/en/copilot/how-tos/cloud-and-local-sandboxes/configuring-local-sandbox-settings)
- Copilot 1.0.124 (2026-12-09): "Set sandbox filesystem rules separately for Windows, Linux, and macOS using `sandbox.userPolicy.filesystem.platforms`" — [GH-log](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md)
- Copilot 1.0.123 Assisted Permissions now "ask for approval before running commands or transferring files on remote hosts you haven't named, even for read-only commands" — [GH-log](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md)

Viewing PNGs (only items not already in the sibling note §5–6)
- Claude Code 2.1.341: "Fixed images sometimes being dropped from the conversation" and "Fixed compaction failing in conversations with many large images". Both matter for long test runs that read many screenshots — [CC-log](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md)
- Copilot 1.0.123–1.0.124: view-image limit raised to 20 MiB, "Retry without images when the model rejects an oversized image", "Image reads no longer show an incorrect line count", and less guessing of unreadable images (already listed in the sibling note) — [GH-log](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md)

### Inferences
- Output folder: always a relative path under the working folder (for example `hmi-runs/...`). Pass it as an argument so Copilot's path analysis sees a workspace path. Never write into the skill folder (installed plugin copies are versioned caches in both CLIs).
- Network, Claude Code: with the sandbox on (opt-in), the VNC script fails with `Network is unreachable` unless the user adds an `excludedCommands` entry. The entry must match the exact `uv run --no-project --no-config "<skill>/scripts/x.py" *` text, which is fragile because the path differs per install. The alternative is to approve the unsandboxed retry each time. README should explain both, and the script's error JSON should recognise `ENETUNREACH`/`EPERM` on connect and say "sandbox may be blocking the VNC connection". An untested option: implement HTTP CONNECT or SOCKS5 through `HTTPS_PROXY`/`ALL_PROXY` in stdlib so that the sandbox proxy can allow the HMI host:port via `allowedDomains`. The docs say an IP-address entry lets commands reach "every service listening on that address", but whether the proxy forwards CONNECT to port 5900 was not verified.
- Network, Copilot: with the sandbox on, a VNC target on the LAN (private IP) should pass under default outbound rules on Linux and macOS. On Windows, private-network access requires turning on "Allow local network" (off by default). A VNC simulator on the same PC's localhost is unreachable from a Linux sandbox in both CLIs, so tests that use a local fake VNC server must run unsandboxed or start the fake server inside the same command.
- Assisted Permissions in Copilot may treat each `tap`/`type` as an action on a remote host. Naming the HMI host in the user's request or config may reduce prompts; this is untested. REQ-022-style "leave approvals to the user's CLI settings" (from wireshark-analysis-kit) still fits.

### Gaps
- Whether Copilot's Windows sandbox (when enabled) allows raw TCP to a private IP once "Allow local network" is on, and how host rules apply to raw TCP rather than HTTP, is not stated beyond the table above. It needs measurement.
- Whether Claude Code's sandbox proxy (SOCKS5 or HTTP CONNECT) forwards arbitrary TCP ports for an allowed IP was not verified.
- Copilot docs do not say whether a Python process's own file writes (as opposed to shell redirections) are checked when the sandbox is off. Only the sandbox enforces paths at OS level.

---

## 7. Plugin and skill spec changes between 2026-12-07 and 2026-12-11 (changelogs and spec)

### Takeaway
No breaking change to plugin manifests or SKILL.md handling was found in either CLI after 2026-12-07. The relevant changes are operational: sandbox credential hiding, image handling and plugin-loading behaviour in Claude Code 2.1.339–2.1.345, and skill-budget warnings, image limits, sandbox per-OS rules and Assisted Permissions in Copilot CLI 1.0.122–1.0.124. Agent Plugins remains at 1.0.0 published and 1.1.0 working draft.

### Cited Findings

Claude Code (versions after 2.1.337, the version measured on 2026-12-07; all from [CC-log](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md))
- 2.1.339:
  - "Changed edits to a plugin loaded from a local marketplace folder to ask first in default and accept edits modes"
  - "Changed open sessions to load newly installed plugins on their own, instead of asking or waiting for `/reload-plugins`"
  - "Changed `/plugin install <name>@<marketplace>` to install at user scope right away"
  - "Fixed numeric environment variables dropping a unit"
- 2.1.340:
  - "Changed skills, commands, and agents from a project or plugin to not load if the frontmatter at the top of their file is over 64 KB"
  - "Changed plugins from third-party marketplaces: most edits to a plugin's marketplace listing now reach you only with a new version or a reinstall"
  - "Windows: Changed how Bash commands treat backslashes, to match Git Bash; check skills and instructions for commands with two backslashes in a row"
  - "Fixed some plugins being turned off by an update (regression in 2.1.339)"
- 2.1.341:
  - "Changed sandboxed commands to no longer read saved SSH, cloud and similar logins by default; allow one with `sandbox.filesystem.allowRead`, or all with `sandbox.credentials.preset` set to `"none"`" (the sandboxing doc confirms "Requires Claude Code v2.1.341 or later")
  - image drop and compaction fixes (§6)
  - "Changed demo mode (`IS_DEMO`) and background sessions to ask for folder trust"
  - "Windows: Changed Bash commands to ask before they write, move or delete shortcuts (`.lnk`) and system files"
- 2.1.345:
  - "Fixed background hooks failing silently"
  - "Fixed worktree sessions and subagents refusing ordinary Bash commands, such as loops and `source`"
  - "Changed auto mode to check sandboxed Bash commands like any other: `sandbox.autoAllowBashIfSandboxed` no longer approves them"
  - "Changed auto mode to ignore approvals from hooks of skills, commands and agents"
  - "Fixed plugins being uninstalled after a rename when their marketplace can't be read"
- Already in 2.1.337 (present on 2026-12-07 but not in the earlier note): "Added 'Run in background' for a running skill in Desktop, cloud and Remote Control sessions … `background: false` in its frontmatter keeps it in the conversation"

Copilot CLI (all from [GH-log](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md))
- 1.0.122 (2026-12-07):
  - "Allow organizations to permit allow-all mode only with mandatory sandbox enforcement"
  - background subagent shells no longer block new prompts
  - Browser Use 0.3.0
- 1.0.123 (2026-12-08):
  - "Copilot CLI warns when skill information is shortened or omitted because it exceeds the prompt budget and points to `SKILL_CHAR_BUDGET` to adjust the limit"
  - "Report the number of skills a plugin actually loads when you install or update it"
  - "Apply normal permission checks when Copilot accesses internal session files"
  - sandbox partial-run continuation
  - Assisted Permissions remote-host and credential-store review ("reviews unrequested searches for private keys and attempts to list or read personal credential stores")
  - image retry and line-count fixes
  - "Retry without images when the model rejects an oversized image"
- 1.0.124 (2026-12-09):
  - per-OS sandbox filesystem rules (`sandbox.userPolicy.filesystem.platforms`)
  - "View images up to 20 MiB"
  - "Copilot is less likely to guess what's in an image it couldn't read or process"
  - "Computer Use is available on Linux"
  - "Avoid repeating temporary warnings within a session, such as skill budget warnings when skills reload"
- No Copilot release dated 2026-12-10 or 2026-12-11 appeared in the changelog fetched on 2026-12-11.

Agent Plugins
- `spec/1.0.0.md` still reads "Status: Published", and `spec/1.1.0.md` "Status: Working Draft". No `1.2.0` file exists. The 1.1.0 draft now also defines `displayName`, `privacyPolicyUrl`, `termsOfServiceUrl` and an `assets/icon.*` convention (PNG required if a client shows icons), and states: "Configured `env` values are visible package data, not a portable secret mechanism. Plugins MUST NOT embed credentials or other secrets in `env`." Its placeholder expansion still covers only MCP and hook subprocesses, not skill bodies — [AP-1.1](https://raw.githubusercontent.com/agentplugins/agent-plugins-spec/main/spec/1.1.0.md); [AP-1.0](https://raw.githubusercontent.com/agentplugins/agent-plugins-spec/main/spec/1.0.0.md)

### Inferences
- A SKILL.md copied from the wireshark-analysis-kit pattern (spec-only frontmatter, prose placeholder for the skill folder, `uv run --no-project --no-config`) is unaffected by these changes.
- Copilot's new skill-budget warning means a long SKILL.md description can be shortened silently in large installs. Keep the description short (the earlier note's ≤ 1,024-char rule), and keep test-procedure guidance in `reference/` files loaded on demand.
- The Claude Code 2.1.340 Windows backslash change matters for any SKILL.md example that shows Windows paths with doubled backslashes. Use forward slashes or single backslashes in quoted paths.

### Gaps
- GitHub API access to the agent-plugins-spec repository was not available in this session, so I could not list spec commits between 2026-12-07 and 2026-12-11. I can't tell whether the 1.1.0 draft text (icons, displayName, env-not-secret) changed in that window or earlier.
- Official docs pages (code.claude.com, docs.github.com) carry no change dates. Changes outside the changelogs could not be dated.

---

## 8. Passing a secret (VNC password) to the skill script safely in both CLIs

### Takeaway
Neither CLI gives skill scripts a secret store. The masking features both now offer (Claude Code `sandbox.credentials` mask/deny, Copilot sandbox "masked environment variables") work by substituting placeholders and injecting the real value only into HTTPS headers. That breaks VNC's raw-TCP authentication rather than protecting it. The practical portable choices:
1. an environment variable set by the user before starting the CLI (vncdotool's own approach); or
2. a file outside the repository (user config folder), read by the script.

In both cases the value never appears on the command line, in stdout JSON, in the log or in the report. Note the CLI features that can strip or mask such a variable.

### Cited Findings
- Claude Code: Bash subprocess environment is "Inherited from Claude Code, including any secrets in its environment" — [CC-sandbox](https://code.claude.com/docs/en/sandboxing)
- Claude Code `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1` strips credentials from Bash, hook and MCP subprocess environments "by its variable name or its value". `DB_PASSWORD` is removed "because the name looks like a credential", and "A secret whose variable name and value don't look like a credential" is left in place. "Leave the scrub unset if a subprocess needs one of the removed variables" — [CC-env](https://code.claude.com/docs/en/env-vars)
- Claude Code sandbox credential protection (2.1.341+) hides common credential locations (for example `~/.ssh`, `~/.aws`). "Environment variables, the macOS Keychain, API keys saved in `~/.claude.json`, and credentials stored in other locations aren't covered". Users can add `sandbox.credentials` entries for files or env vars with `mode` `deny` or `mask` — [CC-sandbox](https://code.claude.com/docs/en/sandboxing)
- Copilot `--secret-env-vars=VAR`: the command reference says "Redact an environment variable from shell and MCP server environments", while the programmatic reference says "An environment variable whose value you want redacted in output … Essential for preventing secrets being exposed in logs". The two pages describe it differently — [GH-cmd](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference); [GH-prog](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference)
- Copilot sandbox masked environment variables: "Sandboxed processes receive placeholder values. A local proxy supplies the real credentials only in HTTPS request headers sent to approved destinations". "Masking is active only while local sandboxing is enabled" — [GH-sbx](https://docs.github.com/en/copilot/how-tos/cloud-and-local-sandboxes/configuring-local-sandbox-settings)
- Copilot command safety analysis flags "Credential access (reading `.env`, SSH keys)". 1.0.123: Assisted Permissions "reviews unrequested searches for private keys and attempts to list or read personal credential stores" — [GH-cmd](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference); [GH-log](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md)
- Copilot blocks inline assignment of only a fixed denylist of dangerous variables (`LD_*`, `PATH`, `GIT_*` hooks, and so on). A `VNC_PASSWORD=… cmd` prefix is not on it, but it would put the secret in the transcript — [GH-cmd](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference)
- Agent Plugins 1.1.0 draft: plugin-configured `env` values "are visible package data, not a portable secret mechanism. Plugins MUST NOT embed credentials" — [AP-1.1](https://raw.githubusercontent.com/agentplugins/agent-plugins-spec/main/spec/1.1.0.md)
- Precedent, vncdotool 2.0.0: `VNCDOTOOL_PASSWORD` (with `VNCDOTOOL_SERVER`, `VNCDOTOOL_USERNAME`) supplies the option default "so a password set this way stays out of `ps` and out of shell history". With no terminal and no password it "exits 3 at once instead, naming the options it needed" — [VNCDO](https://github.com/sibson/vncdotool/blob/main/docs/usage.md)
- Precedent, openQA: variables named `_SECRET_*` or `*_PASSWORD*` are kept out of `vars.json`, and the test API has a separate `type_password` function — [OQA-api](https://open.qa/api/testapi/)
- Agent Skills script guidance (from the earlier note): scripts must not prompt interactively. A blocked prompt hangs the agent — [AS-scripts](https://agentskills.io/skill-creation/using-scripts)

### Inferences
- Recommended order for the script to find the password:
  1. the env var `HMI_VNC_PASSWORD` (or a plugin-specific name), set by the user in their shell before starting `claude`/`copilot`. On Windows, a user environment variable.
  2. a file path given in a non-secret config, or a fixed per-user file such as `%APPDATA%\<skill>\vnc-password` or `~/.config/<skill>/vnc-password` (outside the repo and working folder). On POSIX the script warns if the file is group- or world-readable.
  3. otherwise fail fast with exit code 2 and a JSON message saying how to set it. Never prompt.
- Interactions to document in README:
  - Claude Code with `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1` will probably remove a variable whose name contains `PASSWORD` (the docs give `DB_PASSWORD`). Users of the scrub should use the file option.
  - Claude Code `sandbox.credentials` `mask` and Copilot masked variables would hand the script a placeholder, so VNC auth fails. Do not mask this variable, or use the file. Use `deny` only if the script runs outside the sandbox, which it must anyway for raw TCP in Claude Code (§6).
  - Copilot `--secret-env-vars=HMI_VNC_PASSWORD` is worth recommending for output redaction. Its effect on the shell environment is ambiguous in the docs (it may remove the variable), so measure before recommending it.
- The script must never accept the password as a command-line argument, because the agent's command text lands in transcripts and permission prompts. It must never echo the password in JSON, stderr or `log.jsonl`. For typing secrets into the HMI (login screens), provide `type --secret-env NAME` (or `--secret-file`), which logs `"text":"***"` in the openQA `type_password` style.
- Honest limitation for README: an env var or a readable file is protected from the repository, the transcript and the log, not from the agent. The model could still run a command that prints it. Copilot's Assisted Permissions now reviews such credential-store reads; Claude Code relies on permission prompts and deny rules.
- OS keyrings: the stdlib has no keyring module. Windows Credential Manager is reachable from stdlib `ctypes` (advapi32 `CredReadW`), and Linux has the external `secret-tool` (libsecret). This is a possible later addition, not v1, and untested.
- Keep the VNC classic-auth weakness (DES challenge, 8-character limit) for the protocol researcher's note. It means the password protects little on the wire, which supports a simple env/file approach.

### Gaps
- Whether Copilot CLI passes the full parent environment to the `bash`/`powershell` tool (no scrub by default) is not stated in the docs read. It is presumably yes, but needs a one-line measurement (`uv run … check` reporting `password_source: env|file|none` without the value).
- The exact semantics of `--secret-env-vars` (redact in output vs remove from the environment) conflict between two official pages, so measurement is needed.
- Whether Claude Code's scrub matches custom names like `HMI_VNC_PASSWORD` was not tested. The docs only give `DB_PASSWORD` as an example of name-based removal.
