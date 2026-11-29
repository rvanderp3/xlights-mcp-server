# Feature Spec: Audio-Reactive Sequence Dynamics

**Source design:** `christmas-2026/docs/superpowers/specs/2026-11-29-audio-reactive-sequencing-design.md`

## Summary

Add a generic, model-agnostic amplitude-dynamics feature to the sequence
engine: a per-song loudness curve drives effect **coverage** (which models and
layers are active), **density** (count/width parameters), per-effect
**brightness** (`C_SLIDER_Brightness`), and an optional **relay** on/off
timeline. `dynamics=None` preserves today's output exactly.

## Constitution Check

- **I. Model-Agnostic Design** — roles, anchor tiers, and relay/display names
  arrive as data; no model names appear in engine code.
- **II. Musical Fidelity** — every decision derives from the existing RMS
  loudness envelope; no arbitrary timing.
- **III. Never Destructive** — `dynamics=None` is the legacy path; `.xsq` files
  are never overwritten.
- **IV. Professional Quality Output** — brightness uses xLights' own
  `C_SLIDER_Brightness` palette key, verified against the xLights source.
- **V. Graceful Degradation** — an empty spectrum or empty anchor set falls back
  to the legacy behaviour.
- **VI. Testing/TDD** — tests are written and watched to fail before the
  implementation.

## Non-goals

- Real-time reactive lighting.
- Per-pixel animations or custom geometry.
- Hardcoded model names.
