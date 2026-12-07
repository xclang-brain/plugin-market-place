# Dual-use agent plugin (Claude Code + GitHub Copilot CLI): plugin/skill formats, script bundling, testing

Research date: 2026-12-07. All web sources were fetched on 2026-12-07 unless noted. Versions in play on that date: Claude Code docs reference features up to v2.1.333; Copilot CLI changelog head is 1.0.121 (2026-12-04). Local repository facts were measured by the repo authors on Claude Code 2.1.319/2.1.321 and Copilot CLI 1.0.107/1.0.108 (2026-11-09/10) and are marked "local".

Source abbreviations used below:

- CC-skills = https://code.claude.com/docs/en/skills
- CC-manifest = https://code.claude.com/docs/en/plugins-reference (redirects to the "Plugin manifest reference")
- CC-loading = https://code.claude.com/docs/en/plugins/loading
- CC-market = https://code.claude.com/docs/en/plugins/marketplace-reference
- CC-tools = https://code.claude.com/docs/en/tools-reference
- CC-perm = https://code.claude.com/docs/en/permissions
- CC-evals = https://code.claude.com/docs/en/plugin-evals
- CC-setup = https://code.claude.com/docs/en/setup
- GH-plugin-ref = https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference
- GH-prog-ref = https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference
- GH-cmd-ref = https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference
- GH-skills-cli = https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills
- GH-skills-about = https://docs.github.com/en/copilot/concepts/agents/about-agent-skills
- GH-hooks = https://docs.github.com/en/copilot/reference/hooks-configuration
- GH-install = https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/install-copilot-cli
- GH-changelog = https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md
- VSC-skills = https://code.visualstudio.com/docs/agents/reference/agent-skills-reference
- AP-site = https://agent-plugins.org/
- AP-repo = https://github.com/agentplugins/agent-plugins-spec
- AP-spec = https://raw.githubusercontent.com/agentplugins/agent-plugins-spec/main/spec/1.0.0.md
- AS-spec = https://github.com/agentskills/agentskills/blob/main/docs/specification.mdx (same content as agentskills.io/specification)
- AS-scripts = https://agentskills.io/skill-creation/using-scripts
- L-design = /home/user/plugin-market-place/plugins/embedded-debug-kit/docs/design/design.md
- L-meas = /home/user/plugin-market-place/plugins/embedded-debug-kit/docs/design/measurements.md
- L-req = /home/user/plugin-market-place/plugins/embedded-debug-kit/docs/specs/requirements.md
- L-const = /home/user/plugin-market-place/plugins/embedded-debug-kit/docs/constitution.md
- L-readme = /home/user/plugin-market-place/README.md

---

## 1. Conventions already used in the local repository (plugin-market-place / embedded-debug-kit)

### Takeaway
The repository hosts one marketplace under two catalog files, and its only dual-use plugin (embedded-debug-kit) uses a root `plugin.json` with the Agent Plugins 1.0.0 `$schema` for Copilot CLI, a `.claude-plugin/plugin.json` for Claude Code, one shared `skills/` tree, and per-vendor reverse-domain folders (`com.anthropic.claude-code/`, `com.github.copilot/`) for agents and hooks. Skills call Python scripts with `uv run --project "<this skill's folder>" ...`, return one ASCII-only JSON object on stdout with exit codes 0/1/2, and are tested by per-skill unittest suites, plugin-level independence/docs tests, `claude plugin eval` cases, and a CI matrix on windows-latest and ubuntu-24.04.

### Cited Findings

Marketplace level
- The repo is a Copilot CLI marketplace first; users run `copilot plugin marketplace add xclang-brain/plugin-market-place` then `copilot plugin install <name>@plugin-market-place`. Claude Code users run the same with `claude` and only embedded-debug-kit is available there — [L-readme]
- Two catalogs with the same marketplace `name` (`plugin-market-place`): `.github/plugin/marketplace.json` (all 7 plugins) and `.claude-plugin/marketplace.json` (only plugins that have `.claude-plugin/plugin.json`). Each entry has `name`, `description`, `version`, `source: "./plugins/<name>"` — [/home/user/plugin-market-place/.github/plugin/marketplace.json], [/home/user/plugin-market-place/.claude-plugin/marketplace.json]
- Procedure for adding a plugin: (1) put folder in `plugins/<name>/`; (2) add entry to `.github/plugin/marketplace.json`; (3) if it has `.claude-plugin/plugin.json`, add the same name/version/source to `.claude-plugin/marketplace.json`; (4) add a row to the README table. The version must be identical in both catalogs, `plugin.json`, and `.claude-plugin/plugin.json` — [L-readme]
- README plugin table row format is `| [name](plugins/name/) | description | version |`; a test asserts the row exists and ends with the version — [/home/user/plugin-market-place/plugins/embedded-debug-kit/tests/docs/test_docs.py]

Plugin directory layout (embedded-debug-kit)
- Root `plugin.json`: `$schema: https://agent-plugins.org/schemas/1.0.0/plugin.schema.json`, `name`, `version`, `description`, `author.name`, `repository`, `license`, `keywords`; no component path fields — [/home/user/plugin-market-place/plugins/embedded-debug-kit/plugin.json]
- `.claude-plugin/plugin.json`: same metadata plus `"agents": ["./com.anthropic.claude-code/agents/<a>.md", ...]` (one file per entry) and `"hooks": "./com.anthropic.claude-code/hooks/hooks.json"` — [/home/user/plugin-market-place/plugins/embedded-debug-kit/.claude-plugin/plugin.json]
- File placement table: `plugin.json` (read by Copilot CLI), `.claude-plugin/plugin.json` (read by Claude Code), `skills/<name>/` (both), `com.anthropic.claude-code/agents/*.md` and `.../hooks/hooks.json` (Claude Code), `com.github.copilot/agents/*.agent.md` and `.../hooks/hooks.json` (Copilot CLI), `docs/guide/<stage>-<part>.md` (humans), `docs/` (constitution, spec, design, measurements), `tests/`, `.gitattributes` — [L-design §2]
- The Claude Code namespace is not defined by anyone; the repo chose `com.anthropic.claude-code` itself — [L-design §2]
- Local measurement: Copilot CLI reads a root `plugin.json` carrying the Agent Plugins `$schema` in preference to `.claude-plugin/plugin.json`; Claude Code reads `.claude-plugin/plugin.json`; `claude plugin validate` rejects a directory in `agents`; both CLIs tell the model where a plugin skill's folder is in the skill description — [L-meas M2]
- Other files at plugin root: `README.md` (requirements, install, usage table per stage, a final "してはいけないこと" (must-not) section), `LICENSE`, `.gitignore` (`__pycache__/`, `*.pyc`, `**/evals/results/`, `.venv/`), `.gitattributes` (`*.sh text eol=lf` only) — [/home/user/plugin-market-place/plugins/embedded-debug-kit/.gitattributes], [/home/user/plugin-market-place/plugins/embedded-debug-kit/.gitignore]
- Copilot-only plugins in the repo (ng-repro-pick, handoff-compare-report) use the same root Agent Plugins `plugin.json` (only `$schema`, `name`, `version`, `description`), `mcp.json` at root, `com.github.copilot/agents/*.agent.md`, `com.github.copilot/extensions/<name>/*.mjs` (Node extension), a plugin-level `scripts/<tool>.py`, `skills/<name>/SKILL.md` with `references/`, and `tests/stage2/...` (node `.test.mjs` plus Python tests). They have no `.claude-plugin/` — [/home/user/plugin-market-place/plugins/ng-repro-pick/plugin.json] and directory listing

Skill conventions
- Per-skill folder: `SKILL.md`, `scripts/`, `reference/` (singular in embedded-debug-kit; `references/` in ng-repro-pick), `assets/config-template.yaml`, `tests/` (+ optional `tests/requirements.txt`), `evals/<case>/prompt.md` + `graders/*.md`, `pyproject.toml`, `uv.lock` — directory listing of [/home/user/plugin-market-place/plugins/embedded-debug-kit/skills/]
- SKILL.md frontmatter uses only `name` and `description` (plus `disable-model-invocation: true` on debug-dashboard). Folder name equals `name`. Description contains only "what it does" and "when to use it" — [L-design §3], [/home/user/plugin-market-place/plugins/embedded-debug-kit/skills/cross-build/SKILL.md]
- SKILL.md body order: one-paragraph purpose, config-file location, "コマンド" table, "結果" (JSON fields table), pointers to `reference/*.md` with explicit "read this when ..." conditions, and a final "してはいけないこと" section (enforced by test) — [/home/user/plugin-market-place/plugins/embedded-debug-kit/skills/cross-build/SKILL.md], [L-design §9]
- How skills reference scripts: no variable substitution at all. The command is written literally as `uv run --project "<このスキルのフォルダ>" "<このスキルのフォルダ>/scripts/cross_build.py" run` ("<this skill's folder>" is a placeholder the model fills from the skill-folder path each CLI supplies). The same line is used on Windows and elsewhere; paths are always double-quoted — [/home/user/plugin-market-place/plugins/embedded-debug-kit/skills/cross-build/SKILL.md], [L-design §3]
- Script rules: first argument is a subcommand (`run`, `check`; `check` creates nothing); `--workdir` selects the working folder; stdout is exactly one JSON object with common keys `ok`, `message`, `problems`, `config`; raw tool output and progress go to stderr unmodified, never to files; JSON is ASCII-only (`ensure_ascii=True`, Japanese as `\uXXXX`) so neither PowerShell nor bash garbles it; exit code 0 = success, 1 = task failure, 2 = config/argument problem — [L-design §3], [L-req REQ-105, REQ-110, REQ-113]
- Output is capped inside the script: `error_lines`/`warning_lines` max 20 lines, `tail` 30 lines, 300 chars per line — [/home/user/plugin-market-place/plugins/embedded-debug-kit/skills/cross-build/SKILL.md]
- Scripts derive the skill name from their own folder (`SKILL_DIR = dirname(dirname(abspath(__file__)))`), so a copied/renamed folder still works; per-skill settings live in `<workdir>/.<skill-name>/config.yaml` with a `*` `.gitignore` written first — [/home/user/plugin-market-place/plugins/embedded-debug-kit/skills/cross-build/scripts/cross_build.py], [L-design §3]
- Scripts are standard-library Python (`requires-python = ">=3.8"`, `dependencies = []`); the one third-party dependency (pyserial 3.5) is vendored under `scripts/vendor/` so it works offline; a minimal YAML reader is duplicated in each skill rather than depending on PyYAML — [/home/user/plugin-market-place/plugins/embedded-debug-kit/skills/cross-build/pyproject.toml], [L-design §3, §4]
- Timeouts: the skill tells the agent that `run` can take up to `timeout_seconds` (default 480 s) + 1 min and to raise the command tool's wait time or run in background; the script's default was chosen to fit "Claude Code's 10 minute maximum" — [/home/user/plugin-market-place/plugins/embedded-debug-kit/skills/cross-build/SKILL.md], [cross_build.py comment]
- Each stage-1 skill must be self-contained: copying the folder alone must work with no other skill or plugin (REQ-108); enforced by `tests/independence` copying a lone skill folder and running its tests — [L-req], [L-design §9]
- Required runtime listed for users: Copilot CLI >= 1.0.107 or Claude Code, uv, Git, Windows or Linux PC — [/home/user/plugin-market-place/plugins/embedded-debug-kit/README.md]

