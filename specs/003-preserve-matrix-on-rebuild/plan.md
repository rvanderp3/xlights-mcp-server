# Preserve Matrix (display) config across rebuilds — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When `create_sequence` rebuilds a song that already has a sequence, carry forward the display model (Matrix) effects and the sequence's timing tracks from the previous `.xsq`.

**Architecture:** A new `sequencer/preserve.py` reads a prior `.xsq`, resolving its `EffectDB`/`ColorPalettes` index spaces back into `EffectPlacement`s (for the display models) and `TimingTrack`s. `_generate_auto` finds the newest prior sequence for the song, appends those placements, and merges the timing tracks by name before the writer re-dedups everything.

**Tech Stack:** Python 3.11+, pydantic v2, stdlib `xml.etree`, pytest.

**Spec:** `specs/003-preserve-matrix-on-rebuild/spec.md`

## Global Constraints

- Engine repo `~/xlights-mcp-server`; its constitution requires **TDD** (red-green-refactor, AAA, 100% coverage).
- **No model names in engine code** — display models arrive via `dynamics.display_models`.
- **`dynamics=None` output is unchanged** (the regression contract).
- Output stays **never-overwrite**: the rebuild writes a new `.xsq`; the prior file is untouched.
- Timing tracks merge **by name**; a preserved track replaces a generated one.

## Review Focus

- A prior sequence **with no Matrix effects** adds nothing.
- A prior sequence for a **different song** is never used.
- A **timing-track name collision** resolves to the preserved track, and the track appears once.
- The song length **changed** → warn, keep the preserved times unchanged.
- No prior sequence / no display models → output **byte-identical** to today.

---

### Task 1: `ColorPalette.from_xlights_string`

**Files:**
- Modify: `src/xlights_mcp/xlights/palettes.py`
- Test: `tests/test_palettes.py` (create)

**Interfaces:**
- Produces: `ColorPalette.from_xlights_string(cls, s: str) -> ColorPalette` — the inverse of the existing `to_xlights_string()`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_palettes.py
from xlights_mcp.xlights.palettes import ColorPalette


def test_palette_string_round_trips():
    p = ColorPalette(colors=["#FF0000", "#00FF00", "#FFFFFF"],
                     active_colors=[1, 2, 3], brightness=35)
    assert ColorPalette.from_xlights_string(p.to_xlights_string()) == p


