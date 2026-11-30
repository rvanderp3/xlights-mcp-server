# Preserve the Matrix (display) config across sequence rebuilds — Design

**Date:** 2026-11-30
**Status:** Draft (awaiting approval)
**Repo:** `xlights-mcp-server`

## Intent

When `create_sequence` rebuilds a song that already has a sequence, carry forward
the **display model** (the Matrix) effects and the sequence's **timing tracks**
from the previous sequence, so hand-set pictures/animations/faces and their
lyric tracks survive a rebuild.

## Why

The Matrix is the show's `display` model: the generator deliberately places
nothing on it, and the user sets its content (Pictures/animation, or a Faces
effect + timing track) by hand in xLights. But `_generate_auto` writes a brand
new `SequenceSpec`, so a rebuild produces a new `.xsq` with an **empty Matrix
and no timing tracks** — the hand-set work is orphaned in the old file.

## Design

### 1. Read the previous sequence — new `xlights_mcp/sequencer/preserve.py`

```python
def read_preserved(xsq_path: Path, display_models: set[str]) -> Preserved
# Preserved(effects: list[EffectPlacement], timing_tracks: list[TimingTrack])
```

Parse the `.xsq` tree and resolve its index spaces back into spec objects:

- For each `<ElementEffects>/<Element type="model">` whose `name` is in
  `display_models`: walk each `EffectLayer`/`Effect`, resolve `ref` into the
  `<EffectDB>` settings string (→ `settings` dict) and `palette` into the
  `<ColorPalettes>` string (→ `ColorPalette`), and build an `EffectPlacement`
  (model, layer, effect name, start/end ms).
- For each `<ElementEffects>/<Element type="timing">`: build a `TimingTrack`
  from its `EffectLayer`/`Effect` labels (one layer per `EffectLayer`).

### 2. Integrate in `_generate_auto`

- **Source:** the most recently modified `<base>*.xsq` in the show folder,
  overridable by a new `preserve_from` path. `None`/absent → nothing preserved.
- `preserved = read_preserved(source, set(policy.display_models))` — the same
  role that makes the generator skip the Matrix.
- `all_effects += preserved.effects`; merge `preserved.timing_tracks` into
  `timing_tracks`, **by name** (a preserved track replaces a generated one).
- The writer re-dedups palettes and `EffectDB`, so no index bookkeeping leaks.

### 3. Output

Keep today's never-overwrite behaviour: the rebuild writes a new `.xsq`; the
previous file is left untouched.

## Decisions (correct me)

- **Scope = display-model effects + all timing tracks** (a Matrix face/lyrics
  track travels with its content).
- **Source = newest `<base>*.xsq` by mtime**, overridable with `preserve_from`.
- **Preserve verbatim** — no time clamping. If the song length changed, warn and
  keep the times; the user decides.
- **New file, not in-place** — keeps the never-overwrite guarantee.
- **Timing tracks merge by name**; a preserved track wins over a generated one.
- Keyed to `dynamics.display_models`, so `dynamics=None` (legacy) is unchanged.

## Non-goals

- Preserving hand-edits on **rhythmic** models (the generator owns those).
- Preserving matrix **model/face definitions** — those live in
  `xlights_rgbeffects.xml`, not the sequence.

## Validation

1. Unit: parse a fixture `.xsq` containing a Matrix picture effect + a timing
   track → `read_preserved` returns the right placements/labels (palette and
   settings resolved).
2. Integration: `_generate_auto` against a show whose existing `<base>.xsq` has
   Matrix effects → the written spec contains them, re-deduped.
3. Regression: with no previous sequence (or no display models), the output is
   byte-identical to today's.
