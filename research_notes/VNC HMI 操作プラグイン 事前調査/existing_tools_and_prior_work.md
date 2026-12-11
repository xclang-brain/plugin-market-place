# Existing tools and prior work: AI agents and test-automation tools that operate a remote screen over VNC (survey as of 2026-12-11)

Scope note: this survey covers prior art relevant to a Claude Code / Copilot CLI plugin (one skill plus one stdlib-only Python script, no MCP server) that runs one operation per call against an industrial HMI touch panel over VNC: connect, act, save a PNG, disconnect. Repository star counts and license fields come from GitHub search metadata pulled on 2026-12-11. Items older than 2025 are dated inline.

## Q1. MCP servers and agent tools that drive VNC, plus the major computer-use (CUA) frameworks

### Takeaway
VNC-driving agent tools became common in 2025-2026. Many small MCP servers expose almost the same verb set (screenshot, click, type, key, scroll, drag, wait), and most copy Anthropic's computer-use action names. The better ones add four things: a scaled coordinate space with automatic mapping back to native pixels, a fresh screenshot returned after every action, a wait primitive ("wait for change" or "settle"), and safety features such as stale-screen fencing, view-only mode, host allowlists, and keeping credentials out of tool parameters. Only one VNC server turned up in the official MCP registry. The closest analogue to this project's design is a Claude Code plugin that implements RFB and PNG in pure stdlib Python.

### Cited Findings

**VNC-specific MCP servers, skills and CLIs (2025-2026)**

