# Promo v2 Composer, SVG-First Asset Pipeline & Production Library Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a production-grade asset library, SVG-first acquisition pipeline, EffectCraft `advanced3D` + `pasteSvg` physics motion rig, beat-locked layered SFX mixer, and FilmCraft `.fcproj` Promo v2 master composer, then benchmark a new No-VO SaaS project side-by-side against the user's reference videos.

**Architecture:** Modular extensions keep every new Python file under 600 lines and avoid inflating `promo.py` or `effectcraft.py`. External generators (`svg_kit`, `Playwright`, `Blender 5.3` for physical 3D meshes, `ms gen` solid-bg fallback) feed EffectCraft (`advanced3D` + `edit.pasteSvg` + spring keyframes) and FilmCraft (`.fcproj` multi-track audio/video mix & export), gated by strict video-gen policy and `ms promo critique`.

**Tech Stack:** Python 3.12+, `effectcraft-cli` 0.24.1, `filmcraft-cli` 0.15.0, `vtracer`, `librosa`, `ffmpeg`/`ffprobe`, Playwright Chromium, Blender 5.3, `pytest`, `ruff`.

**Spec:** `docs/superpowers/specs/2026-11-19-promo-v2-composer-and-library-design.md`

## Global Constraints

- Every new or split Python module under `src/media_studio/` MUST stay strictly under **600 lines**.
- Every non-trivial source file MUST include a top-of-file architectural header (`Purpose`, `Data & Logic Flow`, `Key Components`) and 2 blank lines between major top-level definitions.
- All code and documentation MUST be in formal technical English with zero emojis or decorative icons.
- Every task MUST pass `pytest`, `ruff check .`, and `ruff format --check .`.
- AI video generation (`Veo 3.1 Lite`) MUST be blocked by default in motion-driven promotional workflows unless `gen_mode="solid_object"` or `gen_mode="narrative_scene"` under narrative/education/storytelling modes.
- Never force complex photorealistic or glassmorphic raster assets through `vtracer`; reserve `.svg` tracing for icons, logos, and graphic vector components.

## Review Focus

- **Offline / rate-limited external APIs during library bootstrap**: `ms library bootstrap` must succeed gracefully with curated/procedural local fallbacks when Wikimedia/Iconify/Internet Archive are unreachable or throttled, without leaving partial/corrupted files in `~/.local/share/media-studio/library/`.
- **Complex photo accidentally traced to bloated SVG**: `svg_acquire.py` must detect high-color/photographic inputs or `preserve_raster=True` and keep clean RGBA PNGs instead of emitting multi-megabyte path-soup SVGs.
- **Invalid EffectCraft JSON / command failures on `edit.pasteSvg` or `advanced3D`**: `effectcraft_3d.py` and `effectcraft_svg.py` must validate command payloads, sanitize SVG `<style>`/unsupported tags before `edit.pasteSvg`, and surface clear `EffectCraftError` messages.
- **FilmCraft `.fcproj` duration / sample-rate drift on `bgm-only` timelines**: `promo_v2.py` and `promo_music_sfx.py` must align beat timestamps to exact frame boundaries (`fps`), clamp SFX placement to `[0.0, master_dur]`, and guarantee BT.709 (`tv/bt709/yuv420p`) + `-14.0 LUFS` on export.
- **Strict critique false failures on `bgm-only` promos**: `promo_critique_checks.py` must handle empty `word_timings` (no VO) cleanly without failing caption-sync while still enforcing anti-static-hold, `media_avsync`, and fallback checks.

---

### Task 1: SVG-First External Sources (`iconify`, `wikimedia` SVG, `search.py`)

**Files:**
- Create: `src/media_studio/sources/iconify.py`
- Modify: `src/media_studio/sources/__init__.py`
- Modify: `src/media_studio/sources/wikimedia.py`
- Modify: `src/media_studio/search.py`
- Modify: `src/media_studio/cli/assets.py`
- Create: `tests/test_svg_search.py`

**Interfaces:**
- Produces: `iconify.search(query: str, kind: str, limit: int, fetch: Fetcher) -> list[Candidate]`, `search.SEARCH_KINDS = ("image", "video", "audio", "music", "svg")`, `search.run_search(..., prefer_svg: bool = False)`

- [ ] **Step 1: Write failing tests for Iconify search, Wikimedia SVG filter, and SVG ranking**

