"""Unit tests for amplitude-driven sequence dynamics."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from xlights_mcp.audio.spectrum import SpectrumAnalysis
from xlights_mcp.sequencer.dynamics import (
    CoverageTier,
    DynamicsPolicy,
    IntensityCurve,
    build_policy,
)


def _spectrum(rms, times=None):
    return SpectrumAnalysis(
        duration_seconds=float(len(rms)),
        rms_energy=list(rms),
        rms_times=list(times) if times is not None else [float(i) for i in range(len(rms))],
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


def test_short_loud_hit_reaches_top_after_smoothing():
    # Arrange: realistic ~23 ms frames; one short loud hit in a quiet bed
    times = [i * 0.023 for i in range(1300)]
    rms = [0.2] * 1300
    for i in range(600, 622):
        rms[i] = 1.0
    # Act
    curve = IntensityCurve.from_spectrum(_spectrum(rms, times), smooth_seconds=2.0)
    # Assert: the loud hit still reaches the top tier (normalize after smoothing)
    assert curve.level(times[611]) >= 0.9


def _policy(**kw):
    return DynamicsPolicy(**kw)


def test_brightness_maps_floor_to_ceiling():
    # Arrange / Act / Assert
    assert _policy(brightness_floor=20).brightness(0.0) == 20
    assert _policy(brightness_floor=20).brightness(1.0) == 100


def test_coverage_uses_graduated_model_tiers():
    # Arrange
    p = _policy(coverage_tiers=[
        CoverageTier(max_level=0.2, models=["Star"], layers=[0]),
        CoverageTier(max_level=1.01, models=None, layers=[0, 1]),
    ])
    # Act / Assert
    assert p.coverage(0.1, ["Star", "Tree"]) == ({"Star"}, {0})
    assert p.coverage(0.9, ["Star", "Tree"]) == ({"Star", "Tree"}, {0, 1})


def test_coverage_falls_back_to_generic_tiers():
    # Arrange
    p = _policy()
    # Act / Assert
    assert p.coverage(0.1, ["A", "B"]) == ({"A", "B"}, {0})
    assert p.coverage(0.9, ["A", "B"]) == ({"A", "B"}, {0, 1, 2})


def test_density_scales_counts_and_never_below_one():
    # Arrange
    p = _policy(density_floor=0.5)
    # Act / Assert
    assert p.density({"E_SLIDER_Twinkle_Count": "10"}, 0.0)["E_SLIDER_Twinkle_Count"] == "5"
    assert p.density({"E_SLIDER_Twinkle_Count": "1"}, 0.0)["E_SLIDER_Twinkle_Count"] == "1"
    assert p.density({"E_SLIDER_Unknown": "9"}, 0.0)["E_SLIDER_Unknown"] == "9"


def test_relay_dwell_blocks_blip():
    # Arrange: quiet, a 0.4 s loud blip, quiet again
    curve = IntensityCurve(times=[0.0, 1.0, 1.4, 1.8, 10.0], levels=[0.0, 0.0, 1.0, 0.0, 0.0])
    p = _policy(relay_threshold=0.5, relay_hysteresis=0.1, relay_min_dwell_s=2.0)
    # Act
    spans = p.relay_spans(curve, duration_s=10.0)
    # Assert: never turns on (blip is shorter than the dwell)
    assert all(not on for _, _, on in spans)


def test_relay_on_from_start_when_loud():
    # Arrange: the song opens loud
    curve = IntensityCurve(times=[0.0, 12.0], levels=[1.0, 1.0])
    p = _policy(relay_threshold=0.5, relay_hysteresis=0.1, relay_min_dwell_s=2.0)
    # Act
    spans = p.relay_spans(curve, duration_s=12.0)
    # Assert: the relay is on from the start, not after the dwell
    assert spans[0] == (0.0, 12.0, True)


def test_relay_turns_on_and_off_around_a_long_loud_passage():
    # Arrange: quiet, then a sustained loud passage, then quiet
    curve = IntensityCurve(
        times=[0.0, 1.0, 1.01, 9.0, 9.01, 12.0],
        levels=[0.0, 0.0, 1.0, 1.0, 0.0, 0.0],
    )
    p = _policy(relay_threshold=0.5, relay_hysteresis=0.1, relay_min_dwell_s=2.0)
    # Act
    spans = p.relay_spans(curve, duration_s=12.0)
    # Assert: exactly one on-span, back-dated to the loud passage itself
    on_spans = [(a, b) for a, b, on in spans if on]
    assert len(on_spans) == 1
    assert 1.0 <= on_spans[0][0] <= 1.5
    assert 8.8 <= on_spans[0][1] <= 9.4


def test_build_policy_none_and_flat_are_none():
    assert build_policy(None) is None
    assert build_policy({"preset": "flat"}) is None


def test_build_policy_dynamic_and_explicit():
    assert build_policy({"preset": "dynamic"}) is not None
    p = build_policy({"preset": "dynamic", "relay_models": ["Border"]})
    assert p.relay_models == ["Border"]


def test_curve_from_empty_spectrum():
    # Arrange / Act
    curve = IntensityCurve.from_spectrum(SpectrumAnalysis())
    # Assert
    assert curve.times == [] and curve.level(0.0) == 0.0


def test_relay_spans_empty_for_zero_duration():
    # Arrange
    p = _policy()
    # Act / Assert
    assert p.relay_spans(IntensityCurve(times=[0.0], levels=[1.0]), duration_s=0.0) == []


def test_build_policy_rejects_out_of_range():
    # Arrange / Act / Assert
    with pytest.raises(ValidationError):
        build_policy({"brightness_floor": 150})


def test_build_policy_rejects_unsorted_tiers():
    # Arrange / Act / Assert
    with pytest.raises(ValidationError):
        build_policy({"coverage_tiers": [
            {"max_level": 0.9, "layers": [0]},
            {"max_level": 0.3, "layers": [0]},
        ]})


def test_build_policy_rejects_empty_layers():
    # Arrange / Act / Assert
    with pytest.raises(ValidationError):
        build_policy({"coverage_tiers": [{"max_level": 0.5, "layers": []}]})


def test_coverage_falls_back_when_anchor_names_are_unknown():
    # Arrange: every named anchor is a typo
    p = _policy(coverage_tiers=[
        CoverageTier(max_level=0.2, models=["Typo"], layers=[0]),
        CoverageTier(max_level=1.01, layers=[0, 1, 2]),
    ])
    # Act
    models, layers = p.coverage(0.1, ["Star", "Tree"])
    # Assert: the show is never left dead
    assert models == {"Star", "Tree"}
    assert layers == {0}


def test_relay_min_on_time_models_default_to_empty():
    assert DynamicsPolicy().relay_min_on_time_models == {}


def test_relay_min_on_time_models_accept_per_model_durations():
    policy = build_policy({"relay_min_on_time_models": {"Deer 1": 1.0}})
    assert policy.relay_min_on_time_models == {"Deer 1": 1.0}


@pytest.mark.parametrize("duration", [0.0, -0.1])
def test_relay_min_on_time_models_reject_nonpositive_durations(duration):
    with pytest.raises(ValidationError):
        build_policy({"relay_min_on_time_models": {"Deer 1": duration}})


def test_fixed_model_effect_accepts_boundary_brightness_values():
    # Arrange / Act
    dim = build_policy({"fixed_models": {"Nose": {"color": "#DCEBFF", "brightness": 0}}})
    bright = build_policy({"fixed_models": {"Nose": {"color": "#FF0000", "brightness": 100}}})
    # Assert
    assert dim.fixed_models["Nose"].brightness == 0
    assert bright.fixed_models["Nose"].color == "#FF0000"
    assert bright.fixed_models["Nose"].brightness == 100


def test_fixed_model_effect_config_defaults_to_empty():
    assert DynamicsPolicy().fixed_models == {}


@pytest.mark.parametrize("brightness", [-1, 101])
def test_fixed_model_effect_rejects_brightness_outside_zero_to_hundred(brightness):
    with pytest.raises(ValidationError):
        build_policy({"fixed_models": {"Nose": {"color": "#FF0000", "brightness": brightness}}})


@pytest.mark.parametrize("color", ["FF0000", "#FFF", "#GG0000", "#FF00000"])
def test_fixed_model_effect_rejects_non_rgb_hex_color(color):
    with pytest.raises(ValidationError):
        build_policy({"fixed_models": {"Nose": {"color": color, "brightness": 100}}})
