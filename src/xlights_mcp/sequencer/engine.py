"""Sequence generation engine — orchestrates audio analysis → effect placement → .xsq output.

Architecture: 3-layer approach matching professional sequencing patterns:
  Layer 0 (background bed): Sustained effects that run the full section — twinkle, color wash, plasma
  Layer 1 (mid-layer motion): Rhythmic/directional effects synced to downbeats — chase, spirals
  Layer 2 (accent hits): Punchy effects on select beats — shockwave, morph, strobe

Models are assigned ROLES based on their physical type:
  - House outline/rooflines → bass pulse, slow morphs
  - Arches / candy canes → rhythmic chases, mirrored directions
  - Tree → spirals, pinwheels, meteors
  - Custom props → shockwaves, circles, warp
  - Windows / doors → marquee, color wash
  - Flakes / spinners → twinkle, shimmer, pinwheel

Palettes cycle per phrase (every 2-4 bars) for variety, not just per section.
"""

from __future__ import annotations

import logging
import random
import xml.etree.ElementTree as ET
from itertools import pairwise
from pathlib import Path

from pydantic import ValidationError

from xlights_mcp.audio.analyzer import SongAnalysis, StemAnalysis, full_analysis
from xlights_mcp.audio.structure import SongSection
from xlights_mcp.config import AudioConfig
from xlights_mcp.sequencer.dynamics import DynamicsPolicy, IntensityCurve, build_policy
from xlights_mcp.sequencer.profile import (
    BED_EFFECTS,
    BED_LAYER_KEYS,
    MOTION_EFFECTS,
    MOTION_LAYER_KEYS,
    EffectProfile,
    build_profile,
    lean_pool,
)
from xlights_mcp.sequencer.media import stage_media_in_show
from xlights_mcp.sequencer.preserve import (
    Preserved,
    find_previous,
    merge_timing_tracks,
    read_preserved,
)
from xlights_mcp.xlights.models import LightModel, ShowConfig
from xlights_mcp.xlights.palettes import ColorPalette, get_theme_palettes
from xlights_mcp.xlights.show import load_show_config
from xlights_mcp.xlights.xsq_writer import (
    EffectPlacement, SequenceSpec, TimingTrack, TimingTrackLabel, write_xsq,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Professional effect settings — extracted from real human-made sequences
# Multiple variants per effect type for variety
# ---------------------------------------------------------------------------

EFFECT_VARIANTS: dict[str, list[dict[str, str]]] = {
    "Shockwave_hit": [
        # Big expanding shockwave for impact moments
        {"E_CHECKBOX_Shockwave_Blend_Edges": "1", "E_CHECKBOX_Shockwave_Scale": "0",
         "E_SLIDER_Shockwave_Accel": "3", "E_SLIDER_Shockwave_CenterX": "50",
         "E_SLIDER_Shockwave_CenterY": "50", "E_SLIDER_Shockwave_End_Radius": "100",
         "E_SLIDER_Shockwave_End_Width": "5", "E_SLIDER_Shockwave_Start_Radius": "1",
         "E_SLIDER_Shockwave_Start_Width": "25"},
        # Tight imploding shockwave
        {"E_CHECKBOX_Shockwave_Blend_Edges": "1", "E_CHECKBOX_Shockwave_Scale": "0",
         "E_SLIDER_Shockwave_Accel": "0", "E_SLIDER_Shockwave_CenterX": "50",
         "E_SLIDER_Shockwave_CenterY": "50", "E_SLIDER_Shockwave_End_Radius": "0",
         "E_SLIDER_Shockwave_End_Width": "25", "E_SLIDER_Shockwave_Start_Radius": "100",
         "E_SLIDER_Shockwave_Start_Width": "5"},
        # Wide dramatic shockwave
        {"E_CHECKBOX_Shockwave_Blend_Edges": "1", "E_CHECKBOX_Shockwave_Scale": "0",
         "E_SLIDER_Shockwave_Accel": "0", "E_SLIDER_Shockwave_CenterX": "50",
         "E_SLIDER_Shockwave_CenterY": "50", "E_SLIDER_Shockwave_End_Radius": "245",
         "E_SLIDER_Shockwave_End_Width": "50", "E_SLIDER_Shockwave_Start_Radius": "1",
         "E_SLIDER_Shockwave_Start_Width": "10"},
    ],
    "Chase_left": [
        {"B_CHOICE_BufferStyle": "Per Model Single Line", "E_CHECKBOX_Chase_Group_All": "0",
         "E_CHOICE_Chase_Type1": "Left-Right", "E_CHOICE_Fade_Type": "None",
         "E_CHOICE_SingleStrand_Colors": "Palette", "E_NOTEBOOK_SSEFFECT_TYPE": "Chase",
         "E_SLIDER_Color_Mix1": "36", "E_SLIDER_Number_Chases": "1",
         "E_SLIDER_Chase_Rotations": "1"},
    ],
    "Chase_right": [
        {"B_CHOICE_BufferStyle": "Per Model Single Line", "E_CHECKBOX_Chase_Group_All": "0",
         "E_CHOICE_Chase_Type1": "Right-Left", "E_CHOICE_Fade_Type": "None",
         "E_CHOICE_SingleStrand_Colors": "Palette", "E_NOTEBOOK_SSEFFECT_TYPE": "Chase",
         "E_SLIDER_Color_Mix1": "36", "E_SLIDER_Number_Chases": "1",
         "E_SLIDER_Chase_Rotations": "1"},
    ],
    "Chase_from_middle": [
        {"B_CHOICE_BufferStyle": "Per Model Single Line", "E_CHECKBOX_Chase_Group_All": "0",
         "E_CHOICE_Chase_Type1": "From Middle", "E_CHOICE_Fade_Type": "None",
         "E_CHOICE_SingleStrand_Colors": "Palette", "E_NOTEBOOK_SSEFFECT_TYPE": "Chase",
         "E_SLIDER_Color_Mix1": "36", "E_SLIDER_Number_Chases": "1",
         "E_SLIDER_Chase_Rotations": "1"},
    ],
    "Chase_bounce": [
        {"B_CHOICE_BufferStyle": "Per Model Single Line", "E_CHECKBOX_Chase_Group_All": "0",
         "E_CHOICE_Chase_Type1": "Bounce from Left", "E_CHOICE_Fade_Type": "None",
         "E_CHOICE_SingleStrand_Colors": "Palette", "E_NOTEBOOK_SSEFFECT_TYPE": "Chase",
         "E_SLIDER_Color_Mix1": "36", "E_SLIDER_Number_Chases": "1",
         "E_SLIDER_Chase_Rotations": "1"},
    ],
    "Morph_quick": [
        {"E_CHECKBOX_Morph_End_Link": "0", "E_CHECKBOX_Morph_Start_Link": "0",
         "E_CHECKBOX_ShowHeadAtStart": "0", "E_SLIDER_MorphAccel": "0",
         "E_SLIDER_MorphDuration": "20", "E_SLIDER_MorphEndLength": "1",
         "E_SLIDER_MorphStartLength": "1", "E_SLIDER_Morph_End_X1": "0",
         "E_SLIDER_Morph_End_Y1": "0", "E_SLIDER_Morph_Start_X1": "100",
         "E_SLIDER_Morph_Start_Y1": "100"},
        {"E_CHECKBOX_Morph_End_Link": "0", "E_CHECKBOX_Morph_Start_Link": "0",
         "E_CHECKBOX_ShowHeadAtStart": "0", "E_SLIDER_MorphAccel": "0",
         "E_SLIDER_MorphDuration": "20", "E_SLIDER_MorphEndLength": "1",
         "E_SLIDER_MorphStartLength": "1", "E_SLIDER_Morph_End_X1": "100",
         "E_SLIDER_Morph_End_Y1": "100", "E_SLIDER_Morph_Start_X1": "0",
         "E_SLIDER_Morph_Start_Y1": "0"},
    ],
    "Twinkle_ambient": [
        {"E_CHECKBOX_Twinkle_ReRandom": "0", "E_CHECKBOX_Twinkle_Strobe": "0",
         "E_CHOICE_Twinkle_Style": "New Render Method",
         "E_SLIDER_Twinkle_Count": "3", "E_SLIDER_Twinkle_Steps": "14",
         "T_TEXTCTRL_Fadein": "0.5", "T_TEXTCTRL_Fadeout": "1.0"},
    ],
    "Twinkle_dense": [
        {"E_CHECKBOX_Twinkle_ReRandom": "0", "E_CHECKBOX_Twinkle_Strobe": "0",
         "E_CHOICE_Twinkle_Style": "New Render Method",
         "E_SLIDER_Twinkle_Count": "36", "E_SLIDER_Twinkle_Steps": "10",
         "T_TEXTCTRL_Fadein": "0.2", "T_TEXTCTRL_Fadeout": "0.5"},
    ],
    "ColorWash_slow": [
        {"E_CHECKBOX_ColorWash_CircularPalette": "1", "E_TEXTCTRL_ColorWash_Cycles": "1",
         "T_TEXTCTRL_Fadein": "1.0", "T_TEXTCTRL_Fadeout": "1.0"},
    ],
    "ColorWash_fast": [
        {"E_CHECKBOX_ColorWash_CircularPalette": "1", "E_TEXTCTRL_ColorWash_Cycles": "3"},
    ],
    "ColorWash_cycling": [
        {"E_CHECKBOX_ColorWash_CircularPalette": "1", "E_TEXTCTRL_ColorWash_Cycles": "20.0",
         "T_TEXTCTRL_Fadein": "2.5"},
    ],
    "Plasma_slow": [
        {"E_CHOICE_Plasma_Color": "Normal", "E_SLIDER_Plasma_Line_Density": "1",
         "E_SLIDER_Plasma_Speed": "10", "E_SLIDER_Plasma_Style": "10",
         "T_TEXTCTRL_Fadein": "0.5", "T_TEXTCTRL_Fadeout": "0.5"},
    ],
    "Plasma_fast": [
        {"E_CHOICE_Plasma_Color": "Normal", "E_SLIDER_Plasma_Line_Density": "1",
         "E_SLIDER_Plasma_Speed": "80", "E_SLIDER_Plasma_Style": "10",
         "T_TEXTCTRL_Fadein": "0.25", "T_TEXTCTRL_Fadeout": "0.25"},
    ],
    "Spirals_slow": [
        {"E_CHECKBOX_Spirals_3D": "1", "E_CHECKBOX_Spirals_Blend": "0",
         "E_CHECKBOX_Spirals_Grow": "0", "E_CHECKBOX_Spirals_Shrink": "0",
         "E_SLIDER_Spirals_Count": "1", "E_SLIDER_Spirals_Rotation": "20",
         "E_SLIDER_Spirals_Thickness": "50", "E_TEXTCTRL_Spirals_Movement": "1.0",
         "T_TEXTCTRL_Fadein": "0.5", "T_TEXTCTRL_Fadeout": "0.5"},
    ],
    "Spirals_fast": [
        {"E_CHECKBOX_Spirals_3D": "1", "E_CHECKBOX_Spirals_Blend": "0",
         "E_CHECKBOX_Spirals_Grow": "0", "E_CHECKBOX_Spirals_Shrink": "0",
         "E_SLIDER_Spirals_Count": "5", "E_SLIDER_Spirals_Rotation": "20",
         "E_SLIDER_Spirals_Thickness": "18", "E_TEXTCTRL_Spirals_Movement": "3.0"},
    ],
    "Spirals_reverse": [
        {"E_CHECKBOX_Spirals_3D": "1", "E_CHECKBOX_Spirals_Blend": "0",
         "E_CHECKBOX_Spirals_Grow": "0", "E_CHECKBOX_Spirals_Shrink": "0",
         "E_SLIDER_Spirals_Count": "1", "E_SLIDER_Spirals_Rotation": "-20",
         "E_SLIDER_Spirals_Thickness": "50", "E_TEXTCTRL_Spirals_Movement": "-1.0"},
    ],
    "Meteors_explode": [
        {"E_CHECKBOX_Meteors_UseMusic": "0", "E_CHOICE_Meteors_Effect": "Explode",
         "E_CHOICE_Meteors_Type": "Palette", "E_SLIDER_Meteors_Count": "5",
         "E_SLIDER_Meteors_Length": "25", "E_SLIDER_Meteors_Speed": "10",
         "E_SLIDER_Meteors_Swirl_Intensity": "0"},
    ],
    "Meteors_rain": [
        {"E_CHECKBOX_Meteors_UseMusic": "0", "E_CHOICE_Meteors_Effect": "Down",
         "E_CHOICE_Meteors_Type": "Palette", "E_SLIDER_Meteors_Count": "10",
         "E_SLIDER_Meteors_Length": "25", "E_SLIDER_Meteors_Speed": "15",
         "E_SLIDER_Meteors_Swirl_Intensity": "0"},
    ],
    "Pinwheel_sweep": [
        {"E_CHECKBOX_Pinwheel_Rotation": "1", "E_CHOICE_Pinwheel_3D": "Sweep",
         "E_CHOICE_Pinwheel_Style": "New Render Method",
         "E_SLIDER_Pinwheel_ArmSize": "150", "E_SLIDER_Pinwheel_Arms": "10",
         "E_SLIDER_Pinwheel_Speed": "5", "E_SLIDER_Pinwheel_Twist": "60"},
    ],
    "Butterfly_gentle": [
        {"E_CHOICE_Butterfly_Colors": "Palette", "E_CHOICE_Butterfly_Direction": "Normal",
         "E_SLIDER_Butterfly_Chunks": "1", "E_SLIDER_Butterfly_Skip": "2",
         "E_SLIDER_Butterfly_Speed": "10", "E_SLIDER_Butterfly_Style": "1",
         "T_TEXTCTRL_Fadein": "0.25", "T_TEXTCTRL_Fadeout": "0.25"},
    ],
    "Warp_mirror": [
        {"E_CHOICE_Warp_Treatment_APPLYLAST": "constant", "E_CHOICE_Warp_Type": "mirror",
         "E_SLIDER_Warp_X": "50", "E_SLIDER_Warp_Y": "50"},
    ],
    "Warp_wavy": [
        {"E_CHOICE_Warp_Treatment_APPLYLAST": "constant", "E_CHOICE_Warp_Type": "wavy",
         "E_SLIDER_Warp_Speed": "40"},
    ],
    "Marquee_default": [
        {"E_SLIDER_Marquee_Band_Size": "3", "E_SLIDER_Marquee_Skip_Size": "3",
         "E_SLIDER_Marquee_Speed": "3", "E_SLIDER_Marquee_Stagger": "0"},
    ],
    "On_solid": [{}],
}


# ---------------------------------------------------------------------------
# Model role assignments — what role each model type plays in the show
# ---------------------------------------------------------------------------

# Background bed / motion effects now live in `sequencer.profile`, alongside the
# effect-family lean that reshapes them per song.

# Accent effects per model category (Layer 2) — on select beats only
ACCENT_EFFECTS: dict[str, list[str]] = {
    "arch": ["Morph_quick", "Shockwave_hit"],
    "tree": ["Shockwave_hit", "Meteors_explode"],
    "single_line": ["Morph_quick"],
    "poly_line": ["Morph_quick"],
    "window": ["Shockwave_hit"],
    "custom": ["Shockwave_hit", "Morph_quick"],
    "other": ["Shockwave_hit"],
}

# Section energy thresholds
HIGH_ENERGY_THRESHOLD = 0.65
LOW_ENERGY_THRESHOLD = 0.35


# ---------------------------------------------------------------------------
# Stem-driven effect overrides — when a stem dominates, shift effect choices
# ---------------------------------------------------------------------------

# Motion effects to prefer when a specific stem dominates the section
STEM_MOTION_OVERRIDES: dict[str, dict[str, list[str]]] = {
    "drums": {
        "arch": ["Chase_left", "Chase_right", "Chase_bounce"],
        "tree": ["Meteors_rain", "Meteors_explode"],
        "single_line": ["Chase_left", "Chase_right", "Chase_bounce"],
        "poly_line": ["Chase_left", "Chase_right"],
        "window": ["Marquee_default"],
        "custom": ["Plasma_fast", "Warp_wavy"],
        "other": ["Chase_from_middle", "ColorWash_fast"],
    },
    "bass": {
        "arch": ["ColorWash_fast", "Chase_from_middle"],
        "tree": ["Spirals_slow", "Pinwheel_sweep"],
        "single_line": ["ColorWash_fast", "Chase_from_middle"],
        "poly_line": ["ColorWash_fast"],
        "window": ["ColorWash_fast"],
        "custom": ["Plasma_slow", "Warp_mirror"],
        "other": ["ColorWash_fast"],
    },
    "vocals": {
        "arch": ["ColorWash_slow", "Twinkle_ambient"],
        "tree": ["Spirals_slow", "Plasma_slow"],
        "single_line": ["ColorWash_slow"],
        "poly_line": ["ColorWash_slow"],
        "window": ["ColorWash_slow"],
        "custom": ["Butterfly_gentle", "Twinkle_ambient"],
        "other": ["ColorWash_slow"],
    },
    "other": {
        "arch": ["Chase_left", "Chase_right", "Chase_from_middle"],
        "tree": ["Spirals_fast", "Spirals_reverse", "Pinwheel_sweep"],
        "single_line": ["Chase_left", "Chase_right"],
        "poly_line": ["Chase_left", "Chase_right"],
        "window": ["Marquee_default"],
        "custom": ["Plasma_fast", "Warp_wavy", "Warp_mirror"],
        "other": ["Chase_from_middle"],
    },
}

# Accent effects to prefer when a specific stem dominates
STEM_ACCENT_OVERRIDES: dict[str, list[str]] = {
    "drums": ["Shockwave_hit", "Morph_quick"],
    "bass": ["Morph_quick"],
    "vocals": [],  # suppress accents during vocal sections
    "other": ["Shockwave_hit"],
}

# Signature motif: one motion effect stamped on the first bars of each chorus.
SIGNATURE_BARS = 2
SIGNATURE_SECTIONS = frozenset({"chorus", "instrumental"})

# Section-type → effect palette guidance
SECTION_TYPE_CONFIG: dict[str, dict] = {
    "intro": {"use_motion": False, "use_accents": False, "bed_override": "ColorWash_slow"},
    "outro": {"use_motion": False, "use_accents": False, "bed_override": "Twinkle_ambient"},
    "verse": {"use_motion": True, "use_accents": False},
    "chorus": {"use_motion": True, "use_accents": True},
    "bridge": {"use_motion": True, "use_accents": True,
               "motion_override": {"tree": ["Pinwheel_sweep", "Spirals_reverse"],
                                   "custom": ["Warp_mirror", "Warp_wavy"],
                                   "arch": ["Chase_bounce"],
                                   "single_line": ["Chase_bounce"],
                                   "poly_line": ["Chase_bounce"]}},
    "transition": {"use_motion": False, "use_accents": False, "bed_override": "ColorWash_slow"},
    "unknown": {"use_motion": True, "use_accents": False},
    "instrumental": {"use_motion": True, "use_accents": True},
}


# ---------------------------------------------------------------------------
# Model grouping — auto-detect groups from model names
# ---------------------------------------------------------------------------

# Patterns to detect model groups: (group_name, name_patterns, model_category_override)
# DEPRECATED — kept only as fallback when show has no xLights-defined model groups
_LEGACY_GROUP_PATTERNS: list[tuple[str, list[str], str | None]] = [
    ("canes", ["Left Cane", "Right Cane"], "arch"),
    ("arches", ["Arches-"], "arch"),
    ("flakes", ["Flake "], "custom"),
    ("spinners", ["Spinner "], "custom"),
    ("rooflines", ["Roofline", "Roof Peak", "Garage Roofline", "Porch Roofline"], "single_line"),
    ("pillars", ["Pillar"], "single_line"),
    ("windows_doors", ["Window", "Door"], "window"),
    ("bulbs", ["Bulb "], "custom"),
]


def _detect_model_groups(
    models: list[LightModel],
    show_config: ShowConfig,
) -> tuple[
    dict[str, list[LightModel]],  # group_name → member models
    list[LightModel],              # ungrouped models
    dict[str, str],                # group_name → model_category
]:
    """Auto-detect model groups, preferring xLights-defined groups.

    Checks show_config.model_groups first (parsed from xlights_rgbeffects.xml).
    Falls back to common-prefix detection if no xLights groups exist.

    Returns grouped models (effects applied identically to all members),
    ungrouped models (effects applied individually), and category overrides.
    """
    model_by_name: dict[str, LightModel] = {m.name: m for m in models}

    # --- Strategy 1: Use xLights-defined model groups ---
    if show_config.model_groups:
        groups: dict[str, list[LightModel]] = {}
        group_categories: dict[str, str] = {}
        grouped_names: set[str] = set()

        for mg in show_config.model_groups:
            members = [model_by_name[n] for n in mg.members if n in model_by_name]
            if len(members) >= 2:
                groups[mg.name] = members
                grouped_names.update(m.name for m in members)
                # Derive category from majority of member model categories
                cats = [m.model_category for m in members]
                group_categories[mg.name] = max(set(cats), key=cats.count)

        if groups:
            ungrouped = [m for m in models if m.name not in grouped_names]
            logger.info(f"Using {len(groups)} xLights-defined model groups")
            return groups, ungrouped, group_categories

    # --- Strategy 2: Automatic common-prefix grouping ---
    # Group models that share a common prefix (e.g. "Left Cane 1", "Left Cane 2" → "left_cane")
    groups = {}
    group_categories = {}
    grouped_names: set[str] = set()

    prefix_buckets: dict[str, list[LightModel]] = {}
    for model in models:
        # Strip trailing digits/spaces to find the base prefix
        name = model.name.rstrip("0123456789 -")
        if name and name != model.name:
            prefix_buckets.setdefault(name, []).append(model)

    for prefix, members in prefix_buckets.items():
        if len(members) >= 2:
            group_key = prefix.strip().lower().replace(" ", "_")
            groups[group_key] = members
            grouped_names.update(m.name for m in members)
            cats = [m.model_category for m in members]
            group_categories[group_key] = max(set(cats), key=cats.count)

    ungrouped = [m for m in models if m.name not in grouped_names]
    logger.info(f"Auto-detected {len(groups)} model groups by common prefix")
    return groups, ungrouped, group_categories


def generate_sequence(
    mp3_path: Path,
    show_path: Path | None,
    mode: str = "auto",
    palette_hint: str | None = None,
    theme: str | None = None,
    audio_config: AudioConfig | None = None,
    vocal_assignments: dict[str, str] | None = None,
    dynamics: dict | None = None,
    preserve_from: Path | None = None,
    palette: list[str] | None = None,
    effect_profile: dict | None = None,
) -> dict:
    """Generate a complete xLights sequence from a music file.

    Args:
        vocal_assignments: Optional mapping of model_name → vocal track name.
            Use "all" as key to assign a track to all singing models.
            If None and singing models exist, returns discovery info instead
            of generating, so the caller can prompt the user.
    """
    if not show_path or not show_path.exists():
        return {"error": f"Show path not found: {show_path}"}

    if preserve_from is not None and not Path(preserve_from).exists():
        return {"error": f"preserve_from not found: {preserve_from}"}

    show_config = load_show_config(show_path)
    if not show_config.models:
        return {"error": "No models found in show configuration"}

    try:
        policy = build_policy(dynamics)
    except ValidationError as exc:
        first = exc.errors()[0]
        return {"error": f"Invalid dynamics config: {first.get('msg', 'invalid')}"}

    try:
        profile = build_profile(effect_profile, known_keys=set(EFFECT_VARIANTS))
    except (ValidationError, ValueError) as exc:
        return {"error": f"Invalid effect_profile: {exc}"}

    analysis = full_analysis(mp3_path, audio_config)

    if mode == "auto":
        return _generate_auto(
            analysis, show_config, mp3_path, palette_hint, theme,
            vocal_assignments=vocal_assignments, policy=policy,
            preserve_from=preserve_from, palette=palette,
            effect_profile=profile,
        )
    elif mode == "guided":
        return _generate_guided_preview(analysis, show_config)
    elif mode == "template":
        return {"error": "Template mode not yet implemented. Use 'auto' or 'guided'."}
    else:
        return {"error": f"Invalid mode: {mode}"}


def preview_sequence_plan(
    mp3_path: Path,
    show_path: Path | None,
    mode: str = "auto",
    audio_config: AudioConfig | None = None,
) -> dict:
    """Preview what a sequence would look like without generating."""
    if not show_path or not show_path.exists():
        return {"error": f"Show path not found: {show_path}"}

    analysis = full_analysis(mp3_path, audio_config)
    show_config = load_show_config(show_path)

    sections_summary = []
    for s in analysis.sections:
        sections_summary.append({
            "label": s.label,
            "start": f"{s.start_time:.1f}s",
            "end": f"{s.end_time:.1f}s",
            "duration": f"{s.duration:.1f}s",
            "energy": f"{s.energy_level:.2f}",
        })

    return {
        "song": mp3_path.stem,
        "duration": f"{analysis.duration_seconds:.1f}s",
        "tempo": f"{analysis.beats.tempo:.0f} BPM",
        "beat_count": len(analysis.beats.beat_times),
        "sections": sections_summary,
        "models": len(show_config.models),
        "controllers": len(show_config.controllers),
    }


# ---------------------------------------------------------------------------
# Auto-generation engine
# ---------------------------------------------------------------------------


def _tiles(section: SongSection, downbeats: list[float], default_s: float = 2.0) -> list[tuple[int, int]]:
    """Split a section into tiles: bar-aligned where downbeats exist, else default_s."""
    start, end = section.start_time, section.end_time
    interior = [t for t in downbeats if start < t < end]
    boundaries = [start, *interior, end]
    if len(boundaries) < 3:
        boundaries = [start]
        t = start + default_s
        while t < end:
            boundaries.append(t)
            t += default_s
        boundaries.append(end)
    return [
        (int(a * 1000), int(b * 1000))
        for a, b in pairwise(boundaries)
        if b > a
    ]


def _quantize_brightness(brightness: int) -> int:
    """Snap to 5% steps so adjacent bed tiles merge into one effect."""
    return max(0, min(100, round(brightness / 5) * 5))


def _strip_fades(settings: dict[str, str], keep_in: bool, keep_out: bool) -> dict[str, str]:
    """Drop the fade-in/out on interior bed runs so a tile boundary is not a blink."""
    out = dict(settings)
    if not keep_in:
        out.pop("T_TEXTCTRL_Fadein", None)
    if not keep_out:
        out.pop("T_TEXTCTRL_Fadeout", None)
    return out


def _apply_relay_min_on_time(
    effects: list[EffectPlacement],
    minimum_on_time_models: dict[str, float],
    duration_ms: int,
) -> list[EffectPlacement]:
    """Convert configured relay models to solid On/Off windows with minimum pulses."""
    if not minimum_on_time_models:
        return effects

    duration_ms = max(0, duration_ms)
    relay_white = ColorPalette(colors=["#FFFFFF"], active_colors=[1])
    replacements: dict[str, list[EffectPlacement]] = {}

    for model_name, minimum_seconds in minimum_on_time_models.items():
        model_effects = [effect for effect in effects if effect.model_name == model_name]
        if not model_effects:
            continue

        minimum_ms = max(1, round(minimum_seconds * 1000))
        spans: list[tuple[int, int]] = []
        for effect in model_effects:
            if effect.effect_name == "Off":
                continue
            start = max(0, min(duration_ms, effect.start_time_ms))
            end = max(start, min(duration_ms, effect.end_time_ms))
            if end <= start:
                continue
            if end - start < minimum_ms:
                if duration_ms < minimum_ms:
                    start, end = 0, duration_ms
                elif start + minimum_ms > duration_ms:
                    start, end = duration_ms - minimum_ms, duration_ms
                else:
                    end = start + minimum_ms
            spans.append((start, end))

        if not spans:
            continue

        spans.sort()
        merged: list[list[int]] = []
        for start, end in spans:
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])

        model_output: list[EffectPlacement] = []
        cursor = 0
        for start, end in merged:
            if start > cursor:
                model_output.append(EffectPlacement(
                    model_name=model_name, layer=0, effect_name="Off",
                    start_time_ms=cursor, end_time_ms=start,
                ))
            model_output.append(EffectPlacement(
                model_name=model_name, layer=0, effect_name="On",
                start_time_ms=start, end_time_ms=end,
                palette=relay_white,
            ))
            cursor = end
        if cursor < duration_ms:
            model_output.append(EffectPlacement(
                model_name=model_name, layer=0, effect_name="Off",
                start_time_ms=cursor, end_time_ms=duration_ms,
            ))
        replacements[model_name] = model_output

    if not replacements:
        return effects
    return [effect for effect in effects if effect.model_name not in replacements] + [
        effect for model_output in replacements.values() for effect in model_output
    ]


