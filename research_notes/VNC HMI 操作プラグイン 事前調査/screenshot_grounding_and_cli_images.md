# Screenshot-based UI grounding (click coordinates) with Claude / GPT, and how Claude Code and GitHub Copilot CLI ingest PNG files

Research date: 2026-12-11. Sources were fetched live on that date unless noted. Anthropic doc pages carry no publication dates; the version markers they reference (models up to Claude Opus 5.5 / Sonnet 5.5 / Haiku 5.5 / Fable 5.2, the `computer_toolset_20260801` tool, API version `2026-10-21`) date them to late 2026. Some Anthropic migration-guide statements were read from the `claude-api` skill bundled with Claude Code 2.1.345 (model table cached 2026-11-03). That skill mirrors platform.claude.com, but those statements were not re-fetched live and are marked "(via bundled skill)".

---

## 1. Anthropic computer-use tool: versions, screenshot resolution, downscaling, coordinate scaling, zoom, reported accuracy

### Takeaway
The current Anthropic computer-use tool is `computer_toolset_20260801`, which has 17 member tools including `zoom`. It does not downscale screenshots: an oversized screenshot is rejected, so the client must resize it and scale coordinates back to the screen. Coordinates always refer to the pixel space of the screenshot that was returned. Anthropic publishes no accuracy numbers for the tool. It does say that small targets, similar-looking neighbours and unverified actions are the main failure modes, and it recommends zoom, verifying with a screenshot after each step, and keyboard shortcuts.