Per-vendor differences recorded locally
- Agents: Claude file `agents/<n>.md` with `tools: Read, Edit, Write, Grep, Glob, Bash, PowerShell, Skill, AskUserQuestion`, `model: inherit`, `color`; Copilot file `agents/<n>.agent.md` with `tools: ["read","edit","search","execute","skill","ask_user"]`, no model. `skills:` list in frontmatter works in both. Bodies are identical and a test enforces that; bodies never name tools so they can be shared — [L-design §5, §6]
- Invocation in both CLIs: agent `--agent embedded-debug-kit:<name>`; user-invoked skill `/embedded-debug-kit:<skill>`. In Copilot CLI `/<skill>` without the plugin prefix gives "Unknown command" — [L-design §6], [L-meas M6]
- Hooks: Claude format `{"hooks": {"PreToolUse": [{"matcher": ".*", "hooks": [{"type":"command","command":"bash \"${CLAUDE_PLUGIN_ROOT}/...\" PreToolUse","timeout":10,"onFailure":"continue"}]}]}}`; Copilot format `{"version":1,"hooks":{"PreToolUse":[{"type":"command","bash":"bash \"$PLUGIN_ROOT/...\" PreToolUse || true","powershell":"...","timeoutSec":10}]}}` — [/home/user/plugin-market-place/plugins/embedded-debug-kit/com.anthropic.claude-code/hooks/hooks.json], [/home/user/plugin-market-place/plugins/embedded-debug-kit/com.github.copilot/hooks/hooks.json]
- Local measurements for Copilot hooks: registering events in PascalCase yields snake_case input like Claude Code; a PreToolUse hook that exits non-zero denies the tool call (so commands end in `|| true` / `exit 0`); `${PLUGIN_ROOT}` in the field is textually substituted before the shell sees it, so the repo reads the env var `$PLUGIN_ROOT` / `$env:PLUGIN_ROOT` instead; env vars passed to hooks include `PLUGIN_ROOT`, `COPILOT_PLUGIN_ROOT`, `CLAUDE_PLUGIN_ROOT`, `COPILOT_PROJECT_DIR`, `CLAUDE_PROJECT_DIR`, `COPILOT_CLI=1`; `bash` field runs as `/bin/bash --norc --noprofile -c`, `powershell` field runs under `pwsh` if present else `powershell.exe`, with `-NoProfile -NoLogo` — [L-meas M8.2, M8.3]
- Windows-specific hook decisions: `.ps1` is not executed as a file but read and run as a script block (works under the default Restricted execution policy); `$input` is avoided in PowerShell because it re-encodes stdin; `*.sh` forced to LF; Claude PreToolUse hooks get `"onFailure": "continue"` because on Windows without Git Bash the hook runs under PowerShell and may fail (the option exists from Claude Code 2.1.295) — [L-design §8.3], [L-meas M8.1]
- `disable-model-invocation: true` on a skill is honoured by both CLIs (local measurement) but makes skill-creator's `quick_validate` fail because it only accepts base Agent Skills fields — [L-meas M4]

Documents (constitution / requirements / design)
- Constitution (`docs/constitution.md`): header with version and lineage; chapters and numbered articles (総則: purpose, structure, glossary table; 共通条項: Art.5 compliance with Agent Plugins 1.0.0 + official Claude Code + official Copilot CLI plugin specs, Agent Plugins wins on conflict, decisions must be based on latest official info with version/date recorded; Art.6 four artifact kinds with precedence constitution > spec > design > implementation and traceability; Art.7 development order; Art.8 SWEBOK; Art.9 clarity; Art.10 KISS); plugin-specific chapter (multi-agent structure, dashboard, PDS cycle, self-improvement via user-approved Issues, Art.25 component independence, Art.26 four stages); appendix change-history table — [L-const]
- Requirements (`docs/specs/requirements.md`): header `- バージョン：0.1.0` and link to the constitution version; sections 1 purpose, 2 glossary table, then one section per stage; every requirement is a bullet `- REQ-NNN：...` with the hundreds digit = stage (REQ-0xx common, 1xx skills, 2xx worker agent, 3xx orchestrator/verifier, 4xx dashboard). Relevant common ones: REQ-004 works in both CLIs with the same skills; REQ-005 user PC is Windows, Linux also works; REQ-007 plain Japanese, prohibitions collected in a final section; REQ-109 scripts run via uv with deps in the skill's `pyproject.toml`; REQ-110 output not garbled from PowerShell or bash, one fixed-shape JSON — [L-req]
- Design (`docs/design/design.md`): header version + link to spec; "decisions and reasons only", with measured CLI behaviour split into `measurements.md` (sections M2..M9 with tested versions/dates and a final "not yet verified" list); final section is a traceability table REQ -> design section -> implementation -> verification — [L-design], [L-meas]
- Version syncing rule enforced by `tests/docs/test_docs.py`: the two manifests, the `- バージョン：` line in spec and design, both marketplace JSON entries, and the root README row must all carry the same version; every `REQ-NNN` referenced in design or any `.py` must exist in the spec; every spec requirement must appear in the design traceability table — [/home/user/plugin-market-place/plugins/embedded-debug-kit/tests/docs/test_docs.py]

Tests / evals / CI
- Test kinds: per-skill unit tests in `skills/<name>/tests/` (fake build, test FTP server, simulated serial device), plugin `tests/independence/`, `tests/docs/`, `tests/e2e/run_e2e.py` (uses `claude -p` with a simulated device; costs money; Linux only; not in CI), and `claude plugin eval` cases — [L-design §9]
- Commands: `python3 -m unittest discover -s tests/independence -v`, `python3 -m unittest discover -s tests/docs -v`, `claude plugin validate .`; per skill `python3 -m unittest discover -s tests` — [L-design §9]
- Eval case format in use: `evals/<case>/prompt.md` with frontmatter `runs: 2`, `max_turns: 6`, `allowed_tools: [Read, Glob, Grep, Skill]` and a natural-language request; grader `graders/<skill>-fired.md` with `type: tool_used`, `tool: Skill`, `input_match: '"skill"\s*:\s*"(?:[\w-]+:)?cross-build"'`, `min: 1`; negative cases at plugin root `evals/unrelated-request/` use `min: 0`, `max: 0` — [/home/user/plugin-market-place/plugins/embedded-debug-kit/skills/cross-build/evals/build-request/], [/home/user/plugin-market-place/plugins/embedded-debug-kit/evals/unrelated-request/]
- CI workflow per plugin (`.github/workflows/<plugin>.yml`): triggers on `plugins/<plugin>/**` paths; `permissions: contents: read`; matrix `os: [windows-latest, ubuntu-24.04]` x `python: ['3.8','3.12','3.x']` for skills; steps `actions/checkout@v5`, `actions/setup-python@v6`, `astral-sh/setup-uv@v6`; installs each skill's `tests/requirements.txt`; loops over skill folders in `pwsh` so adding a skill needs no workflow edit; second job runs independence and docs tests. E2E and `claude plugin eval` are excluded because they cost model usage. No macOS runner is used — [/home/user/plugin-market-place/.github/workflows/embedded-debug-kit.yml]
- coverity-triage-kit CI additionally sets up Node 22 and installs an external CLI per OS (`apt-get install subversion` on Linux; `choco install sliksvn` + append its bin dir to `$env:GITHUB_PATH` on Windows) — a direct precedent for installing tshark in CI — [/home/user/plugin-market-place/.github/workflows/coverity-triage-kit.yml]
- Locally listed validators: `claude plugin validate`, plugin-dev's plugin-validator / skill-reviewer agents and scripts, skill-creator's validation script — [L-design §9]

### Inferences
- A new pcap plugin that follows the house style would have: root Agent Plugins `plugin.json`; `.claude-plugin/plugin.json` (needed only for metadata unless agents/hooks are added, since Claude Code auto-scans `skills/`); `skills/<skill>/{SKILL.md,scripts/,reference/,tests/,evals/,pyproject.toml,uv.lock}`; `docs/constitution.md`, `docs/specs/requirements.md`, `docs/design/{design,measurements}.md`, `docs/guide/`; `tests/{independence,docs}`; `.gitattributes`; entries in both marketplace files and the README table; a `.github/workflows/<plugin>.yml`.
- If the plugin has only skills (no agents/hooks), the vendor folders `com.anthropic.claude-code/` and `com.github.copilot/` are unnecessary.
- The repo's "placeholder + double-quoted path" script reference is deliberately vendor-neutral; it trades a Claude-only convenience (`${CLAUDE_SKILL_DIR}`) for one SKILL.md that is byte-identical on both CLIs (REQ-004).

