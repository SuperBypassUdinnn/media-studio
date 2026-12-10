# Round 2 E2E Remediation, Native Bezier Choreography & Live-Engine Integration Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Resolve all 13 Round 2 E2E findings (`R2-1` to `R2-13`) and the 3 residual Round 1 gaps across `submodules/media-mcp` and `media-studio`, replacing mocked-only binary assumptions with native Bezier easing, narrative camera choreography, GPU Cycles 3D device rigs, working `prores_ks` HTML video layers, SoundCraft primary audio mixing, variant-driven `design` Craft backends, `xdist`-isolated Inkscape queries, and an opt-in `@pytest.mark.engine` live smoke suite.

**Architecture:** Fixes execute in four sequential waves. Wave 1 lands `R2-9` inside `submodules/media-mcp` on its own PR first; Waves 2–4 implement `media-studio` fixes in focused feature units, splitting only `src/media_studio/design.py` (`643` LOC -> `< 600` LOC via `design_checks.py`) while leaving unrelated monoliths untouched. Every native CLI adapter change pairs offline unit coverage with an opt-in `@pytest.mark.engine` test against real installed binaries.

**Tech Stack:** Python 3.12+, `effectcraft-cli 0.26.0`, `filmcraft-cli 0.21.0`, `soundcraft-cli 0.21.0`, `figcraft-cli 0.19.0`, `vectorcraft-cli 0.25.2`, `photocraft-cli 0.24.1`, `designcraft-cli 0.22.0`, Blender `5.3.0` (`CYCLES` / `BLENDER_EEVEE`), Inkscape `1.4.4`, FFmpeg `n9.1`, Playwright Chromium, `pytest`, `ruff`, `vulture`.

**Spec:** `docs/superpowers/specs/2026-12-08-e2e-round2-fixes-and-choreography-design.md`

## Global Constraints

- Every new or modified Python module under `src/media_studio/` and `submodules/media-mcp/media/` MUST stay strictly under **600 lines**, start with an architectural header (`Purpose`, `Data & Logic Flow`, `Key Components`), and keep 2 blank lines between top-level declarations.
- Only `src/media_studio/design.py` (`643` LOC) is split in this cycle; the remaining 8 `> 600` LOC modules stay unchanged unless required by a task's scope.
- Changes inside `submodules/media-mcp/` MUST be reviewed, tested (`media/.venv/bin/python scripts/verify_pipeline.py`), and merged in the submodule repo before advancing the submodule pointer in `media-studio`.
- Update `docs/ARCHITECTURE.md` alongside `src/media_studio/**` changes (`doc_drift_check.py --check`) and keep `verify_pipeline.py` green before any commit.
- Author all code, docstrings, tests, schemas, and documentation in formal technical English with zero decorative icons, emojis, or speculative abstractions.

## Review Focus

- **Concurrent BRISQUE thread safety (`R2-9`):** Verify 8 simultaneous `media_image_quality` workers never race inside `libsvm` `_brisque_model` initialization or `.score(rgb)` inference.
- **`continuous_world` double-offset clock (`R2-1`):** Verify beat `k >= 1` layers with `layer.timing` `start = t_offset` evaluate animated properties cleanly inside `[t_offset, t_offset + beat_dur]` rather than stalling until `2 * t_offset`.
- **High-DPI static scale vs keyframe list (`R2-5`):** Verify `scale_anim_for_dpr` handles numeric `[sx, sy, 100]` vectors, keyframe lists `[{"t": ..., "v": ...}]`, and `{"start": ..., "end": ...}` dicts identically without throwing `TypeError`.
- **DesignCraft arg placement & blank-canvas guard (`R2-4`):** Verify `--scale`/`--pdf-options` precede `--export` on `designcraft-cli` and `--backend photocraft|designcraft` fails non-zero on missing/blank renders while emitting `design-qc.json`.
- **SoundCraft fallback & `render_path` telemetry (`R2-7`):** Verify `promo_v2` routes SoundCraft's bounced WAV into FilmCraft when valid, falls back cleanly to FFmpeg stems when SoundCraft fails or outputs silence, and propagates `"gpu"`/`"cpu"` `render_path` into `qc_report`.

