# End-to-End Evaluation Report: `media-studio` and `media-mcp` Motion Graphics Pipeline

- **Date:** 2026-12-01
- **Scope:** Blind end-to-end promotional motion graphics production using `media-studio` and `media-mcp`, quantitative and visual comparison against two commercial YouTube SaaS/app promotional references, full technical and non-technical audit, external ecosystem benchmark (2025-2026), and prioritized development roadmap.
- **E2E Deliverable:** `/home/superbypassudin/.local/state/opencode-work/media-studio-e2e/pulseflow-promo/out/video/master-16x9.mp4`
- **Reference Benchmark Directory (inspected strictly post-render):** `/home/superbypassudin/Downloads/Video Testing/Promotional ⁄ Ad`

---

## Executive Summary

An end-to-end blind test was conducted on `media-studio` (v0.1.0 checkout, 125 Python modules, 46,075 LOC, 1,131 collected tests; `verify_pipeline.py --fast` passes while full `verify_pipeline.py` finishes with 1,082 passed, 8 skipped, and 2 live failures) together with `submodules/media-mcp` (6 Python modules, 9,657 LOC) by producing an original 22.55-second, 1920x1080, 60 fps SaaS application promotional motion graphics video (**PulseFlow**) strictly through the workflows, CLI commands, and MCP tools documented inside the repository, without consulting prior video projects or inspecting the reference folder until after the final render was frozen.

**Headline Verdict:**