- **hrrrsn/mcp-vnc** (MIT, Node ≥22, npm `@hrrrsn/mcp-vnc`, about 63 stars). It is configured with VNC_HOST/PORT/PASSWORD env vars and exposes these tools: `vnc_click(x,y,button,double)`, `vnc_move_mouse`, `vnc_key_press` (combos such as `Ctrl+Alt+Delete`), `vnc_type_text(text, enter)`, `vnc_type_multiline(lines[])`, and `vnc_screenshot(delay 0-300000 ms)`. The only wait mechanism is a fixed delay before the screenshot. — [hrrrsn/mcp-vnc README](https://github.com/hrrrsn/mcp-vnc)
- **regulad/vnc-mcp** (AGPL-3.0, Python 3.12, uses its own `pyvnc`, Docker image `ghcr.io/regulad/vnc-mcp`). It adds OCR "for screen reading and text extraction, offering much better integration with non-multimodal LLMs" and does not support Apple ARD auth. The author reports that on Windows 11 with TightVNC "the first poll was always black, but worked as expected afterward", and that a KDE krfb VM showed only a black screen. The author also says the real limit is LLM speed. — [regulad/vnc-mcp README](https://github.com/regulad/vnc-mcp)
- **leonszimmermann/mcp-vnc** (MIT, a single Python script using fastmcp + Pillow + vncdotool). The README says "set the screen resolution of your remote desktop to 1024 x 768, this currently works best" and warns "DO NOT TRUST ANY LLM TO RUN YOUR PC AUTONOMOUSLY WITHOUT SUPERVISION." — [leonszimmermann/mcp-vnc README](https://github.com/leonszimmermann/mcp-vnc)
- **ShuangjieGao/vnc-use** (MIT, Python 3.10+, depends only on Pillow and PyCryptodome).
  - It has two MCP tools: `computer` (screenshot, move, click, drag, scroll, type, key chords, wait) and `vnc_status` (connection state and desktop size).
  - Each action returns a fresh screenshot, and coordinates are converted automatically from screenshot space. The longest screenshot side defaults to 1280 px (`--max-size`), and typing defaults to 65 ms per char (`--type-delay`).
  - It supports RFB 3.3/3.7/3.8, None/VNC-password auth, and only Raw/CopyRect encodings. The README notes that classic VNC passwords use only the first 8 bytes and that traffic is unencrypted, so it recommends loopback or an SSH tunnel.
  — [ShuangjieGao/vnc-use README](https://github.com/ShuangjieGao/vnc-use)
- **mayflower/vnc-use** (a LangGraph agent, also served as a FastMCP 2.0 server with a single high-level `execute_vnc_task` tool, built on vncdotool).
  - It runs an "observe → propose → act" loop with an optional human-in-the-loop (HITL) gate for risky actions.
  - It is "stateless vision": each turn sends only the current screenshot plus a text history.
  - Gemini returns coordinates normalised to 0-999, which are converted to pixels.
  - Actions: `click_at`, `double_click_at`, `hover_at`, `type_text_at(..., press_enter, clear_before_typing)`, `key_combination`, `wait_5_seconds`, and others. Browser-only actions are excluded by default.
  - It generates "Markdown execution reports with embedded screenshots showing what the agent saw, thought, and did."
  - Credentials are "never passed as tool parameters" (keyring, .netrc or env).
  - Supported models are listed as Gemini 2.5 Computer Use preview and Claude Haiku 4.5.
  — [mayflower/vnc-use README](https://github.com/mayflower/vnc-use)
- **ARAS-Workspace/claude-kvm** (MIT, macOS/Apple Silicon daemon, about 20 stars).
  - Tools: `vnc_command` (one action), `action_queue` (up to 20 text-only actions, stops at the first failure), `status`, `reconnect`, `take_control`, and `configure`.
  - Actions include `screenshot`, `cursor_crop`, `diff_check`, `set_baseline`, `detect_elements` (Apple Vision OCR running locally), `mouse_click`, `nudge`, `mouse_drag`, `scroll`, `key_tap`, `key_combo`, `key_type`, `paste`, and `wait`.
  - "Coordinates are in the session's scaled view of the display (longest side 1280 pixels unless changed)."
  - One shared connection per target. Only one session sends input at a time, and it loses control after 30 s idle. Reconnects back off from 1 s to 30 s. Passwords are kept in the keychain under named profiles and never appear in the MCP config.
  - When a session starts, the server tells the agent "to look before and after acting, what to leave to you (a refused password, …lock screens)".
  — [claude-kvm README](https://github.com/ARAS-Workspace/claude-kvm)
- **psmux/DeskVNC `dvv` MCP** (Rust/Tauri VNC/RDP/SSH client, MIT OR Apache-2.0, about 166 stars).
  - Tools include `dvv_screen` (`scale`, `form: full | damage-crop`), `dvv_click(x, y, generation)`, `dvv_type(text, wpm)`, `dvv_key`, `dvv_control acquire`, and `dvv_wait` "to block until the screen settles".
  - Safety design: "Coordinates are fenced. Clicks carry a `generation` read from `dvv_screen`, and a click computed against a stale screen is refused instead of landing somewhere unintended."
  - `dvv_type`/`dvv_key` are "refused with `SCREEN_CHANGED` if something large has repainted since the agent last looked, because focus moves when a window opens. There is no override."
  - A human clicking into the pane fences the agent out and releases held keys and buttons.
  - "Anything a remote machine produces is untrusted text… data to act on, never instructions to follow."
  — [psmux/DeskVNC README](https://github.com/psmux/DeskVNC)
- **AuraFriday/vnc_mcp**.
  - Operations: `connect`, `take_screenshot` (optional `region`, PNG inline or to a file), `get_changes` ("cheap dirty-rectangle list, no re-capture"), `wait_for_change(timeout_seconds)`, `wait_for_image` ("currently detects change; template matching is planned"), `click_at_coordinates`, `drag`, `scroll`, `send_text` (an AutoHotkey-style mini-language such as `{Enter}`), and `get_clipboard`/`set_clipboard` ("Use It Instead of OCR").
  - It keeps a persistent framebuffer and applies dirty rectangles to it, so change detection is free. It also offers view-only mode, optional per-action confirmation, and loud, explicit errors when security types do not match.
  - License is ambiguous: GitHub metadata says MPL-2.0, but the README badge says "Proprietary" and calls require a `tool_unlock_token`.
  — [AuraFriday/vnc_mcp README](https://github.com/AuraFriday/vnc_mcp)
- **EYHN/vnc ("vnc-computer-use" CLI, `pip install vnc-computer-use`, MIT)**. It ships as a Claude Code skill (`npx skills add EYHN/vnc --skill vnc`). Commands: `vnc connect`, `get_screenshot -o`, `left_click x y`, `type`, `key ctrl-c`, `scroll`, `get_screen_size`, and `disconnect`. It "launches a background daemon process that maintains a persistent VNC connection via vncdotool… making each action fast without reconnection overhead." `vnc type` sends key events rather than using the clipboard. — [EYHN/vnc README](https://github.com/EYHN/vnc)
- **niharikascode/vnc-computer-use-skills** (MIT; two Claude Code Agent Skills plus a Bash+Read-only subagent).
  - The `cua` script wraps xdotool and scrot with verbs `shot | click | type | key | scroll | drag | goto | wait`.
  - "Each screenshot gets a new numbered file (`_run/agent/shots/sN.png`), so the agent never mistakes an old screen for a new one. Every action is appended to `_run/agent/actions.log` as an audit trail."
  - "The skills enforce a discipline: one action, then a fresh screenshot to confirm it, and never acting on coordinates from a stale screen." The subagent must ask before anything destructive or outward-facing.
  — [niharikascode/vnc-computer-use-skills README](https://github.com/niharikascode/vnc-computer-use-skills)
- **claudes-world/plugins PR #4 "vnc-computer"** (opened 2026-10-17, merged to `dev` 2026-10-29). This is the closest architectural analogue to this project, though it is an MCP stdio server.
  - Pure Python 3 stdlib with no vncdotool. It has an in-house RFB 3.3/3.7/3.8 client, VNC DES and Apple ARD auth, Raw/CopyRect/Zlib/ZRLE decoding, and a built-in PNG encoder.
  - Tools: screenshot, left/right/middle/double click, move, drag, type, key, scroll, wait, `zoom` (full-resolution crop), and `record_start`/`record_stop`.
  - Screenshots are downscaled to a long edge ≤1568 px and coordinates are mapped back. Each action returns a fresh screenshot after `VNC_SETTLE_MS` (default 400 ms).
  - It only connects to hosts on an exact-match `VNC_ALLOW_HOSTS` list (default localhost). The password is read only from a file, with a warning if the file permissions are loose. Logs omit screenshots, typed text (only its length is logged) and the password. The shared-session flag is set so other viewers stay connected.
  - The author lists these limits: `type` assumes a US keyboard layout, and "Full-screen 1080p updates take a few hundred milliseconds to decode in pure Python."
  — [claudes-world/plugins PR #4](https://github.com/claudes-world/plugins/pull/4)
- Other repos found but not examined in depth: `falleng0d/computer-use-mcp` (Rust, shared Docker desktop with VNC view), `volkan-m/vnc-mcp-server` (also exposes shell command execution), `mehmet21ozcelik/vnc-mcp-server` ("Vision-Action" interface), `faizbawa/mcp-qemu-vnc` (Apache-2.0; QEMU QMP plus VNC), and `Blackphi6/lume-vnc-mcp` (MIT). — [web search results](https://github.com/falleng0d/computer-use-mcp); [GitHub search "mcp-vnc"](https://github.com/faizbawa/mcp-qemu-vnc)
- **Official MCP registry**: searching "vnc" returned 31 entries, and only one is a genuine VNC desktop server: `io.github.YordiLorenzo/oriel-vnc` v0.1.0, published 2026-11-11, "Operates any desktop with a VNC server … through screenshots, clicks and keys". None of the GitHub projects above appeared under that query. — [registry.modelcontextprotocol.io API, search=vnc](https://registry.modelcontextprotocol.io/v0/servers?search=vnc)

**Vendor reference implementations and tool specs**

- **Anthropic computer-use tool (current docs)**.
  - The current `computer_toolset_20260801` has 17 member tools: `screenshot`, `zoom(region)`, `left_click`/`right_click`/`middle_click`/`double_click`/`triple_click` (with optional modifier `text`), `left_click_drag`, `mouse_move`, `left_mouse_down`/`up`, `cursor_position`, `scroll(direction, amount)`, `type`, `key(text, repeat 1-100)`, `hold_key(duration ≤300 s)`, and `wait(duration ≤300 s)`.
  - Older tool versions are `computer_20251124` (zoom off by default) and `computer_20250124`.
  - "Coordinates are in screenshot pixels… with the origin at the top left." The API "doesn't downscale images for you: it rejects an oversized tool_result image". Limits are 1,568 px long edge / ~1.15 MP for earlier models, and 2,576 px / ~3.75 MP for Opus 4.7+.
  - The page provides a `get_scale_factor` snippet and recommends 1024x768 or 1280x720 for desktop tasks.
  - It advises "place the instruction text before the screenshot image… improves click accuracy" and recommends an app-side delay of about 500 ms after clicks.
  — [Anthropic computer use tool docs](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- **Anthropic reference implementation** (`claude-quickstarts/computer-use-demo`, MIT).
  - The Docker image runs Xvfb, Mutter, Tint2, x11vnc and noVNC 1.5.0. Input goes through **xdotool on the local X display**, and VNC is used only so a human can watch.
  - After every action it sleeps a fixed `_screenshot_delay = 2.0` s and then takes a screenshot (gnome-screenshot or scrot).
  - It types in 50-character chunks with `xdotool type --delay 12`, and scales to the XGA (1024x768), WXGA (1280x800) or FWXGA (1366x768) target that matches the aspect ratio.
  — [computer.py](https://github.com/anthropics/claude-quickstarts/blob/main/computer-use-demo/computer_use_demo/tools/computer.py); [Dockerfile](https://github.com/anthropics/claude-quickstarts/blob/main/computer-use-demo/Dockerfile)
- **OpenAI computer use**. The model requests "click, double_click, drag, move, scroll, keypress, type, wait, or screenshot". If you downscale screenshots, "map the model's coordinates back to the environment's coordinate space", and `detail: "original"` preserves resolution. HITL guidance: "Keep users in control of purchases, data transmission, destructive changes, and other actions that are hard to reverse." Page text cannot grant permission. Current docs use `gpt-6.2-sol` and `gpt-6-astra` model names. The sample app is `openai/openai-cua-sample-app` (MIT; Playwright and PyAutoGUI variants). — [OpenAI computer use guide](https://developers.openai.com/api/docs/guides/tools-computer-use); [openai-cua-sample-app](https://github.com/openai/openai-cua-sample-app)

**Major CUA frameworks: status in Dec 2026 (GitHub metadata pulled 2026-12-11)**

- **Bytebot** (Apache-2.0, about 11k stars). The repository is **archived**. Its REST API takes actions such as `{"action":"click_mouse","coordinate":[500,300]}` and `{"action":"screenshot"}`. — [bytebot-ai/bytebot](https://github.com/bytebot-ai/bytebot)
- **UI-TARS / UI-TARS-desktop** (ByteDance, Apache-2.0). **Both repositories are archived.** The UI-TARS README notes that Qwen2.5-VL-based models use absolute coordinates and documents coordinate processing (`factor=1000`). UI-TARS-1.5 scores: OSWorld (100 steps) 42.5, ScreenSpot-V2 94.2, ScreenSpot-Pro 61.6. — [bytedance/UI-TARS README](https://github.com/bytedance/UI-TARS)
- **Cua (trycua)** (MIT core, about 35k stars, active). It has pivoted to "Cua Spaces" sandboxes and "Cua Driver". Several older packages are explicitly deprecated: "will not receive updates or fixes". `cua-som` is AGPL-3.0, and Cua Driver Bench moved to FSL-1.1-MIT in Oct 2026. — [trycua/cua README](https://github.com/trycua/cua)
- **OmniParser** (Microsoft). It parses screenshots into elements to improve grounding. V2 scored 39.5% on ScreenSpot-Pro (announced Jan 2025). In 2026-07 the detector was retrained, and "icon detection and icon caption models are now MIT-licensed". The license is ambiguous: the GitHub metadata field says CC-BY-4.0 while the README badge says MIT. — [microsoft/OmniParser README](https://github.com/microsoft/OmniParser)
- **Agent S (Simular)** (Apache-2.0, active). Agent S3 reported 72.60% on OSWorld on 2025-12-15, the "first to surpass human performance". Agent S4 (2026-10-20) scored 21.3% on the much harder OSWorld V2, against Claude Opus 4.8 at 20.6% and GPT-5.5 at 13.0%. — [simular-ai/Agent-S README](https://github.com/simular-ai/Agent-S)
- **Microsoft UFO** (MIT, active, "UFO³"). — [microsoft/UFO](https://github.com/microsoft/UFO). It is not VNC-based. It was not examined in depth.

### Inferences
- **Per-call connect versus persistent connection.** Every mature tool here (EYHN/vnc daemon, claude-kvm service, AuraFriday persistent framebuffer, DeskVNC) keeps a long-lived connection. Their stated reasons are reconnection overhead and cheap change detection. The project's one-call-one-connection design is simpler and stateless, but each call pays for the handshake plus a full framebuffer fetch, and any "has the screen changed since I last looked" check has to be rebuilt from disk. One way: store the last PNG and its hash per target, and diff against it on the next call.
- **Stale-coordinate fencing works in a stateless design.** DeskVNC refuses a click carrying an old `generation`, and the niharikascode skill numbers its screenshots. The stdlib script could do the same without a server. A click call would carry the screenshot ID it was planned from (for example `--expect-shot s12.png` or its hash). The script then grabs a fresh frame and refuses the tap (non-zero exit with a clear message) if the frame differs beyond a fuzz threshold. This directly addresses the "acting on a stale screen" failure.
- **Interface conventions worth copying:**
  - Return or save a fresh screenshot after every action, after a short settle delay. Observed values: 400 ms (claudes-world), 2.0 s fixed (Anthropic demo), ~500 ms (Anthropic docs).
  - Expose a `wait`/`settle` primitive rather than relying on fixed sleeps.
  - Keep credentials out of model-visible arguments: use env vars, a password file, or a profile.
  - Use an allowlist of hosts.
  - Do not log typed text or passwords.
  - Use numbered evidence files plus an append-only action log.
  - Emit a Markdown report with embedded screenshots, as mayflower/vnc-use does. This last convention maps directly to the test-report use case.
- **Coordinate convention.** The ecosystem has converged on "coordinates are in the pixels of the image the model saw". Most tools downscale (long edge 1280-1568) and map back. HMI panels are usually small (for example 800x480 or 1024x600), so the opposite question, upscaling for model accuracy, is open (see Q4).

### Gaps
- License and maintenance status for `mayflower/vnc-use` and `ShuangjieGao/vnc-use` star counts could not be pulled. The GitHub repo API was blocked in this session, and these repos did not appear in the search metadata.
- Issue trackers of the VNC MCP repos (user-reported problems) could not be read. GitHub GraphQL and issue search were blocked in this session, so user-reported problems come only from README statements.
- Whether the official MCP registry search matches only names was not verified. Other VNC servers may be registered under names without "vnc".
- The reason Bytebot and UI-TARS were archived was not found.

## Q2. vncdotool (Python): commands, expect/stable waits, incremental updates, known server issues

### Takeaway
vncdotool (MIT, sibson) is the de facto Python VNC automation library, and it is actively maintained: 2.0.0 was released 2026-12-10/11 and requires Python ≥3.11. Version 2.0 added the exact primitives this project needs: `stable`/`rstable` (wait until the screen stops changing), pixel-bound `expect` fuzz, a per-wait timeout defaulting to 60 s, and categorised exit codes. Its docs and changelog also catalogue the real-world RFB pitfalls a stdlib re-implementation will hit: click position starting at (0,0), partial or black first captures, cursor pseudo-encodings, reduced pixel depths, keyboard-layout-bound servers, and non-compliant servers.

### Cited Findings

**Release status**
- On PyPI, the latest is 2.0.0 (uploaded 2026-12-11; the changelog dates it 2026-12-10), MIT, `requires_python >=3.11`. Earlier releases: 1.3.0 (2026-04-03), 1.4.0/1.4.1 (2026-08-19), 1.4.2 (2026-09-06). Before that there was a long gap: 1.2.0 (2023) and 1.0.0 (2020-04-10). — [PyPI vncdotool](https://pypi.org/project/vncdotool/); [CHANGELOG](https://github.com/sibson/vncdotool/blob/main/CHANGELOG.md)

**Commands**
- `capture FILE`, `rcapture FILE X Y W H`, `expect FILE [FUZZ]`, `rexpect FILE X Y [FUZZ]`, `stable SECONDS [FUZZ]`, `rstable SECONDS X Y W H [FUZZ]`, `move X Y`, `click BUTTON`, `mousedown`/`mouseup`, `drag X Y`, `key KEY` (with `-` joining modifiers, such as `ctrl-alt-del`), `keydown`/`keyup`, `type TEXT`, `typefile`, `pastefile` (clipboard), `pause`/`sleep`, and `resize W H`.
- Scripts (`.vdo`) can be read from files or stdin. `vnclog` records a session as a man-in-the-middle proxy so it can be replayed.
- Options: `--delay MS` between commands and keypresses; `--warp` divides pauses.
— [commands.md](https://github.com/sibson/vncdotool/blob/main/docs/commands.md); [usage.md](https://github.com/sibson/vncdotool/blob/main/docs/usage.md)

**Click position pitfall (critical for a one-call-one-connection design)**
- `click` acts "at the pointer's current position… starts at (0, 0): a `click` with no `move` before it clicks the top-left corner."
- The docs warn that `vncdo move 100 100` followed by a separate `vncdo click 1` "would actually click at (0, 0)… you need to initialise the position of the mouse."
— [usage.md](https://github.com/sibson/vncdotool/blob/main/docs/usage.md); [commands.md](https://github.com/sibson/vncdotool/blob/main/docs/commands.md)

**`expect` image-match wait**
- Since 2.0, `expect` matches "pixel by pixel (a 0-255 bound)". Before 2.0 it compared "the root-mean-square difference of two histograms". A fuzz of 16 "is a reasonable place to start". Left out, the bound defaults to what the pixel format cannot express (for example 5-bit red).
- A 2x2 patch changing colour scores 126 under the new metric, but only 0.4 under the old histogram metric, which ignored where pixels moved.
- `--jpeg-quality` automatically blurs both images before comparing.
— [usage.md](https://github.com/sibson/vncdotool/blob/main/docs/usage.md); [CHANGELOG 2.0.0](https://github.com/sibson/vncdotool/blob/main/CHANGELOG.md)

**`stable` / `rstable` (new in 2.0)**
- "Wait until the screen has gone SECONDS without changing. Each framebuffer update is compared against the one before it, and one that differs by more than FUZZ starts the wait again."
- It "always takes at least the window you ask for". A screen that never goes quiet ("a clock, a blinking cursor") never satisfies it and fails with exit 40.
- "`rstable` is also the way past a server that never goes quiet: wait on a region that excludes whatever is animating."
- Example: `vncdo key f5 stable 1.5 capture loaded.png`.
— [usage.md](https://github.com/sibson/vncdotool/blob/main/docs/usage.md); [commands.md](https://github.com/sibson/vncdotool/blob/main/docs/commands.md)

**Timeouts and exit codes**
- Since 2.0, `--timeout` bounds each wait (connect, expect, capture, resize), defaults to 60 s, and `0` means wait forever. Previously it had no default and bounded the whole run.
- Exit codes: 0 ok, 1 unexpected, 2 bad command line, 3 auth failed, 10 cannot connect, 11 connection closed early, 20 protocol not understood, 30 action failed, 40 timed out.
- `capture`/`expect`/`stable` previously could "hang forever… when the connection drops mid-call"; they now raise `ConnectionLostError`.
— [usage.md](https://github.com/sibson/vncdotool/blob/main/docs/usage.md); [CHANGELOG 2.0.0](https://github.com/sibson/vncdotool/blob/main/CHANGELOG.md)

**Incremental updates and capture correctness**
- An old flag, `--incremental-refreshes`, was added for capture compatibility (pre-2020 era). — [CHANGELOG](https://github.com/sibson/vncdotool/blob/main/CHANGELOG.md)
- 2.0 fixes partial or black captures. Some servers answer a full-screen request with only part of the framebuffer ("UltraVNC among them"), and "TightVNC's own capture can dribble content across three or more such answers under load". A non-incremental refresh now waits until the received rectangles cover the screen.
- 2.0 also fixes servers that answer the first request with pseudo-encoding rectangles only ("TigerVNC and TightVNC on Windows… cursor shape ahead of any screen content"), which used to give an all-black screenshot with exit 0.
- 1.4.0 fixed black captures from servers that announce DesktopSize before sending pixel data (TightVNC).
— [CHANGELOG](https://github.com/sibson/vncdotool/blob/main/CHANGELOG.md)
- **Cursor**: since 2.0, captures omit the mouse pointer by default (`--cursor none|server|local`), so that `expect` does not depend on pointer position. Server-reported pointer moves ("a person at the physical keyboard, another client sharing the session") now change where the next `click` goes. — [CHANGELOG 2.0.0](https://github.com/sibson/vncdotool/blob/main/CHANGELOG.md); [usage.md](https://github.com/sibson/vncdotool/blob/main/docs/usage.md)

**Encodings and pixel formats**
- The default offer is now `tight,zrle,hextile,raw` (lossless). Tight JPEG is decoded only if `--jpeg-quality` is set.
- `--pixel-format bgrx8888|rgbx8888|rgb565` was added, along with a fix for "`expect` never matching at a reduced-depth format such as `rgb565`".
- Tight gradient filter and TightPNG are not implemented, and the tight security type is not implemented.
— [CHANGELOG 2.0.0](https://github.com/sibson/vncdotool/blob/main/CHANGELOG.md); [usage.md](https://github.com/sibson/vncdotool/blob/main/docs/usage.md)

**Keyboard**
- `type` sends one keypress per character. Since 2.0, chars above U+00FF go out as X11 Unicode keysyms, but "wayvnc and QEMU still drop anything outside their keyboard layout".
- `--force-caps` exists "for servers that otherwise type them lowercase".
- Other bugs fixed in 2.0: `key slash` sent BackSlash, and newline and tab were sent as raw 0x0a/0x09.
— [commands.md](https://github.com/sibson/vncdotool/blob/main/docs/commands.md); [CHANGELOG 2.0.0](https://github.com/sibson/vncdotool/blob/main/CHANGELOG.md)

**`drag`**
- `drag` moves one pixel at a time with 0.2 s steps, so "200 pixels is 40 seconds". — [commands.md](https://github.com/sibson/vncdotool/blob/main/docs/commands.md)

**Server support**
- CI-tested: TigerVNC, x11vnc, wayvnc, LibVNCServer, QEMU, Selenoid. Tested only on their own OS: UltraVNC, TightVNC, TigerVNC/Windows, and Apple Screen Sharing.
- "Broken": KasmVNC, where any pointer event stops the server ("left the RFB specification"); `--dialect kasmvnc` and `--dialect vmware` exist for such servers.
- RealVNC, TurboVNC and PiKVM have "no data gathered".
- No industrial HMI VNC server is listed.
— [vncdotool README](https://github.com/sibson/vncdotool)
- **Other**: `ws://`/`wss://` (noVNC/websockify) server addresses and VeNCrypt TLS were added in 2.0. `VNCDOTOOL_PASSWORD`/`VNCDOTOOL_SERVER` env vars keep secrets out of `ps`. — [usage.md](https://github.com/sibson/vncdotool/blob/main/docs/usage.md)

### Inferences
- **Click correctness.** For a stdlib re-implementation that connects once per tap, the RFB PointerEvent must be sent with the target x,y and button-down, then button-up at the same x,y, within the same connection. Never rely on a pointer position from a prior connection, because vncdotool's documented (0,0) pitfall applies to any client that starts with a fresh state. On touch-panel servers a move-then-press-then-release sequence with a short delay is the safe pattern. This is an inference; it was not verified on an HMI server.
- **Fresh-connection screenshots.** A per-call design is exactly the case where "first framebuffer update is incomplete, black, or cursor-only" bites. The capture routine should request a non-incremental update, wait until the union of received rectangles covers the full framebuffer, and ignore pseudo-encoding rectangles. Black-frame failures should be detected and reported rather than saved silently.
- **Wait semantics.** vncdotool's `stable` semantics (minimum quiet window, fuzz, overall timeout, region variant to exclude clocks or blinking elements) are a well-specified model for the "wait for screen to stabilise" operation. Industrial HMIs commonly show clocks, blinking alarms and animated pumps, so the region form (or an exclude-mask) is likely essential.
- **Pixel depth.** Industrial and embedded VNC servers often run 16-bit colour, so fuzz defaults should account for reduced pixel depth (vncdotool's rgb565 fix shows exact compare fails there).
- **Exit codes.** vncdotool's categorised exit codes (auth, connect, protocol, action, timeout) are a good template for the script's exit statuses. They let the skill tell the LLM what kind of failure happened without parsing prose.

### Gaps
- There is no documented vncdotool experience with industrial HMI VNC servers (Siemens Sm@rtServer, Pro-face, Weintek, etc.). Server support lists contain none.
- vncdotool issue-tracker reports could not be read in this session (GitHub API blocked).

## Q3. Classical GUI test automation via image recognition over VNC (Eggplant, SikuliX, Squish for VNC, Robot Framework / YARF, ecu.test)

### Takeaway
Image-based tools converged on the same reliability toolkit long before LLMs:
- bounded "wait-for" searches instead of fixed sleeps, polling at sub-second intervals;
- per-search tolerance or similarity thresholds;
- restricting searches to regions;
- OCR as an alternative to pixel templates;
- "still screen" or settle waits;
- keyword-driven scripts with screenshots logged as evidence.

They also acknowledge that image-based tests are brittle. In 2026, HMI test vendors such as tracetronic ecu.test started replacing fixed coordinates and 100%-match image checks with LLM prompts.

### Cited Findings

**Eggplant Functional (Keysight)**
- EPF "freezes" its view of the system under test (SUT) screen and searches it. If the element is not found it refreshes and searches again.
- `ImageSearchTime = (ImageSearchCount − 1) × ImageSearchDelay`, and the default ImageSearchDelay is 0.3 s.
- The docs distinguish `WaitFor` (proceed as soon as the element appears, up to a maximum) from `Wait` (always pauses), and recommend being "generous" with WaitFor times.
- `RemoteWorkInterval` is the delay between commands sent to the SUT; the docs suggest raising it by "one or two tenths of a second" for timing failures.
- Troubleshooting: if a failed line passes on re-run, "EPF likely searched before the element appeared".
- Other tools in the kit: `SearchRectangle` to restrict search, scale and rotate options, hot spots offset from the image, and switching to OCR or Find-by-Description when element state varies.
— [Eggplant: Finding images](https://docs.eggplantsoftware.com/epf/epf-finding-images/); [Eggplant: Image and OCR searches](https://docs.eggplantsoftware.com/epf/stk-image-ocr-searches/)
- Search-result summaries of Eggplant docs and forum threads report these tolerance defaults: "Tolerant of Background" 45 and "Precise to Pixel" 1. They also recommend "Smooth" search for images containing text. These values were not confirmed in a fetched page. — [Eggplant docs (search result)](https://docs.eggplantsoftware.com/epf/epf-finding-images/); [Eggplant forum: tolerance](https://forums.eggplantsoftware.com/t/tolerance/2007)

**SikuliX** (forum and mailing-list sources; mostly pre-2020)
- Default minimum similarity is 0.7, and a match below it raises FindFailed. Users report needing `similar(0.99)` instead of `exact()` in some cases. `waitVanish`/`onVanish` misbehave at the 0.7 default. — [Launchpad Q&A](https://answers.launchpad.net/sikuli/+question/176416); [Launchpad Q&A wait vs exists](https://answers.qastaging.launchpad.net/sikuli/+question/674146)
- `observe`/`onChange` has a default pixel-change threshold of 50, and users call it "too sensitive". The maintainer suggests observers pay off only for asynchronous background observation, and recommends polling with `exists()` for inline waits. — [Launchpad: onChange too sensitive](https://answers.launchpad.net/sikuli/+question/682334)

**Squish for VNC (Qt Group, formerly froglogic)**
- It is "not tied to application technology, so it does not try to access the toolkit or internal data structures". It supports anything that can run a VNC server.
- Matching uses OCR plus image search with per-pixel tolerance, cross-correlation and multi-scale lookup, and "image groups" for objects that render differently.
- The embedded demo runs on an i.MX6 touchscreen.
— [Qt: Squish platform VNC GUI testing](https://www.qt.io/quality-assurance/squish/platform-automated-vnc-gui-testing); [Qt blog: embedded testing with Squish](https://www.qt.io/quality-assurance/blog/embedded-testing-with-squish)
- In an interview (2021, updated 2022), the chief architect said of brittleness concerns that "Some of those concerns are certainly valid". Mitigations named were "Fuzzy Image Search and highly-configurable image lookups plus use of image groups". A performance concern for the edition is "data compression and storage for the batches of screenshots". — [Squish for VNC interview](https://www.qt.io/quality-assurance/blog/squish-for-vnc-interview-with-chief-architect-jaroslaw-kubik)

**Robot Framework: YARF (Canonical, "Yet Another Robot Framework")**
- A keyword-driven VNC library, VideoInput. Its keywords and defaults:
  - `Match template timeout=10 tolerance=0.8 region=None`, plus `Match All` and `Match Any`.
  - `Match Text text timeout=10 region=…` (raises ValueError if not found), `Find Text`, and `Read Text`. OCR defaults to RapidOCR, with Tesseract as an option.
  - `Wait Still Screen duration=30.0 still_duration=10.0 screenshot_interval=1.0`, which raises TimeoutError "If the screen does not remain still for the required still_duration within the total duration".
  - `Grab Screenshot` and `Log Screenshot`.
  — [YARF VNC VideoInput library](https://ubuntu.com/docs/yarf/latest/reference/rf_libraries/libraries/vnc/library-VideoInput/)
- Other Robot Framework options: SikuliLibrary offers image-click keywords but is not VNC-specific. ScreenCapLibrary's README notes it "does not work on GNU/Linux with VNC virtual desktop". — [robotframework-SikuliLibrary](https://github.com/rbosse/robotframework-SikuliLibrary); [ScreenCapLibrary](https://github.com/mihaiparvu/ScreenCapLibrary)

**HMI-specific: tracetronic ecu.test 2026.2**
- The `TouchInput` step (click, swipe, rotate on an HMI or website) previously needed fixed coordinates. "The new AI function in the TouchInput test steps allows prompts to be used instead of coordinates."
- The `Image-Read` step previously required a "100%" match with the reference. It can now check complex expectations such as a blue Wi-Fi icon in the upper-right corner.
- The vendor reports "positive experiences with both Claude 4.6 and ChatGPT".
- The page does not say how the screen is captured.
— [ecu.test Release 2026.2](https://www.tracetronic.com/products/ecu-test/2026-2/)

### Inferences
- **Mapping to the plugin's operations:**
  - "wait for screen change" maps to Eggplant `WaitFor` and AuraFriday `wait_for_change`.
  - "wait for stable" maps to YARF `Wait Still Screen` and vncdotool `stable`.
  - Optional "wait until region matches reference PNG" maps to `expect`/`rexpect`/`Match`.
  - Every wait should take a timeout, a poll interval, a fuzz/tolerance, and an optional region.
  - The timeout should fail loudly and save the last frame as evidence.
- **Hybrid procedure format.** Classical keyword-driven suites put deterministic checks (template, OCR text, still-screen) in the procedure itself. A Markdown test procedure for the LLM could allow both: deterministic expectations ("region X matches ref.png", "text 'RUN' visible") checked by the script, and LLM-judged expectations. This reduces dependence on the model's visual judgement for pass/fail. This is a design suggestion, not sourced.
- **Shared mitigation for flakiness.** The industry-wide pattern of "search ran before the element appeared" failures has one fix in every tool: bounded polling waits plus small inter-command delays (Eggplant RemoteWorkInterval, vncdotool `--delay`).

### Gaps
- Ranorex, TestComplete, and Keysight Eggplant's specific automotive/industrial HMI-over-VNC case studies were not researched (time budget).
- The official SikuliX docs were not fetched. SikuliX facts above come from forum and Q&A threads, mostly older than 2020.
- Squish for VNC's synchronisation APIs (for example `waitForImage` default timeouts) were not confirmed from primary docs.
- ecu.test does not disclose how screens are captured (VNC vs. frame grabber), nor accuracy figures.

## Q4. Failure patterns when LLM agents operate GUIs, and benchmark results relevant to small industrial UIs

### Takeaway
The documented failure modes are:
- coordinate errors (systematic offset from scaling mismatches; near-misses on small targets; wrong element among look-alikes);
- acting before the UI has updated (animations, loading);
- assuming an action succeeded without checking ("hallucinated" or "premature" success);
- following instructions embedded in on-screen content (visual prompt injection).

Benchmarks show big progress on general desktops but weak grounding on small targets in dense professional UIs. One industrial data point reports only 23.3% correct UI-coordinate detection on a CNC HMI with GPT-4-class vision. Anthropic's own docs warn against using computer use for tasks needing perfect precision without human oversight.

### Cited Findings

**Vendor-acknowledged failure modes (Anthropic)**
- "Claude sometimes acts as if its actions succeeded without explicitly checking their results." The recommended prompt: "After each step, take a screenshot and carefully evaluate if you have achieved the right outcome… Only when you confirm a step was executed correctly should you move on." — [Anthropic computer use tool docs](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- Listed limitations:
  - "Claude might make mistakes or hallucinate when outputting specific coordinates".
  - Tool-selection reliability "might be lower when interacting with niche applications".
  - Scrolling can fail, with keyboard alternatives suggested.
  - Latency "might be too slow" versus humans, so the docs recommend use cases such as "automated software testing" in trusted environments.
  - "Do not use Claude for tasks requiring perfect precision or sensitive user information without human oversight."
  — [Anthropic computer use tool docs — Limitations](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- **Prompt injection**:
  - "Claude follows commands found in content even when they conflict with your instructions… instructions on webpages or contained in images might override your instructions."
  - Classifiers scan returned screenshots for injections and "steer the model to check whether the instruction really came from you". The docs say these are not ideal without a human in the loop.
  - Recommended precautions: VM or container isolation, no sensitive data, and human confirmation of consequential actions.
  — [Anthropic computer use tool docs — Security](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- **Click-failure taxonomy (Anthropic best-practices blog, 2026-05-13)**:
  - "Consistent offset": display or image dimension mismatch, silent downscaling, or text placed after the image.
  - "Right area, missed target": small target, detail lost in downscaling, or aspect-ratio distortion.
  - "Wrong element": ambiguous instruction or visually similar neighbours.
  - Recommendations: default to 1280x720; avoid "anything below 960x540"; enable zoom for dense UIs; prefer keyboard for tiny targets.
  - Each screenshot costs about 1,000-1,800 tokens, and "a 200k window can fill up in well under 100 screenshots". Suggested rolling buffer: keep_n=3.
  — [Anthropic: Best practices for computer and browser use](https://claude.com/blog/best-practices-for-computer-and-browser-use-with-claude)

**Academic failure studies (2025-2026)**
- **VPI-Bench** (ICLR 2026): 306 test cases with visually embedded malicious instructions. Computer-use agents were "deceived at rates of up to 51%" and browser-use agents up to 100% on some platforms, and "system prompt defenses are largely ineffective". — [VPI-Bench (arXiv 2506.02456)](https://arxiv.org/abs/2506.02456v2); [ICLR 2026 poster](https://iclr.cc/virtual/2026/poster/10009231)
- **EVIDENT** (arXiv, 2026-11-16): "surface success can hide a critical failure: the final answer may not be supported by evidence observed during navigation". It uses 220 tasks with separate outcome-success and evidence-grounded-success metrics. — [EVIDENT abstract](https://arxiv.org/abs/2611.20488). A search snippet attributed "48.6% True Success / 34.5% hidden failures" to it, but those numbers were not in the abstract (see Gaps).
- A browser-use intervention study classifies runs that end with "done" while a required change is still missing as "belief" failures. Per the search-result summary, it counted 1,454 "misleading success" and 433 "premature done" cases. — [arXiv 2609.35814](https://arxiv.org/pdf/2609.35814) (figures from search snippet; not verified in full text)
- The "Towards Trustworthy GUI Agents" survey notes that animations and transitions can make elements temporarily non-interactive, "causing premature or misaligned actions". — [arXiv 2503.23434](https://arxiv.org/html/2503.23434) (from search snippet)
- "Naive Visual Memory is Not Enough" splits failures into planning, perception ("visual state misunderstanding"), action-space ("hidden operation blindness") and execution ("grounding error") stages. — [arXiv 2606.14106](https://arxiv.org/pdf/2606.14106). A search summary placed it at Findings of ACL 2025, which conflicts with the 2606 arXiv ID; the venue and date are unverified.

**Benchmarks**
- **ScreenSpot-Pro** (submitted 2025-04-04): 23 professional applications, 5 industries, 3 OSes, with high-resolution screens and "smaller target sizes". The best model scored "only 18.9%" at publication. A narrowed search area (the ScreenSeekeR cascaded search) reached 48.1% without training. — [arXiv 2504.07981](https://arxiv.org/abs/2504.07981)
- Later ScreenSpot-Pro scores: UI-TARS-1.5 61.6 ([UI-TARS README](https://github.com/bytedance/UI-TARS)); OmniParser V2 39.5% ([OmniParser README](https://github.com/microsoft/OmniParser)); MAI-UI 32B 67.9% on a March-2026 leaderboard snapshot ([GUI grounding leaderboard, via search](https://gui-agent.github.io/grounding-leaderboard)). That last figure may be out of date.
- **OSWorld-Verified**: a June-2026 report put the top three at about 85% (Claude Mythos Preview 85.4%, Fable 5 85.0%, Opus 4.8 83.4%) against a human baseline of about 72%. The report is a low-authority aggregator ([cryptobriefing](https://cryptobriefing.com/computer-use-agents-85-percent-osworld-benchmark/)). Other leaderboards disagree: Steel (Oct 2026) lists a self-reported 86.1% and Yutori (Aug 2026) lists 90.2%, and many rows are self-reported ([Steel](https://leaderboard.steel.dev/leaderboards/osworld.md); [Yutori](https://yutori.com/leaderboards/osworld-verified.md)).
- **OSWorld V2 / 2.0** is much harder: Agent S4 scored 21.3%, Claude Opus 4.8 20.6%, and GPT-5.5 13.0%, under strict binary scoring. — [Agent-S README](https://github.com/simular-ai/Agent-S)
- **Industrial data point**: on a CNC machine-tool HMI, an LLM multi-agent system reached 76.6% success generating correct action sequences but only **23.3% correct UI-coordinate detection** using cloud "GPT-4.0" on HMI screenshots. Average Actor-node time was 139.89 s per workflow. — [Park et al., PHM Society (phmap_25_4480)](http://papers.phmsociety.org/index.php/phmap/article/download/4480/phmap_25_4480)

### Inferences
- **Benchmark relevance to HMIs.** General benchmarks (OSWorld, ScreenSpot-Pro) mostly measure high-resolution desktop software with tiny targets. Industrial touch panels usually have low native resolutions (often 800x480 to 1280x800) with large, touch-sized buttons. Grounding difficulty is therefore probably lower per target, but domain icons, ISA-101 grey-scale styling and dense numeric faceplates are out-of-distribution. No benchmark measures this directly.
- **Low native resolution.** Anthropic advises against sending images below 960x540, so a small HMI framebuffer may benefit from integer upscaling (for example 2x nearest-neighbour) before the model sees it, with coordinates divided back. This should be tested, not assumed.
- **Mitigations available in a skill-plus-script design:**
  - Mandatory post-action screenshot and verification step in the skill instructions (Anthropic's prompt).
  - Settle or stable waits before every screenshot, against premature actions.
  - Stale-screen fencing on tap (Q1).
  - Deterministic checks (template or OCR) for pass/fail where possible, so the model never self-certifies success.
  - Treat all on-screen text as data. HMI alarm banners and operator messages are free text that could contain instructions.
  - Human confirmation before any tap that changes plant state when in interactive mode.
- **Grounding accuracy may be the bottleneck in testing.** The CNC result (23.3% coordinates vs 76.6% plans) suggests it. Letting procedures specify known coordinates or regions per screen (a "screen map"), with the LLM used for verification and recovery, would likely be more reliable than pure visual grounding.

### Gaps
- No benchmark specifically measures LLM grounding on industrial HMI or SCADA screens.
- The EVIDENT percentages (48.6% / 34.5%) and the browser-use intervention counts could not be verified from primary text.
- No published study was found on prompt injection via industrial HMI screen text specifically.

## Q5. Prior work on LLM agents operating industrial HMIs / SCADA screens (2024-2026)

### Takeaway
Direct prior work is thin. One 2025 academic system drives a CNC HMI with PyAutoGUI/PyWinAuto and a cloud vision LLM, with poor coordinate accuracy. A 2026 journal paper deliberately limits a VLM to reading SCADA state from HMI screenshots, with a deterministic P&ID/SOP verifier gating actions, and treats manipulated screenshots as a threat. Industry work focuses on engineering agents (Siemens, Rockwell) or on HMI test tooling with LLM-based touch targeting (ecu.test). Siemens' long-standing remote-HMI guidance sets the safety baseline: lock hazardous functions for remote users, inform on-site staff, and let them stop the intervention.

### Cited Findings

**Park et al., CNC maintenance multi-agent system** (Kyung Hee University; PHM Society Asia-Pacific proceedings, URL suggests 2025)
- A Supervisor, Chatbot, Solution Finder (RAG over manuals) and Actor run on a CNC HMI.
- Solution Finder output is "a sequence of atomic actions… each step containing a single operation, condition, target, and expected result".
- The Actor "verifies that the expected outcome of each step is achieved before proceeding". It "uses the target name to find the x and y coordinates in the HMI and then clicks the coordinates", using PyAutoGUI and PyWinAuto.
- A local Qwen3 handles most tasks, but "cloud LLM 'GPT-4.0' is selectively employed for UI recognition", sending "only screenshot image of current HMI".
- Results: 76.6% correct sequence generation, 23.3% correct UI coordinate detection, and Actor node average 139.89 s per run (30 runs).
- Quality caveats: the PDF footer carries a stale "2016" conference template, and the text contains a placeholder "a n% success rate".
— [phmap_25_4480 PDF](http://papers.phmsociety.org/index.php/phmap/article/download/4480/phmap_25_4480)

**Schall (2026), "Safe integration of Large Language Models into industrial process control"** (*Autonomous Intelligent Systems* vol. 6, art. 14)
- Proposes the Autonomous Action Execution (AAE) framework.
- Per abstract-level search snippets, a 3B VLM (Qwen2.5-VL-3B-Instruct) extracts SCADA state from HMI screenshots, and the LLM is restricted to an observation-only layer.
- A deterministic verifier checks proposed actions against P&ID topology (tag existence, actuatability, fail-state consistency, downstream impact) and SOP rules before execution.
- The threat model includes manipulated HMI screenshots. It is evaluated on five scenarios, three derived from the Tennessee Eastman Process.
— [Springer link](https://link.springer.com/article/10.1007/s43684-026-00136-1); [HEP mirror](https://journal.hep.com.cn/ais/EN/10.1007/s43684-026-00136-1) (full text not accessed)

**Alternatives to screen operation**
- "Beyond touch-based HMI" (arXiv 2510.11300) uses tool-equipped LLMs over OPC UA instead of the touch HMI, with no fine-tuning. — [alphaXiv 2510.11300](https://www.alphaxiv.org/abs/2510.11300)
- A Stuttgart digital-twin and LLM-agent framework also exists. — [arXiv 2606.20761](https://arxiv.org/pdf/2606.20761)

**Vendor and practitioner signals**
- tracetronic ecu.test 2026.2 offers LLM prompts instead of coordinates for HMI touch steps (see Q3). — [ecu.test 2026.2](https://www.tracetronic.com/products/ecu-test/2026-2/)
- Siemens' engineering AI agent generates PLC code and HMI layouts in TIA Portal for human review. It is engineering-time, not runtime HMI operation. — [Robotics & Automation News, 2026-04-20](https://roboticsandautomationnews.com/2026/04/20/siemens-launches-ai-engineering-agent-to-automate-plc-coding-and-industrial-workflows/100758/)
- A practitioner write-up drives an AI agent against S7-PLCSIM Advanced by writing simulated inputs and M-bits to imitate HMI presses, rather than using screenshots. It reported an e-stop defect found this way. — [DEV Community: AI + TiaLink](https://dev.to/tiaforge/ai-tialink-plc-test-automation-in-tia-portal-and-the-e-stop-that-didnt-stop-the-outputs-2ab2)

**Industrial VNC server behaviour and safety (Siemens Sm@rtServer)**
- Remote-access guidance (Entry-ID 109476153, V2.0, 04/2020; older material):
  - "the user remotely accessing the plant cannot see what is happening in the plant… The intervention must not put the staff on site or the plant at risk… lock certain functions (e.g., manual control of a gripper) for the remote maintenance user… staff on site should be informed of an intervention and be able to stop it at any time".
  - Recommends VPN.
  - "Up to four Sm@rtClients per WinCC Runtime Advanced station are possible simultaneously (number depends on the device)".
  - "Operator actions are displayed on the device on site".
  - Two passwords, each with a "View only" option.
  - Connected client IPs are exposed in tags (`VncClient1..4`, `VncConnectionCount`), so the panel can show who is connected.
  — [Siemens: Remote Access to WinCC Runtime Advanced (PDF)](https://cache.industry.siemens.com/dl/files/153/109476153/att_1016762/v3/109476153_Remote_Panels_RTAdv_V16_DOC_en.pdf)
- A Siemens forum answer says Unified Basic panels do not support Sm@rtServer, and that Comfort panels can be reached with a generic VNC client once Sm@rtServer is enabled. — [Siemens forum](https://support.industry.siemens.com/forum/us/en/post/1202700)
- Low-authority third-party blogs claim two further limits; neither is confirmed by Siemens:
  - Sm@rtServer's keyboard extension works only with Siemens' own client, so third-party RFB clients need the on-screen keyboard. — [industrialmonitordirect](https://industrialmonitordirect.com/blogs/knowledgebase/siemens-tp1900-smrtserver-vnc-virtual-keyboard-not-working)
  - Intermittent SSL handshake failures also affect third-party clients. — [industrialmonitordirect](https://industrialmonitordirect.com/blogs/knowledgebase/siemens-hmi-ssl-handshake-failed-smrtclient-connection-fix)

### Inferences
- **Grounding and safety cautions from prior work.** The two academic data points pull the same way: visual grounding on HMIs is unreliable, and safety-critical designs keep the LLM away from direct actuation or put a deterministic gate in front of it. For this plugin that means two things:
  - (a) Default to view-only or "dry-run" modes, and require explicit human confirmation for state-changing taps in interactive mode.
  - (b) Support a per-panel safe-zone or deny-zone configuration (regions or screens where taps are refused), analogous to Siemens' "lock certain functions for the remote user". Example: never tap inside the E-stop, Start or Manual-jog areas without confirmation.
- **Typing on HMI VNC servers.** Typing via VNC key events may not work on some HMI servers (keyboard-extension issues, layout-bound servers). Procedures may need to tap the HMI's own on-screen keypad instead, so the script's `type` should be documented as best-effort and verified by screenshot.
- **Connection-slot limits.** HMI VNC servers often have small client limits (Sm@rtServer: up to 4, device-dependent) and visible on-site indications. A connect-per-operation design produces many short sessions, which may trigger on-panel "client connected" messages or exhaust slots if disconnects are not clean. Clean, explicit disconnects and a minimum inter-call gap are advisable. This is an inference; it has not been tested.

### Gaps
- No published 2024-2026 paper or vendor demo was found in which a general computer-use LLM operates a physical industrial HMI over VNC end-to-end. The closest are the CNC (PyAutoGUI) and AAE (observation-only) works.
- The full text of Schall (2026) was not accessible (Springer auth redirect), so its quantitative results are unknown.
- No primary documentation was found on RFB version, encodings or pixel formats supported by Sm@rtServer, Pro-face, Weintek, Beijer or Rockwell PanelView VNC servers. Compatibility with stdlib RFB clients needs hands-on testing.