---

## Wave 1: `submodules/media-mcp` Thread Safety

### Task 1: Serialize BRISQUE Init & Inference in `media-mcp` (`R2-9`)

**Files:**
- Modify: `submodules/media-mcp/media/iqa.py:160-189`
- Modify: `submodules/media-mcp/tests/test_image_quality.py`

**Interfaces:**
- Produces: Thread-safe `_brisque_score(img) -> float | None` guarded by `_BRISQUE_LOCK: threading.Lock`.

- [ ] **Step 1: Write failing concurrency test in `submodules/media-mcp/tests/test_image_quality.py`**

```python
def test_brisque_score_is_serialized_under_concurrent_threads(
    tmp_path: Path, monkeypatch
) -> None:
    from concurrent.futures import ThreadPoolExecutor
    import time
    from media import iqa

    active = 0
    overlap = False

    class GuardedBrisque:
        def score(self, rgb) -> float:
            nonlocal active, overlap
            active += 1
            if active > 1:
                overlap = True
            time.sleep(0.02)
            active -= 1
            return 22.5

    monkeypatch.setattr(iqa, "_brisque_model", GuardedBrisque())
    p = tmp_path / "ui.png"
    _write_checkerboard(p, 200, 200)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: iqa.image_quality(p, profile="ui"), range(8)))
    assert all(r["metrics"]["brisque_score"] == 22.5 for r in results)
    assert overlap is False
```

- [ ] **Step 2: Run test to verify it fails (`AssertionError: assert True is False`)**

Run: `(cd submodules/media-mcp && media/.venv/bin/python -m pytest tests/test_image_quality.py -k concurrent -v)`

- [ ] **Step 3: Guard `_brisque_model` lazy creation and `.score(rgb)` with `_BRISQUE_LOCK = threading.Lock()` in `submodules/media-mcp/media/iqa.py`**
- [ ] **Step 4: Run `media/.venv/bin/python scripts/verify_pipeline.py` inside `submodules/media-mcp` and confirm `exit=0`, then commit/PR/merge to `media-mcp` `main` before parent tasks.**

---

## Wave 2: P0 Native CLI & Storyboard Parity (`media-studio`)

### Task 2: Fix `continuous_world` Double-Offset Timing & Bridge Camera/Stage (`R2-1`)

**Files:**
- Modify: `src/media_studio/effectcraft_scene_world.py:147-307`
- Modify: `tests/test_effectcraft_scene.py`

**Interfaces:**
- Consumes: `effectcraft_scene.build_custom_scene_commands`
- Produces: `_rewrite_beat_commands(...)` preserving layer-local keyframe timestamps (`0..beat_dur`) when `layer.timing` `start = t_offset`, plus shared `__WorldCam` bridge trajectory and background cross-tween inside `build_continuous_world_commands(...)`.

- [ ] **Step 1: Write failing unit tests in `tests/test_effectcraft_scene.py`**

```python
def test_continuous_world_keeps_layer_local_key_times_with_start_offset(tmp_path: Path) -> None:
    s0 = {"stage": {"background": "#071410"}, "layers": [{"type": "text", "name": "A", "text": "ONE", "animate": {"pos": {"start": [0.4, 0.5, 0], "end": [0.5, 0.5, 0]}}}]}
    s1 = {"stage": {"background": "#F4F7F4"}, "layers": [{"type": "text", "name": "B", "text": "TWO", "animate": {"pos": {"start": [0.3, 0.5, 0], "end": [0.5, 0.5, 0]}}}]}
    cmds = effectcraft_scene_world.build_continuous_world_commands([(s0, 2.0, "portal_wipe"), (s1, 2.0, "portal_wipe")], width=1920, height=1080, fps=30.0, scratch=tmp_path)
    b1_keys = [c for c in cmds if c["id"] == "prop.addKey" and str(c["params"].get("layer", "")).startswith("w01_")]
    assert b1_keys and all(float(c["params"]["time"]) <= 2.0 for c in b1_keys)
    timings = [c for c in cmds if c["id"] == "layer.timing" and "w01_B" in (c["params"].get("layers") or [])]
    assert timings and timings[0]["params"]["start"] == pytest.approx(2.0)
```