```python
from media_studio import search
from media_studio.sources import iconify, wikimedia


def test_iconify_search_parses_lucide_candidates():
    def fake_fetch(url: str) -> bytes:
        assert "api.iconify.design/search" in url
        return (
            b'{"icons":["lucide:zap","tabler:bolt"],'
            b'"collections":{"lucide":{"name":"Lucide","license":{"spdx":"ISC"}},'
            b'"tabler":{"name":"Tabler Icons","license":{"spdx":"MIT"}}}}'
        )

    items = iconify.search("zap", "svg", 5, fake_fetch)
    assert len(items) == 2
    assert items[0].source == "iconify"
    assert items[0].download_url == "https://api.iconify.design/lucide/zap.svg"
    assert items[0].license_text == "ISC"
    assert items[0].extra["mime"] == "image/svg+xml"


def test_wikimedia_svg_uses_drawing_filter():
    seen_urls = []

    def fake_fetch(url: str) -> bytes:
        seen_urls.append(url)
        return b'{"query":{"pages":{"1":{"title":"File:Bolt.svg","imageinfo":[{"url":"https://upload.wikimedia.org/bolt.svg","mime":"image/svg+xml","extmetadata":{"LicenseShortName":{"value":"CC0"}}}]}}}}'

    items = wikimedia.search("bolt", "svg", 3, fake_fetch)
    assert "filetype%3Adrawing" in seen_urls[0] or "filetype:drawing" in seen_urls[0]
    assert items[0].extra["mime"] == "image/svg+xml"


def test_rank_candidates_prefers_svg_when_prefer_svg_true():
    png = search.Candidate(
        source="wikimedia", identifier="1", title="Zap.png", kind="image",
        license_text="CC0-1.0", download_url="https://example.com/zap.png",
        extra={"mime": "image/png"},
    )
    svg = search.Candidate(
        source="iconify", identifier="lucide:zap", title="lucide zap", kind="svg",
        license_text="CC0-1.0", download_url="https://api.iconify.design/lucide/zap.svg",
        extra={"mime": "image/svg+xml"},
    )
    ranked = search.rank_candidates([png, svg], "zap", prefer_svg=True)
    assert ranked[0].source == "iconify"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/test_svg_search.py -v`
Expected: FAIL (`ImportError: cannot import name 'iconify'`)

- [ ] **Step 3: Implement `sources/iconify.py`, update `sources/__init__.py`, `sources/wikimedia.py`, `search.py`, and `cli/assets.py`**

- `sources/iconify.py`: `NAME = "iconify"`, `KINDS = ("image", "svg")`, queries `https://api.iconify.design/search?query=...&limit=...&prefixes=lucide,tabler,ph,heroicons,solar`, builds `https://api.iconify.design/<prefix>/<name>.svg` with SPDX license from `collections[prefix].license.spdx` (default `"MIT"`) and `extra={"mime": "image/svg+xml", "format": "svg"}`.
- `sources/__init__.py`: register `iconify` in `CLIENTS`.
- `sources/wikimedia.py`: add `"svg": "filetype:drawing"` to `KINDS` and `SEARCH_FILTER`.
- `search.py`: add `"svg"` to `SEARCH_KINDS`, add `prefer_svg: bool = False` to `rank_candidates()` and `run_search()` (auto-enabled when `kind == "svg"`), boosting `.svg` / `image/svg+xml` ahead of bitmap entries within equivalent license tier.
- `cli/assets.py`: add `--format` (`any` | `svg`) flag on `ms assets search` passing `prefer_svg=(args.format == "svg")`.

- [ ] **Step 4: Run tests and lint**

Run: `.venv/bin/pytest tests/test_svg_search.py tests/test_search.py -v && .venv/bin/ruff check src/media_studio/sources/ src/media_studio/search.py src/media_studio/cli/assets.py tests/test_svg_search.py`
Expected: PASS

---

### Task 2: Production Library Bootstrap (`library_bootstrap.py` + Expanded SFX, LUTs, SVG Icons, CC0 BGM)

**Files:**
- Create: `src/media_studio/library_bootstrap.py`
- Modify: `src/media_studio/cli/library.py`
- Create: `tests/test_library_bootstrap.py`

**Interfaces:**
- Consumes: `library.register_asset(...)`, `library.load_catalog(...)`, `sources.iconify`, `audio.analyze_rhythm`
- Produces: `library_bootstrap.bootstrap_library(root: Path = LIBRARY_ROOT, *, offline: bool = False, include_categories: tuple[str, ...] = ("svg", "bgm", "sfx", "lut")) -> BootstrapReport`

- [ ] **Step 1: Write failing tests for library bootstrap across SVG, BGM, SFX, and LUT categories**

```python
from pathlib import Path
from media_studio import library, library_bootstrap


def test_bootstrap_library_populates_all_four_categories_offline(tmp_path: Path):
    report = library_bootstrap.bootstrap_library(root=tmp_path, offline=True)
    assert report.svg_count >= 20
    assert report.bgm_count >= 5
    assert report.sfx_count >= 40
    assert report.lut_count >= 15

    catalog = library.load_catalog(root=tmp_path)
    assert len(catalog) >= 80
    # Idempotent re-run must not duplicate existing entries.
    report2 = library_bootstrap.bootstrap_library(root=tmp_path, offline=True)
    assert report2.added == 0
    assert len(library.load_catalog(root=tmp_path)) == len(catalog)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/test_library_bootstrap.py -v`
Expected: FAIL (`ImportError: cannot import name 'library_bootstrap'`)

- [ ] **Step 3: Implement `library_bootstrap.py` and `ms library bootstrap` CLI command**

