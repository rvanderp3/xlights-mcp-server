"""Carry display-model effects and timing tracks forward across a rebuild.

When `create_sequence` rebuilds a song that already has a sequence, the display
models (the Matrix) were hand-set in xLights and are deliberately skipped by the
generator, so their effects — and any timing track a face or lyric uses — would
otherwise be lost. `read_preserved` resolves a prior `.xsq`'s ``EffectDB`` and
``ColorPalettes`` index spaces back into :class:`EffectPlacement` /
:class:`TimingTrack` objects the writer can re-emit.
"""

from __future__ import annotations

import glob
import logging
import xml.etree.ElementTree as ET
from pathlib import Path

from pydantic import BaseModel, Field

from xlights_mcp.xlights.palettes import ColorPalette
from xlights_mcp.xlights.xsq_writer import (
    EffectPlacement,
    TimingTrack,
    TimingTrackLabel,
)

logger = logging.getLogger(__name__)


class Preserved(BaseModel):
    """Display-model effects and timing tracks read from a prior sequence."""

    effects: list[EffectPlacement] = Field(default_factory=list)
    timing_tracks: list[TimingTrack] = Field(default_factory=list)
    duration_ms: int = 0


def merge_timing_tracks(generated: list[TimingTrack],
                        preserved: list[TimingTrack]) -> list[TimingTrack]:
    """Generated tracks win by name; preserved tracks not already present are added.

    Keeps generator-owned tracks (drums/vocals) fresh against the current audio,
    while still carrying over a hand-made track the generator does not produce.
    """
    names = {t.name for t in generated}
    return list(generated) + [t for t in preserved if t.name not in names]


def find_previous(show_path: Path, base_name: str) -> Path | None:
    """Newest existing sequence for ``base_name`` in the show folder, or None.

    Matches only ``<base>.xsq`` and ``<base> (generated N).xsq`` — never another
    song whose name merely starts with the same text.
    """
    candidates = [
        p for p in show_path.glob(f"{glob.escape(base_name)}*.xsq")
        if _is_for_song(p.stem, base_name)
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _is_for_song(stem: str, base_name: str) -> bool:
    return stem == base_name or (
        stem.startswith(f"{base_name} (generated ") and stem.endswith(")")
    )


def read_preserved(xsq_path: Path, display_models: set[str]) -> Preserved:
    """Read display-model effects and timing tracks from an existing ``.xsq``."""
    if not display_models:
        return Preserved()

    root = ET.parse(xsq_path).getroot()
    element_effects = root.find("ElementEffects")
    if element_effects is None:
        return Preserved()

    head = root.find("head")
    duration_ms = 0
    if head is not None:
        try:
            duration_ms = round(float((head.findtext("sequenceDuration") or "").strip()) * 1000)
        except ValueError:
            duration_ms = 0

    effect_db = root.find("EffectDB")
    settings_list = [e.text or "" for e in (effect_db if effect_db is not None else [])]
    palettes_elem = root.find("ColorPalettes")
    palette_list = [p.text or "" for p in (palettes_elem if palettes_elem is not None else [])]

    effects: list[EffectPlacement] = []
    timing_tracks: list[TimingTrack] = []

    for elem in element_effects:
        etype = elem.get("type", "")
        name = elem.get("name", "")
        if etype == "model" and name in display_models:
            for layer_idx, layer in enumerate(elem.findall("EffectLayer")):
                for eff in layer.findall("Effect"):
                    effects.append(EffectPlacement(
                        model_name=name,
                        layer=layer_idx,
                        effect_name=eff.get("name", ""),
                        start_time_ms=int(eff.get("startTime", "0")),
                        end_time_ms=int(eff.get("endTime", "0")),
                        settings=_settings(_indexed(settings_list, eff.get("ref"))),
                        palette=_palette(_indexed(palette_list, eff.get("palette"))),
                    ))
        elif etype == "timing":
            labels = [
                [
                    TimingTrackLabel(
                        label=e.get("label", ""),
                        start_time_ms=int(e.get("startTime", "0")),
                        end_time_ms=int(e.get("endTime", "0")),
                    )
                    for e in layer.findall("Effect")
                ]
                for layer in elem.findall("EffectLayer")
            ]
            timing_tracks.append(TimingTrack(name=name, labels=labels))

    return Preserved(effects=effects, timing_tracks=timing_tracks, duration_ms=duration_ms)


def _indexed(items: list[str], ref: str | None) -> str:
    if ref and ref.isdigit() and int(ref) < len(items):
        return items[int(ref)]
    return ""


def _settings(settings_str: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for pair in settings_str.split(","):
        if "=" in pair:
            key, _, val = pair.partition("=")
            out[key.strip()] = val.strip()
    return out


def _palette(palette_str: str) -> ColorPalette | None:
    return ColorPalette.from_xlights_string(palette_str) if palette_str else None