- [ ] **Step 2: Run test (`pytest tests/test_effectcraft_scene.py -k continuous_world_keeps_layer_local -v`) to verify failure (`4.0 <= 2.0` fails)**
- [ ] **Step 3: Update `_rewrite_beat_commands` to leave `prop.addKey` times in layer-local beat seconds while shifting `layer.timing` (`start`, `in`, `out`) by `t_offset`, and bridge adjacent `world_group` beats via continuous camera handoff and background opacity cross-tween in `build_continuous_world_commands`.**
- [ ] **Step 4: Run `pytest tests/test_effectcraft_scene.py -q` and `ruff check src/media_studio/effectcraft_scene_world.py`.**

---

### Task 3: Fix `html_video` Transparent ProRes 4444 Codec (`R2-2`)

**Files:**
- Modify: `src/media_studio/html_motion.py:138-193`
- Modify: `tests/test_html_motion.py`

**Interfaces:**
- Produces: `_encode_frames(...)` emitting `-c:v prores_ks -profile:v 4444 -pix_fmt yuva444p10le -vendor apl0` when `transparent=True`.

- [ ] **Step 1: Write/update failing assertion in `tests/test_html_motion.py` asserting `_encode_frames(..., transparent=True)` passes `prores_ks` and `yuva444p10le` instead of `png` / `rgba`.**
- [ ] **Step 2: Run `pytest tests/test_html_motion.py -v` to confirm failure (`'png' != 'prores_ks'`).**
- [ ] **Step 3: Update `_encode_frames` in `src/media_studio/html_motion.py` to encode `transparent=True` via `prores_ks` (`4444`, `yuva444p10le`, `-vendor apl0`).**
- [ ] **Step 4: Run `pytest tests/test_html_motion.py tests/test_effectcraft_scene.py -q` and `ruff check`.**

---

### Task 4: Fix Static DPR Scaling, Storyboard Diagnostics, `camera.pos` Alias, `FigCraft` Opaque Vars & Inkscape Isolation (`R2-5`, `R2-6`, `R2-11`)

**Files:**
- Modify: `src/media_studio/effectcraft_scene_text.py:88-103`
- Modify: `src/media_studio/promo_storyboard.py:108-128`
- Modify: `src/media_studio/effectcraft_scene.py:406-488`
- Modify: `src/media_studio/figcraft.py:150-161`
- Modify: `src/media_studio/fonts.py:281-312`
- Modify: `src/media_studio/design.py:341-366`
- Modify: `tests/test_figcraft_vectorcraft.py`, `tests/test_effectcraft_scene.py`, `tests/test_design.py`, `tests/test_promo_polish.py`

**Interfaces:**
- Produces:
  - `scale_anim_for_dpr(anim: Any, dpr: float) -> Any` supporting static `[sx, sy, sz]` vectors alongside keyframe lists/dicts.
  - `run_inkscape(arguments: list[str], *, destination: Path | None, environment: dict[str, str] | None, check_file: bool = True)` isolating `DBUS_SESSION_BUS_ADDRESS=""` and temporary `XDG_CONFIG_HOME`/`XDG_CACHE_HOME` for `fonts.py` and `design.query_box`.