### Gaps
- The local "not yet verified" list still applies: Copilot CLI on real Windows running the `powershell` hook field, and Copilot CLI end-to-end runs after the hook refactor, were never exercised ([L-meas], last section).
- macOS is not a stated target of the existing plugin (README says Windows or Linux) and has no CI coverage; a pcap plugin that claims macOS needs its own verification.
- The local plugin-dev reference (installed under /root/.claude/plugins/synced/.../cdcf6ad2-.../skills/) still teaches `${CLAUDE_PLUGIN_ROOT}` only and third-person "This skill should be used when..." descriptions with 1,500-2,000-word bodies; it does not mention `${CLAUDE_SKILL_DIR}`, `claude plugin eval`, or Copilot. Treat it as older guidance than the live docs.

---

## 2. Claude Code: plugin layout, manifest, marketplace, skills, script references, permissions, Windows

### Takeaway
As of December 2026 a Claude Code plugin is a directory whose optional manifest lives at `.claude-plugin/plugin.json`; `skills/` is auto-scanned and plugin skills are namespaced `/plugin:skill`. The documented way to reference a bundled script is `${CLAUDE_SKILL_DIR}` (or `${CLAUDE_PLUGIN_ROOT}`) written in the SKILL.md body — these are substituted inline at load time and are NOT environment variables in the Bash tool — and `allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/x" *)` pre-approves exactly that script for the turn.

### Cited Findings

