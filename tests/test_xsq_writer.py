"""Unit tests for .xsq serialization details."""

from __future__ import annotations

from xlights_mcp.xlights.palettes import ColorPalette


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