- Keep `library_bootstrap.py` under 550 lines with clean top-of-file header.
- **SVG pack**: download curated Lucide/Tabler SVG icon pack from Iconify JSON (`https://api.iconify.design/lucide.json?icons=...` / `tabler.json`) when online (`offline=False`), plus always generate/bundle 24+ geometric UI vector primitives (badges, brackets, grids, shields, arrows, checkmarks, waveform bars, Sparkle marks) so offline bootstrap still provides `>= 20` valid SVGs (`>= 100` when online).
- **BGM pack**: when online, search Wikimedia Commons / Internet Archive for CC0 instrumental electronic/ambient/synthwave/corporate tracks (`>= 30s`, verified CC0/PD license) and download up to 8; supplement/fallback cleanly with procedurally synthesized multi-layer 120-128 BPM stereo ambient/tech-pulse CC0 tracks (chord progression + kick/hat groove + sub-bass pad, 32s-45s, normalized to `-16 LUFS`) so `bgm_count >= 5` in both online and offline modes, tagged with detected BPM (`bpm:124`, `cc0`, `bgm`).
- **SFX pack**: register existing `data/sfx/*.wav` plus synthesize 40+ crisp, distinct luxury UI/cinema WAVs (`numpy`/FFmpeg PCM-16 48 kHz: tactile mechanical clicks, glass pings, magnetic latch snaps, shimmer sweeps, reverse suction risers, sub-bass drops, kinetic whooshes, HUD ticks) tagged cleanly (`sfx`, `ui`, `riser`, `impact`, `shimmer`, `whoosh`).
- **LUT pack**: write and register 15+ mathematically distinct 33x33x33 `.cube` LUTs (SaaS Dark Obsidian, Indigo Glass, Nordic Daylight, Teal-Orange Commercial, Emerald Fintech, Warm Studio, Crisp Editorial Mono, Velvet Noir, etc.) alongside existing `data/luts/*.cube`.
- Wire `ms library bootstrap [--offline] [--category svg,bgm,sfx,lut]` in `src/media_studio/cli/library.py`.

- [ ] **Step 4: Run tests and live bootstrap into `~/.local/share/media-studio/library/`**

Run: `.venv/bin/pytest tests/test_library_bootstrap.py -v && .venv/bin/ms library bootstrap && .venv/bin/ruff check src/media_studio/library_bootstrap.py src/media_studio/cli/library.py`
Expected: PASS and `~/.local/share/media-studio/library/catalog.json` populated with `>= 100` assets across all 4 categories.

---

### Task 3: SVG-First Acquisition & Trace Fallback Pipeline (`svg_acquire.py`)

**Files:**
- Create: `src/media_studio/svg_acquire.py`
- Create: `tests/test_svg_acquire.py`

**Interfaces:**
- Consumes: `library.search_assets`, `search.run_search`, `svg_kit.trace`, `cutout.remove_background`, `gen.pipeline.generate_asset`
- Produces: `SvgAcquireResult(path: Path, format: str, source: str, traced: bool)`, `acquire_svg_asset(query: str, dest_dir: Path, *, allow_gen_fallback: bool = True, preserve_raster: bool = False, library_root: Path = LIBRARY_ROOT) -> SvgAcquireResult`

- [ ] **Step 1: Write failing tests for the 4-step SVG ladder and raster-preservation guard**

```python
from pathlib import Path
from PIL import Image
from media_studio import svg_acquire


def test_acquire_svg_prefers_local_library_hit(tmp_path: Path):
    lib_root = tmp_path / "lib"
    src_svg = tmp_path / "spark.svg"
    src_svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M2 2h20v20H2z"/></svg>')
    from media_studio import library
    library.register_asset(src_svg, name="spark-icon", type="image", tags=["svg", "spark"], root=lib_root)

    res = svg_acquire.acquire_svg_asset("spark", tmp_path / "out", library_root=lib_root)
    assert res.format == "svg"
    assert res.source == "library"
    assert res.traced is False
    assert res.path.suffix == ".svg"


def test_acquire_svg_preserves_raster_when_preserve_raster_true(tmp_path: Path, monkeypatch):
    png = tmp_path / "photo.png"
    Image.new("RGBA", (64, 64), (10, 20, 30, 255)).save(png)
    monkeypatch.setattr(svg_acquire, "_fetch_external_png", lambda q, d: (png, "wikimedia"))

    res = svg_acquire.acquire_svg_asset("camera photo", tmp_path / "out", library_root=tmp_path / "empty", preserve_raster=True)
    assert res.format == "png"
    assert res.traced is False
    assert res.path.suffix == ".png"


def test_acquire_svg_traces_solid_bg_generated_png_as_last_resort(tmp_path: Path, monkeypatch):
    png = tmp_path / "gen.png"
    img = Image.new("RGBA", (64, 64), (0, 255, 0, 255))
    for x in range(20, 44):
        for y in range(20, 44):
            img.putpixel((x, y), (255, 255, 255, 255))
    img.save(png)
    monkeypatch.setattr(svg_acquire, "_fetch_external_svg", lambda q, d: None)
    monkeypatch.setattr(svg_acquire, "_fetch_external_png", lambda q, d: None)
    monkeypatch.setattr(svg_acquire, "_generate_solid_png", lambda q, d: png)

    res = svg_acquire.acquire_svg_asset("shield emblem", tmp_path / "out", library_root=tmp_path / "empty")
    assert res.format == "svg"
    assert res.source == "google_flow+vtracer"
    assert res.traced is True
    assert res.path.is_file() and "<svg" in res.path.read_text()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/test_svg_acquire.py -v`