- [ ] **Step 1: Write failing tests for all five behaviors:**
  - `test_scale_anim_for_dpr_handles_static_numeric_vector` in `tests/test_effectcraft_scene.py` (`scale_anim_for_dpr([74, 74, 100], 2.0) == [37.0, 37.0, 100.0]`).
  - `test_custom_scene_accepts_camera_pos_alias` in `tests/test_effectcraft_scene.py`.
  - `test_storyboard_logs_custom_scene_failure_without_silent_pass` in `tests/test_promo_polish.py`.
  - `test_figcraft_opaque_card_creates_variables_before_background` in `tests/test_figcraft_vectorcraft.py` (`build_ui_card_commands(FigCraftCardSpec(transparent=False))` places `variable.createCollection` before `page.setBackground`).
  - `test_query_box_isolates_dbus_and_retries_gio_abort` in `tests/test_design.py`.
- [ ] **Step 2: Run the 5 targeted tests to confirm current failures.**
- [ ] **Step 3: Implement minimal targeted fixes across `effectcraft_scene_text.py`, `effectcraft_scene.py`, `promo_storyboard.py`, `figcraft.py`, `fonts.py`, and `design.py`.**
- [ ] **Step 4: Run `pytest tests/test_effectcraft_scene.py tests/test_figcraft_vectorcraft.py tests/test_design.py tests/test_promo_polish.py -q` and `ruff check`.**

---

## Wave 3: Native Bezier Choreography, Reading Holds & Cycles 3D Devices

### Task 5: Native EffectCraft Bezier Easing, Choreography Matrix & Reading-Hold Calibration (`R2-12`, `R2-13`)

**Files:**
- Modify: `src/media_studio/effectcraft_scene_helpers.py:83-260`
- Modify: `src/media_studio/effectcraft_3d.py:127-141`
- Modify: `src/media_studio/promo_planner.py:302-355`
- Modify: `src/media_studio/promo_v2_helpers.py:290-296`
- Modify: `src/media_studio/promo_critique_checks.py:29-87,184-203`
- Modify: `tests/test_effectcraft_scene.py`, `tests/test_promo_v2.py`, `tests/test_effectcraft_3d_svg.py`

**Interfaces:**
- Produces:
  - `BEAT_CAMERA_CHOREOGRAPHY: dict[str, str]` mapping `hook`, `problem`, `reveal`, `demo`, `feature`, `proof`, `cta` -> distinct moves (`snap_zoom`, `lateral_glide`, `center_push`, `locked_drift`, `orbital_arc`, `crane_rise`, `calm_settle`).
  - Native Bezier emission in `_emit_segment_samples(...)` appending `keys.select` + `keys.interpolation` (`bezier`/`continuousBezier`) + `keys.setEase` (`speed`, `influence`) and smooth `speed_ramp` S-curve progress.
  - `measure_static_hold_ratio(...)` / `run_strict_promo_checks(...)` allowing brief post-entrance reading rests (`<= 1.2s`) inside dynamic beats while blocking full-beat holds (`>= 1.5s`).

- [ ] **Step 1: Write failing tests covering:**
  - Non-linear Bezier emission (`keys.interpolation` + `keys.setEase`) from `animate_prop_commands(..., ease="speed_ramp")` and `speed_ramp(0.5) == 0.5` with active mid-beat slope (`_ease_progress(0.55, "speed_ramp") - _ease_progress(0.45, "speed_ramp") >= 0.08`).
  - Distinct per-beat `camera_move` assignments from `plan_promo(..., composer="v2")` and distinct non-diagonal vectors in `effectcraft_3d._camera_move_target` (`snap_zoom`, `lateral_glide`, `crane_rise`, `calm_settle`).
  - `run_strict_promo_checks` accepting a dynamic beat with a `0.8s` text reading pause while failing a `1.8s` frozen segment.