def test_palette_reads_colors_checkboxes_and_brightness():
    s = ("C_BUTTON_Palette1=#FF0000,C_BUTTON_Palette2=#00FF00,"
         "C_CHECKBOX_Palette1=1,C_SLIDER_Brightness=35")
    p = ColorPalette.from_xlights_string(s)
    assert p.colors[:2] == ["#FF0000", "#00FF00"]
    assert p.active_colors == [1]
    assert p.brightness == 35
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ~/xlights-mcp-server && .venv/bin/pytest tests/test_palettes.py -q`
Expected: FAIL — `AttributeError: type object 'ColorPalette' has no attribute 'from_xlights_string'`.

- [ ] **Step 3: Implement**

Add a `classmethod from_xlights_string` to `ColorPalette`: split on `,`; collect `C_BUTTON_Palette<i>=<hex>` into `colors` in slot order; `C_CHECKBOX_Palette<i>=1` into `active_colors`; `C_SLIDER_Brightness=<n>` into `brightness`; `C_SLIDER_SparkleFrequency` / `C_COLOURPICKERCTRL_SparklesColour` into the sparkle fields. Ignore unknown keys.

- [ ] **Step 4: Run to verify it passes**

Run: `cd ~/xlights-mcp-server && .venv/bin/pytest tests/test_palettes.py -q`
Expected: PASS (2).

- [ ] **Step 5: Commit**

```bash
cd ~/xlights-mcp-server
git add src/xlights_mcp/xlights/palettes.py tests/test_palettes.py
git commit -m "feat(palettes): ColorPalette.from_xlights_string"
```

---

### Task 2: `preserve.py` — find the prior sequence and read it back

**Files:**
- Create: `src/xlights_mcp/sequencer/preserve.py`
- Test: `tests/test_preserve.py`

**Interfaces:**
- Consumes: `ColorPalette.from_xlights_string` (Task 1); `EffectPlacement`, `TimingTrack`, `TimingTrackLabel`, `SequenceSpec`, `write_xsq` (`xlights_mcp.xlights.xsq_writer`).
- Produces:
  - `class Preserved(BaseModel)`: `effects: list[EffectPlacement] = []`, `timing_tracks: list[TimingTrack] = []`
  - `find_previous(show_path: Path, base_name: str) -> Path | None`
  - `read_preserved(xsq_path: Path, display_models: set[str]) -> Preserved`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_preserve.py
import time
from pathlib import Path

from xlights_mcp.sequencer.preserve import find_previous, read_preserved
from xlights_mcp.xlights.models import LightModel, ShowConfig
from xlights_mcp.xlights.palettes import ColorPalette
from xlights_mcp.xlights.xsq_writer import (
    EffectPlacement, SequenceSpec, TimingTrack, TimingTrackLabel, write_xsq,
)


def _write_seq(path: Path, effects, tracks=()):
    show = ShowConfig(show_path=str(path.parent), show_name="t",
                      models=[LightModel(name="Matrix", display_as="Matrix", pixel_count=1),
                              LightModel(name="Tree 1", display_as="Tree", pixel_count=1)])
    spec = SequenceSpec(song_title="song", media_file="song.mp3", duration_ms=8000,
                        timing_ms=25, effects=list(effects), timing_tracks=list(tracks))
    write_xsq(spec, show, path)


def test_find_previous_picks_newest_matching_song(tmp_path):
    (tmp_path / "song.xsq").write_text("<x/>")
    time.sleep(0.01)
    newest = tmp_path / "song (generated 1).xsq"
    newest.write_text("<x/>")
    (tmp_path / "other.xsq").write_text("<x/>")
    assert find_previous(tmp_path, "song") == newest


def test_find_previous_none_when_absent(tmp_path):
    assert find_previous(tmp_path, "song") is None


def test_reads_display_model_effects_with_resolved_settings_and_palette(tmp_path):
    pal = ColorPalette(colors=["#FF0000"], active_colors=[1], brightness=40)
    _write_seq(tmp_path / "song.xsq", [
        EffectPlacement(model_name="Matrix", layer=0, effect_name="Pictures",
                        start_time_ms=1000, end_time_ms=4000,
                        settings={"E_FILEPICKER_Pictures_Filename": "a.gif"}, palette=pal),
        EffectPlacement(model_name="Tree 1", layer=0, effect_name="Twinkle",
                        start_time_ms=0, end_time_ms=8000),
    ])
    got = read_preserved(tmp_path / "song.xsq", {"Matrix"})
    assert len(got.effects) == 1
    e = got.effects[0]
    assert (e.model_name, e.effect_name) == ("Matrix", "Pictures")
    assert e.settings == {"E_FILEPICKER_Pictures_Filename": "a.gif"}
    assert e.palette == pal


def test_reads_timing_tracks(tmp_path):
    _write_seq(tmp_path / "song.xsq", [], tracks=[
        TimingTrack(name="Lyrics", labels=[[TimingTrackLabel(label="hi", start_time_ms=0, end_time_ms=500)]])])
    got = read_preserved(tmp_path / "song.xsq", {"Matrix"})
    assert [t.name for t in got.timing_tracks] == ["Lyrics"]
    assert got.timing_tracks[0].labels[0][0].label == "hi"


def test_no_display_models_reads_nothing(tmp_path):
    _write_seq(tmp_path / "song.xsq", [
        EffectPlacement(model_name="Matrix", layer=0, effect_name="Pictures",
                        start_time_ms=0, end_time_ms=1000)])
    got = read_preserved(tmp_path / "song.xsq", set())
    assert got.effects == [] and got.timing_tracks == []
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ~/xlights-mcp-server && .venv/bin/pytest tests/test_preserve.py -q`
Expected: FAIL — `ModuleNotFoundError: xlights_mcp.sequencer.preserve`.

- [ ] **Step 3: Implement `preserve.py`**

- `find_previous`: glob `f"{base_name}.xsq"` and `f"{base_name} (generated *.xsq"`, exclude any without a matching stem pattern, return the newest by `st_mtime` (or `None`).
- `read_preserved`: parse the tree; build `EffectDB` and `ColorPalettes` index lists; for each `<ElementEffects>/<Element type="model">` whose `@name` is in `display_models`, walk `EffectLayer`/`Effect` and build an `EffectPlacement` (resolve `@ref` → `EffectDB[idx]` → settings dict, `@palette` → `ColorPalettes[idx]` → `ColorPalette.from_xlights_string`). For each `<Element type="timing">`, build a `TimingTrack` (one label list per `EffectLayer`).

- [ ] **Step 4: Run to verify it passes**