Expected: FAIL (`ImportError: cannot import name 'svg_acquire'`)

- [ ] **Step 3: Implement `src/media_studio/svg_acquire.py`**

- Enforce the 4-tier order: (1) local `library.search_assets(type="image", tags=["svg", ...])`, (2) external SVG (`iconify` / `wikimedia`), (3) external PNG -> optional background flatten/remove + `svg_kit.trace(..., engine="vtracer")`, (4) `google_flow` (`Nano Banana Pro` / `generate_asset(kind="image", prompt=f"{query}, flat vector icon on pure solid #00FF00 background, centered, no text")`) -> chroma/solid background strip -> `svg_kit.trace`.
- If `preserve_raster=True` or traced output exceeds complexity threshold (e.g. photographic image with `> 128` quantized colors when not explicitly forced), return clean RGBA `.png` instead of bloated SVG path soup.

- [ ] **Step 4: Run tests and lint**

Run: `.venv/bin/pytest tests/test_svg_acquire.py -v && .venv/bin/ruff check src/media_studio/svg_acquire.py tests/test_svg_acquire.py`
Expected: PASS

---

### Task 4: EffectCraft `advanced3D` Physics Rig, Camera, Solid Keying & SVG Paste (`effectcraft_3d.py`, `effectcraft_svg.py`)

**Files:**
- Create: `src/media_studio/effectcraft_3d.py`
- Create: `src/media_studio/effectcraft_svg.py`
- Create: `tests/test_effectcraft_3d_svg.py`

**Interfaces:**
- Consumes: `effectcraft.EffectCraftRunner`, `effectcraft.calc_spring`, `stage_3d.Stage3DSpec` (optional hybrid Blender pass)
- Produces: `effectcraft_3d.build_3d_card_comp(...) -> Path`, `effectcraft_3d.sample_spring_3d(...)`, `effectcraft_3d.apply_solid_key_commands(...)`, `effectcraft_svg.paste_svg_assembly_commands(...)`, `effectcraft_svg.sanitize_svg_for_effectcraft(svg_text: str) -> str`

- [ ] **Step 1: Write failing unit + live-CLI verification tests for 3D physics curves, camera/light rig, solid keying, and `edit.pasteSvg`**

```python
from pathlib import Path
from media_studio import effectcraft_3d, effectcraft_svg


def test_sample_spring_3d_overshoots_and_settles():
    samples = effectcraft_3d.sample_spring_3d(
        start=[0.0, 22.0, -320.0],
        end=[0.0, 0.0, 0.0],
        duration=0.6,
        fps=60.0,
        damping=12.0,
        stiffness=180.0,
    )
    assert len(samples) >= 12
    assert samples[0]["v"] == [0.0, 22.0, -320.0]
    assert samples[-1]["v"] == [0.0, 0.0, 0.0]
    assert any(s["v"][2] > 0.0 for s in samples[1:-1])


def test_build_3d_card_comp_generates_advanced3d_and_motion_blur_commands(tmp_path: Path):
    img = tmp_path / "card.png"
    img.write_bytes(b"png")
    cmds = effectcraft_3d.build_3d_card_commands(
        card_paths=[img],
        title="Zero-latency Deploy",
        subtitle="Instant Rollback",
        width=1920,
        height=1080,
        duration=3.2,
        fps=60.0,
        camera_move="orbit_dolly",
        accent_color="#8B5CF6",
    )
    ids = [c["id"] for c in cmds]
    assert "comp.new" in ids
    comp_params = next(c["params"] for c in cmds if c["id"] == "comp.new")
    assert comp_params["renderer"] == "advanced3D"
    assert "layer.newCamera" in ids
    assert "layer.newLight" in ids
    assert any(c["id"] == "layer.setSwitch" and c["params"].get("switch") == "threeD" for c in cmds)
    assert any(c["id"] == "effect.apply" and c["params"].get("effect") == "ec.generate.cclightsweep" for c in cmds)


def test_paste_svg_assembly_commands_builds_shape_trim_and_extrusion():
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M4 12h16M12 4v16" stroke="#fff"/></svg>'
    cmds = effectcraft_svg.paste_svg_assembly_commands(
        svg_markup=svg,
        name="plus_icon",
        position=[960.0, 540.0, 0.0],
        duration=2.4,
        stagger_delay=0.12,
        three_d=True,
    )
    assert cmds[0]["id"] == "edit.pasteSvg"
    assert any(c["id"] == "layer.addShapeItem" and c["params"].get("kind") == "trim" for c in cmds)
    assert any(c["id"] == "layer.setSwitch" and c["params"].get("switch") == "threeD" for c in cmds)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/test_effectcraft_3d_svg.py -v`
