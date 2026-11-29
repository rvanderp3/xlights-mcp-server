"""Unit tests for amplitude-driven sequence dynamics."""

from __future__ import annotations

from xlights_mcp.audio.spectrum import SpectrumAnalysis
from xlights_mcp.sequencer.dynamics import IntensityCurve


def _spectrum(rms):
    return SpectrumAnalysis(
        duration_seconds=float(len(rms)),
        rms_energy=list(rms),
        rms_times=[float(i) for i in range(len(rms))],
    )


def test_curve_normalizes_percentiles():
    # Arrange: a curve whose max sits well above its 95th percentile
    curve = IntensityCurve.from_spectrum(_spectrum([0.1, 0.2, 0.3, 0.4, 1.0]), smooth_seconds=0.0)
    # Act / Assert: p5 -> 0, p95 -> 1
    assert curve.level(0.0) == 0.0
    assert curve.level(4.0) == 1.0


def test_curve_level_interpolates():
    # Arrange
    curve = IntensityCurve(times=[0.0, 2.0], levels=[0.0, 1.0])
    # Act / Assert
    assert curve.level(1.0) == 0.5


def test_curve_clamps_outside_range():
    # Arrange
    curve = IntensityCurve(times=[1.0, 2.0], levels=[0.25, 0.75])
    # Act / Assert
    assert curve.level(-5.0) == 0.25
    assert curve.level(99.0) == 0.75