Run: `cd ~/xlights-mcp-server && .venv/bin/pytest tests/test_preserve.py -q`
Expected: PASS (5).

- [ ] **Step 5: Commit**

```bash
cd ~/xlights-mcp-server
git add src/xlights_mcp/sequencer/preserve.py tests/test_preserve.py
git commit -m "feat(sequencer): read display-model effects + timing tracks from a prior .xsq"
```

---

### Task 3: Integrate into generation + MCP param + skill note

**Files:**
- Modify: `src/xlights_mcp/sequencer/engine.py` (`_generate_auto`, `generate_sequence`)
- Modify: `src/xlights_mcp/server.py` (`create_sequence`)
- Test: `tests/test_preserve_integration.py`
- Modify: `~/.t3/projects/christmas-2026/.agents/skills/christmas-sequence/SKILL.md`

**Interfaces:**
- Consumes: `find_previous`, `read_preserved` (Task 2).
- Produces: `_generate_auto(..., preserve_from: Path | None = None)`, `generate_sequence(..., preserve_from: Path | None = None)`, `server.create_sequence(..., preserve_from: str | None = None)`.

- [ ] **Step 1: Write the failing test**

Follow the `tests/test_engine_accents.py` pattern (build a `SongAnalysis`, monkeypatch `engine.write_xsq`, call `_generate_auto`, inspect `captured["spec"]`).

```python
# tests/test_preserve_integration.py
# Build a show dir whose prior "song.xsq" has a Matrix "Pictures" effect +
# a "Lyrics" timing track; run _generate_auto for the same song with a
# dynamics policy whose display_models == {"Matrix"}; assert:
#   - captured spec has a Matrix "Pictures" placement at the same times
#   - captured spec timing_tracks names include "Lyrics" exactly once
#   - without a prior file, no "Pictures" placement is added (regression)
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ~/xlights-mcp-server && .venv/bin/pytest tests/test_preserve_integration.py -q`
Expected: FAIL — `_generate_auto() got an unexpected keyword argument 'preserve_from'`.

- [ ] **Step 3: Integrate**

- `_generate_auto(..., preserve_from=None)`: after building `all_effects`/`timing_tracks` and before the spec, compute `display = set(policy.display_models) if policy else set()`; `source = preserve_from or find_previous(Path(show_config.show_path), mp3_path.stem)`; if set and `display`: `preserved = read_preserved(source, display)`; `all_effects += preserved.effects`; replace-by-name merge of `preserved.timing_tracks` into `timing_tracks`; log if `preserved` times exceed `analysis.duration_ms`.
- `generate_sequence(..., preserve_from=None)` → forward.
- `server.create_sequence(..., preserve_from: str | None = None)` → forward (docstring).

- [ ] **Step 4: Run the whole suite**

Run: `cd ~/xlights-mcp-server && .venv/bin/pytest -q`
Expected: PASS, no regressions (`test_engine_accents`, `test_dynamics_integration` stay green).

- [ ] **Step 5: Update the skill**

In `christmas-sequence/SKILL.md`, note under the Matrix row / workflow that a **rebuild carries the Matrix content and its timing track forward** from the newest prior `.xsq` for the song (override with `preserve_from`).

- [ ] **Step 6: Commit**

```bash
cd ~/xlights-mcp-server
git add src/xlights_mcp/sequencer/engine.py src/xlights_mcp/server.py tests/test_preserve_integration.py
git commit -m "feat(sequencer): preserve display-model effects + timing tracks on rebuild"
cd ~/.t3/projects/christmas-2026
git add .agents/skills/christmas-sequence/SKILL.md
git commit -m "docs(skill): rebuilds preserve the Matrix config + timing track"
```

---

## Self-Review

- **Spec coverage:** read prior sequence (T2), display-model effects + timing tracks (T2), source = newest `<base>*.xsq` + `preserve_from` (T2/T3), writer re-dedup (free — writer already dedups), new-file output (unchanged), warn on duration change (T3 Step 3), palette index resolution (T1). ✓
- **Step scan:** each step names one action and its checkable result. ✓
- **Type consistency:** `Preserved.effects/timing_tracks`, `find_previous(Path, str)`, `read_preserved(Path, set[str])`, `preserve_from: Path | None` used identically across tasks. ✓
- **Review Focus:** no-Matrix prior (T3 regression), different song (T2 `find_previous` test), timing collision (T3 by-name merge), duration change (T3 warn), byte-identical (T3 regression). ✓
- **Proportion:** 3 tasks; code blocks are signatures/assertions. ✓