Expected: FAIL (`ImportError: cannot import name 'effectcraft_3d'`)

- [ ] **Step 3: Implement `effectcraft_3d.py` and `effectcraft_svg.py` (< 550 lines each)**

- `effectcraft_3d.py`:
  - `sample_spring_3d`: samples analytical damped harmonic oscillator (`effectcraft.calc_spring`) across `[start, end]` vectors (supporting `position` 3D `[x,y,z]`, `scale` `[sx,sy,sz]`, scalar `rotationX`/`rotationY`/`rotationZ`, and `opacity`) with `keys.interpolation` (`continuousBezier`).
  - `build_3d_card_commands` & `render_3d_card_scene`: constructs `advanced3D` comp (`motionBlurSamples: 16`, `adaptiveSampleLimit: 128`), `comp.setSwitch motionBlur=true`, `layer.newCamera` (`twoNode`, `35mm`, optional `dof`) with smooth `dolly`/`orbit` keyframes, `layer.newLight` (`Spot` + `Ambient` PBR fill), imports transparent UI card PNGs/Blender passes, enables `threeD` + `motionBlur` switches, adds `ec.generate.cclightsweep` + `ec.stylize.glow` + kinetic 3D text layers, and renders transparent ProRes 4444 `.mov` (or RGB master) via `EffectCraftRunner`.
  - `apply_solid_key_commands`: builds `ec.key.linearcolor` + `ec.key.advancedspill` command steps for solid-bg clips (`#00FF00` / `#0000FF`).
  - `should_use_blender_stage(beat_meta)`: returns `True` only when `model_path` (`.glb`/`.fbx`/`.obj`) or `blender_preset` (refractive glass/volumetric 3D stage) is declared.
- `effectcraft_svg.py`:
  - `sanitize_svg_for_effectcraft`: strips XML prologs/comments/`<style>` blocks if needed and ensures explicit `viewBox` + stroke/fill attributes so `edit.pasteSvg` parses reliably.
  - `paste_svg_assembly_commands` & `render_svg_assembly_comp`: executes `edit.pasteSvg`, attaches `layer.addShapeItem(kind="trim")` (`Start`/`End` 0% -> 100% spring draw-on), optional `frontColor`/`bevelColor`/`sideColor` extrusion in `advanced3D`, and staggered 3D spring entrance (`scale`, `rotationY`, `position`), returning rendered ProRes 4444 `.mov` + `.ecproj`.
- Verify live `effectcraft-cli` execution of `edit.pasteSvg` + `advanced3D` + `render-frame` in a smoke test!

- [ ] **Step 4: Run tests and lint**

Run: `.venv/bin/pytest tests/test_effectcraft_3d_svg.py -v && .venv/bin/ruff check src/media_studio/effectcraft_3d.py src/media_studio/effectcraft_svg.py tests/test_effectcraft_3d_svg.py`
Expected: PASS

---

### Task 5: AI Video Gen Guardrails (`promo_gen_policy.py`) & Promo v2 Plan Fields

**Files:**
- Create: `src/media_studio/promo_gen_policy.py`
- Modify: `src/media_studio/promo.py` (minimal surgical additions for `audio_mode`, `promo_style`, `gen_mode`, `svg_queries`, `card_3d`, `camera_move` + delegating gen check to `promo_gen_policy`)
- Create: `tests/test_promo_gen_policy.py`

**Interfaces:**
- Produces: `promo_gen_policy.validate_video_gen_request(promo_style: str, audio_mode: str, gen_mode: str | None, has_local_or_stock: bool) -> GenPolicyVerdict(allowed: bool, reason: str, enforced_prompt_suffix: str)`

- [ ] **Step 1: Write failing tests for AI video generation restrictions**

```python
from media_studio.promo_gen_policy import validate_video_gen_request


def test_blocks_video_gen_by_default_in_motion_promo():
    verdict = validate_video_gen_request(
        promo_style="motion", audio_mode="bgm-only", gen_mode=None, has_local_or_stock=False
    )
    assert verdict.allowed is False


def test_allows_solid_object_video_gen_with_chroma_suffix():
    verdict = validate_video_gen_request(
        promo_style="motion", audio_mode="bgm-only", gen_mode="solid_object", has_local_or_stock=False
    )
    assert verdict.allowed is True
    assert "#00FF00" in verdict.enforced_prompt_suffix or "solid green" in verdict.enforced_prompt_suffix.lower()


def test_allows_narrative_scene_only_when_no_local_or_stock():
    denied = validate_video_gen_request(
        promo_style="storytelling", audio_mode="vo+bgm", gen_mode="narrative_scene", has_local_or_stock=True
    )
    assert denied.allowed is False
    allowed = validate_video_gen_request(
        promo_style="education", audio_mode="vo+bgm", gen_mode="narrative_scene", has_local_or_stock=False
    )
    assert allowed.allowed is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/test_promo_gen_policy.py -v`
Expected: FAIL (`ImportError`)