- [ ] **Step 2: Run targeted pytest to confirm failures.**
- [ ] **Step 3: Implement native `keys.select`/`keys.interpolation`/`keys.setEase` emission and `speed_ramp` S-curve in `effectcraft_scene_helpers.py`, update `effectcraft_3d.py` + `promo_planner.py` + `promo_v2_helpers.py`, and calibrate reading-hold checks in `promo_critique_checks.py`.**
- [ ] **Step 4: Run `pytest tests/test_effectcraft_scene.py tests/test_promo_v2.py tests/test_effectcraft_3d_svg.py -q` and `ruff check`.**

---

### Task 6: Cycles GPU `stage_3d` Device Rigs & `blender_3d` Custom-Scene Layer (`R2-3`)

**Files:**
- Modify: `src/media_studio/stage_3d.py:194-318`
- Modify: `src/media_studio/stage_3d_devices.py:55-140`
- Modify: `src/media_studio/effectcraft_scene.py:93-170`
- Modify: `schemas/promo-plan-v2.schema.json:106-120`
- Create or Modify: `tests/test_stage_3d_devices.py` (or `tests/test_engine_dispatcher.py`), `tests/test_effectcraft_scene.py`

**Interfaces:**
- Produces:
  - `build_blender_stage_script(spec: Stage3DSpec, ...)` using `CYCLES` + `film_transparent=True` RGBA when `spec.preset_geometry in DEVICE_RIG_PRESETS` and gating amber bokeh spheres on `spec.preset_geometry == "luxury-perfume-flacon"`.
  - `type: "blender_3d"` layer branch in `effectcraft_scene.build_custom_scene_commands`.

- [ ] **Step 1: Write failing tests verifying:**
  - `build_blender_stage_script(Stage3DSpec(model_path=None, preset_geometry="curved-phone-ui"))` emits `scene.render.engine = 'CYCLES'`, `film_transparent = True`, `deform_axis = 'X'`, and zero `"WarmBokeh"` objects.
  - `build_blender_stage_script(Stage3DSpec(model_path=None, preset_geometry="luxury-perfume-flacon"))` preserves `WarmBokeh` studio lighting.
  - `effectcraft_scene.build_custom_scene_commands` accepts `{"type": "blender_3d", "preset": "curved-phone-ui", ...}` and passes schema validation.
- [ ] **Step 2: Run tests to verify current failures (`BLENDER_EEVEE` and `WarmBokeh` present on device rig).**
- [ ] **Step 3: Implement Cycles device path + X-axis bend + `Generated` screen texture coordinates in `stage_3d.py` / `stage_3d_devices.py`, and add `blender_3d` layer dispatch + schema enum entry.**
- [ ] **Step 4: Run `pytest tests/test_effectcraft_scene.py tests/test_engine_dispatcher.py tests/test_promo_schema.py -q` and `ruff check`.**

---

## Wave 4: Design Backends, SoundCraft Timeline, Attribution, Parity & Engine Smoke Tests

### Task 7: Fix `CraftCliDialect` Export Arg Ordering, Split `design.py` (`< 600` LOC) & Variant-Drive `photocraft`/`designcraft` (`R2-4`)

**Files:**
- Modify: `src/media_studio/craft_adapter.py:290-298`
- Create: `src/media_studio/design_checks.py`
- Modify: `src/media_studio/design.py` (re-export facade `< 450` LOC)
- Modify: `src/media_studio/photocraft.py:45-95`
- Modify: `src/media_studio/designcraft.py:69-94`
- Modify: `src/media_studio/cli/design.py:140-185`
- Modify: `tests/test_craft_tier2.py`, `tests/test_design.py`

**Interfaces:**
- Produces:
  - `CraftCliDialect.extra_before_output: bool = False` (set `True` for `designcraft`) so `--scale` / `--pdf-options` precede `--export <out>`.
  - `src/media_studio/design_checks.py` containing `contrast_ratio`, `check_contrast`, `check_min_font_size`, `query_box`, `check_overflow`, `check_variant`, `contact_sheet`, `validate_design` (all re-exported by `design.py` via proxy lookups so existing tests keep working).
  - `render_design_photocraft(project, variants, ...)` and `render_design_designcraft(project, variants, ...)` emitting variant-parameterized visuals (headline, subhead, brand palette, logo) plus real `design-qc.json` and failing non-zero if outputs are blank or missing.

