"""Unit tests for .xsq serialization details."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from xlights_mcp.xlights.models import LightModel, ShowConfig
from xlights_mcp.xlights.palettes import ColorPalette
from xlights_mcp.xlights.xsq_writer import EffectPlacement, SequenceSpec, write_xsq


def test_brightness_omitted_at_100():
    # Arrange / Act
    s = ColorPalette(colors=["#FF0000"], active_colors=[1]).to_xlights_string()
    # Assert
    assert "C_SLIDER_Brightness" not in s


def test_brightness_serialized_when_set():
    # Arrange / Act
    s = ColorPalette(colors=["#FF0000"], active_colors=[1], brightness=35).to_xlights_string()
    # Assert
    assert "C_SLIDER_Brightness=35" in s


def test_written_xsq_keeps_dimmed_palette(tmp_path):
    # Arrange: an effect whose palette is dimmed and not listed in spec.palettes
    dim = ColorPalette(colors=["#FF0000"], active_colors=[1], brightness=40)
    spec = SequenceSpec(
        duration_ms=1000,
        effects=[EffectPlacement(model_name="Tree", layer=0, effect_name="Color Wash",
                                 start_time_ms=0, end_time_ms=1000, settings={}, palette=dim)],
    )
    show = ShowConfig(show_path=str(tmp_path), show_name="t", models=[LightModel(name="Tree")])
    # Act
    out = write_xsq(spec, show, tmp_path / "t.xsq")
    root = ET.parse(out).getroot()
    # Assert: the palette is written with its brightness, and the effect references it
    palettes = [p.text or "" for p in root.iter("ColorPalette")]
    assert any("C_SLIDER_Brightness=40" in p for p in palettes)
    effect = root.find(".//ElementEffects/Element/EffectLayer/Effect")
    assert effect.get("palette") is not None