- [ ] **Step 3: Implement `promo_gen_policy.py` and wire `audio_mode` / `promo_style` / `gen_mode` into `PromoBeat` / `PromoPlan` & `plan_promo`**

- In `promo.py`, add optional backward-compatible fields on `PromoBeat` (`gen_mode`, `camera_move`, `card_3d`, `svg_queries`, `sfx_layers`, `model_asset`) and `PromoPlan` (`audio_mode: str = "vo+bgm"`, `promo_style: str = "motion"`, `composer: str = "v1"`).
- Default `plan_promo(..., audio_mode="vo+bgm", promo_style="motion", allow_video_gen=False)` sets `estimated_gen_calls = 0` in motion promos (using `svg_queries` / `template` / `preset` / `effectcraft_3d` instead of `Veo 3.1 Lite` B-roll!).

- [ ] **Step 4: Run tests and lint**

Run: `.venv/bin/pytest tests/test_promo_gen_policy.py tests/test_promo_polish.py -v && .venv/bin/ruff check src/media_studio/promo_gen_policy.py src/media_studio/promo.py`
Expected: PASS

---

### Task 6: Beat-Locked BGM Rhythm & Layered Luxury SFX Engine (`promo_music_sfx.py`)

**Files:**
- Create: `src/media_studio/promo_music_sfx.py`
- Create: `tests/test_promo_music_sfx.py`

**Interfaces:**
- Consumes: `audio.analyze_rhythm`, `sfx.SfxCue`, `sfx.mix_transition_sfx`, `library.search_assets`
- Produces: `snap_beats_to_music(beats: tuple[PromoBeat, ...], music_path: Path, *, fps: int = 60) -> BeatSyncPlan`, `build_luxury_sfx_cues(sync_plan: BeatSyncPlan, beats: tuple[PromoBeat, ...]) -> list[SfxCue]`, `master_bgm_with_sfx(music_path: Path, cues: list[SfxCue], output: Path, *, total_duration: float, target_lufs: float = -14.0) -> Path`

- [ ] **Step 1: Write failing tests for beat snapping, layered riser->impact->click choreography, and audio mastering**

```python
from pathlib import Path
from media_studio import promo_music_sfx
from media_studio.promo import PromoBeat


def test_snap_beats_to_music_aligns_boundaries_to_downbeats(monkeypatch, tmp_path: Path):
    music = tmp_path / "bgm.wav"
    music.write_bytes(b"wav")
    monkeypatch.setattr(
        promo_music_sfx.audio,
        "analyze_rhythm",
        lambda p: {
            "bpm": 120.0,
            "beats": [0.5 * i for i in range(40)],
            "downbeats": [0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0],
            "energy": [0.3] * 28,
            "window": 0.5,
            "duration": 14.0,
            "sections": [],
        },
    )
    beats = (
        PromoBeat(kind="hook", text="Launch faster", duration=2.2),
        PromoBeat(kind="demo", text="3D Cards", duration=3.7),
        PromoBeat(kind="cta", text="Try now", duration=2.1),
    )
    sync = promo_music_sfx.snap_beats_to_music(beats, music, fps=60)
    assert sync.beat_starts[1] in (2.0, 4.0)
    assert len(sync.effective_beats) == 3
    assert abs(sum(b.duration for b in sync.effective_beats) - sync.total_duration) < 1e-3


def test_build_luxury_sfx_cues_emits_riser_impact_and_intra_beat_foley():
    beats = (
        PromoBeat(kind="hook", text="Hook", duration=2.0),
        PromoBeat(kind="demo", text="Demo", duration=4.0, template="saas-feature-card"),
    )
    sync = promo_music_sfx.BeatSyncPlan(
        bpm=120.0,
        beats=(0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0),
        downbeats=(0.0, 2.0, 4.0),
        beat_starts=(0.0, 2.0),
        effective_beats=beats,
        total_duration=6.0,
    )
    cues = promo_music_sfx.build_luxury_sfx_cues(sync, beats)
    ids = {c.path_or_id for c in cues}
    assert "reverse-vacuum-riser" in ids
    assert "crystalline-impact-hit" in ids or "sub-drop-40hz" in ids
    assert any(c.lead_in_sec > 0.0 for c in cues)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/test_promo_music_sfx.py -v`
Expected: FAIL (`ImportError`)

- [ ] **Step 3: Implement `src/media_studio/promo_music_sfx.py`**

- Use `audio.analyze_rhythm(music_path)` to snap beat cut points to nearest musical downbeat (or strong beat) quantized cleanly to `fps`.
- `build_luxury_sfx_cues`: at each beat transition `t_cut > 0`, schedule a `reverse-vacuum-riser` (`lead_in_sec=0.85`, `at=t_cut`) + downbeat impact stack (`crystalline-impact-hit` + `sub-drop-40hz`), plus intra-beat motion foley (`magnetic-cap-click`, `metallic-gleam-shimmer`, `silk-cloth-sweep`, `glass-crystal-resonance`) aligned to visual spring peaks and mid-beat BGM pulses.
- `master_bgm_with_sfx`: applies subtle high-shelf clarity + stereo room ambience (`aecho` / gentle reverb tail) to transition SFX stem, transient-sidechain ducks the BGM by ~3-4 dB under impact hits, sums stems via `sfx.mix_transition_sfx` (or `ffmpeg` filtergraph), and normalizes to `-14.0 LUFS` / `-1.5 dBTP`.