- [ ] **Step 1: Write failing tests covering:**
  - `CraftAppAdapter("designcraft").build_run_argv(..., output_path=Path("out.pdf"), extra_args=["--scale", "2.0"])` places `--scale 2.0` *before* `--export out.pdf`.
  - `ms design render <proj> --backend photocraft` and `--backend designcraft` process declared `project.design.variants` (`headline`, `size`, `brand.palette`), write `out/reports/<slug>-design-qc.json`, and return exit `1` if the rendered image is blank/solid or missing.
  - `python3 scripts/check_module_loc.py` reports `src/media_studio/design.py` and `design_checks.py` both strictly `< 600` LOC.
- [ ] **Step 2: Run `pytest tests/test_craft_tier2.py tests/test_design.py -v` to confirm failures.**
- [ ] **Step 3: Implement `extra_before_output` in `craft_adapter.py`, extract `design_checks.py` with facade compatibility in `design.py`, and wire variant composition + QC checks into `photocraft.py`, `designcraft.py`, and `cli/design.py`.**
- [ ] **Step 4: Run `pytest tests/test_craft_tier2.py tests/test_design.py -q`, `python3 scripts/check_module_loc.py src/media_studio/design.py src/media_studio/design_checks.py`, and `ruff check`.**

---

### Task 8: Wire SoundCraft Bounce as Primary Audio & Propagate `render_path` (`R2-7`)

**Files:**
- Modify: `src/media_studio/promo_v2_filmcraft.py:268-292`
- Modify: `src/media_studio/promo_v2.py:289-310,485-566`
- Modify: `tests/test_promo_v2.py`, `tests/test_soundcraft.py` (or `tests/test_craft_tier1.py`)

**Interfaces:**
- Produces:
  - `export_promo_v2_fcproj(...) -> tuple[Path, str]` (or `FilmCraftExportResult` / preserved `render_path`) returning both exported `.mp4` path and `"gpu"`/`"cpu"`.
  - `render_promo_v2` passes `master_wav_path` + `stems_dir` to `soundcraft.build_and_bounce_mix`, mounts valid non-silent SoundCraft master WAV on FilmCraft `A2`, falls back to FFmpeg stems on `CraftError` or silent WAV, and stamps `"audio_engine"` + real `"render_path"` into `qc_report` and `promo-render-meta.json`.

- [ ] **Step 1: Write failing tests in `tests/test_promo_v2.py` verifying:**
  - When `soundcraft` bounces a non-empty `master_wav_path`, `build_promo_v2_fcproj` receives that WAV path (not FFmpeg `audio-bgm.wav`) and `promo-render-meta.json` records `"audio_engine": "soundcraft"`.
  - When `soundcraft` fails or leaves an empty/silent file, `render_promo_v2` falls back cleanly to FFmpeg stems (`"audio_engine": "ffmpeg"`).
  - `promo_qc` and `promo-render-meta.json` propagate `render_path` (`"gpu"`/`"cpu"`) instead of `"unknown"`.
- [ ] **Step 2: Run `pytest tests/test_promo_v2.py -k "soundcraft or render_path" -v` to confirm failures.**
- [ ] **Step 3: Implement `master_wav_path` timeline selection + `render_path` propagation in `promo_v2_filmcraft.py` and `promo_v2.py`.**
- [ ] **Step 4: Run `pytest tests/test_promo_v2.py -q` and `ruff check`.**

---

### Task 9: Enrich Iconify Attribution, Unify Critique Schema/CLI Flags & Sync Docs (`R2-8`, `R2-10`)