### Cited Findings
**Tool versions and models**
- Current version: `computer_toolset_20260801`, no beta header. The entry is `{"type": "computer_toolset_20260801"}` with no `name` and no display size. An optional `configs` map turns members on or off, e.g. `{"zoom": {"enabled": false}}`. All 17 members, `zoom` included, are on by default. — [Anthropic computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- Models:
  - The toolset is supported on Claude Fable 5.2, Mythos 5.2, Opus 5.5, Sonnet 5.5 and Haiku 5.5. On those models, `computer_20251124` returns HTTP 400 on the Claude API.
  - `computer_20251124` (beta header `computer-use-2025-11-24`; parameters `display_width_px`, `display_height_px`, `display_number`, `enable_zoom` default false) is the version for Opus 4.7, Opus 4.6, Sonnet 4.6 and Opus 4.5.
  - `computer_20250124` is the oldest version listed.
  - Source: [Anthropic computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- On Opus 5.5 and Sonnet 5.5, the Claude API and Google Cloud accept computer use only through `computer_toolset_20260801`; Amazon Bedrock still accepts `computer_20251124`. No platform accepts `computer_20250124` for Sonnet 5.5. — [Anthropic migration guide](https://platform.claude.com/docs/en/about-claude/models/migration-guide) (via bundled skill)
- Member tools:
  - `screenshot`, `zoom` (`region`)
  - `left_click` / `right_click` / `middle_click` / `double_click` / `triple_click` (`coordinate`, optional modifier `text`)
  - `left_click_drag`, `mouse_move`, `left_mouse_down` / `left_mouse_up`, `cursor_position`
  - `scroll` (`scroll_direction`, `scroll_amount`)
  - `type`, `key` (`text`, `repeat` 1–100), `hold_key`, `wait`
  - Claude can return several `tool_use` blocks per turn ("batch actions"). The client runs them in order, stops at the first failure, and answers the skipped ones with `is_error: true`.
  - Source: [Anthropic computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)

**Recommended resolution**
- Current page wording:
  - General desktop tasks: 1024x768 or 1280x720.
  - Web applications: 1280x800 or 1366x768.
  - "Avoid resolutions above 1920x1080".
  - If accuracy is poor, try 1280x720 as a baseline.
  - The page no longer uses the names XGA/WXGA.
  - Source: [Anthropic computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- The migration guide's high-resolution-tier guidance (Opus 4.7, Sonnet 5 sections) says "Sending images at 1080p provides a good balance of performance and cost", with 720p or 1366x768 as lower-cost options "with strong performance". — [Anthropic migration guide](https://platform.claude.com/docs/en/about-claude/models/migration-guide) (via bundled skill)
  - This is a soft inconsistency with the tool page's "avoid above 1920x1080". Both put 1080p as the upper bound.

**Oversized images and coordinate scaling**
- The toolset does not downscale. The API rejects an oversized `tool_result` image with a validation error, so screenshots must be resized before they are returned. — [Anthropic computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool); [Vision coordinates](https://platform.claude.com/docs/en/build-with-claude/vision-coordinates)
- With earlier tool versions (`computer_20251124` and older), an oversized screenshot is downscaled like any other image. — [Vision coordinates](https://platform.claude.com/docs/en/build-with-claude/vision-coordinates)
- Coordinates:
  - Claude's coordinates always refer to the pixel space of the screenshot you return, with the origin at the top left.
  - `zoom` images don't change this: after zooming, Claude still answers in full-screenshot coordinates.
  - The page's example scales the screenshot by `scale = min(1, 1568/long_edge, sqrt(1_150_000/(w*h)))` and executes clicks at `(x/scale, y/scale)`.
  - Source: [Anthropic computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
  - That example uses the standard-tier limits (1568 px / about 1.15 MP). The same page states 2,576 px / 4,784 visual tokens (about 3.75 MP) for Opus 4.7 and later, including every toolset model. The sample code is therefore conservative or legacy for new models.
- Retina/HiDPI: either downscale by the device pixel ratio or divide the coordinates by it. — [Anthropic computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)

**Zoom action**
- Input is `region: [x0, y0, x1, y1]`.
- It returns an image of only that region, "captured at full resolution and scaled to fit the usual screenshot dimensions with aspect ratio preserved".
- Its stated purpose is reading small text or dense UI: file names, tab titles, status-bar text, line numbers and button labels.
- Don't leave it enabled if the environment can't produce zoom images.
- Source: [Anthropic computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)

**Reported accuracy, limitations and tips**
- Anthropic reports no accuracy benchmark for the tool. Limitations it lists:
  - Claude sometimes acts as if an action succeeded without checking.
  - Dropdowns and scrollbars are hard to operate with the mouse.
  - Small targets may be missed.
  - Downscaling a 4K+ source loses detail, and distorted aspect ratios hurt accuracy.
  - Visually similar nearby elements cause wrong clicks.
  - Prompt injection via on-screen text.
  - Source: [Anthropic computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- Prompting tips from the same page:
  - Verify after each step. Suggested wording: "After each step, take a screenshot and carefully evaluate if you have achieved the right outcome. State in one sentence what the screenshot shows and whether the step succeeded…"
  - Prefer keyboard shortcuts for dropdowns and scrollbars.
  - Give example screenshots and successful tool calls for repeatable tasks.
  - Put the instruction text before the screenshot image ("improves click accuracy").
  - Ask about specific regions to trigger `zoom`.
  - Use positional descriptions, e.g. "the blue Submit button in the bottom-right".
  - Break interactions into smaller steps and end each batch with a screenshot.
  - Source: [Anthropic computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- Model and effort notes:
  - Among `computer_20251124` models, Sonnet 4.6 is "more mechanically precise than Opus 4.6 and handles heavy downscaling better". Opus 4.7 is roughly comparable to Sonnet 4.6.
  - Avoid `max` effort for UI tasks.
  - Source: [Anthropic computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- Claude Opus 5.5:
  - Anthropic says it "reads visual material more accurately at every effort level without extra tooling" and is "more reliable at multistep computer use from screenshots: at its default effort it matched the success rate Claude Opus 5 reached only at a much higher effort setting, in fewer steps and with roughly 40% fewer tokens."
  - Anthropic also says "harness scaffolding built for visual inputs on earlier models may no longer be needed - re-test it". For the densest inputs, higher-resolution images and crop/zoom tools still add accuracy.
  - Source: [Anthropic migration guide](https://platform.claude.com/docs/en/about-claude/models/migration-guide) (via bundled skill)
- Earlier models:
  - Opus 5: "giving it tools to iteratively analyze, crop, and visually verify its own work" is "a markedly more cost-effective lever than raising thinking alone".
  - Fable 5.1: "most of the uplift comes from a single crop tool that takes a bounding box and returns that region cropped and enlarged". At `low` effort the model may skip calling it.
  - Source: [Anthropic migration guide](https://platform.claude.com/docs/en/about-claude/models/migration-guide) (via bundled skill)
- OpenAI's computer-use guide, for comparison:
  - Examples use `gpt-6.2-sol` with the computer tool and send screenshots with `detail: "original"`.
  - "Use screenshot coordinates". If you downscale a screenshot, map coordinates back before executing.
  - Check the screen "after a short group of actions" and verify the outcome in the application.
  - No resolution limits, no zoom feature and no accuracy figures are stated.
  - The page is undated (it references openai Python SDK 3.31.0).
  - Source: [OpenAI computer use guide](https://developers.openai.com/api/docs/guides/tools-computer-use)

### Inferences
- The plugin will not use the API computer-use tool directly. The agent reads a PNG through the CLI's file tool, so the API "regular image" rules apply: silent server-side downscaling, not rejection. The toolset's concepts still transfer well: an explicit `zoom` step (crop plus enlarge), a fixed known screenshot size with deterministic scaling, and a screenshot after every action.
- For a 1920x1080 HMI on a high-resolution-tier Claude model (4.7 and later), the full-resolution PNG fits without resizing, so coordinates map 1:1. On a standard-tier model (Sonnet 4.6, Opus 4.6, Haiku 4.5, any of which may still be selectable in Copilot CLI) the API silently downscales it to 1456x819. Pixel coordinates the model reads off the image would then be about 1.32x too small unless converted.
- To be robust to both tiers and both CLIs, the script should send images at or below the standard-tier envelope (long edge ≤1568, ≤1568 visual tokens; for 16:9 that is ≤1456x819), or rely on labelled rulers (section 3) so the coordinates do not depend on resize state.

### Gaps
- No official per-model click-accuracy numbers for Claude computer use were found.
- The truncated tail of the computer-use page (about 17 KB not read) covers `computer_20250124` details.
- Whether `zoom` exists for older tool versions beyond the `enable_zoom` flag on `computer_20251124` was not confirmed from page text.

---

## 2. Anthropic vision docs: size limits, token cost, max images, best practices

### Takeaway
Anthropic charges `ceil(w/28) × ceil(h/28)` visual tokens per image, which replaces the older `w*h/750` estimate. Models fall into two tiers:

| Tier | Models | Max long edge | Max visual tokens |
|---|---|---|---|
| High-resolution | Claude 4.7 and later | 2,576 px | 4,784 |
| Standard | All other models | 1,568 px | 1,568 |

Typical HMI resolutions cost 522 to 2,691 tokens per screenshot. Ask for absolute pixel coordinates (not normalized 0–1000) and pre-resize so the coordinates need no conversion.

### Cited Findings
**Token cost and resizing rule**
- "An image … costs `⌈width / 28⌉ × ⌈height / 28⌉` visual tokens." — [Anthropic Vision](https://platform.claude.com/docs/en/build-with-claude/vision)
- The tier limits are those in the table above. High-resolution support is automatic, with no beta header. — [Anthropic Vision](https://platform.claude.com/docs/en/build-with-claude/vision)
- Worked examples from the page:

| Image | Standard tier | High-resolution tier |
|---|---|---|
| 1000x1000 | not resized, 1,296 tokens | not resized, 1,296 tokens |
| 1092x1092 | 1,521 tokens | 1,521 tokens |
| 1920x1080 | resized to 1456x819, 1,560 tokens | not resized, 2,691 tokens |
| 3840x2160 | 1456x819, 1,560 tokens | 2576x1449, 4,784 tokens |

  Source: [Anthropic Vision](https://platform.claude.com/docs/en/build-with-claude/vision)
- Resizing rule:
  - Claude resizes to the largest aspect-preserving size that satisfies both the edge limit and the visual-token limit.
  - "For nearly all photos and screenshots, the visual token limit is what determines the final size". A 1920x1080 screenshot resizes to 1456x819, not 1568x882, and "assuming the edge limit puts every coordinate noticeably off target".
  - It then pads to a multiple of 28 on the bottom and right edges. Always rescale by the resized dimensions, never the padded ones.
  - Source: [Vision coordinates](https://platform.claude.com/docs/en/build-with-claude/vision-coordinates)
- Pricing examples: at Claude Opus 5.5's $4 per million input tokens (high-resolution tier), a 1000x1000 image costs about $5.18 per thousand images and a 4K image about $19.14 per thousand. — [Anthropic Vision](https://platform.claude.com/docs/en/build-with-claude/vision)
- High-resolution images can use about 3x more visual tokens than on a standard-tier model; "downsample images before sending to control token costs" if the fidelity isn't needed. — [Anthropic Vision](https://platform.claude.com/docs/en/build-with-claude/vision)

**Request limits**
- Images per request: 20 per message on claude.ai; 100 per API request for 200k-context models; 600 per request for all other models. — [Anthropic Vision](https://platform.claude.com/docs/en/build-with-claude/vision)
- Maximum dimensions are 8000x8000 px. Above 20 images in one request, a stricter per-image dimension limit applies to every image, counting resent history and screenshots inside `tool_result`. — [Anthropic Vision](https://platform.claude.com/docs/en/build-with-claude/vision)
  - The computer-use page says the API keeps "at most 20 images per request before stricter per-side limits apply". — [computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
  - A note in the migration guide suggests resizing screenshots "to 2000 px or less per side" in long computer-use loops. — [migration guide](https://platform.claude.com/docs/en/about-claude/models/migration-guide) (via bundled skill)
- Maximum size per image: 10 MB base64 on the Claude API and on Google-managed Google Cloud; 5 MB on Amazon Bedrock; 10 MB on claude.ai. Requests are capped at 128 MB on the first-party API. — [Anthropic Vision](https://platform.claude.com/docs/en/build-with-claude/vision)
- Formats: JPEG, PNG, GIF, WebP; only the first frame of an animation is used. — [Anthropic Vision](https://platform.claude.com/docs/en/build-with-claude/vision)

**Coordinates and best practices**
- Coordinates:
  - "Claude works best with absolute pixel coordinates… Claude does not work well when you ask for normalized coordinates, for example: 'between 0 and 1000'."
  - The origin is the top left. Returned coordinates refer to the image Claude processed, after any resize.
  - Clamp coordinates to the resized size before rescaling.
  - Source: [Vision coordinates](https://platform.claude.com/docs/en/build-with-claude/vision-coordinates)
- Small elements: "Small elements lose precision when an image is downscaled: for fine targets, crop the region of interest and send the crop (offset returned coordinates by the crop origin), or use a high-resolution-tier model." — [Vision coordinates](https://platform.claude.com/docs/en/build-with-claude/vision-coordinates)
- Image-block option `"transformations": {"oversized_image": "error"}` turns silent resizing into a 400 error that names the size that fits. This is API-only, so it is not usable from within the CLIs. — [Vision coordinates](https://platform.claude.com/docs/en/build-with-claude/vision-coordinates)
- Stated limitations:
  - "Spatial reasoning: Claude's coordinate and localization outputs are approximate… verify outputs before relying on them."
  - Accuracy drops on "low-quality, rotated, or very small images under 200 pixels".
  - Counting is approximate.
  - Source: [Anthropic Vision](https://platform.claude.com/docs/en/build-with-claude/vision)
- Image quality: keep text legible; consider pre-resizing and cropping. Lossy JPEG/WebP compression "can introduce artifacts… heavy JPEG compression can make text difficult to read". — [Anthropic Vision](https://platform.claude.com/docs/en/build-with-claude/vision)

### Inferences
- Computed with the documented formula (my calculation):

| HMI size | Standard tier | High-resolution tier |
|---|---|---|
| 800x480 | 522 tokens, not resized | 522 tokens, not resized |
| 800x600 | 638 tokens | 638 tokens |
| 1024x600 | 814 tokens | 814 tokens |
| 1024x768 | 1,036 tokens | 1,036 tokens |
| 1280x720 | 1,196 tokens | 1,196 tokens |
| 1280x800 | 1,334 tokens | 1,334 tokens |
| 1366x768 | 1,372 tokens | 1,372 tokens |
| 1920x1080 | resized to 1456x819, 1,560 tokens | not resized, 2,691 tokens |
| 1920x1200 | resized to 1389x868, 1,550 tokens | not resized, 2,967 tokens |
| 800x480 upscaled 2x to 1600x960 | resized to 1400x840 | 2,030 tokens, not resized |

  Every HMI screen up to 1366x768 is below both tiers' limits, so the coordinates the model sees equal HMI pixels.
- Use PNG, not JPEG, for HMI screens. Lossless compression keeps small Japanese glyphs and thin digit strokes intact.
- Since one visual token covers a 28x28 patch, a 10–12 px Japanese label spans less than half a patch. This is the theoretical reason the zoom/crop step helps with small labels and numeric fields.

### Gaps
- No Anthropic statement quantifies the minimum legible text height or the minimum reliably clickable target size in pixels.
- Whether Claude Code's own client-side resize of large images uses exactly the API algorithm is not documented (see section 5).

---

## 3. Grounding techniques (Set-of-Mark, grids/rulers, crop-and-zoom, verification) and benchmark evidence (ScreenSpot-Pro, ScreenSpot-v2, OSWorld-G)

### Takeaway
On professional high-resolution UIs the strongest documented lever is shrinking the search area: two-stage crop-and-zoom grounding. Anthropic (zoom tool, crop tool) and the ScreenSpot-Pro authors (ReGround and ScreenSeekeR roughly doubled accuracy) both say this. The second lever is verifying with a fresh screenshot after each action. Frontier models are now reported at about 85–93% on ScreenSpot-Pro, but all of those figures are self-reported. No source found evaluates numbered-grid or coordinate-ruler overlays for Claude specifically.

### Cited Findings
**ScreenSpot-Pro (April 2025; possibly outdated for model numbers, still valid for task characteristics)**
- Targets occupy 0.07% of the screenshot area on average, versus 2.01% in the original ScreenSpot. Screens above 1080p were prioritized. — [ScreenSpot-Pro paper (HTML)](https://arxiv.org/html/2504.07981)
- The benchmark covers 23 applications, 5 industries and 3 operating systems. "The best model achieving only 18.9%". — [ScreenSpot-Pro arXiv abstract](https://arxiv.org/abs/2504.07981)
- Overall accuracy reported in the paper: GPT-4o 0.8%, Qwen2-VL-7B 1.6%, UGround-7B 16.5%, OS-Atlas-7B 18.9% (text 28.1%, icon 4.0%). — [ScreenSpot-Pro paper (HTML)](https://arxiv.org/html/2504.07981)
- Search-area reduction, using OS-Atlas-7B (base 18.9%):

| Method | Accuracy |
|---|---|
| Iterative Zooming | 31.0% |
| Iterative Narrowing | 31.9% |
| ReGround (crop 1024x1024) | 40.2% |
| ScreenSeekeR (GPT-4o planner, cascaded search) | 48.1% (text 64.1%, icon 22.4%) |
| ScreenSeekeR without recursive search | 41.9% |

  Source: [ScreenSpot-Pro paper (HTML)](https://arxiv.org/html/2504.07981)
- ReGround crop size matters: 512x512 gives 25.1%, 768x768 gives 34.2%, 1024x1024 gives 40.2%, 1280x1280 gives 40.1%. Too small loses context; too large exceeds model capacity. — [ScreenSpot-Pro paper (HTML)](https://arxiv.org/html/2504.07981)

**Current leaderboard figures (aggregators, all self-reported)**
- llm-stats.com (page "Last updated December 11, 2026"): GPT-6 Astra 92.7%, Claude Opus 4.8 87.9%, GPT-5.2 86.3%, Qwen3.8 Max 84.5%, Muse Spark 84.1%. The page states that all 28 results are self-reported and none are verified, and it gives no tool-use conditions. — [llm-stats ScreenSpot-Pro](https://llm-stats.com/benchmarks/screenspot-pro)
- Other aggregators, seen only through search summaries and not fetched:
  - Claude Opus 4.6 at 83.1%, Claude Opus 4.5 at 45.7%, Claude Sonnet 4.5 at 36.2%, GPT-5.4 at 85.4%.
  - A note that "GPT-5 in minimal mode reaches only 18.5% when images are simply resized".
  - Source: [benchlm.ai ScreenSpot-Pro](https://benchlm.ai/benchmarks/screenspot-pro), [anotherwrapper](https://anotherwrapper.com/tools/llm-pricing/evals/screenspot-pro)
  - Treat these as unverified.
- The official grounding leaderboard page (last updated Nov 10, 2026) showed only per-application breakdown tables, not model rows, when fetched. — [GUI grounding leaderboard](https://gui-agent.github.io/grounding-leaderboard/)

**OSWorld (end-to-end computer use; search-summary only, not verified against Anthropic's announcement)**
- Claude Opus 5.5 is reported at 81.8% on OSWorld 2.0 / 2.1 (partial-pass metric), Fable 5.1 at 80.7% and Sonnet 5.5 at 80.1%. — [benchlm OSWorld 2.1](https://benchlm.ai/benchmarks/osworld-2-1), [Vellum Opus 5.5 benchmarks](https://www.vellum.ai/blog/claude-opus-5-5-benchmarks-explained)
- No OSWorld-G or ScreenSpot-v2 numbers for current Claude/GPT models were found.

**Set-of-Mark (2023; old evidence, GPT-4V only)**
- SoM overlays numbers, masks or boxes on regions segmented by an off-the-shelf model so the LMM can refer to them by mark. With SoM, zero-shot GPT-4V outperformed the state-of-the-art fully fine-tuned referring-expression model on RefCOCOg. — [Set-of-Mark arXiv 2310.11441](https://arxiv.org/abs/2310.11441)

**Vendor guidance on crop-and-zoom and verification**
- Anthropic computer use: use `zoom` for small text and dense UI; take a screenshot after each step and state whether it succeeded; use keyboard shortcuts for hard widgets. — [Anthropic computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- Anthropic vision: crop the region of interest for fine targets and offset coordinates by the crop origin. — [Vision coordinates](https://platform.claude.com/docs/en/build-with-claude/vision-coordinates)
- Claude Code docs: "If Claude misses fine pixel-level detail in a large image, ask it to crop the region you care about, such as with ImageMagick via Bash, and then read the crop." — [Claude Code tools reference](https://code.claude.com/docs/en/tools-reference)
- OpenAI computer use: check the screen after a short group of actions and verify the outcome in the application. — [OpenAI computer use guide](https://developers.openai.com/api/docs/guides/tools-computer-use)

### Inferences
These are design recommendations for the HMI plugin, derived from the findings above.
1. **Fixed geometry.** Have the script always save the screenshot at a known size, either native HMI resolution if ≤1366x768 or a pre-downscaled size within 1456x819 for 1080p panels. Print the image size and the HMI→image scale factor to stdout. Let the script do the image→HMI coordinate conversion (e.g. `tap --image-xy 512,300`), so the LLM never does arithmetic.
2. **Coordinate rulers or grid as a fallback.** Optionally draw a light grid every 50 or 100 HMI px, with tick labels in HMI pixel units on the top and left margins (outside the HMI content, so labels don't hide UI). The model can then read coordinates off the labels. This also makes coordinates robust to any hidden client-side downscaling (Copilot CLI and Claude Code both may resize). It is untested for Claude: no study of grid overlays with Claude was found. Offer the overlay as a separate file (`screen_grid.png`) next to a clean `screen.png`, so overlays don't obscure small labels.
3. **Two-stage crop-and-zoom.** Provide `zoom x0 y0 x1 y1 [scale]`, which crops a region of the last frame, enlarges it (2–4x, nearest-neighbour), adds rulers in *full-screen HMI coordinates*, and saves it as a PNG for the agent to read. This mirrors the computer-use `zoom` member and the ReGround/ScreenSeekeR evidence. ScreenSpot-Pro suggests context matters: crops of moderate size beat tiny crops.
4. **Verify after every tap.** After each tap, wait for the HMI to settle, take a new screenshot, and have the agent state in one sentence what changed. Optionally the script can report a pixel-diff ratio or bounding box of changed pixels between before and after frames. This is cheap in stdlib and gives a non-visual signal that the tap registered.
5. **Set-of-Mark-like numbering for known screens.** For recurring HMI screens, a screen-definition file in the skill that maps button names (including Japanese labels) to HMI coordinates removes most of the grounding burden. The vision model then only needs to recognise *which* screen is showing.
6. **Stdlib-only image work.** Python's stdlib has no image library. Cropping, nearest-neighbour scaling, grid drawing and PNG writing need a small hand-written PNG codec (`zlib` + `struct`, filter types 0–4). Text labels need an embedded bitmap font for digits. This is feasible but should be budgeted. VNC framebuffer data arrives raw, so the PNG encoder (filter 0 + zlib) is the easy part; decoding is only needed if images are re-read.

### Gaps
- No primary source measures Claude's or GPT's raw click accuracy (pixels of error) on industrial HMI-like screens, or the effect of grid or ruler overlays on Claude/GPT accuracy.
- Current ScreenSpot-Pro numbers are self-reported via aggregators. The tool conditions (zoom allowed or not) are unknown.
- No OSWorld-G or ScreenSpot-v2 numbers for 2026 Claude/GPT models were found.

---

## 4. Japanese text reading in screenshots (Claude / GPT)

### Takeaway
No rigorous 2026 benchmark comparing Claude and GPT on Japanese UI screenshots was found. The evidence is anecdotal and partly conflicting, and research benchmarks of Japanese scene text (JaWildText, March 2026) test only open-weight models. They identify kanji recognition and small or dense text as the main error sources. Plan for zoom-in verification of Japanese labels rather than trusting a single full-screen read.

### Cited Findings
- JaWildText (arXiv 2603.27942, 30 Mar 2026) evaluates 14 open-weight VLMs and 3 OCR models, and no Claude, GPT or Gemini models. Findings:
  - Recognition errors are the largest failure category; even the best model, Qwen3-VL-8B, has a 14.2% recognition-error rate on Dense STVQA.
  - Kanji have the highest character error rate in handwriting OCR, attributed to the large character inventory.
  - Source: [JaWildText](https://arxiv.org/abs/2603.27942)
- ASCII.jp (July 2026) compared ChatGPT, Gemini and Claude OCR on everyday Japanese documents. The scores I saw in the search summary conflict (Claude 90 vs ChatGPT 80 or 95). — [ASCII.jp OCR comparison](https://ascii.jp/elem/000/004/419/4419955/) (not fetched; low confidence)
- A blog test of Japanese vertical manuscript-paper OCR gave GPT-5 97/100 and reported that Claude models (Opus 4.1, Sonnet 4) had trouble with vertical layouts. The methodology is thin, and the models are 2025-era. — [nakamura196 blog](https://nakamura196.pages.dev/en/posts/be3f3132e28677) (search summary only; low confidence)
- Anthropic's general guidance is to keep text legible and not too small, crop or zoom for small text, and use lossless formats. — [Anthropic Vision](https://platform.claude.com/docs/en/build-with-claude/vision); [computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)

### Inferences
- HMI labels are horizontal, rendered (not handwritten) text with limited vocabulary. That is much easier than JaWildText's wild or handwritten text, so frontier models will likely read larger labels well. Risk concentrates on small kanji, similar-looking characters (e.g. 入/人, 開/閉 status indicators) and numeric fields with units.
- Mitigations:
  - Zoom 2–3x on label regions before acting.
  - Keep a glossary of expected labels per screen in the skill, so the model matches against known strings instead of free OCR.
  - For safety-relevant toggles (運転/停止, 開/閉), require a zoomed confirmation before tapping.

### Gaps
- No primary benchmark of Claude Opus 5.5 / Sonnet 5.5 or GPT-5.x/6.x on Japanese UI-screenshot OCR or Japanese GUI grounding was found. The project should run its own small eval on real HMI screenshots.

---

## 5. Claude Code: can it read PNGs produced by a script?

### Takeaway
Yes. Claude Code's built-in Read tool returns PNG, JPEG, GIF and WebP files as visual content the model sees, with no setting needed. Large images are resized and recompressed client-side to fit the model's limits, and files over 128 MB are refused. A script should therefore save the PNG and the agent (as instructed by the skill) should call Read on the path. Images are not delivered through Bash stdout.

### Cited Findings
- "**Images**: PNG, JPEG, GIF, and WebP files are returned as visual content that Claude can see, not as raw bytes. Claude Code resizes and recompresses large images to fit the model's image size limits before sending them, so Claude may see a downscaled version of a large screenshot." — [Claude Code tools reference](https://code.claude.com/docs/en/tools-reference) (fetched 2026-12-11; the page references features of v2.1.290–v2.1.296)
- "If Claude misses fine pixel-level detail in a large image, ask it to crop the region you care about, such as with ImageMagick via Bash, and then read the crop." — [Claude Code tools reference](https://code.claude.com/docs/en/tools-reference)
- "Read refuses an image file larger than 128 MB with an error that tells Claude to resize the image or export a smaller copy, then read that copy." — [Claude Code tools reference](https://code.claude.com/docs/en/tools-reference)
- Windows: the tools reference has Windows-specific notes for Glob, PowerShell, Git Bash and encodings, but none for image reads. — [Claude Code tools reference](https://code.claude.com/docs/en/tools-reference)
- Downstream API limits that apply to whatever Claude Code sends:
  - Tiers: high-resolution 2,576 px / 4,784 tokens; standard 1,568 px / 1,568 tokens.
  - Stricter per-image dimension limit above 20 images per request.
  - Source: [Anthropic Vision](https://platform.claude.com/docs/en/build-with-claude/vision)

### Inferences
- The skill's SKILL.md should tell the agent explicitly: "after running `hmi.py screenshot`, use the Read tool on the printed PNG path". Bash returns text only; the tools reference describes image viewing only for Read.
- Keep PNGs well under the limits (an HMI frame at ≤1920x1080 is at most a few MB as PNG), so Claude Code's client-side resize either doesn't trigger or is predictable.
- Each Read of a screenshot stays in the conversation context until compaction, so cost accumulates (section 7).
- This session runs Claude Code 2.1.345 (the bundled skill path is `/tmp/claude-0/bundled-skills/2.1.345/…`), so image reads are supported in current builds.

### Gaps
- The exact target size of Claude Code's client-side resize ("to fit the model's image size limits") is not documented. It is unclear whether it follows the per-model tier or a fixed cap.
- No documentation was found on whether images returned by MCP tools or in Bash output are rendered to the model. Only Read is documented.
- No Windows-specific image-read caveats are documented. Path handling for backslash paths was not verified.

---

## 6. GitHub Copilot CLI: can it read PNGs from disk, and how?

### Takeaway
Yes, as of December 2026. Copilot CLI can see images through several routes:
- user attachments: `@`-mention since 0.0.333 (2025-10-02); paste or drag-drop since November 2025; `--attachment PATH` in `-p` mode since 1.0.41 (2026-05-05);
- the agent's own `view` tool reading image files;
- images returned by tools, including MCP tools.

The 1.0.124 release (2026-12-09) raised the view-image limit to 20 MiB. Vision requires a vision-capable model. Since 2026-07-01 vision is on by default for all plans, with no "Editor preview features" policy needed. The CLI may downscale oversized images itself.

### Cited Findings
**Official docs**
- The `view` tool is the built-in tool that "Read[s] files or directories". `--attachment PATH`: "Attach a file to the initial prompt (can be used multiple times). Image files are accepted, but sending them successfully requires the selected model and organization policy to allow vision input." Shortcuts: `Ctrl+V` pastes from clipboard as an attachment; `Alt+V` pastes an image from the clipboard. — [Copilot CLI command reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference) (fetched 2026-12-11)
- Copilot vision GA (2026-07-01):
  - In the CLI you "attach image paths".
  - Formats: JPEG, PNG, GIF, WebP and PDF.
  - Available on Free, Pro, Pro+, Business and Enterprise.
  - Previously Business/Enterprise needed the "Editor Preview Features" policy; now vision is on by default.
  - Image attachments are retained about 24 h for Business/Enterprise.
  - Source: [GitHub changelog: Copilot vision GA](https://github.blog/changelog/2026-07-01-copilot-vision-is-generally-available/)
- Copilot SDK (same runtime):
  - The model must have `capabilities.supports.vision = true`.
  - Limits are exposed as `capabilities.limits.vision.max_prompt_images`, `max_prompt_image_size` (bytes) and `supported_media_types`.
  - "The runtime automatically processes images to fit within the model's constraints", resizing with aspect ratio preserved or reducing quality. If an image still doesn't fit, "it is skipped and not sent to the LLM". SVG is not processed as an image.
  - Source: [Copilot SDK image input](https://docs.github.com/en/copilot/how-tos/copilot-sdk/use-copilot-sdk/image-input)

**Changelog entries** (latest version 1.0.124, 2026-12-09). All from [copilot-cli changelog](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md):

| Version (date) | Entry |
|---|---|
| 0.0.333 (2025-10-02) | "Added image support! `@`-mention files to add them as input to the model." |
| 0.0.357 (2025-11-13) | "Recovery release to fix an issue with image resizing" (shows the CLI resizes images) |
| 0.0.359 (2025-11-17) | "Support adding images to context via drag & dropping and pasting paths to image files" |
| 0.0.362 (2025-11-20) | "Paste image data from your clipboard directly into the CLI" |
| 0.0.376 (2026-01-08) | "Task tool subagents can now process images" |
| 1.0.26 (2026-04-14) | "Anthropic BYOM correctly includes image data when viewing image files" (shows `view` returns image data) |
| 1.0.41 (2026-05-05) | "Add --attachment flag in non-interactive (-p/--prompt) mode to attach files (images or native documents)" |
| 1.0.62 (2026-06-13) | An image rejected because vision is disabled by policy or unsupported by the model "no longer poisons the rest of the session" |
| 1.0.63 (2026-06-15) | The blocked-image message explains the options: enable the "Editor preview features" policy, switch to a vision-capable model, or try a different image |
| 1.0.64 (2026-06-23) | "Images returned by tools stay visible to the model across later turns and after resuming a session" |
| 1.0.74 (2026-07-23) | "Downscale oversized tool-result images so CAPI Responses requests continue" |
| 1.0.85 (2026-09-16) | BMP/TIFF are reported as unsupported and should be converted to PNG, JPEG, WebP or GIF. "When image-heavy requests exceed model limits, user-provided images are prioritized over tool-generated images, newer messages are kept first, and the CLI reports any removals." |
| 1.0.92 (2026-10-05) | "Large Anthropic requests rejected by provider size limits now retry after downscaling images or removing attachments" |
| 1.0.106 (2026-11-05) | "Attach @mentioned images in -p prompts"; "Non-vision models now get an explicit note when a tool returns an image that is not sent." |
| 1.0.115 (2026-11-23) | BYOK: well-known models (e.g. gpt-4o, o3) accept images by default; `COPILOT_PROVIDER_VISION=true/false` overrides |
| 1.0.121 (2026-12-04) | "Image attachments retain more detail when the selected model supports higher resolutions." |
| 1.0.123 (2026-12-08) | "Retry without images when the model rejects an oversized image"; "Image reads no longer show an incorrect line count" |
| 1.0.124 (2026-12-09) | "View images up to 20 MiB instead of the previous 10 MiB limit"; "Copilot is less likely to guess what's in an image it couldn't read or process." |

**Model coverage (third party, April 2026)**
- A test with Copilot CLI v1.0.34 found image attachment worked on all 12 models tried: Claude Sonnet 4.6 (default), Sonnet 4.5, Haiku 4.5, Opus 4.6, Opus 4.5, Sonnet 4, GPT-5.4, GPT-5.3-Codex, GPT-5.2-Codex, GPT-5.2, GPT-5 mini and GPT-4.1. It was a single-image recognition check, and the `view` tool was not tested. — [Classmethod DevelopersIO (2026-04-21)](https://dev.classmethod.jp/articles/github-copilot-cli-image-attachment-models/)

### Inferences
- The same plugin flow works in Copilot CLI: the script writes a PNG, and the skill instructs the agent to open it with the `view` tool. `view` is Copilot's equivalent of Claude Code's Read. The skill text should name both tools, e.g. "open the PNG with your file-viewing tool (Read in Claude Code, view in Copilot CLI)".
- Copilot CLI may downscale tool-result images (1.0.74, 1.0.92), with targets that depend on the model and are undocumented. It may also drop older tool images when limits are hit (1.0.85). Pixel coordinates read off the image can therefore silently refer to a smaller image. Mitigations:
  - keep screenshots small (≤1366x768 or ≤1456x819);
  - draw labelled HMI-coordinate rulers;
  - have the script confirm the target with a zoom crop before tapping.
- Require users to choose a vision-capable model. If a non-vision model is selected, the CLI now tells the model the image was not sent (1.0.106), and the skill should instruct the agent to stop rather than guess.
- On Windows, attachments and `view` work the same. Changelog fixes cover Windows/WSL clipboard paste (0.0.362 era and 1.0.66 "Paste WSL images when Windows env vars are unavailable"). No Windows-specific restriction on viewing image files was found.

### Gaps
- The official docs.github.com pages don't state the `view` tool's image size limit or resize targets. These come only from the changelog (20 MiB as of 1.0.124).
- The per-model vision limits for the GPT models in Copilot (max image size, how GPT models internally downscale) were not found in official docs for 2026 models.
- Whether `view` passes images to GPT models at full resolution or downscales them first was not documented.
- No source documented how Copilot CLI's premium-request or AI-credit billing counts image tokens.

---

## 7. Token and cost implications of one screenshot per action (e.g., a 100-step test)

### Takeaway
Image tokens per step are modest: 522 for 800x480, 1,036 for 1024x768, and 2,691 for 1920x1080 on high-resolution-tier Claude. But in an agent CLI every screenshot stays in the conversation and is re-sent on later turns. A 100-step run therefore accumulates about 52k–269k image tokens of context, and uncached re-reading grows quadratically. Prompt caching (automatic in the CLIs) and smaller or cropped images keep this manageable. Check that the CLI's context compaction behaves well, and plan to split long tests into sessions.

### Cited Findings
- Per-image token cost is `⌈w/28⌉ × ⌈h/28⌉`. The Opus 5.5 input price is $4 per million tokens, so a 1000x1000 image costs about $5.18 per 1,000 images. — [Anthropic Vision](https://platform.claude.com/docs/en/build-with-claude/vision)
- The computer-use page estimates "roughly 1,000–1,800 input tokens" per screenshot. Its cost advice: resize screenshots, prune history in batches (e.g. keep the last 3, prune every 25 turns), and use prompt-caching breakpoints. On Fable 5.2, Mythos 5.2, Fable 5.1, Mythos 5.1, Opus 5.5, Sonnet 5.5 and Haiku 5.5, "avoid pruning screenshots from history" because it invalidates later thinking blocks. — [Anthropic computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)
- Many-image requests: above 20 images in one request, a stricter per-image dimension limit applies to all images, including screenshots resent from earlier turns. — [Anthropic Vision](https://platform.claude.com/docs/en/build-with-claude/vision)
- Pricing (cached 2026-11-03), from the [Anthropic migration guide / model table](https://platform.claude.com/docs/en/about-claude/models/migration-guide) (via bundled skill):

| Model | Input / output per MTok | Cache read per MTok |
|---|---|---|
| Opus 5.5 | $4 / $20 | $0.20 |
| Sonnet 5.5 | $2 / $10 | $0.10 |
| Haiku 5.5 | $0.10 / $0.50 | not stated |

- Copilot CLI behaviour on image-heavy sessions: when limits are exceeded, user-provided images are kept over tool images, newer messages are kept first, and removals are reported (1.0.85). Oversized tool images are downscaled (1.0.74). — [copilot-cli changelog](https://raw.githubusercontent.com/github/copilot-cli/main/changelog.md)

### Inferences
These are my calculations. They count image tokens only and exclude text, tool-call and thinking/output tokens, which may dominate.

**Context held after 100 screenshots**

| Screen | Tokens per image | Total after 100 steps |
|---|---|---|
| 800x480 | 522 | 52,200 |
| 1280x800 | 1,334 | 133,400 |
| 1920x1080, high-resolution tier | 2,691 | 269,100 |
| 1920x1080, standard tier | 1,560 | 156,000 |

All of these fit in 1M-context models. On 200k-context models (e.g. Haiku 4.5), a 1080p run approaches the limit, so compaction is likely.

**Re-send cost if every turn re-sends all prior images (about 5,050 × T tokens over 100 turns)**

| Screen | Uncached tokens | Uncached cost at Opus 5.5 $4/MTok | Cached cost |
|---|---|---|---|
| 1920x1080, high-resolution tier | about 13.6M | about $54 | about $3–4 |
| 800x480 | about 2.6M | about $10.5 | under $1 |

  The cached estimate assumes each image is written once at about 1.25x the base price (an assumption; the write premium was not verified here) and read afterwards at $0.20/MTok.
- For subscription users (Claude Code Pro/Max, Copilot plans) the cost shows up as usage-limit or premium-request consumption rather than dollars.

**Practical levers**
1. Send native HMI resolution when ≤1366x768. For 1080p panels, consider a 1456x819 downscale plus zoom crops for detail.
2. Don't take a full screenshot when a zoom crop of the affected region suffices for verification. A 400x300 crop costs about 165 tokens.
3. Use the script's pixel-diff output as a cheap first check.
4. Split long tests into chunks or sessions, with a text log as the hand-off.
5. Avoid re-reading identical frames: the script can report "screen unchanged" via a hash.

### Gaps
- No source quantified how Claude Code's auto-compaction treats old images.
- No source documented how Copilot CLI's 2026 AI-credit or premium-request billing scales with image tokens.
- The cache-write premium and Haiku 5.5 cache pricing were not verified live in this session.