def _generate_auto(
    analysis: SongAnalysis,
    show_config: ShowConfig,
    mp3_path: Path,
    palette_hint: str | None,
    theme: str | None,
    vocal_assignments: dict[str, str] | None = None,
    policy: DynamicsPolicy | None = None,
    preserve_from: Path | None = None,
    palette: list[str] | None = None,
    effect_profile: EffectProfile | None = None,
) -> dict:
    """Professional-quality automatic sequence generation.

    Uses a 3-layer approach with model group synchronization:
      Layer 0: Background bed (twinkle, wash) — runs full section
      Layer 1: Motion (chase, spirals) — synced to bars
      Layer 2: Accent hits (shockwave, morph) — on drum hits, or the beat grid without stems

    Grouped models (canes, arches, etc.) get identical effects for synchronization.
    """
    rng = random.Random(hash(mp3_path.stem))  # deterministic per song

    # Build palette pool
    theme_palettes = get_theme_palettes(theme)
    palette_pool = list(theme_palettes.values())
    if palette:
        palette_pool = [ColorPalette(colors=list(palette),
                                     active_colors=list(range(1, len(palette) + 1)))]
    if not palette_pool:
        palette_pool = [ColorPalette(colors=["#FFFFFF"], active_colors=[1])]

    all_palettes: list[ColorPalette] = list(palette_pool)
    all_effects: list[EffectPlacement] = []

    # Pre-compute beats within each section
    section_beats = _precompute_section_beats(analysis)
    section_downbeats = _precompute_section_downbeats(analysis)

    # Amplitude dynamics: a curve plus the models excluded from rhythmic effects.
    curve = IntensityCurve.from_spectrum(analysis.spectrum) if policy is not None else None
    excluded: set[str] = set()
    fixed_models = {}
    relay_min_on_time_models = {}
    if policy is not None:
        known = {m.name for m in show_config.models}
        for field in ("relay_models", "display_models"):
            names = getattr(policy, field)
            missing = [n for n in names if n not in known]
            if missing:
                logger.warning(f"dynamics: ignoring unknown {field}: {missing}")
            policy = policy.model_copy(update={field: [n for n in names if n in known]})

        fixed_models = {
            name: effect for name, effect in policy.fixed_models.items()
            if name in known
        }
        for name in policy.fixed_models:
            if name not in known:
                logger.warning(f"dynamics: ignoring unknown fixed model '{name}'")

        relay_min_on_time_models = {
            name: seconds
            for name, seconds in policy.relay_min_on_time_models.items()
            if name in known and name not in fixed_models
        }
        for name in policy.relay_min_on_time_models:
            if name not in known:
                logger.warning(f"dynamics: ignoring unknown relay minimum-on model '{name}'")
            elif name in fixed_models:
                logger.warning(f"dynamics: fixed effect takes precedence over relay minimum-on model '{name}'")
        excluded = set(policy.display_models) | set(policy.relay_models) | set(fixed_models)
    pipeline_models = [m for m in show_config.models if m.name not in excluded]
    all_pipeline_names = [m.name for m in pipeline_models]

    # Detect model groups (uses xLights-defined groups, falls back to prefix detection)
    groups, ungrouped, group_categories = _detect_model_groups(pipeline_models, show_config)
    logger.info(f"Detected {len(groups)} model groups, {len(ungrouped)} ungrouped models")
    for gname, members in groups.items():
        logger.info(f"  Group '{gname}': {[m.name for m in members]}")

    # Identify singing models (models with face definitions) — exclude from regular pipeline
    singing_models: dict[str, str] = {}  # model_name → face_definition_name
    singing_model_names: set[str] = set()
    for m in pipeline_models:
        if m.face_definitions:
            singing_models[m.name] = m.face_definitions[0]
            singing_model_names.add(m.name)

    # Remove singing models from groups and ungrouped lists
    for group_name in list(groups.keys()):
        groups[group_name] = [m for m in groups[group_name] if m.name not in singing_model_names]
        if not groups[group_name]:
            del groups[group_name]
            group_categories.pop(group_name, None)
    ungrouped = [m for m in ungrouped if m.name not in singing_model_names]

    if singing_models:
        logger.info(f"Singing models excluded from regular pipeline: {list(singing_models.keys())}")

    # Track last motion effect key to avoid consecutive repeats
    last_motion_key_per_group: dict[str, str] = {}

    # Helper to generate effects for a model category and apply to a list of model names
    def generate_for_models(model_names: list[str], cat: str, group_seed: str):
        group_rng = random.Random(hash(group_seed + mp3_path.stem))
        stem_data: StemAnalysis = analysis.stem_analysis

        def emit(layer, effect_name, start_ms, end_ms, settings, palette, trim=True,
                 brightness=None, level=None):
            """Emit an effect, applying coverage/brightness/density when a policy is set."""
            if policy is not None:
                if level is None:
                    level = curve.level((start_ms + end_ms) / 2000.0)
                active_models, active_layers = policy.coverage(level, all_pipeline_names)
                # Groups are indivisible: any active member means the whole group is on.
                if layer not in active_layers or not any(n in active_models for n in model_names):
                    return
                if trim:
                    settings = policy.density(settings, level)
                    b = brightness if brightness is not None else policy.brightness(level)
                    palette = palette.model_copy(update={"brightness": b})
            for name in model_names:
                all_effects.append(EffectPlacement(
                    model_name=name, layer=layer, effect_name=effect_name,
                    start_time_ms=start_ms, end_time_ms=end_ms,
                    settings=settings, palette=palette,
                ))

        for sec_idx, section in enumerate(analysis.sections):
            is_high = section.energy_level >= HIGH_ENERGY_THRESHOLD
            is_low = section.energy_level < LOW_ENERGY_THRESHOLD

            pal_idx = (sec_idx // 2 + hash(group_seed)) % len(palette_pool)
            palette = palette_pool[pal_idx]

            downbeats_in_section = section_downbeats.get(sec_idx, [])

            # Determine section type config
            sec_config = SECTION_TYPE_CONFIG.get(section.label, SECTION_TYPE_CONFIG["unknown"])
            use_motion = sec_config.get("use_motion", True) and not is_low
            use_accents = sec_config.get("use_accents", False) and is_high

            # Determine dominant stem for this section
            dom_stem = "other"
            if stem_data.available:
                dom_stem = stem_data.dominant_stem(section.start_time, section.end_time)

            # --- LAYER 0: Background bed ---
            bed_override = sec_config.get("bed_override")
            if bed_override:
                bed_key = bed_override
            elif is_high:
                bed_choices = lean_pool(BED_EFFECTS.get(cat, BED_EFFECTS["other"]),
                                        BED_LAYER_KEYS, effect_profile)
                bed_key = "Twinkle_dense" if "Twinkle_ambient" in bed_choices else bed_choices[0]
            else:
                bed_choices = lean_pool(BED_EFFECTS.get(cat, BED_EFFECTS["other"]),
                                        BED_LAYER_KEYS, effect_profile)
                bed_key = group_rng.choice(bed_choices)

            bed_settings = _get_settings(bed_key)
            bed_name = _effect_name_from_key(bed_key)
            if policy is None:
                emit(0, bed_name, section.start_time_ms, section.end_time_ms, bed_settings, palette)
            else:
                # Merge adjacent tiles in the same brightness bucket into one run, so
                # the bed does not restart (and fade from black) at every bar line.
                runs: list[list] = []  # [start_ms, end_ms, brightness, level]
                for tile_start_ms, tile_end_ms in _tiles(section, downbeats_in_section):
                    lvl = curve.level((tile_start_ms + tile_end_ms) / 2000.0)
                    bright = _quantize_brightness(policy.brightness(lvl))
                    if runs and runs[-1][2] == bright:
                        runs[-1][1] = tile_end_ms
                    else:
                        runs.append([tile_start_ms, tile_end_ms, bright, lvl])
                for idx, (run_start, run_end, bright, lvl) in enumerate(runs):
                    settings = _strip_fades(bed_settings, idx == 0, idx == len(runs) - 1)
                    emit(0, bed_name, run_start, run_end, settings, palette,
                         brightness=bright, level=lvl)

            # --- LAYER 1: Motion (stem-reactive, section-varied) ---
            if use_motion:
                # Pick motion choices based on stem dominance and section type
                motion_override = sec_config.get("motion_override", {}).get(cat)
                if motion_override:
                    motion_choices = lean_pool(motion_override, MOTION_LAYER_KEYS, effect_profile)
                elif stem_data.available and dom_stem in STEM_MOTION_OVERRIDES:
                    stem_motions = STEM_MOTION_OVERRIDES[dom_stem].get(cat)
                    motion_choices = lean_pool(
                        stem_motions if stem_motions else MOTION_EFFECTS.get(cat, MOTION_EFFECTS["other"]),
                        MOTION_LAYER_KEYS, effect_profile)
                else:
                    motion_choices = lean_pool(MOTION_EFFECTS.get(cat, MOTION_EFFECTS["other"]),
                                               MOTION_LAYER_KEYS, effect_profile)

                # The song's signature motif stamps the opening bars of a chorus.
                sig_key = (
                    effect_profile.signature
                    if effect_profile
                    and effect_profile.signature
                    and section.label in SIGNATURE_SECTIONS
                    and effect_profile.signature in motion_choices
                    else None
                )

                # Avoid repeating the same motion as the previous section
                last_key = last_motion_key_per_group.get(group_seed)
                available = [k for k in motion_choices if k != last_key]
                if not available:
                    available = motion_choices

                if len(downbeats_in_section) >= 2:
                    # Vary effect every 2-4 bars within the section
                    bars_per_variant = 2 if is_high else 4
                    variant_idx = 0
                    for j in range(len(downbeats_in_section) - 1):
                        if sig_key and j < SIGNATURE_BARS:
                            motion_key = sig_key
                        else:
                            if j > 0 and j % bars_per_variant == 0:
                                variant_idx += 1
                            motion_key = available[variant_idx % len(available)]
                        motion_settings = _get_settings(motion_key)

                        start_ms = int(downbeats_in_section[j] * 1000)
                        end_ms = int(downbeats_in_section[j + 1] * 1000)
                        motion_pal_idx = (pal_idx + j // 2) % len(palette_pool)
                        emit(1, _effect_name_from_key(motion_key), start_ms, end_ms,
                             motion_settings, palette_pool[motion_pal_idx])
                    last_motion_key_per_group[group_seed] = motion_key
                else:
                    motion_key = sig_key or group_rng.choice(available)
                    motion_settings = _get_settings(motion_key)
                    emit(1, _effect_name_from_key(motion_key),
                         section.start_time_ms, section.end_time_ms, motion_settings, palette)
                    last_motion_key_per_group[group_seed] = motion_key

            # --- LAYER 2: Accent hits (stem-reactive timing) ---
            if use_accents:
                # Choose accent effects based on dominant stem
                stem_accent = STEM_ACCENT_OVERRIDES.get(dom_stem, ["Shockwave_hit"])
                if not stem_accent:
                    # Vocals dominant → skip accents to not compete with faces
                    continue

                accent_choices = lean_pool(stem_accent, [], effect_profile)
                accent_key = group_rng.choice(accent_choices)
                accent_settings = _get_settings(accent_key)

                # Use drum onsets for timing when available, fall back to downbeats
                if stem_data.available and "drums" in stem_data.stems:
                    accent_times = stem_data.get_onsets_in_range(
                        "drums", section.start_time, section.end_time
                    )
                    # Thin out to every 2nd or 4th hit to avoid over-accenting
                    accent_interval = 2 if section.energy_level > 0.85 else 4
                    accent_times = accent_times[::accent_interval]
                else:
                    # No drum stems: hit the beat grid at roughly the density the
                    # drum path aims for (every 2nd/4th drum hit ≈ every 1st/2nd beat)
                    accent_interval = 1 if section.energy_level > 0.85 else 2
                    accent_times = section_beats.get(sec_idx, [])[::accent_interval]

                beat_dur_ms = int(60000 / max(analysis.beats.tempo, 60))
                accent_dur = min(beat_dur_ms, 500)

                for j, t in enumerate(accent_times):
                    t_ms = int(t * 1000)
                    accent_pal_idx = (pal_idx + j) % len(palette_pool)
                    emit(2, _effect_name_from_key(accent_key), t_ms, t_ms + accent_dur,
                         accent_settings, palette_pool[accent_pal_idx], trim=False)

    # Process grouped models — all members get identical effects
    for group_name, members in groups.items():
        cat = group_categories[group_name]
        member_names = [m.name for m in members]
        generate_for_models(member_names, cat, group_name)

    # Process ungrouped models individually
    for model in ungrouped:
        generate_for_models([model.name], model.model_category, model.name)

    # --- Relay: an explicit on/off timeline on the relay model(s) ---
    if policy is not None and policy.relay_models and curve is not None:
        relay_white = ColorPalette(colors=["#FFFFFF"], active_colors=[1])
        for span_start_s, span_end_s, on in policy.relay_spans(curve, analysis.duration_seconds):
            for relay_name in policy.relay_models:
                if relay_name in fixed_models:
                    continue
                all_effects.append(EffectPlacement(
                    model_name=relay_name, layer=0,
                    effect_name="On" if on else "Off",
                    start_time_ms=int(span_start_s * 1000),
                    end_time_ms=int(span_end_s * 1000),
                    settings={}, palette=relay_white if on else None,
                ))

    # --- Fixed model effects: an explicit full-song color/brightness override ---
    for model_name, fixed_effect in fixed_models.items():
        all_effects.append(EffectPlacement(
            model_name=model_name,
            layer=0,
            effect_name="On",
            start_time_ms=0,
            end_time_ms=int(analysis.duration_seconds * 1000),
            settings={},
            palette=ColorPalette(
                colors=[fixed_effect.color],
                active_colors=[1],
                brightness=fixed_effect.brightness,
            ),
        ))

    # --- Instrument timing tracks from stem onsets ---
    timing_tracks: list[TimingTrack] = []

    if analysis.stem_analysis.available:
        stem_track_map = {
            "drums": "Drums",
            "bass": "Bass",
            "other": "Instruments",
        }
        beat_dur_ms = int(60000 / max(analysis.beats.tempo, 60))
        onset_label_dur = min(beat_dur_ms // 2, 200)  # label duration for onset markers

        for stem_name, track_name in stem_track_map.items():
            if stem_name not in analysis.stem_analysis.stems:
                continue
            stem = analysis.stem_analysis.stems[stem_name]
            if not stem.onset_times:
                continue

            labels = []
            for t in stem.onset_times:
                t_ms = int(t * 1000)
                labels.append(TimingTrackLabel(
                    label="x",
                    start_time_ms=t_ms,
                    end_time_ms=t_ms + onset_label_dur,
                ))

            timing_tracks.append(TimingTrack(
                name=track_name,
                labels=[labels],
            ))
            logger.info(f"Added '{track_name}' timing track: {len(labels)} onsets")

    # --- Singing Faces: multi-track extraction + vocal assignment ---
    has_lyrics = False
    resolved_assignments: dict[str, str] = {}

    if singing_models:
        # Extract all available vocal tracks
        vocal_tracks = _try_extract_vocal_tracks(mp3_path)

        if vocal_tracks:
            has_lyrics = True

            # If no vocal_assignments provided, return discovery info for the agent
            if vocal_assignments is None:
                singing_info = []
                for mname, fdef in singing_models.items():
                    singing_info.append({
                        "model_name": mname,
                        "face_definition": fdef,
                    })
                track_info = []
                for t in vocal_tracks:
                    track_info.append({
                        "track_name": t.track_name,
                        "source": t.source,
                        "word_count": len(t.words),
                    })
                return {
                    "needs_vocal_assignment": True,
                    "singing_models": singing_info,
                    "vocal_tracks": track_info,
                    "message": (
                        "Singing face models and vocal tracks detected. "
                        "Please assign vocal tracks to models using the vocal_assignments parameter. "
                        "Pass a dict mapping model names to track names, "
                        'or use {"all": "<track_name>"} to assign one track to all singing models.'
                    ),
                }

            # Resolve "all" shorthand → expand to every singing model
            resolved_assignments: dict[str, str] = {}
            if "all" in vocal_assignments:
                track_name = vocal_assignments["all"]
                for mname in singing_models:
                    resolved_assignments[mname] = track_name
            else:
                resolved_assignments = dict(vocal_assignments)

            # Build a timing track name → LyricTrack lookup
            track_lookup: dict[str, "LyricTrack"] = {t.track_name: t for t in vocal_tracks}

            # Add ALL vocal timing tracks to the sequence (not just assigned ones)
            for lyric_track in vocal_tracks:
                word_labels = []
                for w in lyric_track.words:
                    word_labels.append(TimingTrackLabel(
                        label=w.word,
                        start_time_ms=int(w.start_time * 1000),
                        end_time_ms=int(w.end_time * 1000),
                    ))
                phoneme_labels = []
                for p in lyric_track.phonemes:
                    phoneme_labels.append(TimingTrackLabel(
                        label=p.phoneme,
                        start_time_ms=p.start_time_ms,
                        end_time_ms=p.end_time_ms,
                    ))
                timing_tracks.append(TimingTrack(
                    name=lyric_track.track_name,
                    labels=[word_labels, word_labels, phoneme_labels],
                ))

            logger.info(f"Added {len(timing_tracks)} timing tracks to sequence")

            # Place effects on singing models based on assignments
            for model_name, face_def in singing_models.items():
                assigned_track_name = resolved_assignments.get(model_name)
                assigned_track = track_lookup.get(assigned_track_name) if assigned_track_name else None

                if not assigned_track:
                    # No assignment for this model — use the first available track
                    assigned_track = vocal_tracks[0]
                    assigned_track_name = assigned_track.track_name
                    logger.info(f"No assignment for '{model_name}', defaulting to '{assigned_track_name}'")

                singing_rng = random.Random(hash(model_name + mp3_path.stem))

                # Layer 0: Section-aware background that illuminates the whole model
                for sec_idx, section in enumerate(analysis.sections):
                    is_high = section.energy_level >= HIGH_ENERGY_THRESHOLD
                    is_low = section.energy_level < LOW_ENERGY_THRESHOLD
                    pal_idx = sec_idx % len(palette_pool)
                    palette = palette_pool[pal_idx]
                    if effect_profile is not None and effect_profile.bed_brightness != 100:
                        palette = palette.model_copy(
                            update={"brightness": effect_profile.bed_brightness})

                    if is_high:
                        bed_key = "Twinkle_dense"
                    elif is_low:
                        bed_key = "ColorWash_slow"
                    else:
                        bed_key = singing_rng.choice(["Twinkle_ambient", "ColorWash_cycling", "Butterfly_gentle"])

                    bed_settings = _get_settings(bed_key)
                    all_effects.append(EffectPlacement(
                        model_name=model_name, layer=0,
                        effect_name=_effect_name_from_key(bed_key),
                        start_time_ms=section.start_time_ms,
                        end_time_ms=section.end_time_ms,
                        settings=bed_settings, palette=palette,
                    ))

                # Layer 1: Faces effect with the assigned vocal track
                faces_settings = {
                    "E_CHECKBOX_Faces_Outline": "1",
                    "E_CHOICE_Faces_EyeBlinkDuration": "Normal",
                    "E_CHOICE_Faces_EyeBlinkFrequency": "Normal",
                    "E_CHOICE_Faces_Eyes": "Auto",
                    "E_CHOICE_Faces_FaceDefinition": face_def,
                    "E_CHOICE_Faces_TimingTrack": assigned_track_name,
                    "T_TEXTCTRL_Fadein": "0.5",
                    "T_TEXTCTRL_Fadeout": "0.5",
                }
                all_effects.append(EffectPlacement(
                    model_name=model_name,
                    layer=1,
                    effect_name="Faces",
                    start_time_ms=0,
                    end_time_ms=analysis.duration_ms,
                    settings=faces_settings,
                    palette=all_palettes[0] if all_palettes else ColorPalette(),
                ))

            logger.info(
                f"Added singing pipeline for {list(singing_models.keys())} "
                f"with assignments: {resolved_assignments}"
            )
        else:
            # Lyrics unavailable — treat singing models as regular custom models
            for model_name in singing_models:
                generate_for_models([model_name], "custom", model_name)
            logger.info("Lyrics unavailable — singing models treated as regular custom models")

    # Carry the display model(s) (the Matrix) and any timing track forward from
    # the previous sequence for this song: they are hand-set in xLights and the
    # generator deliberately places nothing on them.
    display_models = set(policy.display_models) if policy else set()
    preserved_from_name: str | None = None
    preserved_effects_n = 0
    preserved_tracks_n = 0
    if display_models:
        source = preserve_from or find_previous(Path(show_config.show_path), mp3_path.stem)
        if source is not None:
            try:
                preserved = read_preserved(source, display_models)
            except (ET.ParseError, OSError) as exc:
                logger.warning(f"Ignoring unreadable prior sequence {source}: {exc}")
                preserved = Preserved()
            all_effects.extend(preserved.effects)
            timing_tracks = merge_timing_tracks(timing_tracks, preserved.timing_tracks)
            preserved_from_name = source.name
            preserved_effects_n = len(preserved.effects)
            preserved_tracks_n = len(preserved.timing_tracks)
            logger.info(
                f"Preserved {preserved_effects_n} display-model effects and "
                f"{preserved_tracks_n} timing track(s) from {source.name}"
            )
            if preserved.duration_ms and abs(preserved.duration_ms - analysis.duration_ms) > 50:
                logger.warning(
                    "Song length changed (%.1fs -> %.1fs); preserved Matrix effects keep "
                    "their original times",
                    preserved.duration_ms / 1000, analysis.duration_ms / 1000,
                )
    elif preserve_from is not None:
        logger.warning(
            f"preserve_from={preserve_from} ignored: dynamics has no display_models"
        )

    # Relay-controlled props cannot reproduce sub-second effect flicker. Collapse
    # their generated activity into stable on/off windows with the configured hold.
    all_effects = _apply_relay_min_on_time(
        all_effects, relay_min_on_time_models, analysis.duration_ms,
    )

    # Build sequence spec. Stage the media inside the show folder so the
    # App-Sandboxed xLights build can read it (files outside its container,
    # such as Google Drive, render silent).
    media_file = stage_media_in_show(mp3_path, Path(show_config.show_path))
    spec = SequenceSpec(
        song_title=mp3_path.stem, artist="", album="",
        media_file=str(media_file),
        duration_ms=analysis.duration_ms, timing_ms=25,
        palettes=all_palettes, effects=all_effects,
        timing_tracks=timing_tracks,
    )

    # Write (never overwrite existing)
    base_name = mp3_path.stem
    output_path = Path(show_config.show_path) / f"{base_name}.xsq"
    if output_path.exists():
        counter = 1
        while output_path.exists():
            output_path = Path(show_config.show_path) / f"{base_name} (generated {counter}).xsq"
            counter += 1

    write_xsq(spec, show_config, output_path)

    layers_used = set(e.layer for e in all_effects)

    return {
        "success": True,
        "output_path": str(output_path),
        "song": mp3_path.stem,
        "duration": f"{analysis.duration_seconds:.1f}s",
        "tempo": f"{analysis.beats.tempo:.0f} BPM",
        "sections": len(analysis.sections),
        "models_with_effects": len(show_config.models),
        "total_effects": len(all_effects),
        "layers_used": len(layers_used),
        "unique_palettes": len(all_palettes),
        "model_groups": len(groups),
        "has_lyrics": has_lyrics,
        "timing_tracks": [t.name for t in timing_tracks],
        "singing_models": list(singing_models.keys()) if has_lyrics else [],
        "vocal_assignments": resolved_assignments if has_lyrics and singing_models else {},
        "message": f"Sequence created: {output_path.name}. Open in xLights to preview and render.",
        "preserved_from": preserved_from_name,
        "preserved_effects": preserved_effects_n,
        "preserved_timing_tracks": preserved_tracks_n,
    }


# ---------------------------------------------------------------------------
# Guided mode
# ---------------------------------------------------------------------------


def _generate_guided_preview(analysis: SongAnalysis, show_config: ShowConfig) -> dict:
    """Return analysis for guided/interactive mode."""
    sections = []
    for i, s in enumerate(analysis.sections):
        sections.append({
            "index": i,
            "label": s.label,
            "start_time": f"{s.start_time:.1f}s",
            "end_time": f"{s.end_time:.1f}s",
            "energy": f"{s.energy_level:.2f}",
        })

    models_by_category = {}
    for m in show_config.models:
        cat = m.model_category
        models_by_category.setdefault(cat, []).append(m.name)

    return {
        "mode": "guided",
        "message": "Here's the song analysis. Tell me which effects you want for each section.",
        "song_info": {
            "tempo": f"{analysis.beats.tempo:.0f} BPM",
            "duration": f"{analysis.duration_seconds:.1f}s",
            "beat_count": len(analysis.beats.beat_times),
        },
        "sections": sections,
        "models_by_category": models_by_category,
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get_settings(variant_key: str) -> dict[str, str]:
    """Get effect settings for a named variant."""
    variants = EFFECT_VARIANTS.get(variant_key, [{}])
    return variants[0].copy() if variants else {}


def _effect_name_from_key(variant_key: str) -> str:
    """Extract the xLights effect name from a variant key.

    e.g. 'Chase_left' → 'SingleStrand', 'Shockwave_hit' → 'Shockwave'
    """
    key_to_effect = {
        "Shockwave_hit": "Shockwave",
        "Chase_left": "SingleStrand",
        "Chase_right": "SingleStrand",
        "Chase_from_middle": "SingleStrand",
        "Chase_bounce": "SingleStrand",
        "Morph_quick": "Morph",
        "Twinkle_ambient": "Twinkle",
        "Twinkle_dense": "Twinkle",
        "ColorWash_slow": "Color Wash",
        "ColorWash_fast": "Color Wash",
        "ColorWash_cycling": "Color Wash",
        "Plasma_slow": "Plasma",
        "Plasma_fast": "Plasma",
        "Spirals_slow": "Spirals",
        "Spirals_fast": "Spirals",
        "Spirals_reverse": "Spirals",
        "Meteors_explode": "Meteors",
        "Meteors_rain": "Meteors",
        "Pinwheel_sweep": "Pinwheel",
        "Butterfly_gentle": "Butterfly",
        "Warp_mirror": "Warp",
        "Warp_wavy": "Warp",
        "Marquee_default": "Marquee",
        "On_solid": "On",
    }
    return key_to_effect.get(variant_key, variant_key.split("_")[0])


def _precompute_section_beats(analysis: SongAnalysis) -> dict[int, list[float]]:
    """Pre-compute which beats fall in each section."""
    result: dict[int, list[float]] = {}
    for i, section in enumerate(analysis.sections):
        result[i] = [
            b for b in analysis.beats.beat_times
            if section.start_time <= b < section.end_time
        ]
    return result


def _precompute_section_downbeats(analysis: SongAnalysis) -> dict[int, list[float]]:
    """Pre-compute which downbeats fall in each section."""
    result: dict[int, list[float]] = {}
    for i, section in enumerate(analysis.sections):
        result[i] = [
            b for b in analysis.beats.downbeat_times
            if section.start_time <= b < section.end_time
        ]
    return result


def _try_extract_lyrics(mp3_path: Path):
    """Try to extract lyrics using Whisper. Returns None if unavailable."""
    try:
        from xlights_mcp.audio.lyrics import extract_lyrics
        return extract_lyrics(mp3_path, whisper_model="base")
    except ImportError:
        logger.info("Whisper not installed — skipping lyric extraction")
        return None
    except Exception as e:
        logger.warning(f"Lyric extraction failed: {e}")
        return None


def _try_extract_vocal_tracks(mp3_path: Path) -> list:
    """Try to extract all vocal timing tracks. Returns empty list if unavailable."""
    try:
        from xlights_mcp.audio.lyrics import extract_vocal_tracks
        tracks = extract_vocal_tracks(mp3_path, whisper_model="base")
        return [t for t in tracks if t.available and t.phonemes]
    except ImportError:
        logger.info("Whisper not installed — skipping vocal track extraction")
        # Fall back to single-track extraction
        track = _try_extract_lyrics(mp3_path)
        if track and track.available and track.phonemes:
            return [track]
        return []
    except Exception as e:
        logger.warning(f"Vocal track extraction failed: {e}")
        # Fall back to single-track extraction
        track = _try_extract_lyrics(mp3_path)
        if track and track.available and track.phonemes:
            return [track]
        return []