**Files:**
- Modify: `src/media_studio/sources/iconify.py:53-74`
- Modify: `src/media_studio/critique.py:318-328`
- Modify: `src/media_studio/cli/promo.py:131-172,294-355`
- Modify: `.agents/skills/multimodal-critic-gate/SKILL.md`
- Modify: `README.md:20-26`, `docs/ARCHITECTURE.md`
- Modify: `tests/test_search.py`, `tests/test_cli_promo.py` (or `tests/test_promo_v2.py`), `tests/test_engine_dispatcher.py`

**Interfaces:**
- Produces:
  - `iconify.search(...)` populating `Candidate.creator`, `license_url`, and `source_page` from `collections[prefix]`.
  - `evaluate_vision_critique(...)` accepting `"passed"` or `"ok"` consistently with `.agents/skills/multimodal-critic-gate/SKILL.md`.
  - `ms promo qc` supporting `--json` and `--out PATH`, and `ms promo critique` supporting `--json` and `--out PATH`.

- [ ] **Step 1: Write failing tests covering:**
  - `iconify.search` returning non-empty `creator`, `license_url`, and `source_page` (`https://icon-sets.iconify.design/...`) when present in `collections`.
  - `evaluate_vision_critique` passing when `vision-critique.json` specifies `{"ok": true, "scores": {...}}` without `"passed"`.
  - `ms promo qc <proj> --json --out <path>` and `ms promo critique <proj> --json --out <path>` writing valid JSON files.
- [ ] **Step 2: Run targeted pytest to confirm failures.**
- [ ] **Step 3: Implement fixes in `sources/iconify.py`, `critique.py`, `cli/promo.py`, update `.agents/skills/multimodal-critic-gate/SKILL.md`, `README.md`, and `docs/ARCHITECTURE.md`.**
- [ ] **Step 4: Run `pytest tests/test_search.py tests/test_promo_v2.py -q`, `python3 scripts/doc_drift_check.py --check`, and `ruff check`.**

---

### Task 10: Register `@pytest.mark.engine` Live Smoke Suite & Final Submodule/Repo Verification

**Files:**
- Modify: `pyproject.toml:63-67`
- Create: `tests/test_engines_live.py`
- Modify: `submodules/media-mcp` pointer in `media-studio` (after Wave 1 lands on `media-mcp` `main`)

**Interfaces:**
- Produces: `@pytest.mark.engine` live smoke suite exercising `effectcraft-cli`, `figcraft-cli`, `designcraft-cli`, `photocraft-cli`, `soundcraft-cli`, and `blender` with `pytest.mark.skipif(shutil.which(...) is None)` guards so CI runners stay green while local workstations catch native dialect regressions.

- [ ] **Step 1: Register `engine` marker in `pyproject.toml` and write `tests/test_engines_live.py` covering:**
  - `continuous_world` multi-beat frame change at `t > t_offset`
  - `html_motion` `prores_ks` `.mov` non-blank frame render inside `effectcraft-cli`
  - `effectcraft_scene_helpers` native `keys.interpolation` / `keys.setEase` inspection via `effectcraft-cli get`
  - `figcraft-cli` `transparent=False` opaque card render
  - `designcraft-cli` `--scale 2.0 --export` variant PDF/PNG render
  - `photocraft-cli` variant render + `soundcraft-cli` non-silent WAV bounce
- [ ] **Step 2: Run `.venv/bin/python -m pytest -m engine -v` locally against installed CLIs and verify `100%` pass.**
- [ ] **Step 3: Advance `submodules/media-mcp` gitlink to Wave 1's merged commit, run full verification in both repos (`python3 scripts/verify_pipeline.py`, `python3 scripts/check_module_loc.py`, `python3 scripts/doc_drift_check.py --check`, `python3 scripts/sync_backlog_status.py --check`), and run two-axis `code-review` (Standards + Spec) before committing via feature branch/PR.**