1. **Technical & Broadcast Engineering is Production-Grade:** `media-studio` produced a crisp, BT.709-compliant, 60 fps H.264/AAC deliverable mastered to `-14.03 LUFS` (`-1.78 dBTP` true peak, `0.03 LU` from YouTube's `-14.0 LUFS` target), outperforming both commercial YouTube references on broadcast loudness compliance (`Supahub`: `-18.45 LUFS`; `Sberbank`: `-10.02 LUFS` with `+0.28 dBTP` clipping). It also emitted editable `.fcproj`, `.ecproj`, `.otio`, REUSE `.license` sidecars, and `CREDITS.md` automatically.
2. **Motion Craft Closes ~60-65% of the Gap to Agency Work, With Clear Structural Ceilings:** Using Promo v2 (`composer: "v2"`), `effectcraft_scene` (`advanced3D`), custom 2x-DPI HTML/CSS UI cards, live-trimmed SVG vector art, per-character 3D kinetic typography, and native FilmCraft whip-pan transitions, the output achieved strong editorial contrast, zero static holds (`quiet_share: 0.022`), and clean 3D UI layering. However, compared against **Supahub** and **Sberbank Online**, it remains constrained by four architectural ceilings: (a) isolated per-beat compositions preventing continuous infinite-canvas morphing, (b) static PNG card snapshots instead of live micro-animated UI inside 3D space, (c) rigid planar cards instead of curved/deformable 3D surfaces and tracked shallow DOF, and (d) mechanical luxury-themed SFX over-stacking (38 cues in 22.5 s, `LRA 1.1 LU`).
3. **Eleven Concrete Runtime, Statistical, and Contract Bugs Were Uncovered Live:** Most critically, `media_avsync` (`submodules/media-mcp/media/media.py:2888-2895`) contains a mathematical threshold flaw that makes a `synced` verdict impossible whenever `baseline_share > 0.85` (any dense upbeat track >= ~4.5 onsets/s), causing our frame-accurate 29.0 ms median-offset render to fail `ms promo critique` with a false-positive `Verdict: unsynced`. Other high-impact bugs include `ms assets search --class svg` -> `ms assets pull` crashing on unknown class `svg`, `promo_storyboard.py` rendering at 960x540 with unscaled pixel camera-Z and card dimensions (producing mismatched framing vs 1920x1080), `video.encode_with_loudness` crashing with FFmpeg exit 222 on silent tracks (`measured_I = -inf`, failing `test_heterogeneous_scene_graph_assembly_and_critique`), and `media_image_quality` photo-exposure heuristics falsely flagging light-mode and dark-mode SaaS UI screens as `poor`.

---

## 1. Blind E2E Production Walkthrough (`PulseFlow` App Promo)

### 1.1 Protocol and Environment Baseline

To guarantee an uncontaminated evaluation, no prior project directories, session histories, or reference videos were read before finalizing the rendered MP4. Environment verification via `ms doctor --deep` confirmed all required native engines (`Blender 5.3.0`, `FFmpeg n9.1`, `Inkscape 1.4.4`, `ImageMagick 7.1.2-36`, `filmcraft-cli 0.21.0`, `effectcraft-cli 0.26.0`, Playwright Chromium, NVIDIA Vulkan ICD) and exposed two non-fatal version-pinning warnings (`filmcraft-0.15.0` and `effectcraft-0.24.1` pinned paths missing despite newer binaries on `PATH`). `media_cache(action="stats")` confirmed `media-mcp` operational with `rhythm/.venv` (librosa) and `transcribe.sh` verified.

### 1.2 Pipeline Stages Executed

1. **Project Initialization & Manifest Validation:** Initialized `pulseflow-promo` under `~/.local/state/opencode-work/media-studio-e2e/pulseflow-promo` using `ms project init`, authored `brief.md` per the `media-create` 9-stage contract, configured dual-aspect deliverables (`master-16x9` 1920x1080@60fps and `reel-9x16` 1080x1920@60fps) with installed local typography (`Poppins`, `Plus Jakarta Sans`, `Space Mono`), and verified `0 error(s), 0 warning(s)` via `ms project validate`.
2. **Music Selection & Asset Ledger:** Inspected local library BGM candidates using `media_music` and `media_beats` (via `media-mcp`). Selected `bgm-online-4.wav` (CC0-1.0, F major confidence `0.84`, upbeat/percussive harmonic ratio `0.33`, beat confidence `0.94`, librosa tempo `161.5 BPM`). Staged BGM and custom brand SVGs (`pulseflow-mark.svg`, `pulse-wave.svg`, `pointer-cursor.svg`) with `ms assets stage --class music|design` and regenerated `assets/index.json` + `assets/CREDITS.md` via `ms assets index`. Also tested external SVG discovery (`ms assets search "sparkles" --class svg` -> 16 Iconify/Wikimedia hits; `ms assets pull` failed with Bug #1 documented in Section 3.2).
3. **Reference-Driven Open Scene Authoring (`composer: "v2"`):** Rather than falling back to fixed HTML presets (`saas-feature-card`, `metric-counter`), authored 10 custom self-contained HTML/CSS UI cards (captured at `dpr: 2.0` with transparent backgrounds) and a 7-beat `out/promo/promo-plan.json` driving `effectcraft_scene` (`advanced3D`, 3D Spot/Point/Ambient lighting, 35mm animated cameras, motion blur, live SVG stroke `trim`, per-character 3D `text_animator`, `color_sweep`, `color_wave`, `ec.generate.cclightsweep`, and `ec.stylize.glow`):
   - **Beat 0 (`hook`, 2.53s snapped):** Dark obsidian-indigo-teal gradient stage, tilted 3D orbital trim rings, floating `PULSEFLOW 2.0` glass pill, extruded `"STOP CHASING"` with cyan word sweep + `"SCATTERED UPDATES."` with living hue wave.
   - **Beat 1 (`problem`, 1.98s snapped, `whip` transition):** High-contrast editorial light-studio stage (`#F4F7FC`), kinetic navy `"TOO MANY TABS. ZERO FLOW."`, three staggered 3D-tilted chaos notification cards (Slack, blocked sprint ticket, conflicting meeting) flying in from outer edges with spring overshoot and motion blur.
   - **Beat 2 (`reveal`, 4.00s snapped, `zoom_through`):** Deep indigo-teal stage, glowing cyan trim halo ring, specular glass squircle tile with diagonal `light_sweep`, live-drawn white SVG ECG heartbeat path (`trim: true`), extruded `"PULSEFLOW"` wordmark, and subtitle.
   - **Beat 3 (`demo`, 4.00s snapped, `slide_up`):** Light editorial stage showcasing a 3D-tilted macOS-styled **PulseFlow Desktop Workspace** window (`Q4 Launch Sprint`, sidebar focus timer, task rows, bar velocity chart), a foreground floating frosted-indigo **Pulse AI** card at negative Z-depth, and a vector cursor SVG gliding onto and clicking `"Auto-Prioritize Sprint ->"`.
   - **Beat 4 (`feature`, 4.00s snapped, `light_sweep`):** Midnight navy stage, glowing cyan orbital sync arc, dark-glass **Autopilot Workflow Graph** (`PR Merged -> Smart Triage -> Team Digest`), and floating `"98% ON-TIME"` telemetry badge.
   - **Beat 5 (`proof`, 3.00s snapped, `flip_motion`):** Rich indigo accent stage with `"PROVEN VELOCITY AT SCALE"` and three Z-staggered 3D glass metric cards (`3.4x`, `-42%`, `4.9★`) generated from one parameterized `window.__msSeek` HTML card.
   - **Beat 6 (`cta`, 3.02s snapped):** Obsidian finale with pulsing indigo halo, PulseFlow squircle + live-trimmed heartbeat + diagonal light sweep, `"SHIP CALMER. MOVE FASTER."`, and luminous `"pulseflow.app  Launch Free ->"` CTA pill.

### 1.3 Visual QA Iterations and Final Verification Evidence

Visual inspection caught three real production defects before freezing the deliverable:

- **Iteration 1 (Gate 1 Storyboard `960x540`):** `ms promo render` (gated) generated `out/promo/storyboard.png`. Reading the image immediately exposed (a) `edit.pasteSvg` + `extrusion: true` + `front_color` overriding inner white SVG strokes into a solid purple block, and (b) severe framing mismatch caused by `promo_storyboard.py` rendering at 960x540 while camera Z and HTML card dimensions stayed in raw 1080p pixel units. Fix: separated the logo into `cards/logo-tile.html` + pure-stroke `assets/design/pulse-wave.svg` with `trim: true`, and verified native `1920x1080` single-frame previews directly.
- **Iteration 2 (Native `1920x1080` Previews -> First Full 60fps Render):** Native 1080p previews exposed 35mm camera FOV edge-clipping on top headlines (`y=0.10-0.14`) and outer metric/badge cards at `z=-1380`. Pulling cameras back to `z=-1620..-2140` eliminated all clipping. Full 60fps render succeeded in **492s** (`ms promo qc`: PASS; `ms promo critique`: PASS, 0 defects; `media_avsync`: `1.0` share on onset, `34.3ms` median). However, `media_motion` flagged 5 tail holds (`quiet_share: 0.262`) caused by `snap_beats_to_music` stretching Beats 2-4 from 3.2-3.4s to 4.0s past hardcoded keyframe timestamps, and frame inspection at `21.0s` spotted slight box-shadow clipping on `FinaleTile`.
- **Iteration 3 (Final Polish Render — Frozen Deliverable):** Switched all beat cameras to auto-duration `{"start", "end", "ease": "speed_ramp"}` dicts so motion spans any snapped beat length, padded `logo-tile.html` card canvases to `400x400`, and tuned `motion_blur_samples` from `6` to `4`. Render wall-clock time dropped 22% to **385s** (`6m 25s`), `media_motion` holds dropped from **5 to 0** (`quiet_share`: `0.262 -> 0.022`), and `ms promo qc` passed 9/9 checks.

| Verification Check | Tool / Gate | Result | Measured Value |
| --- | --- | --- | --- |
| Resolution & Frame Rate | `ms promo qc` / `media_probe` | PASS | `1920x1080`, `60.000 fps`, `1,352 frames`, `22.549 s` |
| Color & Container | `ms promo critique` / `ffprobe` | PASS | `h264`, `yuv420p`, `bt709`, `color_range=tv`, `33.85 MB` |
| Loudness & True Peak | `ms promo qc` (`loudnorm`) | PASS | `-14.03 LUFS` (`0.03 LU` delta), `-1.78 dBTP`, `LRA 1.1 LU` |
| Integrity (Black/Frozen) | `ms promo qc` | PASS | `0` black segments, `0` frozen segments, A/V offset `+0.000 s` |
| Static Hold Ratio | `promo_critique_checks` | PASS | `0.0%` total, `0.0%` contiguous (limits: `25%` / `35%`) |
| Motion Dynamics | `media_motion` | PASS | `quiet_share: 0.022`, `0` hold events, `mean_diff: 6.79`, `peak_diff: 183.25` |
| A/V Beat Alignment | `media_avsync` | FALSE FAIL (see Bug #3) | `median 29.0 ms`, `p90 62.7 ms`, `87.5%` on onset, beat phase `0.8928` (`baseline 0.9469`) |
| Visual Contact Sheet | `ms see` + `media_frames` + `read` | PASS | Zero clipped text, zero card overlap, clean whip-pan transition (`2.533 s`), clean finale (`21.0 s`) |
| On-Screen Text OCR | `media_ocr` | PASS | Zero forbidden boilerplate; core headlines & UI labels recognized (`conf 0.58-0.87`) |

---

## 2. Benchmark Comparison Against Two YouTube Reference Videos

Only **after** freezing `master-16x9.mp4` were the two reference videos under `/home/superbypassudin/Downloads/Video Testing/Promotional ⁄ Ad` inspected via `media_probe`, `media_manifest`, `media_motion`, `media_beats`, `media_avsync`, `media_music`, `media_ocr`, dense contact sheets (`media_frames`), and `ffprobe`/`loudnorm`.

### 2.1 Reference Profiles

1. **Reference A — Supahub SaaS Promotional Brand Video (`Best SaaS Marketing Video | Promotional Brand Video | Supahub [aAvDI1qae-U].mp4`):**
   - **Format & Audio:** `1920x1080`, `30.00 fps`, `56.69 s`, VP9/Opus (`8.24 MB`), `-18.45 LUFS`, `-9.75 dBTP`, `LRA 3.10 LU`, BGM `161.5 BPM` (F minor, harmonic ratio `0.74`).
   - **Visual & Motion Language:** High-craft After Effects SaaS promo style. Alternates obsidian-plum dark backgrounds with crisp lavender-white studio scenes. Uses a **continuous spatial world** where elements morph via curved bezier paths, large organic purple/white 4-point sparkle masks acting as zoom-through portal transitions (`20.6s`, `26.5s`, `41.7s`), radial neon arcs, 3D-perspective tilted UI boards, scrolling feed animations inside mockups, floating integration pills, and playful 3D emoji avatars around a kanban roadmap. Minimal copy per frame (2-5 words with single highlighted glow/gradient keyword like `"Prioritize feedback"`).
2. **Reference B — Sberbank Online Mobile UI Explainer (`Video Markting | SaaS Explainer Video | Simple and practical UI design will gains more popularity! [kaGP7tuTmeE].mp4`):**
   - **Format & Audio:** `1080x1920` (9:16 vertical), `30.00 fps`, `12.79 s`, VP9/Opus (`7.30 MB`), `-10.02 LUFS`, `+0.28 dBTP` (true peak clipping), `LRA 1.90 LU`, `129.2 BPM` (F minor, harmonic ratio `0.83`).
   - **Visual & Motion Language:** High-gloss 3D product UI showcase (Cinema 4D / Blender + After Effects aesthetic). Features a **continuous curved/bent glassmorphic smartphone UI**, **physically refracting 3D water/glass spheres** gliding over interactive interface rows (`"Пополняйте"`, `"Двигайте"`, `"Настраивайте"`, `"Добавляйте"`), stacked exploding horizontal drawer cards peeling out in Z-space, real micro-animations *inside* the mobile screen (scrolling transactions, drawer expansions, drag-reordering), shallow optical depth-of-field (`85mm` macro tilt), and one clean centered bold imperative verb per beat.

### 2.2 Quantitative Comparison Matrix

| Dimension | PulseFlow E2E (`media-studio` v2) | Reference A: Supahub (YouTube) | Reference B: Sberbank Online (YouTube) | Assessment |
| --- | --- | --- | --- | --- |
| **Resolution / FPS** | `1920x1080` @ **60.00 fps** | `1920x1080` @ 30.00 fps | `1080x1920` @ 30.00 fps | `media-studio` leads on temporal smoothness (60 fps) |
| **Duration / Bitrate** | `22.55 s` (`33.85 MB`, ~12 Mbps H.264) | `56.69 s` (`8.24 MB`, ~1.16 Mbps VP9) | `12.79 s` (`7.30 MB`, ~4.56 Mbps VP9) | `media-studio` has zero compression banding; high bitrate archival default |
| **Loudness Compliance** | **-14.03 LUFS**, `-1.78 dBTP`, LRA `1.1 LU` | `-18.45 LUFS`, `-9.75 dBTP`, LRA `3.1 LU` | `-10.02 LUFS`, **`+0.28 dBTP` (clipped)**, LRA `1.9 LU` | **`media-studio` wins on broadcast target**; tight LRA (`1.1`) indicates slight over-compression/SFX density |
| **Static Hold (`promo_critique`)** | **0.0% total / 0.0% contig** | `7.1% total / 1.8% contig` | `0.0% total / 0.0% contig` | Parity with Sberbank; intentional 0.9-2.3s reading holds in Supahub improve text legibility |
| **Motion Mean / Quiet Share** | `mean_diff 6.79`, `quiet 0.022` | `mean_diff 8.13`, `quiet 0.129` | **`mean_diff 13.11`**, `quiet 0.008` | Reference B sustains 2x continuous optical/camera energy per second |
| **Chromatic Sweep Energy** | `color_mean 1.40`, `p95_chroma 51.7` | `color_mean 2.18`, `p95_chroma 91.9` | **`color_mean 6.82`**, `p95_chroma 82.9` | References use bolder localized luminance/glow blooms and light portals |
| **Audio Character / Mix** | Percussive + 38 SFX cues (`harmonic 0.32`) | Harmonic melodic bed + subtle UI pops (`0.74`) | Harmonic synth + tactile foley (`0.83`) | `media-studio` `build_luxury_sfx_cues` over-stacks cues (`38` in 22.5 s) |
| **A/V Cut Median Distance** | `29.0 ms` (`87.5%` onsets, 7 cuts) | `58.0 ms` (`78.6%` onsets, 14 cuts) | **`14.0 ms`** (`85.7%` onsets, 7 cuts) | `media-studio` actually beat Supahub on median onset precision despite failing `media_avsync` |

### 2.3 Qualitative Craft Comparison

1. **Where `PulseFlow` (`media-studio`) Stands Strong:**
   - **Typography & Editorial Contrast:** Dark/light rhythm swings (`#0B1020` <-> `#F4F7FC`), extruded 3D Poppins headlines, per-character range-selector rises, and dual-word color sweeps visually sit in the same design family as Supahub's typography scenes.
   - **Glassmorphic UI Mockups & Depth Layering:** HTML/CSS `2x` DPI rendering gives sharp typography, crisp borders, and true 3D multi-plane parallax (`WorkspaceWindow` behind floating `AiFocusPop` + animated vector `PointerCursor`), avoiding generic flat slide decks.
   - **Audio Loudness Engineering:** Broadcast-grade EBU R128 mastering (`-14.03 LUFS`, `-1.78 dBTP`) is measurably cleaner than both real-world YouTube uploads.

2. **Where Both References Clearly Outperform `PulseFlow`:**
   - **Continuous World Morphing vs. Cut-Separated Beats:** Supahub and Sberbank feel like *one unbroken kinetic camera journey* — logos mask-zoom directly into light worlds (`Supahub 1.5s-4.5s`), cards slide across seam boundaries, and Sberbank's UI folds seamlessly from macro screen to stacked drawers. In `promo_v2`, each beat renders as an isolated `.ecproj` clip spliced sequentially onto FilmCraft V1 (`promo_v2.py:444-502`), so even `zoom_through` or `whip` transitions remain bounded cuts between disconnected stages.
   - **Live Animated Mockup Internals vs. Static Card Screenshots:** `effectcraft_scene.py:96-107` materializes every `type: "card"` HTML file as a **single frozen PNG** (`render_html_still_png`). By contrast, Sberbank animates scrolling rows, expanding drawers, and sliding cards *inside* the device bezel while the whole 3D surface bends, and Supahub animates internal list scrolls and floating avatars inside the mockup.
   - **Deformable Geometry, Optical Refraction & Macro DOF:** Sberbank bends its UI plane along a spline curve with glass refraction spheres (`IOR` specular highlights) and tight macro depth-of-field. EffectCraft cards are strictly flat 2.5D textured planes in 3D space (Blender 5.3.0 sits right inside `media-studio`, yet `promo_v2` only invokes `stage_3d` for a hardcoded perfume flacon/primitive pedestal or user-supplied `.glb`).
   - **Pacing Restraint & Sound Design Balance:** Supahub keeps headline beats ultra-sparse (2-4 words + subtle ambient whoosh + single crisp pop). `promo_music_sfx.py` injects an opening hit + sub, cut risers + impact + sub, tactile clicks, and silk sweeps automatically on almost every beat (`38 SFX` over `22.5s`), which flattens dynamic range (`LRA 1.1 LU`) and introduces percussive clutter over upbeat BGM.

---

## 3. Comprehensive Architecture, Technical, Code & Non-Technical Critique

### 3.1 Architectural Assessment

**Strengths:**
1. **Contract-First Declarative Separation (`project.yaml` / `promo-plan.json` -> Engine Adapters -> Derived Outputs):** Assets carry mandatory SPDX `.license` sidecars (`ledger.py`), `assets/index.json` and `CREDITS.md` are purely derived, and `render_promo_v2` coordinates Playwright (HTML still rendering), EffectCraft (`advanced3D` compositing), librosa (rhythm/downbeat grid), FFmpeg (sidechain + EBU R128 mastering), FilmCraft (`.fcproj` multi-track timeline), and OpenTimelineIO (`.otio` interchange).
2. **Closed-Loop Multimodal Observability (`ms see` + `media-mcp` + Dual-Gate Critic):** Unlike blind renderers that stop at exit code `0`, the platform integrates local `media-mcp` (`media_probe`, `media_motion`, `media_beats`, `media_avsync`, `media_ocr`, `media_frames`, `media_image_quality`) so the AI agent inspects pixel evidence, temporal motion curves, OCR text integrity, and loudness before shipping.
3. **Graceful Multi-Engine Substrate:** Native Rust engines (`effectcraft-cli` 0.26.0, `filmcraft-cli` 0.21.0), Blender 5.3.0 headless GPU rendering, Chromium/Playwright, Inkscape, and FFmpeg run 100% locally with zero cloud render lock-in or proprietary subscription barriers.

**Architectural Weaknesses:**
1. **Six Partially Overlapping Video/Promo Pipelines Without Consolidation:** The codebase maintains `video.py` (MLT legacy), `video.render_filmcraft` (`fcproj.py`), `promo.py` (`v1` legacy backdrop+HTML+MLT/OTIO), `promo_v2.py` (`v2` EffectCraft+FilmCraft), and `scene_graph.py` (`ms scene`, hardcoding a `luxury-perfume-flacon` Blender preset in `storyboard.py:49`). This architectural sprawl inflates `promo.py` to 2,219 LOC and fragments bug fixes across paths. The experimental `remotion.py` renderer was removed during this evaluation because the project does not intend to use Remotion.
2. **Hard Cut-Per-Beat Topology in `promo_v2`:** Each beat compiles to an isolated `.ecproj` -> `.mp4` clip placed sequentially on FilmCraft Track V1 (`promo_v2_filmcraft.py:148-184`). That boundary makes true continuous-world motion (cross-beat element persistence, morphing portals, overlapping animation settle across cuts) structurally impossible inside `promo_v2`.
3. **Domain Coupling & Hardcoded Creative Assumptions:** Traces of an earlier luxury-perfume / dark-hero test case remain baked into core modules: `promo_music_sfx.py` names functions `build_luxury_sfx_cues` and auto-schedules `sub-drop-40hz` + `crystalline-impact-hit` + `magnetic-cap-click`; `storyboard.py:49` hardcodes `preset_geometry="luxury-perfume-flacon"`; `critique.py:159-212` assumes `primary`/`secondary` brand hexes represent dominant frame RGB luminance, penalizing intentional editorial light-mode beats (`#F4F7FC`) when `primary` is dark (`#0B1020`).
4. **Heavy Monolithic Subprocess Boundary Overhead:** Every single beat renders through Playwright Chromium startup + full EffectCraft CLI compile + full EffectCraft render + FilmCraft `.fcproj` batch CLI calls + FilmCraft export + FFmpeg BT.709 re-encode (`video.encode_with_loudness`). On a 7-beat 22.5s 1080p60 render, total wall time was **385 seconds (6m 25s)** even with zero `3D` Blender passes, and `render_promo_v2` still passes `intermediate_mp4` through an extra FFmpeg encode rather than streaming or direct EffectCraft/FilmCraft color metadata tags.

### 3.2 Concrete Technical & Code Bugs Observed Live

Every bug below was directly observed or verified in source code during the blind E2E test:

| # | Severity | Component / File:Line | Observed Failure & Root Cause |
| --- | --- | --- | --- |
| 1 | **High** | `src/media_studio/ledger.py:36`, `cli/assets.py:99`, `search.py` | **Broken SVG Search-to-Pull Workflow:** `ms assets search "sparkles" --class svg` succeeds and prints `next: ms assets pull <project> --search ... --index <n>`, yet `ms assets pull` rejects `--class svg` (defaults/validates against `ASSET_CLASSES = ("3d", "video", "audio", "music", "design")`) and exits 1 with `unknown asset class 'svg'`. |
| 2 | **High** | `src/media_studio/promo_storyboard.py` & `effectcraft_scene.py` | **Storyboard Scale/Camera Mismatch:** `render_custom_scene_frame` runs at `960x540` by default while `camera.position` Z (`-1350`) and HTML `card_width`/`card_height` remain unscaled 1080p pixel values (`1240x740`), causing cards and 3D text in `out/promo/storyboard.png` to zoom ~2x larger than the actual `1920x1080` render (`beat-03`/`beat-05` looked cropped/overlapping in storyboard vs clean in 1080p). |
| 3 | **High** | `submodules/media-mcp/media/media.py:2888-2895` | **Statistical Impossibility in `media_avsync`:** Verdict requires `share >= max(0.5, baseline_share + 0.15)` for `"synced"`, else `<= baseline_share + 0.05` triggers `"unsynced"`. Because our upbeat BGM + SFX track has `155` onsets in `22.5s` (`6.89/s`), random shuffled placement yields `baseline_share = 0.9469`. `0.9469 + 0.15 = 1.0969 > 1.0` — mathematically impossible to pass! Result: `87.5%` onset hit rate (`median 29.0 ms`) was condemned as `Verdict: unsynced`, failing `ms promo critique` (`exit=1`). |
| 4 | **High** | `src/media_studio/promo_music_sfx.py:111-223` & `audio.py:153-162` | **Double Tempo Drift & Beat Stretching:** `library list` tagged `bgm-online-4.wav` as `bpm:120` (actual librosa beat_track in `audio.py:161` returns `119.68 BPM`, while `media-mcp` `media_beats` detected `161.5 BPM` at 0.948 confidence). `snap_beats_to_music` snapped `2.8s/3.2s/3.4s` beats up to `2.53s/1.98s/4.00s`, stretching beats beyond hardcoded layer keyframe times (`3.2s`) and causing 5 static hold defects (`quiet_share 0.262`) until camera dicts were converted to relative duration mode. |
| 5 | **Medium** | `src/media_studio/promo_critique_checks.py:166-178` | **Unfiltered `media_avsync` Hard Block:** `ms promo critique` hard-fails with `severity: "error"` whenever `media_avsync` prints `Verdict: unsynced`, ignoring both `baseline_share >= 0.85` saturation and `promo-render-meta.json` authoritative beat-cut timestamps (violating the `media-create` skill's own guidance on `avsync` false negatives). |
| 6 | **Medium** | `submodules/media-mcp/media/server.py:1899-1903` & `media_frames` | **Timestamp Label Overlay Collision & Cache Overwrite:** `media_frames(at=[...], tile="individual", labels=True)` burns huge `00:00:21.000` monospace text directly across the top-left of the `1280px` frame (occluding icons/headlines), and re-running with `labels=False` overwrites the exact same cache filename (`000021-000.png`) without keying `labels` in the filename or cache. Also, `media_frames(..., at=float, window=float)` raises an uncaught `Error executing tool media_frames` when called concurrently right after another `media_frames` or with mismatched params (succeeded sequentially on retry). |
| 7 | **Medium** | `submodules/media-mcp/media/media.py:4656-4702` | **Photo-Bias in `media_image_quality`:** Brightness (`> 210` -> `poor`, `< 40` -> `poor`) is calibrated for natural photography, causing high-contrast dark-navy (`brightness 35.24`) and crisp white SaaS UI frames (`brightness 211.15`, `233.89`) to be classified as `Quality tier: poor` despite Laplacian sharpness `553-832` (`very sharp`). |
| 8 | **Medium** | `src/media_studio/effectcraft_scene.py:108-179` | **SVG Extrusion + `front_color` Clobbers Multi-Shape SVGs:** Setting `extrusion: true` with `front_color` on a composite SVG (`rect` + white `path`) applies uniform front fill across all shape sub-groups, turning the icon background and foreground waveform into one solid purple silhouette. Workaround required splitting background tile into HTML and stroke path into a separate SVG. |
| 9 | **Medium** | `src/media_studio/filmcraft.py:26`, `effectcraft.py:93`, `cli/doctor.py`, `~/.config/opencode/media-engines.json` | **Version Pinning & Module Size Drift (Fails Full Suite):** `ms doctor --deep` warns `engine filmcraft FAIL` (`0.15.0` missing) and `engine effectcraft FAIL` (`0.24.1` missing) while running `0.21.0` and `0.26.0`, causing `tests/test_tools.py::test_deep_checks_reports_engines_from_config` to fail in full `verify_pipeline.py`; `media_studio/promo.py` (`2,219` LOC), `effectcraft.py` (`2,047` LOC), `svg_kit.py` (`1,725` LOC), and 11 other modules exceed the 600-line ceiling declared in `feature-dev-workflow`. |
| 10 | **Low/Medium** | `src/media_studio/promo.py:2218`, `promo_v2.py:529-534`, `AGENTS.md`, `library.py:173` | **Inconsistent Telemetry, Deprecations & Planning State:** `qc_promo` reports `render_path: "unknown"` and `engine_version: null` for `promo_v2` renders even though `filmcraft-cli 0.21.0` and `effectcraft-cli 0.26.0` ran; `library.py:173` emits 654 `datetime.utcnow()` deprecation warnings across pytest; `docs/ARCHITECTURE.md` still shows generic scaffold boilerplate (`API Gateway / Reverse Proxy`, `Persistent Database`), `.planning/README.md` shows `01-architecture-mvp.md` as `Draft`, and the working tree carries ~60 uncommitted modified/untracked files from in-flight Promo v2 work. |
| 11 | **High** | `src/media_studio/video.py:592`, `scene_graph.py:497` | **Two-Pass `loudnorm` Crash on Silent Clips (Fails Full Suite):** When `encode_with_loudness` runs two-pass FFmpeg `loudnorm` on a silent audio stream (measured `measured_I = -inf`), FFmpeg aborts with exit `222` (`Value -inf for parameter 'measured_I' out of range [-99 - 0]`). Directly breaks `tests/test_pipeline_e2e.py::test_heterogeneous_scene_graph_assembly_and_critique` during full `verify_pipeline.py`. |

### 3.3 Code Quality & Maintainability Metrics

| Metric | Measurement | Standard / Target | Gap Analysis |
| --- | --- | --- | --- |
| `src/media_studio/` size | `125` files, `46,075` LOC | Modular `< 600` LOC per file | `14` files exceed `600` LOC (`promo.py` 2,219; `effectcraft.py` 2,047; `svg_kit.py` 1,725) |
| `submodules/media-mcp/media/` size | `6` files, `9,657` LOC | Modular `< 600` LOC per file | `media.py` (`4,702` LOC) and `server.py` (`3,493` LOC) are severe monoliths |
| Fast Verification Gate | `verify_pipeline.py --fast` (`ruff`, 8 core suites) | Pass cleanly | **PASS** (`exit 0`; `sync_backlog_status.py --check` exit 0) |
| Full Verification Gate | `verify_pipeline.py` (`1,092` of `1,131` collected, `598s`) | Pass cleanly | **FAIL (`exit 1`)**: `1,082` passed, `8` skipped, **`2` failed** (`test_heterogeneous_scene_graph_assembly_and_critique`, `test_deep_checks_reports_engines_from_config`) + `654` `utcnow()` warnings |
| `media-mcp` local test venv | `submodules/media-mcp/media/.venv` | Isolated test runner | `media/.venv` path missing (system/other venv used by gateway); `media-mcp` unit tests not run by parent `verify_pipeline.py` |
| Uncommitted Repo Hygiene | `25` modified + `36` untracked files | Clean feature branches | Large amount of Promo v2 code (`promo_v2.py`, `effectcraft_scene.py`, etc.) is currently uncommitted in working tree |

### 3.4 Non-Technical Evaluation (UX, Ergonomics, Documentation & Creative Agency Fit)

1. **High Cognitive & Discovery Friction for New Users or Agents:**
   - Achieving a high-craft render required reading `effectcraft_scene.py`, `effectcraft_scene_helpers.py`, `effectcraft_scene_text.py`, `promo_v2.py`, and `promo_music_sfx.py` directly because `effectcraft_scene`'s exact JSON schema (`stage`, `lights`, `camera`, `layers[]`, `text_animator`, `color_sweep`, `color_wave`, `dpr` auto-scaling) is not formally validated by a JSON Schema or CLI `--schema` command.
   - `ms promo plan` creates a legacy v1 5-beat template plan (`saas-feature-card`), forcing manual hand-writing of a 650-line JSON `promo-plan.json` for `composer: "v2"` custom scenes.
2. **Documentation & Reality Divergence:**
   - `README.md` still highlights Phase 1 `mlt`/`melt` as the main video path, while `AGENTS.md` and `media-studio` skill point to FilmCraft + EffectCraft, `docs/ARCHITECTURE.md` is still an uncustomized web-API template (`HTTP / WebSocket`, `Persistent Database`), and `ms doctor` complains about old pinned binary paths (`0.15.0` / `0.24.1`) even when newer versions (`0.21.0` / `0.26.0`) are installed and working.
3. **Creative Control vs. Opinionated Automation:**
   - `promo_v2` imposes opinionated defaults without granular opt-outs: `snap_beats_to_music` alters authored beat durations unpredictably when librosa mis-tracks double-time (`119.68` vs `161.5`), and `build_luxury_sfx_cues` injects 38 aggressive cinema impacts/risers/swishes automatically even on a clean minimalist SaaS ad where 8-12 subtle foley accents would sound far more premium.
4. **Slow Iteration Loop at 60 fps:**
   - Full `1920x1080@60fps` render takes `~6.5` minutes for `22.5s` (`~17x` slower than real-time), and `9:16` + `16:9` dual render doubles that to `~13` minutes without a quick per-beat incremental MP4 preview or cached GPU composite pass.

---

## 4. Comparison With Agentic Video Editing Ecosystem (2025–2026)

To benchmark `media-studio` against industry and open-source peers, external searches evaluated contemporary programmatic motion graphics and agentic video systems across four categories:

| Project / Ecosystem | Primary Paradigm | Motion Graphics Ceiling | Agentic Closed-Loop QA | Local-First / NLE Interop | Key Takeaway vs `media-studio` |
| --- | --- | --- | --- | --- | --- |
| **Remotion + Agent Skills** (`remotion.dev`) | React/TypeScript `useCurrentFrame()` + CSS/WebGL/Three.js + Chromium | **Very High** for continuous UI animations, animated SVG charts, live scrolling mockups, CSS/Canvas shaders | Live Remotion Studio browser preview; relies on agent screenshot checks (lacks built-in LUFS/beat-sync/OCR critique gates) | Yes (local Chromium render); no native NLE project export | Remotion lets UI mockups *animate internally* every frame; `media-studio` renders HTML cards through Playwright snapshots, and its short-lived experimental `remotion.py` renderer was removed because the project does not intend to adopt Remotion |
| **Motion Canvas** (`motion-canvas/motion-canvas`) | TypeScript generator coroutines (`yield*` tweening, Signals, SVG morphing) | **Very High** for vector/diagram/algorithm explainers, smooth continuous spatial camera transitions | Visual live-editor server; no native audio LUFS or AV-sync MCP | Yes (local Vite editor); video export only | Coroutine sequencing allows overlapping cross-scene continuous motion without cut-per-beat boundaries |
| **HyperFrames (`heygen-com/hyperframes`) & OpenFilm (`openfilm/openfilm`)** | Agent-authored HTML/CSS/GSAP/web-native motion components + live studio co-editing | **High** for SaaS UI promos (live DOM interaction + GSAP timelines) | Visual frame self-inspection loop | Local web render; OpenFilm offers live human+agent pane | Directly validates `media-studio`'s HTML-to-video direction, but executes *live DOM animation per frame* cleanly without static card freeze |
| **OpenCut (`OpenCut-app/OpenCut`) & Pireel (`pireel/pireel`)** | Rust/WASM/WGPU NLE + Next.js UI + MCP server control | Medium (timeline NLE + captions/effects; less procedural 3D motion) | Transcript + timeline state MCP | Yes + Premiere/Resolve export (`Pireel`) | Mirrors `media-studio`'s FilmCraft Rust/WGPU + MCP strategy; `media-studio` has a *stronger* dual-engine architecture because EffectCraft adds true AE-class 3D compositing + Blender 5.3.0 |
| **DaVinci Resolve MCP / Premiere Filmit MCP / `agentic-video-editor`** | LLM driving external GUI NLE or FFmpeg multi-agent ensemble | Dependent on manual AE/Fusion templates or raw footage | Frame grabs + LLM review | Requires proprietary/heavy GUI runtime (`Resolve Studio` / `Adobe`) | `media-studio` is dramatically more portable, deterministic, license-clean, and headless-CI testable on Linux |

**Strategic Differentiation of `media-studio` + `media-mcp`:**
Among open-source agentic media systems, `media-studio` has the **strongest compliance and verification stack** (REUSE SPDX asset ledger, EBU R128 mastering, BT.709 enforcement, `media-mcp` signal analytics: librosa rhythm, optical motion energy curve, Tesseract OCR, BRISQUE/sharpness IQA, and Dual-Gate critique). Where peers like **Remotion**, **Motion Canvas**, and **HyperFrames** pull ahead visually on SaaS UI promos is **continuous multi-beat canvas continuity** and **live-animated DOM/WebGL UI components** (rather than static PNG snapshots).

### 4.2 Storytold Craft Suite Expansion Analysis (`github.com/storytold`, Verified 2026-12-01)

A direct repository audit of `github.com/storytold` (owner of `FilmCraft` and `EffectCraft`) revealed that `media-studio` currently integrates only **2** of a broader suite of pure-Rust, local-first, headless-CLI + MCP-native creative applications. Every candidate below ships pre-built `linux-x86_64.tar.gz` binaries, a uniform JSON command registry (`<app>-cli run`), an interactive bridge (`--control <port>`), and a sandboxed MCP server (`<app>-cli mcp`):

| Storytold App | Latest Release (2026-12-01) | Role & Verified Capabilities | `media-studio` Gap Closed | Adoption Tier |
| --- | --- | --- | --- | --- |
| **`SoundCraft`** (`storytold/soundcraft`) | `v0.21.0` (4,637 stars) | Pro-Tools-class pure-Rust DAW: multitrack Edit/Mix windows, 10 inserts + 10 sends/track, busses, VCAs, EQ/dynamics plugins, breakpoint automation, MIDI piano roll, built-in **subtractive synth, drum synth & sampler**, headless bounce (`WAV/AIFF/FLAC` stems), `soundcraft-cli` + MCP. | Replaces rigid Python/FFmpeg audio graphs (`sfx_synth.py`, `build_luxury_sfx_cues` stacking 38 flat cues -> `LRA 1.1 LU`) with true DAW bus mixing, sidechain ducking, editable audio project export, and 100% original synthesized UI SFX/stingers. | **Tier 1 (High ROI)** |
| **`FigCraft`** (`storytold/figcraft`) | `v0.19.0` (5,612 stars) | Figma-class pure-Rust UI design & prototyping: flex/grid auto-layout, components & variants, design variables (Light/Dark modes), vector networks, Smart Animate prototypes, `figcraft-cli render --scale 2` / `export --format svg`, 400+ commands + MCP. | Eliminates slow, brittle hand-coded HTML/Playwright card rendering for SaaS promos; syncs `project.yaml` brand tokens into Light/Dark variable modes and outputs overflow-free 2x PNG or layered SVG assets straight into EffectCraft. | **Tier 1 (High ROI)** |
| **`VectorCraft`** (`storytold/vectorcraft`) | `v0.25.1` (12,232 stars) | Illustrator-class pure-Rust vector suite: Pathfinder booleans, Gradient Mesh, Live Blends, Envelope Distort, 3D Revolve, Perspective Grids, clean multi-artboard SVG/PDF/PSD/PNG export, `vectorcraft-cli` + MCP. | Replaces the 1,725-LOC string-built `svg_kit.py` + Inkscape headless calls; enables art-directed vector illustrations, glowing ribbons, and Supahub-style portal sparkle masks directly consumable by EffectCraft `edit.pasteSvg` / `trim`. | **Tier 1 (High ROI)** |
| **`PhotoCraft`** (`storytold/photocraft`) | `v0.23.1` (82,387 stars) | Photoshop-class raster/layer compositor: 16 live adjustment layers, layer styles (Glow, Bevel, Drop Shadow, Gradient Overlay), Blur Gallery, vector masks, real `.psd` round-trip, 500+ CLI/MCP commands (`photocraft-cli run`). | Upgrades `ms design` raster post-processing beyond raw ImageMagick (`magick`), adding non-destructive layered thumbnails, YouTube covers, and editable `.psd` deliverables. | **Tier 2 (Design Pillar)** |
| **`DesignCraft`** (`storytold/designcraft`) | `v0.22.0` (5,450 stars) | InDesign-class page/editorial layout engine: multi-column grids, hyphenated typography, PDF/X-4, PNG, `.pptx`, and IDML export, CLI + MCP. | Extends `ms design` for posters, editorial lookbooks, brand sheets, and multi-page visual collateral without raw SVG layout hacks. | **Tier 2 (Design Pillar)** |
| **`MaterialCraft`** (`storytold/materialcraft`) & **`TextureCraft`** (`storytold/texturecraft`) | `v0.4.1` (479 stars) / `v0.6.1` (805 stars) | Substance Designer/Painter-class procedural PBR node graphs (`16px` to `8K`, 16-bit PNG base color/normal/roughness/metallic/height/AO) and 3D layered mesh painting/baking (`GLB/FBX/USD/OBJ` -> textured `GLB/USD` + GPU path-traced `render`), CLI + MCP. | Upgrades `ms 3d` / Blender 5.3.0 (`stage_3d.py`): lets agents synthesize bespoke anodized metal, frosted obsidian glass, and painted product textures headlessly instead of relying solely on stock Poly Haven downloads. | **Tier 2 (3D Pillar — Early Alpha)** |
| **`AniCraft`** (`storytold/anicraft`) | `v0.3.0` (578 stars) | 2D vector animation editor (Flash/Animate-class): timeline, nested symbols, classic tweens, **shape tweens (arbitrary vector contour morphing)**, SVG import, headless export to PNG sequences, SVG frames, **Lottie**, sprite sheets, GIF, MP4/WebM via FFmpeg + MCP. | Directly addresses Supahub-style organic vector shape morphing and lively 2D micro-icon animations that flat HTML cards cannot express. Still `v0.3.0` alpha — adopt as an optional/experimental EffectCraft asset generator. | **Tier 2 (Watchlist — Alpha)** |
| **`LightCraft`** (`storytold/lightcraft`) | `v0.22.0` (16,608 stars) | Lightroom-class non-destructive photo/RAW developer: 3-way cinematic color wheels, tone curves, 41 filmic presets, AI masking/culling, CLI + MCP (`lightcraft --control`). | Optional enhancement for photo-heavy campaigns (developing hero product stills and batch color-matching reference shots); low priority for pure SaaS motion graphics. | **Tier 3 (Optional)** |

**Shared Craft Infrastructure & Scope Guardrails:**
- **Shared Driver Opportunity:** All Craft apps share identical architectural conventions (command registry + headless `<app>-cli` + `--control` JSON bridge + sandboxed `--automation-read-root`/`--automation-write-root` MCP + shared `storytold/craft-fonts`). Rather than replicating 2,000-LOC per-app wrappers like `effectcraft.py`, `media-studio` should extract one generic `craft_adapter.py` driver so each additional Craft app needs only a thin (~100-150 LOC) domain module.
- **Explicitly Out of Scope (YAGNI):** `WordCraft`, `GridCraft`, `PdfCraft`, `CADCraft`, `StencilCraft`, `DeckCraft` (unless slide-to-video is added later), and `AutoCraft` (GitHub backlog triage harness) sit outside `media-studio`'s media production scope and should not be integrated.

---

## 5. Actionable Recommendations & Development Roadmap

### P0 — Fix Immediately (Bugs Blocking Correctness & Trust)

1. **Fix `media_avsync` High-Density Onset Saturation (`submodules/media-mcp/media/media.py:2888-2895`):**
   - Replace naive `baseline_share + 0.15` fixed additive gate (which breaks whenever `baseline_share > 0.85`) with a statistical enrichment / distance metric: e.g. compare observed median cut-to-nearest-onset distance against shuffled Monte Carlo median distance (effect size / z-score) plus beat-phase clustering near `0.0/1.0`, or clamp to `"inconclusive"` when `baseline_share >= 0.80` (as an edit cannot statistically beat a near-1.0 random hit floor).
   - In `src/media_studio/promo_critique_checks.py:166-178`, pass `promo-render-meta.json` `beat_ranges` starts to `edl.sync_check` (or cross-check `sync.json` `median_distance_s <= 0.05` and `baseline_share >= 0.80`) before emitting a blocking `error`.
2. **Fix `ms assets pull --class svg` / Ledger Asset Class Parity (`src/media_studio/ledger.py:36`, `cli/assets.py`):**
   - Map `svg` search results to asset class `design` automatically inside `ms assets pull` (or register `svg` as a valid alias/subclass in `ASSET_CLASSES`) so the command suggested by `ms assets search --class svg` works end-to-end.
3. **Fix Storyboard Resolution Scaling in `promo_storyboard.py`:**
   - Render custom `effectcraft_scene` storyboard previews at `1920x1080` (`1080x1920` for `9:16`) using EffectCraft's `scale=0.5` (`max_side=960`) output flag instead of setting `width=960, height=540` inside `comp.new`, or scale camera Z and HTML card pixel sizes proportionally to `width / 1920.0`. Gate 1 storyboards must match final framing 1:1.
4. **Fix `media_frames` Label Cache Key Collision & Burn-In Intrusiveness (`submodules/media-mcp/media/server.py`):**
   - Include `_l1`/`_l0` (and `max_edge`) in individual frame cache filenames so toggling `labels=False` never silently collides with a `labels=True` file, and shrink `drawtext` font size / add a translucent bottom-corner pill instead of giant top-left text overlapping content. Also inspect concurrency safety in `_frames_work` for `at=float, window=float`.
5. **Guard Two-Pass `loudnorm` Against Silent Tracks (`src/media_studio/video.py:592`):**
   - Detect non-finite `measured_I` (`-inf`) or `measured_TP` before emitting two-pass `loudnorm` filter parameters and fall back cleanly to single-pass copy/encode on silent audio streams, fixing `test_heterogeneous_scene_graph_assembly_and_critique`. Also update `~/.config/opencode/media-engines.json` and `doctor` checks to match installed `filmcraft-cli 0.21.0` / `effectcraft-cli 0.26.0` (fixing `test_deep_checks_reports_engines_from_config`).

### P1 — High-ROI Visual & Audio Craft Upgrades (Closing the Gap to Supahub & Sberbank)

6. **Support Animated Video/Web Layers Inside `effectcraft_scene` (`type: "html_video"` or `animate_html: true`):**
   - `effectcraft_scene.py:96-107` currently captures HTML cards as a **single frozen PNG** (`render_html_still_png`). When a card specifies `animate_html: true` (or `duration`), render it via `html_motion.render_html_motion(..., transparent=True)` into an alpha `.mov` and import it into EffectCraft `advanced3D` so UI dashboards can scroll lists, update live charts, animate button hovers, and reveal drawers *simultaneously* with 3D camera movement — matching Sberbank and Supahub.
7. **Add Master-Comp Continuous World Mode (`continuous_world` / Persistent Layers Across Beats):**
   - Allow `promo_v2` (or `effectcraft_scene`) to render an entire multi-beat sequence or overlapping bridge transitions inside a **single continuous `.ecproj` composition** (or pass shared layer exit-to-entry state across beats with portal scale-masks like Supahub's expanding 4-point sparkle wipe), eliminating hard visual restarts between adjacent dark/light scenes.
8. **Integrate `SoundCraft` (`v0.21.0`) & De-Couple Audio Mixing (`promo_music_sfx.py`):**
   - Split `build_luxury_sfx_cues` into selectable sound profiles (`minimal-saas`, `luxury-cinematic`, `kinetic-amv`, `none`), cap automatic foley density per beat (`<= 1.2 cues/s`), preserve musical dynamic range (`LRA >= 3.0 LU` instead of `1.1 LU` brickwall), and reconcile `audio.analyze_rhythm` with `media-mcp`'s `rhythm/` pipeline so BPM detection (`161.5 BPM` vs `119.68 BPM`) never splits between `snap_beats_to_music` and `media_avsync`.
   - Adopt **`soundcraft-cli`** as the native multitrack DAW backend for `ms audio` / `promo_v2` mixing so agents can synthesize clean UI pops/melodic stingers with SoundCraft's built-in synth/sampler, apply real bus compression + send reverb + breakpoint automation, and bounce editable stems + master WAVs alongside `.fcproj`/`.ecproj`.
9. **Integrate `FigCraft` (`v0.19.0`) & `VectorCraft` (`v0.25.1`) for Native UI Cards & Vector Art:**
   - Add `type: "figcraft"` / `type: "vectorcraft"` asset sources inside `promo_v2` and `ms design`: sync `project.yaml` brand tokens into `FigCraft` Light/Dark variable modes to render crisp, auto-layout-guaranteed 2x UI mockups without spawning Playwright Chromium, and use `VectorCraft` to replace brittle hand-built `svg_kit.py` paths and Inkscape raster calls with clean art-directed SVG logos, blends, and portal masks for EffectCraft.
10. **True 3D Hybrid Blender + UI Mockup Integration (`stage_3d.py` + `promo_v2`):**
    - Generalize `stage_3d.py` beyond `luxury-perfume-flacon` to expose parametric **curved phone/laptop/glass-slab 3D device rigs** and **refractive glass orb/lens overlays** driven by rendered HTML/FigCraft UI textures in Blender 5.3.0 (`Cycles`/`EEVEE`), unlocking Sberbank-caliber deformable screens and optical refraction.
11. **Calibrate `media_image_quality` and `critique_palette` for Motion Graphics UI (`critique.py`, `media-mcp/media/media.py`):**
    - Separate photographic vs UI/graphics quality profiles in `media_image_quality` (stop flagging crisp `#F4F7FC` light UI or `#0B1020` dark UI as `poor` based on `brightness 40..210` photo thresholds), and evaluate `critique_palette` against a *palette cluster set* (allowing both `surface`/`light` and `primary`/`dark` editorial beats without false off-palette errors).

### P2 — Architecture, DX & Maintainability Modernization

12. **Extract Unified `craft_adapter.py` Base Driver & Consolidate Overlapping Pipelines:**
    - Build one shared Rust Craft CLI/MCP adapter (`craft_adapter.py`) covering binary discovery, JSON command batching, `--control` bridge handshakes, and `--automation-read-root`/`--automation-write-root` sandboxing so `FilmCraft`, `EffectCraft`, `SoundCraft`, `FigCraft`, `VectorCraft`, and future Craft apps avoid repeating 1,000–2,000 LOC boilerplate.
    - Formally deprecate or isolate legacy `promo.py` (`v1`, 2,219 LOC) and `mlt.py` (`1,119` LOC) behind a `legacy/` namespace; extract `promo_v2` + `effectcraft_scene` schema contracts into `schemas/promo-plan-v2.schema.json` with `ms promo plan --composer v2 --validate`.
    - Split `submodules/media-mcp/media/media.py` (`4,702` LOC) and `server.py` (`3,493` LOC) into domain modules (`probe.py`, `motion.py`, `rhythm.py`, `iqa.py`, `ocr.py`, `avsync.py`) under the `< 600` LOC ceiling.
13. **Expand Optional Craft Suite Adapters for Design, 3D Materials & 2D Shape Morphing:**
    - **`PhotoCraft` (`v0.23.1`) & `DesignCraft` (`v0.22.0`):** Optional `ms design` backends replacing ImageMagick post-processing for layered thumbnails (`.psd`) and multi-page posters/lookbooks (`PDF/X-4`).
    - **`MaterialCraft` (`v0.4.1`) & `TextureCraft` (`v0.6.1`):** Optional `ms 3d` PBR material/texture generators feeding Blender 5.3.0 custom product shaders (`16-bit` PBR maps + textured `.glb`/`.usd`).
    - **`AniCraft` (`v0.3.0`, experimental):** Track maturity for 2D vector shape-tween morphing and Lottie/alpha-PNG micro-animation loops imported as EffectCraft layers.
14. **Optimize 60 fps Render Speed & Eliminate Double Encoding:**
    - Add beat-level content-hash caching (`compute_beat_cache_key` already exists in `promo.py:415` but is bypassed for `custom_scene` cache hits when debugging/iterating individual beats), parallelize independent card captures + per-beat EffectCraft renders, and avoid the redundant FFmpeg re-encode after `filmcraft-cli export` by passing BT.709 color tags directly into FilmCraft export (`-color_range tv -color_space bt709`).
15. **Synchronize Docs, Doctor Version Checks & Git Hygiene:**
    - Update `docs/ARCHITECTURE.md` (currently generic web-API boilerplate), `README.md` (still MLT-centric), and `ms doctor` pinned binary checks (`filmcraft-0.15.0` -> `>=0.21.0`, `effectcraft-0.24.1` -> `>=0.26.0`), and organize/commit the 60+ uncommitted Promo v2 working-tree changes cleanly via feature branches and `verify_pipeline.py`.

---

## Appendix A: Artifact & Evidence Index

- **E2E Project Root:** `/home/superbypassudin/.local/state/opencode-work/media-studio-e2e/pulseflow-promo`
- **Final 60fps Deliverable:** `/home/superbypassudin/.local/state/opencode-work/media-studio-e2e/pulseflow-promo/out/video/master-16x9.mp4`
- **Editable Native Engines Output:**
  - FilmCraft Timeline: `/home/superbypassudin/.local/state/opencode-work/media-studio-e2e/pulseflow-promo/out/promo/master-16x9.fcproj`
  - OpenTimelineIO Interchange: `/home/superbypassudin/.local/state/opencode-work/media-studio-e2e/pulseflow-promo/out/promo/master-16x9.otio`
- **QC, Critique & Contact Sheets:**
  - `ms promo qc` JSON: `/home/superbypassudin/.local/state/opencode-work/media-studio-e2e/promo-qc-final.json`
  - `ms promo critique` JSON: `/home/superbypassudin/.local/state/opencode-work/media-studio-e2e/promo-critique-final.json`
  - `ms see` Contact Sheet: `/home/superbypassudin/.local/state/opencode-work/media-studio-e2e/pulseflow-promo/out/promo/see-sheet-final.png`
  - Render Metadata: `/home/superbypassudin/.local/state/opencode-work/media-studio-e2e/pulseflow-promo/out/promo/promo-render-meta.json`
- **`media-mcp` Cache Entries Inspected:**
  - PulseFlow Final (`49f193d937c05f49`): `~/.cache/media-mcp/entries/49f193d937c05f49/{motion.json,beats.json,sync.json,music.json}`
  - Reference A — Supahub (`1bb912920edec12e`): `~/.cache/media-mcp/entries/1bb912920edec12e/{motion.json,beats.json,sync.json,music.json}`
  - Reference B — Sberbank (`b19c8da9e5458c5c`): `~/.cache/media-mcp/entries/b19c8da9e5458c5c/{motion.json,beats.json,sync.json,music.json}`