- [ ] **Step 4: Run tests and lint**

Run: `.venv/bin/pytest tests/test_promo_music_sfx.py -v && .venv/bin/ruff check src/media_studio/promo_music_sfx.py tests/test_promo_music_sfx.py`
Expected: PASS

---

### Task 7: EffectCraft -> FilmCraft Promo v2 Master Composer & Strict Critique Updates (`promo_v2.py`, `promo_critique_checks.py`, `cli/promo.py`)

**Files:**
- Create: `src/media_studio/promo_v2.py`
- Modify: `src/media_studio/promo_critique_checks.py`
- Modify: `src/media_studio/promo.py` (delegate `composer="v2"` or `audio_mode="bgm-only"` to `promo_v2.render_promo_v2`)
- Modify: `src/media_studio/cli/promo.py` (`--audio-mode`, `--style`, `--composer`)
- Create: `tests/test_promo_v2.py`

**Interfaces:**
- Consumes: `effectcraft_3d`, `effectcraft_svg`, `promo_music_sfx`, `svg_acquire`, `fcproj.TimelineCompiler` / `filmcraft.FilmCraftRunner`, `stage_3d` (hybrid Blender mesh pass when requested)
- Produces: `promo_v2.render_promo_v2(project: Project, plan: PromoPlan, *, auto: bool, force: bool, deliverables: tuple[str, ...], fps: int) -> PromoRenderResult`

- [ ] **Step 1: Write failing tests for Promo v2 `.fcproj` multi-track assembly and `bgm-only` critique checks**

```python
from pathlib import Path
from media_studio import promo_critique_checks


def test_critique_checks_allow_empty_word_timings_in_bgm_only_mode(tmp_path: Path, monkeypatch):
    meta_dir = tmp_path / "out" / "promo"
    meta_dir.mkdir(parents=True)
    (meta_dir / "promo-render-meta.json").write_text(
        '{"audio_mode":"bgm-only","fallback_beats":[],"beat_ranges":[{"index":0,"start":0.0,"end":2.0}],"word_timings":[]}'
    )
    dummy_mp4 = tmp_path / "out" / "video" / "master-16x9.mp4"
    dummy_mp4.parent.mkdir(parents=True)
    dummy_mp4.write_bytes(b"mp4")

    monkeypatch.setattr(promo_critique_checks, "measure_static_hold_ratio", lambda p: (0.05, 0.10))
    defects = promo_critique_checks.run_strict_promo_checks(
        tmp_path, "master-16x9", dummy_mp4, mcp_result={"avsync": "verdict: synced"}
    )
    assert defects == []
```

- [ ] **Step 2: Run test to verify it fails / inspect existing critique behavior**

Run: `.venv/bin/pytest tests/test_promo_v2.py -v`
Expected: FAIL (`ImportError` or test failure before `promo_v2.py` exists)

- [ ] **Step 3: Implement `promo_v2.py`, update `promo.py`, `promo_critique_checks.py`, and `cli/promo.py`**

- `promo_v2.py` (< 580 lines):
  1. Resolve BGM track (from `project.assets` or `library.search_assets(type="audio", tags=["bgm"])`).
  2. In `audio_mode="bgm-only"`, run `promo_music_sfx.snap_beats_to_music(...)` + `build_luxury_sfx_cues(...)` + `master_bgm_with_sfx(...)` (no TTS VO). In `vo+bgm`, preserve `promo_audio.synthesize_per_beat_vo`.
  3. Acquire SVG icon/graphic elements per beat via `svg_acquire.acquire_svg_asset(...)` (local library -> online SVG -> PNG trace -> solid-bg gen trace).
  4. Render per-beat components:
     - Playwright high-DPI transparent UI cards (using `templates/motion-html/*.html`) OR Blender 3D mesh pass (`stage_3d` when `beat.model_asset` is set) -> passed into `effectcraft_3d.render_3d_card_scene` (`advanced3D` 3D tilt, camera dolly/orbit, PBR light + `ec.generate.cclightsweep` + kinetic 3D text + `motionBlur`).
     - SVG assembly overlay via `effectcraft_svg.render_svg_assembly_comp` (`edit.pasteSvg` + `trim` + 3D spring burst).
     - Fast animated aurora backdrop (`promo_backdrop.render_motion_backdrop`) on `V1`.
  5. Assemble master timeline in **FilmCraft** (`filmcraft-cli` / `TimelineCompiler` pattern): `V1` (aurora/stage), `V2` (EffectCraft 3D card & SVG ProRes 4444 layers), `V3` (3D title/CTA lockup or captions), `A2` (BGM with `parametric_eq`), `A3` (layered SFX with `constant_power`), applying native FilmCraft transitions (`flip_motion`, `spin_3d`, `light_sweep`, `whip`) between beats and exporting via `file.exportMedia` (`h264`, `loudnessLufs=-14.0`, `fps=fps`) + FFmpeg BT.709 color compliance ensure (`tv/bt709/yuv420p`) + `.fcproj` persisted under `out/promo/<deliv_id>.fcproj`.
  6. Write `promo-render-meta.json` (`audio_mode`, `composer="v2"`, `bpm`, `beat_ranges`, `fallback_beats`, `sfx_count`) and run `video.qc_report` + `export_otio_timeline`.