Manifest and layout
- Manifest is optional and lives at `.claude-plugin/plugin.json`; everything else sits at the plugin root. `name` is the only required key; unknown top-level keys are stripped with a validate warning; `$schema` is ignored at load time — [CC-manifest](https://code.claude.com/docs/en/plugins-reference)
- Default locations: `skills/` (one `<name>/SKILL.md` each), `commands/` ("Prefer `skills/` for new plugins"), `agents/`, `hooks/hooks.json`, `.mcp.json`, `.lsp.json`, `output-styles/`, `workflows/`, `themes/`, `monitors/monitors.json`, `bin/` (files are on the Bash tool's PATH while the plugin is enabled; claude.ai and Cowork refuse plugins that have `bin/`) — [CC-manifest](https://code.claude.com/docs/en/plugins-reference)
- Component keys combine differently with defaults: `skills` adds to the default `skills/` scan; `commands`, `agents`, `outputStyles`, `workflows` replace their default folder; `hooks`, `mcpServers`, `lspServers` merge with the default file. `agents` accepts only `.md` files, not directories. All paths must start with `./` and stay inside the plugin root — [CC-manifest](https://code.claude.com/docs/en/plugins-reference)
- Plugin `name` rules: no spaces, `@`, `:`, path separators; kebab-case recommended; names starting with `claude-`, `anthropic-`, `cc-plugin-` etc. are reserved errors — [CC-manifest](https://code.claude.com/docs/en/plugins-reference)
- `engines: {"claude-code": ">=x"}` needs v2.1.323+, and versions v2.0.15-v2.1.75 reject a manifest containing it — [CC-manifest](https://code.claude.com/docs/en/plugins-reference)
- A `CLAUDE.md` at the plugin root is not loaded; put instructions in a skill — [CC-manifest](https://code.claude.com/docs/en/plugins-reference)
- `claude plugin validate <dir>` is "the authoritative check"; `--strict` turns warnings (unknown field, non-kebab name, missing version/description/author) into failures for CI — [CC-manifest](https://code.claude.com/docs/en/plugins-reference)

Marketplace
- File at `.claude-plugin/marketplace.json`; required `name`, `owner` (`name` required), `plugins`; `metadata.description`/`metadata.version`/`metadata.pluginRoot` accepted. Entry requires `name` and `source`; relative sources must start with `./` and resolve from the marketplace root — [CC-market](https://code.claude.com/docs/en/plugins/marketplace-reference)
- When both the entry and `plugin.json` set `version`, `plugin.json` wins and `claude plugin validate` warns (and warns with "Entry declares version x but plugin.json says y" on mismatch) — [CC-market](https://code.claude.com/docs/en/plugins/marketplace-reference)

Install location, versions, updates
- Marketplace plugins are copied to `~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/`; `${CLAUDE_PLUGIN_ROOT}` points there and changes with every version; files outside the plugin directory are not copied. `--plugin-dir` and local-path marketplaces load in place — [CC-loading](https://code.claude.com/docs/en/plugins/loading)
- Version resolution order: manifest `version`, then marketplace entry `version`, else the git commit SHA (12 chars). "a manifest that pins `"version": "1.0.0"` keeps every user on the cached copy until its author changes the string, however many commits they push" — [CC-loading](https://code.claude.com/docs/en/plugins/loading)
- Auto-update is on by default only for Anthropic's official marketplaces; off for every other marketplace unless the user toggles it. Old version directories are removed 14 days after being orphaned — [CC-loading](https://code.claude.com/docs/en/plugins/loading)
- Persistent state belongs in `${CLAUDE_PLUGIN_DATA}` (`~/.claude/plugins/data/<id>/`), which survives updates — [CC-manifest](https://code.claude.com/docs/en/plugins-reference)

Skills: discovery, frontmatter, limits
- Plugin skills load from `<plugin>/skills/<skill-name>/SKILL.md` and are invoked as `/plugin-name:skill-name`; personal `~/.claude/skills/`, project `.claude/skills/`; custom commands have been merged into skills — [CC-skills](https://code.claude.com/docs/en/skills)
- Frontmatter fields currently documented (all optional; `description` recommended): `name`, `description`, `when_to_use`, `argument-hint`, `arguments`, `disable-model-invocation`, `user-invocable`, `allowed-tools`, `disallowed-tools`, `model`, `effort`, `context` (`fork`), `agent`, `background`, `hooks`, `paths`, `shell` (`bash`|`powershell`), `metadata`, `license`, `compatibility` (<= 500 chars, accepted but not acted on). Unrecognized fields are ignored without error — [CC-skills](https://code.claude.com/docs/en/skills)
- The combined `description` + `when_to_use` text is truncated at 1,536 characters in the skill listing; "Keep `SKILL.md` under 500 lines" — [CC-skills](https://code.claude.com/docs/en/skills)
- Outside Claude Code (claude.ai uploads, Skills API, `package_skill.py`) only `name`, `description`, `license`, `compatibility`, `metadata`, `allowed-tools` are allowed; any other key is a hard error — [CC-skills](https://code.claude.com/docs/en/skills)
- Substitutions in skill content: `$ARGUMENTS`, `$ARGUMENTS[N]`, `$N`, `$name`, `${CLAUDE_SESSION_ID}`, `${CLAUDE_EFFORT}`, `${CLAUDE_SKILL_DIR}` ("The directory containing the skill's `SKILL.md` file"; for plugin skills the skill's subdirectory, not the plugin root), `${CLAUDE_PROJECT_DIR}`, `${CLAUDE_PLUGIN_ROOT}` and `${CLAUDE_PLUGIN_DATA}` (plugin skills only). A literal `$` before a digit must be escaped as `\$1.00` — [CC-skills](https://code.claude.com/docs/en/skills)
- "The variables aren't present in the environment of commands Claude runs through the Bash tool ... write the `${...}` reference in the Markdown body instead, and Claude Code substitutes the path inline when it loads the content" — [CC-manifest](https://code.claude.com/docs/en/plugins-reference)
- On Windows most substituted paths use forward slashes (`C:/Users/you/...`) — [CC-manifest](https://code.claude.com/docs/en/plugins-reference)
- Documented script pattern: frontmatter `allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/render.sh" *)` and body ``Run `"${CLAUDE_SKILL_DIR}/scripts/render.sh" <csv-file>` `` — [CC-skills](https://code.claude.com/docs/en/skills)
- `allowed-tools` semantics: pre-approves listed tools once the skill is invoked; the grant clears when the user sends a message after the invoking turn; unlisted tools still follow normal permission settings; in auto mode the classifier can still block a listed Bash/PowerShell command; ignored for project/personal skills under `allowManagedPermissionRulesOnly` — [CC-skills](https://code.claude.com/docs/en/skills)
- Dynamic injection (`` !`cmd` `` and ```` ```! ```` blocks) runs before Claude sees the skill; a failed command aborts the invocation; `shell: bash` on Windows without Git Bash fails with "requires bash ... but Git Bash was not found"; can be disabled by `disableSkillShellExecution` — [CC-skills](https://code.claude.com/docs/en/skills)

Permissions for Bash
- Rule order is deny, then ask, then allow. `Bash(cmd *)` matches the command text Claude writes; text before the first `*` is matched as written; `:*` is the legacy trailing-wildcard form — [CC-perm](https://code.claude.com/docs/en/permissions)
- Compound commands are split on `&&`, `||`, `;`, `|`, `|&`, `&`, newlines and every subcommand must be allowed. A fixed set of wrappers (`timeout`, `time`, `nice`, `nohup`, `stdbuf`, `command`, `builtin`, `noglob`) is stripped before matching; environment runners such as `npx`, `docker exec`, `devbox run`, `mise exec` are not, so a rule like `Bash(devbox run *)` allows anything after it — write the runner plus the inner command — [CC-perm](https://code.claude.com/docs/en/permissions)
- "Bash permission patterns that try to constrain command arguments are fragile"; rules are not a security boundary — [CC-perm](https://code.claude.com/docs/en/permissions)
- PowerShell has separate rules of the same shape (`PowerShell(Get-ChildItem *)`); a `Bash` rule does not cover the PowerShell tool — [CC-perm](https://code.claude.com/docs/en/permissions), [CC-tools](https://code.claude.com/docs/en/tools-reference)

Bash tool limits
- Default command timeout two minutes (`BASH_DEFAULT_TIMEOUT_MS`), ceiling ten minutes (`BASH_MAX_TIMEOUT_MS`); Claude passes a `timeout` per call. A foreground command that hits its timeout is moved to the background instead of being killed (unless disabled); background commands get 30 minutes by default, up to 2 hours — [CC-tools](https://code.claude.com/docs/en/tools-reference)
- Output: a successful result is inline "up to roughly 30,000 characters by default. Past that, the path of a file saved to the session directory ... plus a preview of up to 2,000 characters"; a failing command is inline up to roughly 10,000 characters, beyond that a head-and-tail excerpt with no file path. `BASH_MAX_OUTPUT_LENGTH` default 30,000, hard ceiling 150,000; `bashOutputMaxChars` setting up to 128,000 (v2.1.261+) — [CC-tools](https://code.claude.com/docs/en/tools-reference)
- `cd` persists only from a foreground command that exits 0 and ends inside the project/additional directories; subagents never carry cwd; env vars do not persist between Bash calls unless `CLAUDE_ENV_FILE` is used — [CC-tools](https://code.claude.com/docs/en/tools-reference)

Windows and sandbox
- Native Windows: Git for Windows is optional. "Without Git for Windows, Claude Code runs shell commands via the PowerShell tool"; with it, Bash tool uses Git Bash (`CLAUDE_CODE_GIT_BASH_PATH` to point at it) and the PowerShell tool is also on by default for claude.ai/Console accounts — [CC-setup](https://code.claude.com/docs/en/setup), [CC-tools](https://code.claude.com/docs/en/tools-reference)
- PowerShell tool auto-detects `pwsh.exe` (7+) and falls back to `powershell.exe` 5.1; it is spawned with `-ExecutionPolicy Bypass` at process scope (Group Policy still applies); when enabled "Claude treats PowerShell as the primary shell"; same timeout rules as Bash — [CC-tools](https://code.claude.com/docs/en/tools-reference)
- OS-level sandboxing is "Not supported" on native Windows (supported on WSL 2, macOS, Linux) — [CC-setup](https://code.claude.com/docs/en/setup)
- Hooks on Windows: PowerShell is "the default shell on Windows when Git Bash isn't installed"; a hook can set `"shell": "powershell"`; exec-form hooks (`args`) avoid quoting — [CC-manifest](https://code.claude.com/docs/en/plugins-reference), [CC-tools](https://code.claude.com/docs/en/tools-reference)

Runtime shipped with Claude Code
- Native installer is the recommended install; the npm package requires Node.js 22+ only to install and "downloads a native binary that doesn't use your Node.js at runtime ... The installed `claude` binary does not itself invoke Node" — [CC-setup](https://code.claude.com/docs/en/setup)
- System requirements list no Node.js and no Python; only OS, 4 GB RAM, network, and a shell (Bash, Zsh, PowerShell, or CMD); ripgrep is bundled; Git optional — [CC-setup](https://code.claude.com/docs/en/setup)

### Inferences
- Because the local `.claude-plugin/plugin.json` and the Claude marketplace entry both set `version`, `claude plugin validate` on the marketplace should emit the documented "plugin.json takes precedence" warning; `--strict` in CI would therefore fail unless the entry version is dropped. This conflicts with the repo rule (and test) that all four places carry the version. Record both; the repo convention currently wins locally.
- Pinning `version` in the manifest (repo convention) means Claude Code users receive no update until the version string is bumped, and third-party marketplaces do not auto-update by default — a release checklist item.
- A skill that invokes `uv run --project "<dir>" "<dir>/scripts/x.py"` cannot be narrowly pre-approved by path the way the documented `Bash("${CLAUDE_SKILL_DIR}/scripts/x" *)` example can, because the command starts with `uv run` (an environment runner that is not stripped). The exact rule would need to embed the full `uv run --project "<abs path>" "<abs path>/scripts/x.py" *` prefix, which only works if the SKILL.md uses `${CLAUDE_SKILL_DIR}` so the text is deterministic.
- On Windows the same SKILL.md command line may be executed by Git Bash or by PowerShell depending on the user's install, so command lines in a skill should avoid shell-specific syntax (heredocs, `$VAR`, `&&` on PowerShell 5.1) and use double-quoted paths only.
- Output over ~30,000 characters is not lost in Claude Code (it is spilled to a file with a 2,000-character preview), but a failing command is cut to ~10,000 characters with no file — so error paths should be the most compact.

### Gaps
- `"onFailure": "continue"` on Claude Code hooks is used locally and attributed to v2.1.295+, but I did not fetch the hooks reference page to confirm the field in official docs (unverified against docs; local measurement only).
- No explicit maximum length for a skill `name` is stated on the Claude Code skills page (the 64-character limit comes from the Agent Skills spec).
- I did not fetch the dedicated sandboxing page; the only sandbox facts recorded are from the setup, permissions, and evals pages.
- The CC-skills page was truncated at 100,000 of 112,188 characters; the tail ("Evaluate and iterate on a skill" onward) was not read.

---

## 3. GitHub Copilot CLI: plugin system, skills, script location, tool approval, Windows

### Takeaway
Copilot CLI (1.0.121 on 2026-12-04) natively supports the Agent Plugins format: a root `plugin.json` whose `$schema` is exactly the agent-plugins.org 1.0.0 or 1.1.0 URL switches it into "Agent Plugins semantics" (skills from `skills/`, MCP from `mcp.json`, everything Copilot-specific from `com.github.copilot/`), and otherwise it falls back to a legacy manifest lookup that also accepts `.claude-plugin/plugin.json`. Its skills follow the open Agent Skills format; official docs describe only four frontmatter fields and give no variable for the skill directory — the model is told to run scripts "from this skill's base directory".

### Cited Findings

Plugin commands and install locations
- Commands: `copilot plugin install SPEC` (alias `add`), `uninstall`, `list [--json]`, `update NAME|--all`, `enable`, `disable`, `marketplace add|list|browse|update|remove`. Install specs: `plugin@marketplace`, `OWNER/REPO`, `OWNER/REPO:PATH/TO/PLUGIN`, git URL, local path. Marketplace add accepts `owner/repo`, `owner/repo#ref`, URL, local path — [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)
- Installed to `~/.copilot/installed-plugins/MARKETPLACE/PLUGIN-NAME` (marketplace) or `~/.copilot/installed-plugins/_direct/SOURCE-ID/` (direct); marketplace cache `~/.cache/copilot/marketplaces/` (Linux), `~/Library/Caches/copilot/marketplaces/` (macOS); `COPILOT_HOME` and `COPILOT_CACHE_HOME` override. No Windows path is given in the docs — [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)
- `copilot --plugin-dir <dir>` loads a local plugin for a session (local measurement; also appears in changelog entries) — [L-meas M6], [GH-changelog](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md)

Manifest lookup and schema
- "Agent Plugins: `plugin.json` at the plugin root. It takes precedence over `.plugin/plugin.json` and `.claude-plugin/plugin.json`." Legacy lookup order: `.plugin/plugin.json`, `plugin.json`, `.github/plugin/plugin.json`, `.claude-plugin/plugin.json` — [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)
- Format detection: a manifest with an exact Agent Plugins `$schema` value (v1.0.0 or v1.1.0) uses Agent Plugins semantics; anything else is legacy; an unsupported Agent Plugins version is rejected and the plugin contributes nothing — [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)
- Agent Plugins manifest fields accepted: `$schema` (required), `name` (required; 1-64 chars, lowercase ASCII letters, digits, hyphens, periods; no `--` or `..`), `version`, `description`, `author`, `homepage`, `repository`, `license`, `keywords`, `extensions`. Component path fields (`agents`, `skills`, `hooks`, `mcpServers`, `lspServers`) are not allowed; unknown top-level fields are reported and ignored — [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)
- Legacy manifest: `name` kebab-case max 64, `description` max 1024, plus component path fields `agents` (default `agents/`), `skills` (default `skills/`), `commands`, `hooks` (default files `hooks.json`, `hooks/hooks.json`), `extensions`, `mcpServers` (default `.mcp.json`, `.github/mcp.json`), `lspServers` — [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)
- In Agent Plugins mode: skills are the immediate subdirectories of `skills/` containing `SKILL.md` (no root `SKILL.md` fallback); MCP is `mcp.json` at root; Copilot-specific components live in `com.github.copilot/agents/`, `com.github.copilot/commands/`, `com.github.copilot/rules/`, `com.github.copilot/hooks/hooks.json`, `com.github.copilot/lsp.json` — [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)
- Marketplace file: documented location `.github/plugin/marketplace.json`; lookup order `marketplace.json`, `.plugin/marketplace.json`, `.github/plugin/marketplace.json`, `.claude-plugin/marketplace.json`. Required `name`, `owner`, `plugins`; entry requires `name`, `source` (relative path, leading `./` optional, or `{source:"github", repo, ref?, sha?, path?}` or URL); `strict` default true — [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)
- Claude Code compatibility explicitly documented: `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json` are recognized; agents/skills/commands load from `.claude/agents/`, `.claude/skills/`, `.claude/commands/`; `${CLAUDE_PLUGIN_ROOT}` and `${CLAUDE_PLUGIN_DATA}` are aliases — [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)

Environment variables / expansion
- For Agent Plugins stdio MCP servers `PLUGIN_ROOT` and `PLUGIN_DATA` are set in the subprocess environment, and `${PLUGIN_ROOT}`, `${PLUGIN_DATA}`, `${CLAUDE_PLUGIN_DATA}`, `${COPILOT_PLUGIN_DATA}` expand in `args`, `env` values and `cwd` — [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)
- In a plugin-shipped agent's `mcp-servers` frontmatter, `${PLUGIN_ROOT}` (aliases `${CLAUDE_PLUGIN_ROOT}`, `${COPILOT_PLUGIN_ROOT}`) expands to the plugin root — [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)
- 1.0.115 (2026-11-23): "Plugin language servers and plugin hooks work when their paths use `${COPILOT_PLUGIN_ROOT}`"; 1.0.118 (2026-12-01): "Command hooks can find scripts next to their hook file through `COPILOT_HOOK_DIR`" — [GH-changelog](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md)
- No official statement was found that any `${...}` variable is substituted inside a SKILL.md body, and VS Code's skills reference lists no `${...}` variable for the skill directory — [GH-skills-cli](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills), [VSC-skills](https://code.visualstudio.com/docs/agents/reference/agent-skills-reference)

Skills
- Agent skills are "folders that can contain instructions, scripts, and resources"; the Agent Skills specification is described as an open standard (link to github.com/agentskills/agentskills) "used by a range of different AI systems"; supported in Copilot CLI, the Copilot app, cloud agent/code review, and agent mode in VS Code, Visual Studio, JetBrains — [GH-skills-about](https://docs.github.com/en/copilot/concepts/agents/about-agent-skills)
- Skill locations: project `.github/skills`, `.claude/skills`, `.agents/skills`; personal `~/.copilot/skills`, `~/.agents/skills` — [GH-skills-cli](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills)
- Load order (first found wins): project `.github/skills`, `.agents/skills`, `.claude/skills`, parents, `~/.copilot/skills`, `~/.agents/skills`, plugin `skills/` dirs, `COPILOT_SKILLS_DIRS`. Skills are deduplicated by the `name` field, so a project or personal skill with the same name silently hides the plugin's — [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)
- CLI doc frontmatter table: `name` (required), `description` (required), `license` (optional), `allowed-tools` (optional; example `allowed-tools: shell`). The page does not mention `user-invocable`, `disable-model-invocation`, or `argument-hint` — [GH-skills-cli](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills)
- VS Code's reference (shared Copilot skill implementation) adds `argument-hint`, `user-invocable` (default true), `disable-model-invocation` (default false), `context` (experimental, `fork`); `name` max 64 chars, lowercase letters/digits/hyphens, "Must match the parent directory name ... If the name does not match, the skill is not loaded"; `description` max 1024 — [VSC-skills](https://code.visualstudio.com/docs/agents/reference/agent-skills-reference)
- Plugin skills are prefixed with the plugin name (`/my-plugin:test-runner`); a namespace prefix inside `name` (`myorg:skill`) "causes the skill to silently fail to load" — [VSC-skills](https://code.visualstudio.com/docs/agents/reference/agent-skills-reference); consistent with local measurement that `/skill` without prefix is "Unknown command" in Copilot CLI — [L-meas M6]
- How scripts are used: "When a skill is invoked, Copilot discovers all files in the skill's directory and makes them available"; SKILL.md can tell Copilot to run a script "from this skill's base directory"; the SKILL.md content is injected into context when chosen — [GH-skills-cli](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills)
- `allowed-tools` warning: only pre-approve `shell`/`bash` if you have reviewed the skill and scripts; it removes the confirmation for terminal commands. If a tool isn't listed, Copilot prompts, except that in Copilot CLI existing permission settings/approvals can already allow it — [GH-skills-cli](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills)
- Skill management: `/skills list|get NAME|add DIR|reload|remove`, `copilot skill list|add|remove|enable|disable`, `gh skill` for search/install/publish. Plugin skills cannot be removed individually — [GH-skills-cli](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills)
- Local measurement: `disable-model-invocation: true` on a skill works in Copilot CLI 1.0.108 — [L-meas M4]

Tool approval
- Flags: `--allow-all` / `--yolo` (= `--allow-all-tools --allow-all-paths --allow-all-urls`), `--allow-all-tools`, `--allow-all-paths`, `--allow-all-urls`, `--allow-tool=TOOL ...`, `--deny-tool=TOOL ...`, `--available-tools`, `--excluded-tools`, `--allow-url`, `--deny-url` (takes precedence over `--allow-url`), `--add-dir` — [GH-prog-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference)
- Tool kinds for `--allow-tool`: `shell`, `write`, `read`, `url`, `memory`, and MCP-SERVER. Patterns: `shell(git:*)` (all git subcommands), `shell(npm test)` (exact command), `write(README.md)`, `url(github.com)`, `github(create_issue)`. "Wildcards are only supported for `shell` to match all subcommands of a specified tool, and for `url` ..." — [GH-prog-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference)
- Slash commands: `/permissions [default|assisted|allow-all|show]`, `/permissions reset`, `/allow-all`, `/yolo` — [GH-cmd-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference)
- `COPILOT_ALLOW_ALL=true` gives full permissions — [GH-prog-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference)

Hooks and agents (for completeness)
- Hook file format `{ "version": 1, "hooks": { "preToolUse": [ { "type": "command", "bash": "...", "powershell": "...", "timeoutSec": 30 } ] } }`; fields include `command` (cross-platform fallback), `exec`/`args`, `cwd`, `env`, `matcher`; events `sessionStart`, `sessionEnd`, `userPromptSubmitted`, `preToolUse`, `postToolUse`, `postToolUseFailure`, `agentStop`, `subagentStart`, `subagentStop`, `errorOccurred`, `preCompact`, `permissionRequest`, `notification`; PascalCase names are accepted with snake_case input and Claude tool names/matcher semantics — [GH-hooks](https://docs.github.com/en/copilot/reference/hooks-configuration)
- `preToolUse` is fail-closed on non-zero exit (denies), exit 2 denies even if stdout says allow; timeouts are fail-open; default `timeoutSec` 30 — [GH-hooks](https://docs.github.com/en/copilot/reference/hooks-configuration)
- Custom agent load order puts plugin `agents/` after user/project agents; agent ID comes from the filename (`reviewer.agent.md` -> `reviewer`) — [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)

Install / runtime / Windows
- Install methods: npm `@github/copilot` (requires Node.js 22+), WinGet `GitHub.Copilot`, Homebrew cask `copilot-cli`, install script `curl -fsSL https://gh.io/copilot-install | bash`, standalone executables from the releases page. Node.js is listed as required only for the npm method — [GH-install](https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/install-copilot-cli)
- Windows needs PowerShell; "Copilot CLI can also use Windows PowerShell 5.1" — [GH-install](https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/install-copilot-cli)
- Local measurement: the `execute` tool runs PowerShell on Windows and bash elsewhere — [L-meas M6]
- Recent Windows-relevant changelog items: 1.0.119 (2026-12-02) "On Windows, pnpm 12 installs and `uv tool` commands work in the sandbox"; 1.0.120 (2026-12-03) sandboxed pip on Windows reads machine-wide `pip.ini`; 1.0.116 (2026-11-25) "PowerShell parameters with digits honor allow rules again" — [GH-changelog](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md)

Auto-update / versioning
- Only first-party `awesome-copilot` plugins auto-update at session start; self-added marketplaces can opt in with `autoUpdate: true` on their `extraKnownMarketplaces` entry in user or managed settings only — [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)
- 1.0.121 (2026-12-04): "Unchanged marketplace plugins no longer reinstall at every startup when the manifest and catalog list different versions"; 1.0.119: plugin updates report which plugins changed without reinstalling unchanged ones — [GH-changelog](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md)

### Inferences
- Because the docs disallow component path fields in an Agent Plugins manifest and define fixed locations, the local layout (root `plugin.json` + `skills/` + `com.github.copilot/...`) is exactly the documented Agent Plugins mode; the legacy `hooks.json`/`agents/` locations described on the hooks page do not apply to such a plugin.
- The Copilot CLI skills how-to under-documents frontmatter relative to VS Code's reference and the local measurement; `disable-model-invocation` and `user-invocable` are very likely honoured by Copilot CLI but the only direct evidence for the CLI is the local M4 measurement.
- `allowed-tools` cannot be shared verbatim across the two CLIs: Claude Code expects its own tool/rule syntax (`Bash(...)`), Copilot documents `shell`. A dual-use skill should either omit `allowed-tools` (repo convention) or accept that the value is meaningful on only one side.
- Copilot dedupes skills by `name` across all sources (first found wins), so generic skill names in a plugin can be silently shadowed by a user's personal skill — supports the repo rule REQ-008 (collision-resistant names).

### Gaps
- No official Copilot CLI documentation was found for: a shell-command timeout, an output-truncation threshold, or large-output spill-to-file behaviour. The huge CLI command reference page (483k chars) was only partly read (first ~200k chars); the options/tool/hook/skill reference tables in the remainder were not reached. Unverified.
- No official statement of how the skill's base directory path is communicated to the model (docs say only "this skill's base directory"); the local measurement M2 says the skill description shown to the model includes the folder location in both CLIs.
- Whether WinGet/Homebrew/standalone Copilot CLI builds bundle a Node runtime is "not stated" on the install page; do not assume `node` is on PATH for skill scripts.
- Whether `--deny-tool` beats `--allow-tool` is not stated on the programmatic reference page (only `--deny-url` > `--allow-url` is).
- No Windows install/cache path for plugins is documented.
- Changelog entries older than 1.0.112 were not read (file is 631k chars); the versions that introduced Agent Plugins `$schema` support and skill frontmatter fields were not located.

---

## 4. The cross-vendor standards: Agent Plugins (agent-plugins.org) and Agent Skills (agentskills.io)

### Takeaway
Agent Plugins 1.0.0 is a published, deliberately small standard: a required root `plugin.json` (closed schema, `$schema` pinned to the 1.0.0 URL), skills in `skills/`, MCP servers in `mcp.json`, and reverse-domain "extension" namespaces/directories for anything client-specific; hooks, agents, commands, rules and LSP are explicitly outside v1 (portable hooks are a 1.1.0 working draft). Agent Skills is the SKILL.md format both CLIs consume: `name` (<= 64, lowercase/hyphen, equals directory name) and `description` (<= 1024) required, optional `license`, `compatibility` (<= 500), `metadata`, experimental `allowed-tools`.

### Cited Findings

Agent Plugins
- "an open, vendor-neutral standard for packaging reusable components into portable plugins"; 1.0.0 defines a shared format for Agent Skills and MCP servers; distribution, installation, permissions and UX stay with each client — [AP-site](https://agent-plugins.org/)
- Governance: initial Technical Steering Committee includes Core Maintainers from Amazon, Cursor, Microsoft, OpenAI, and Vercel; spec repo github.com/agentplugins/agent-plugins-spec — [AP-site](https://agent-plugins.org/)
- Repo state: 1.0.0 is "the current published release"; 1.1.0 is "a working draft that adds portable hooks"; ~125 commits, ~1.5k stars; contains `spec/1.0.0.md`, `spec/1.1.0.md`, `schemas/1.0.0`, `schemas/1.1.0`, `GOVERNANCE.md`, `FUTURE_CONSIDERATIONS.md` — [AP-repo](https://github.com/agentplugins/agent-plugins-spec)
- Spec 1.0.0: status "Published"; `plugin.json` required at plugin root; closed schema with fields `$schema`, `name`, `version`, `description`, `author`, `homepage`, `repository`, `license`, `keywords`, `extensions`; `$schema` must be `https://agent-plugins.org/schemas/1.0.0/plugin.schema.json` and clients "MUST NOT retrieve a schema while loading a plugin"; unknown fields are reported and ignored — [AP-spec](https://raw.githubusercontent.com/agentplugins/agent-plugins-spec/main/spec/1.0.0.md)
- `name`: 1-64 chars of `a-z`, `0-9`, `-`, `.`; starts/ends alphanumeric; no `--` or `..`. `version`: SemVer RECOMMENDED; clients MAY use it for update checks and cache freshness — [AP-spec](https://raw.githubusercontent.com/agentplugins/agent-plugins-spec/main/spec/1.0.0.md)
- Discovery is fixed: `skills/` and `mcp.json`; the manifest cannot override locations or inline component config. Each immediate child of `skills/` containing `SKILL.md` is one skill; clients "MUST NOT recursively search deeper descendants"; skill format defers to the Agent Skills specification — [AP-spec](https://raw.githubusercontent.com/agentplugins/agent-plugins-spec/main/spec/1.0.0.md)
- Client extensions (section 8): client-specific data goes under a reverse-domain namespace key in `extensions` and/or a top-level directory of the same name; a client "SHOULD base its namespace on a domain name it controls"; no namespaces are registered in the spec (only the placeholder `com.example.client`) — [AP-spec](https://raw.githubusercontent.com/agentplugins/agent-plugins-spec/main/spec/1.0.0.md)
- Environment: clients MUST provide `PLUGIN_ROOT` and `PLUGIN_DATA` to stdio MCP subprocesses; `${...}` expansion applies only to MCP `args`, `env` values and `cwd`. Nothing in the spec defines a variable for skill bodies — [AP-spec](https://raw.githubusercontent.com/agentplugins/agent-plugins-spec/main/spec/1.0.0.md)
- Out of scope for v1 (Design Decisions): commands, hooks, agents, rules, LSP servers; marketplaces are not covered; the spec does not sandbox subprocesses — [AP-spec](https://raw.githubusercontent.com/agentplugins/agent-plugins-spec/main/spec/1.0.0.md)
- Client support that is positively documented: GitHub Copilot CLI ("Agent Plugins (Open Plugin Spec)", `$schema` 1.0.0 and 1.1.0, `com.github.copilot` directory) — [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)
- Claude Code's manifest reference does not mention Agent Plugins, agent-plugins.org, or a root `plugin.json` as the manifest location; it documents `.claude-plugin/plugin.json` and says `$schema` is ignored — [CC-manifest](https://code.claude.com/docs/en/plugins-reference). The `claude plugin eval` requirements do say "A plugin directory with a `plugin.json` or `.claude-plugin/plugin.json` manifest" — [CC-evals](https://code.claude.com/docs/en/plugin-evals)

Agent Skills
- Frontmatter: `name` required, 1-64 chars, lowercase alphanumerics and hyphens, no leading/trailing or consecutive hyphens, must match the parent directory name; `description` required, 1-1024 chars, what it does and when to use it; `license` optional; `compatibility` optional, 1-500 chars, "Only include when the skill has specific environment requirements, such as the intended product, system packages, or network access"; `metadata` optional string map; `allowed-tools` optional space-separated string, Experimental, "support may vary between agent implementations" — [AS-spec](https://github.com/agentskills/agentskills/blob/main/docs/specification.mdx)
- Directories: `scripts/` (executable code: self-contained or clearly documented dependencies, helpful error messages, handle edge cases; "Common options are Python, Bash, and JavaScript", language support depends on the agent), `references/`, `assets/` — [AS-spec](https://github.com/agentskills/agentskills/blob/main/docs/specification.mdx)
- Progressive disclosure: metadata ~100 tokens loaded at startup for all skills; SKILL.md body under 5,000 tokens recommended and under 500 lines; resources loaded as needed; file references use relative paths from the skill root, one level deep — [AS-spec](https://github.com/agentskills/agentskills/blob/main/docs/specification.mdx)
- Validation: `skills-ref validate ./my-skill` checks frontmatter and naming — [AS-spec](https://github.com/agentskills/agentskills/blob/main/docs/specification.mdx)

### Inferences
- Agent Plugins has no Anthropic representative on its initial TSC and Claude Code documents no support for it; for Claude Code the root `plugin.json` is simply ignored and the `.claude-plugin/plugin.json` remains necessary for metadata/version. "Dual-use" therefore means two manifests, not one. The folder name `com.anthropic.claude-code` is the repo's own invention, harmless because Claude Code only reads it via explicit paths in `.claude-plugin/plugin.json`.
- The constitution's rule "Agent Plugins 1.0.0 wins on conflict" is workable because the standard is a strict subset (skills + MCP) of what both CLIs load from a root `skills/` folder.
- The spec's skill directory name is `references/` (plural); embedded-debug-kit uses `reference/` (singular). Both work (any extra directory is allowed) but a new plugin could align with the spec name. Record both.
- A skill that uses only spec fields (`name`, `description`, `license`, `compatibility`, `metadata`) passes `skills-ref`/skill-creator validation, loads in claude.ai/Skills API, and loads in both CLIs; adding Claude-only fields breaks the first two.

### Gaps
- No release date for Agent Plugins 1.0.0 or the 1.1.0 draft was found on the site or repo page; the local measurement note dates its reading of 1.0.0 to 2026-11-09.
- The agent-plugins.org site does not list supporting clients; only Copilot CLI's support was confirmed from a primary source. Whether Cursor, Codex, VS Code, or Amazon tools load the format was not verified.
- The 1.1.0 draft text (portable hooks) was not read; do not rely on it.
- Copilot docs call the standard "Agent Plugins (Open Plugin Spec)" and the hooks page mentions "the Open Plugins format"; the agent-plugins.org site does not use that name. The exact relationship/rename history is unverified.

---

## 5. Differences that bite a dual-use plugin

### Takeaway
The portable core is exactly `skills/<name>/SKILL.md` with `name` + `description` and plain-Markdown bodies; almost everything else (manifest location, script-path variables, pre-approval syntax, hooks, agents, update behaviour, shell on Windows) differs and must either be duplicated per vendor or avoided.

### Cited Findings

| Topic | Claude Code | Copilot CLI | Sources |
| --- | --- | --- | --- |
| Manifest read | `.claude-plugin/plugin.json` (optional) | Root `plugin.json` with Agent Plugins `$schema` wins; legacy fallbacks incl. `.claude-plugin/plugin.json` | [CC-manifest](https://code.claude.com/docs/en/plugins-reference), [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference) |
| Marketplace file | `.claude-plugin/marketplace.json` | `.github/plugin/marketplace.json` documented; also reads `.claude-plugin/marketplace.json` | [CC-market](https://code.claude.com/docs/en/plugins/marketplace-reference), [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference) |
| Install copy | `~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/` | `~/.copilot/installed-plugins/MARKETPLACE/PLUGIN-NAME` | [CC-loading](https://code.claude.com/docs/en/plugins/loading), [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference) |
| Plugin-root variable in skill body | `${CLAUDE_SKILL_DIR}`, `${CLAUDE_PLUGIN_ROOT}` substituted inline; not env vars in Bash | None documented for skill bodies; `PLUGIN_ROOT`/aliases only for MCP, agent `mcp-servers`, hooks/LSP paths | [CC-skills](https://code.claude.com/docs/en/skills), [CC-manifest](https://code.claude.com/docs/en/plugins-reference), [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference) |
| Skill frontmatter beyond spec | ~20 fields (`when_to_use`, `arguments`, `context`, `agent`, `model`, `effort`, `hooks`, `paths`, `shell`, ...) ; unknown fields ignored | Docs: `name`, `description`, `license`, `allowed-tools`; VS Code ref adds `argument-hint`, `user-invocable`, `disable-model-invocation`, `context` | [CC-skills](https://code.claude.com/docs/en/skills), [GH-skills-cli](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills), [VSC-skills](https://code.visualstudio.com/docs/agents/reference/agent-skills-reference) |
| `name` requirement | Optional (defaults to directory name) | Required; must match directory or the skill is not loaded | [CC-skills](https://code.claude.com/docs/en/skills), [VSC-skills](https://code.visualstudio.com/docs/agents/reference/agent-skills-reference) |
| Description length | Listing truncates `description`+`when_to_use` at 1,536 chars | Max 1024 (VS Code ref; spec) | [CC-skills](https://code.claude.com/docs/en/skills), [VSC-skills](https://code.visualstudio.com/docs/agents/reference/agent-skills-reference) |
| `allowed-tools` value | Claude permission-rule syntax, e.g. `Bash("${CLAUDE_SKILL_DIR}/scripts/x" *)`; grant lasts for the turn | Tool names such as `shell`; warns it removes confirmation | [CC-skills](https://code.claude.com/docs/en/skills), [GH-skills-cli](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills) |
| User invocation | `/plugin-name:skill-name` | `/plugin-name:skill-name` (prefix mandatory per local test) | [CC-skills](https://code.claude.com/docs/en/skills), [VSC-skills](https://code.visualstudio.com/docs/agents/reference/agent-skills-reference), [L-meas M6] |
| Commands | `commands/` merged into skills; still loaded | Agent Plugins mode: `com.github.copilot/commands/`; skills override commands | [CC-skills](https://code.claude.com/docs/en/skills), [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference) |
| Hooks file | `{"hooks":{Event:[{matcher,hooks:[{type,command,timeout}]}]}}` at `hooks/hooks.json` or manifest path | `{"version":1,"hooks":{event:[{type,bash,powershell,timeoutSec}]}}` at `com.github.copilot/hooks/hooks.json` | [CC-manifest](https://code.claude.com/docs/en/plugins-reference), [GH-hooks](https://docs.github.com/en/copilot/reference/hooks-configuration), [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference) |
| Agent files | `agents/*.md`, tools `Read, Edit, Bash, ...`, `model`, `color` | `*.agent.md`, tools `read, edit, search, execute, skill, ask_user`; ID from filename | [L-design §6], [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference) |
| Versioning / updates | Manifest `version` pins users until bumped; third-party marketplaces do not auto-update by default | Third-party marketplaces auto-update only if the user opts in (`autoUpdate: true`); `copilot plugin update` | [CC-loading](https://code.claude.com/docs/en/plugins/loading), [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference) |
| Shell on Windows | Git Bash if installed, else PowerShell tool; PowerShell tool may be primary even with Git Bash | PowerShell (5.1 supported) | [CC-setup](https://code.claude.com/docs/en/setup), [CC-tools](https://code.claude.com/docs/en/tools-reference), [GH-install](https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/install-copilot-cli) |
| Sandbox on native Windows | Not supported | Changelog shows a Windows sandbox exists (uv/pip/pnpm fixes in 1.0.119-1.0.120) | [CC-setup](https://code.claude.com/docs/en/setup), [GH-changelog](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md) |
| Skill precedence | Enterprise > personal > project; plugin skills namespaced so no clash | First found wins by `name`; project/personal skill hides a plugin skill with the same name | [CC-skills](https://code.claude.com/docs/en/skills), [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference) |

- Claude Code scans `skills/` by default and Copilot (Agent Plugins mode) scans immediate children of `skills/` only — one shared `skills/` tree satisfies both — [CC-manifest](https://code.claude.com/docs/en/plugins-reference), [GH-plugin-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)
- skill-creator's `quick_validate` and the claude.ai/Skills API reject non-spec frontmatter keys such as `disable-model-invocation` — [L-meas M4], [CC-skills](https://code.claude.com/docs/en/skills)

### Inferences
- If a SKILL.md body contains `${CLAUDE_SKILL_DIR}`, Claude Code replaces it with an absolute path but Copilot CLI would most likely pass the literal text to the model (no substitution is documented). Three workable patterns: (a) repo convention — a prose placeholder ("this skill's folder") that the model resolves from the skill location both CLIs supply; (b) Agent Skills convention — relative paths from the skill root (`scripts/x.py`), which assumes the agent resolves them; (c) Claude-only variable, accepting degraded behaviour on Copilot. Only (a) has local evidence of working in both CLIs (the e2e test verified it on Claude Code; Copilot was verified for skill listing, not for end-to-end runs).
- In SKILL.md bodies, a literal `$1`, `$ARGUMENTS`, or `$name`-looking token would be rewritten by Claude Code but not by Copilot; avoid `$` followed by digits in shared skill text (relevant when documenting tshark display filters or awk snippets) or escape as `\$1`, noting the backslash would then show literally on Copilot.
- Since descriptions are the sole triggering signal on both sides and the tightest limit is 1024 characters, write descriptions <= 1024 chars with the key use case first.
- Keep `name` == directory name, lowercase ASCII + hyphens, <= 64 chars, no plugin prefix inside `name` — the intersection of all four rule sets.

### Gaps
- Actual Copilot CLI behaviour when a skill body contains `${CLAUDE_SKILL_DIR}` or `${CLAUDE_PLUGIN_ROOT}` was not tested and is not documented (Copilot documents these aliases only for MCP/agent/hook contexts).
- Whether Copilot CLI ignores or errors on unknown `allowed-tools` values written in Claude syntax is undocumented.
- Whether Claude Code warns on a root `plugin.json` it does not use was not checked (`claude plugin validate .` passes locally according to the design doc).

---

## 6. Script portability best practices for skills (Windows / macOS / Linux; external CLI such as tshark)

### Takeaway
Neither CLI guarantees any script runtime: Claude Code ships as a native binary that "does not itself invoke Node", Copilot CLI only needs Node for its npm install path, and neither bundles Python. The portable choice is a standard-library-only script in one language, launched through an explicit launcher the plugin lists as a prerequisite (the repo uses `uv run`), emitting one small JSON document on stdout, diagnostics on stderr, documented exit codes, and self-limited output well under ~10,000 characters on failure paths.

### Cited Findings
- Agent Skills guidance: use relative paths from the skill root; state prerequisites in SKILL.md "rather than assuming the agent's environment has them" and use the `compatibility` field for runtime-level requirements; pin versions — [AS-scripts](https://agentskills.io/skill-creation/using-scripts)
- `uv run scripts/x.py` with PEP 723 inline metadata is the recommended way to run a self-contained Python script; uv/uvx are "Not bundled with Python — requires a separate install"; npx is bundled with Node.js — [AS-scripts](https://agentskills.io/skill-creation/using-scripts)
- Design rules for agent-run scripts: no interactive prompts ("hard requirement"; a blocked script hangs indefinitely); concise `--help`; error messages that say what went wrong, what was expected, what to try; structured output (JSON/CSV/TSV); "send structured data to stdout and progress messages, warnings, and other diagnostics to stderr"; idempotency; dry-run; "Use distinct exit codes for different failure types ... and document them"; safe defaults — [AS-scripts](https://agentskills.io/skill-creation/using-scripts)
- Output size: "Many agent harnesses automatically truncate tool output beyond a threshold (e.g., 10-30K characters) ... default to a summary or a reasonable limit, and support flags like `--offset`", or require an `--output` file flag for large output — [AS-scripts](https://agentskills.io/skill-creation/using-scripts)
- Claude Code specifics: ~30,000 chars inline on success then spill-to-file with 2,000-char preview; ~10,000 chars on failure with head-and-tail excerpt; 2-minute default and 10-minute maximum foreground timeout; auto-backgrounding at timeout — [CC-tools](https://code.claude.com/docs/en/tools-reference)
- Claude Code runtime: native binary, no Node at runtime; system requirements list no Python or Node — [CC-setup](https://code.claude.com/docs/en/setup)
- Copilot CLI runtime: Node.js 22+ required only for the npm install method — [GH-install](https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/install-copilot-cli)
- Plugin-level Node dependencies: Claude Code auto-installs a plugin's `package.json` deps (npm/Bun lockfile, `--ignore-scripts`, 60 s timeout) using the package manager from the user's PATH; Python dependencies are not auto-installed ("install it from a hook into the persistent data directory") — [CC-loading](https://code.claude.com/docs/en/plugins/loading)
- Claude Code `bin/` directory puts plugin executables on the Bash tool PATH, but claude.ai/Cowork refuse plugins with `bin/`, and it is Claude-only — [CC-manifest](https://code.claude.com/docs/en/plugins-reference)
- Repo practice (works on Windows + Linux CI): Python >= 3.8 stdlib only, vendored pure-Python deps, `uv run --project "<skill dir>" "<skill dir>/scripts/x.py" <subcommand>`, ASCII-only JSON, exit codes 0/1/2, stderr passthrough, in-script line/char caps, config/argument errors listed in `problems` — [L-design §3], [L-req REQ-109, REQ-110]
- Repo practice for encodings on Windows: decode child-process output using the ANSI code page on Windows (not `locale.getpreferredencoding`, which returns UTF-8 in Python UTF-8 mode), read config with `utf-8-sig` to tolerate BOM, write generated shell scripts with `newline="\n"` — [/home/user/plugin-market-place/plugins/embedded-debug-kit/skills/cross-build/scripts/cross_build.py]
- Repo practice for line endings / executable bit: only `*.sh text eol=lf` is pinned in `.gitattributes`; scripts are always launched via an interpreter (`uv run`, `bash "<path>"`), never by shebang, so the executable bit and CRLF in `.py` files do not matter — [/home/user/plugin-market-place/plugins/embedded-debug-kit/.gitattributes], [L-design §8.3]
- Repo practice for PowerShell: do not execute `.ps1` files directly under default execution policy in Copilot hooks (read and invoke as script block); Claude Code's own PowerShell tool uses `-ExecutionPolicy Bypass` at process scope — [L-design §8.3], [CC-tools](https://code.claude.com/docs/en/tools-reference)
- Repo practice for long-running commands: script enforces its own timeout (default 480 s) below the agent's ceiling, kills the child process tree (Windows job object / POSIX process group), and the SKILL.md tells the agent to raise the tool wait time or background the command — [/home/user/plugin-market-place/plugins/embedded-debug-kit/skills/cross-build/SKILL.md], [cross_build.py]
- Repo practice for locating external tools: `check` subcommand verifies that configured commands exist (`shutil.which`-style) and returns `problems` with plain-language guidance before any work is done; shell-missing messages are tailored per OS (for example "install Git for Windows or switch shell") — [/home/user/plugin-market-place/plugins/embedded-debug-kit/skills/cross-build/scripts/cross_build.py]
- CI precedent for an external CLI not on PATH on Windows: install with Chocolatey then append the install dir to `$env:GITHUB_PATH` — [/home/user/plugin-market-place/.github/workflows/coverity-triage-kit.yml]

### Inferences
- Language choice: Python (stdlib only) launched via `uv run` is the repo standard and the only option with existing dual-OS CI and conventions; it requires users to install uv (uv then provisions Python itself). Node.js cannot be assumed on either CLI any more; bash is absent on Windows without Git for Windows; PowerShell is absent by default on macOS/Linux. A single-language script behind one launcher avoids maintaining `.sh` + `.ps1` twins.
- Launching through `uv run` also sidesteps the `python3` vs `python` vs `py` naming problem on Windows, because the agent never names the interpreter. If uv is not acceptable, the SKILL.md would need per-OS interpreter guidance, which the repo deliberately avoids ("Windows でもほかでも同じ").
- For tshark, the script (not the SKILL.md) should locate the binary: PATH lookup first, then an explicit config/env override, then well-known install directories per OS, and return an exit-code-2 JSON `problems` entry telling the user how to install or configure it. This mirrors the repo's `check` pattern and keeps OS-specific knowledge out of the shared skill text.
- A `check` subcommand that reports the tshark path and version in JSON gives the agent a cheap, self-correcting first step and is easy to unit-test with a fake tshark on PATH (the repo's fake_build/fake_device pattern).
- Given the ~10,000-character failure cap in Claude Code and unknown caps in Copilot CLI, pcap summaries should default to bounded output (top-N, counts, `--limit`/`--offset`) and write bulky detail to a file whose path is returned in the JSON.
- tshark runs on large captures can exceed 2 minutes; the script should take a `--timeout`, default it below 10 minutes, and say so in SKILL.md (as cross-build does) so the agent sets the tool timeout or backgrounds the call.
- ASCII-only JSON (`ensure_ascii=True`) is the repo's proven way to avoid mojibake when PowerShell 5.1 captures stdout; it should be kept for any output that may contain non-ASCII (file paths, protocol strings).

### Gaps
- I found no official source stating which interpreter names exist on a default Windows install (`python`, `python3` Microsoft Store alias, `py` launcher); this is common knowledge but unsourced here — treat as unverified and prefer the uv launcher.
- The default Wireshark/tshark install location on Windows and macOS and whether the installers add tshark to PATH were not researched here (outside the sources consulted); needs a Wireshark-docs citation from the tshark-focused researcher.
- Copilot CLI shell timeout and output cap remain undocumented (see section 3 gaps), so the "safe" budget for Copilot is unknown; the Agent Skills guide's "10-30K characters" is a generic figure, not a Copilot statement.
- Whether Copilot CLI's Windows sandbox (seen in changelog) restricts launching executables outside the workspace, such as `C:\Program Files\...`, was not determined.
- uv availability inside each CLI's sandbox: only "`uv tool` commands work in the sandbox" on Windows as of Copilot CLI 1.0.119 is documented; `uv run` under the Copilot sandbox was not specifically confirmed.

---

## 7. Testing and evaluation on both platforms

### Takeaway
Claude Code now has first-class tooling — `claude plugin validate [--strict]` for structure and `claude plugin eval` (v2.1.269+) for behaviour with free transcript-based graders such as "was the Skill tool called" — while Copilot CLI offers no eval framework, only non-interactive `copilot -p` with permission flags and `--plugin-dir`. Deterministic script tests on a GitHub Actions OS matrix remain the only model-free, cost-free layer and are what the repository gates on.

### Cited Findings

Claude Code
- `claude plugin validate ./my-plugin` reports `Validation passed`, `passed with warnings`, or `failed`; `--strict` turns warnings into failures; also validates MCP entries (v2.1.281+) and marketplace files named `marketplace.json` — [CC-manifest](https://code.claude.com/docs/en/plugins-reference), [CC-market](https://code.claude.com/docs/en/plugins/marketplace-reference)
- `claude plugin eval` "runs your plugin against a suite of test cases and scores the results"; requires Claude Code v2.1.269+, Git 2.31+ if git is installed, and a plugin directory with `plugin.json` or `.claude-plugin/plugin.json` (or a skills-directory plugin). Every run and judge grader is a real, billed model call — [CC-evals](https://code.claude.com/docs/en/plugin-evals)
- Layout: `evals/<case>/prompt.md` (frontmatter `max_turns`, `timeout_seconds`, `model`, `tags`, `allowed_tools`, `runs`; body = the prompt) and `graders/<name>.md`, optional `case.yaml` for `context.scaffold_script`, `history_file`, `add_dirs`; results in `evals/results/<timestamp>/` (`aggregate-result.json`, `report.html`); the eval directory can be moved with `"experimental": {"evals": "..."}` or `--eval-dir` — [CC-evals](https://code.claude.com/docs/en/plugin-evals)
- Six grader types: `regex`, `tool_used`, `tool_order`, `file_exists` (free, computed from transcript/files) and `llm`, `baseline` (judge model, cost money). "There are no custom-code graders" — [CC-evals](https://code.claude.com/docs/en/plugin-evals)
- Each case runs 3 times by default with the plugin and again without it (WITH / W/OUT / delta); `--ablation none` halves cost; `tool_used: Skill` graders are excluded from scoring in two-arm runs unless `arm: both`; defaults 10 turns and 300 s per run — [CC-evals](https://code.claude.com/docs/en/plugin-evals)
- Runs never prompt for permission; tools not granted are removed. Read-only tools come from the case's `allowed_tools`; `Bash`, `Write`, `Edit`, `WebFetch`, `WebSearch` need `--allow-tools`, e.g. `claude plugin eval . --allow-tools Write Edit "Bash(npm test *)"` — [CC-evals](https://code.claude.com/docs/en/plugin-evals)
- "When you grant `Bash` in any form, every command runs under Claude Code's OS-level sandbox ... If you grant Bash or PowerShell on a machine with no sandbox backend, Claude Code refuses each run ... Native Windows has no backend, so run shell-granting suites under WSL2; on Linux, install `bubblewrap` and `socat` first" — [CC-evals](https://code.claude.com/docs/en/plugin-evals)
- CI recipe: `claude plugin eval . --trust-plugin --json results.json --threshold 0.8 --model <id> --judge-model <id> --no-publish --max-cost-usd 20`; exit codes 0 pass, 1 below threshold/load error, 2 partial (cost ceiling or credential), 130 interrupted, 143 terminated; needs credentials such as `ANTHROPIC_API_KEY` — [CC-evals](https://code.claude.com/docs/en/plugin-evals)
- skill-creator has its own separate eval format (`evals/evals.json`); "neither tool reads the other's case files" — [CC-evals](https://code.claude.com/docs/en/plugin-evals)
- Headless end-to-end: the repo drives `claude -p` against a simulated device in `tests/e2e/run_e2e.py` (Linux only, excluded from CI for cost) — [L-design §9]

Copilot CLI
- `copilot -p PROMPT` runs non-interactively; `-s` prints only the response; `--output-format=json` emits JSONL; `--no-ask-user` prevents pauses; `--share=PATH` exports the transcript; exit status is nonzero if interrupted or the final response is empty — [GH-prog-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference)
- Permissions for unattended runs: `--allow-tool='write, shell'`, `--allow-tool='shell(git:*)'`, `--deny-tool`, `--allow-all-tools`, `--allow-all`, plus `COPILOT_ALLOW_ALL`; auth via `COPILOT_GITHUB_TOKEN` > `GH_TOKEN` > `GITHUB_TOKEN` (classic `ghp_` PATs unsupported) — [GH-prog-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference), [GH-cmd-ref](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference)
- Model-free structural checks available locally: `copilot --plugin-dir <dir> skill list` shows the plugin's skills; `/skills get NAME` shows a skill's location; `/env` shows all loaded components — [L-meas M6, M9], [GH-skills-cli](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills)
- Plugin hooks run under `-p` and in untrusted folders (local measurement; 1.0.119 changelog: "Hooks from installed plugins and `--plugin-dir` plugins run again in untrusted folders") — [L-meas M8.3], [GH-changelog](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md)

Cross-vendor / CI
- `skills-ref validate ./my-skill` validates SKILL.md frontmatter and naming against the Agent Skills spec — [AS-spec](https://github.com/agentskills/agentskills/blob/main/docs/specification.mdx)
- Repo CI pattern: matrix `windows-latest` + `ubuntu-24.04`, Python 3.8/3.12/3.x, `astral-sh/setup-uv@v6`, per-skill unittest discovery, independence + docs tests; model-driven tests excluded — [/home/user/plugin-market-place/.github/workflows/embedded-debug-kit.yml]

### Inferences
- The repo's eval cases grant only read-only tools (`Read, Glob, Grep, Skill`) and use `tool_used` graders; that keeps them runnable on native Windows (no shell grant, so no sandbox requirement) and free of judge costs — they test triggering, not script execution. Testing that the agent actually runs the tshark script via `claude plugin eval` would need a Bash grant and therefore Linux/macOS/WSL2 with a sandbox backend.
- With the repo's "must not fire" cases (`min: 0`, `max: 0`), `arm: both` is the documented way to have the grader scored in two-arm runs; the local grader files do not set `arm`, so under default two-arm runs those `tool_used: Skill` graders are indicator-only unless every grader in the case is excluded (in which case they are scored normally — which is the situation for the local single-grader cases).
- A practical test pyramid for the pcap plugin: (1) unit tests of the script against small committed `.pcap` fixtures with real tshark on a `windows-latest`/`ubuntu-24.04`/`macos-latest` matrix (install tshark per OS, add to PATH as the svn precedent does) plus a fake-tshark path for error handling; (2) `tests/docs` + `tests/independence` clones; (3) `claude plugin validate .` (optionally `--strict`, minding the version-duplication warning); (4) `skills-ref validate`; (5) costed, manual: `claude plugin eval .` trigger cases and a `copilot -p ... --plugin-dir . --allow-tool='shell'` smoke run, recorded in `measurements.md` with versions and dates as the constitution requires.

### Gaps
- No Copilot-side equivalent of `claude plugin validate` or `claude plugin eval` was found in the docs consulted; whether `copilot plugin install` validation output is suitable for CI is unknown.
- No official GitHub Actions example for running `copilot -p` in CI appeared on the programmatic reference page.
- The local design claims `claude plugin eval .` also works when run inside a single skill folder; the official docs describe plugin-root or "skills-directory plugin" targets, and I did not verify the single-skill-folder case.
- How tshark is best installed on `windows-latest` and `macos-latest` runners (Chocolatey/Homebrew package names, PATH handling, Npcap requirement for offline reads) was not researched here.
- Whether `claude plugin validate` and `claude plugin eval` can run in CI without interactive login beyond `ANTHROPIC_API_KEY` (for validate, presumably no credentials needed) was not confirmed.