- Wire `ms promo plan --audio-mode bgm-only|vo+bgm --style motion|narrative|education --composer v2|v1` and `ms promo render` dispatch.

- [ ] **Step 4: Run tests and lint**

Run: `.venv/bin/pytest tests/test_promo_v2.py tests/test_promo_polish.py -v && .venv/bin/ruff check src/media_studio/promo_v2.py src/media_studio/promo.py src/media_studio/promo_critique_checks.py src/media_studio/cli/promo.py`
Expected: PASS

---

### Task 8: Live E2E Benchmark Project `~/Projects/novapulse-promo-v2` (No-VO SaaS Hybrid)

**Files:**
- Create (outside repo, user workspace): `~/Projects/novapulse-promo-v2/project.yaml` and SVG/card/audio staging via `ms` CLI

- [ ] **Step 1: Scaffold and stage `~/Projects/novapulse-promo-v2`**

- Configure `NovaPulse` (fintech/SaaS observability platform) with obsidian-indigo brand palette (`#070913`, `#131A2E`, `#6366F1` / `#22D3EE`, `#F8FAFC`), **NO voiceover** (`audio_mode: bgm-only`, `composer: v2`, `promo_style: motion`), BGM track selected from populated `~/.local/share/media-studio/library/`, SVG icons acquired via `svg_acquire` (e.g. `shield`, `zap`, `activity`, `layers`, `arrow-right`), and **0 AI video generation calls**.
- Plan 5 beat-locked scenes combining *SberBank* (3D tilted glassmorphic feature cards, crisp foley snaps, tactile `9:16` layout) and *Supahub* (dark aurora stage, dynamic 3D kinetic typography, SVG vector assembly, `16:9` widescreen pacing).

- [ ] **Step 2: Run Gate 1 Storyboard, EffectCraft -> FilmCraft Render (`60 fps`), `ms promo qc`, and `ms promo critique`**

Run:
```bash
.venv/bin/ms promo render ~/Projects/novapulse-promo-v2 --auto --force --fps 60
.venv/bin/ms promo qc ~/Projects/novapulse-promo-v2
.venv/bin/ms promo critique ~/Projects/novapulse-promo-v2
```
Expected: Both `master-16x9.mp4` and `reel-9x16.mp4` pass `qc` (`-14.0 LUFS`, `tv/bt709/yuv420p`, 60 fps) and `critique` (`exit=0`, `0` errors), with `.fcproj` and `.ecproj` artifacts saved under `out/promo/`.

- [ ] **Step 3: Quantitative & Visual Inspection vs Reference Videos**

- Run `media_motion`, `media_avsync`, and `media_frames` (`image_inline=true`) on both `master-16x9.mp4` and `reel-9x16.mp4`.
- Compare motion energy, onset sync score, LRA/loudness, 3D card perspective, SVG assembly, and SFX layering honestly against *Supahub SaaS* and *SberBank SaaS* in `/home/superbypassudin/Downloads/Video Testing/Promotional ⁄ Ad/`.

---

## Self-Review Checklist

1. **Spec coverage**:
   - Production library bootstrap across all 4 categories -> Task 2.
   - SVG-first search (`iconify` + `wikimedia` SVG + `--format svg`) -> Task 1.
   - 4-step SVG acquire + PNG trace + solid-bg image-gen fallback + raster photo preservation -> Task 3.
   - EffectCraft `advanced3D` physics (`calc_spring`, 3D transforms, camera, lights, light sweep, solid keying, `edit.pasteSvg` assembly) + Blender mesh routing -> Task 4.
   - AI video gen guardrails (`solid_object` / `narrative_scene` only) -> Task 5.
   - Beat-locked BGM + layered luxury SFX + EQ/reverb/ducking -> Task 6.
   - EffectCraft -> FilmCraft `.fcproj` Promo v2 composer + critique updates -> Task 7.
   - New No-VO SaaS Hybrid benchmark project in `~/Projects/novapulse-promo-v2` -> Task 8.
2. **File size discipline**: Every new module (`iconify.py`, `library_bootstrap.py`, `svg_acquire.py`, `effectcraft_3d.py`, `effectcraft_svg.py`, `promo_gen_policy.py`, `promo_music_sfx.py`, `promo_v2.py`) is scoped to stay strictly `< 600` lines.
3. **Consistency check**: `PromoPlan` / `PromoBeat` fields (`audio_mode`, `promo_style`, `composer`, `gen_mode`, `camera_move`, `card_3d`, `svg_queries`) align identically across Tasks 5, 6, 7, and 8.

