"""Amplitude-driven sequence dynamics.

Turns the per-song loudness curve into effect decisions: which models and
layers are active (coverage), how dense each effect is, how bright it is, and
when an optional relay is on. Nothing here knows a model name — the show's
roles and anchor tiers arrive as data.
"""

from __future__ import annotations

from itertools import pairwise
import math
import re

import numpy as np
from pydantic import BaseModel, Field, field_validator

from xlights_mcp.audio.spectrum import SpectrumAnalysis


def _smooth(values: np.ndarray, width: int) -> np.ndarray:
    """Box-smooth with edge padding, mirroring ``spectrum._smooth_energy``."""
    if width <= 1:
        return values
    width = width if width % 2 else width - 1
    padded = np.pad(values, width // 2, mode="edge")
    return np.convolve(padded, np.ones(width) / width, mode="valid")


class IntensityCurve(BaseModel):
    """A per-song normalized loudness envelope, sampled over time (seconds)."""

    times: list[float] = Field(default_factory=list)
    levels: list[float] = Field(default_factory=list)

    @classmethod
    def from_spectrum(
        cls, spectrum: SpectrumAnalysis, smooth_seconds: float = 2.0
    ) -> IntensityCurve:
        """Normalize the RMS curve per song (p5 -> 0, p95 -> 1), then smooth."""
        raw = np.asarray(spectrum.rms_energy, dtype=float)
        if raw.size == 0:
            return cls(times=[], levels=[])
        # Smooth first, then normalize: smoothing the already-normalized curve
        # compresses its peak below 1.0, so loud passages never reach the top tier.
        if smooth_seconds > 0 and len(spectrum.rms_times) > 1:
            spacing = spectrum.rms_times[1] - spectrum.rms_times[0]
            if spacing > 0:
                raw = _smooth(raw, max(1, round(smooth_seconds / spacing)))
        lo, hi = np.percentile(raw, [5, 95])
        norm = np.clip((raw - lo) / (hi - lo + 1e-8), 0.0, 1.0)
        return cls(times=list(spectrum.rms_times), levels=norm.tolist())

    def level(self, t: float) -> float:
        """Loudness at time ``t`` seconds, 0..1, linearly interpolated."""
        if not self.times:
            return 0.0
        return float(np.interp(t, self.times, self.levels))


# Effect settings where a higher value means denser (more/thicker/longer).
DENSITY_KEYS: set[str] = {
    "E_SLIDER_Twinkle_Count",
    "E_SLIDER_Number_Chases",
    "E_SLIDER_Color_Mix1",
    "E_SLIDER_Meteors_Count",
    "E_SLIDER_Meteors_Length",
    "E_SLIDER_Spirals_Count",
    "E_SLIDER_Spirals_Thickness",
    "E_SLIDER_Marquee_Band_Size",
    "E_SLIDER_Shockwave_Start_Width",
    "E_SLIDER_Shockwave_End_Width",
}


class CoverageTier(BaseModel):
    """What is active below ``max_level``. ``models=None`` means all models."""

    max_level: float = Field(ge=0.0, le=1.01)
    models: list[str] | None = None
    layers: list[int] = Field(default_factory=lambda: [0])

    @field_validator("layers")
    @classmethod
    def _layers_nonempty(cls, layers: list[int]) -> list[int]:
        if not layers:
            raise ValueError("layers must not be empty")
        return layers


DEFAULT_COVERAGE_TIERS: list[CoverageTier] = [
    CoverageTier(max_level=0.25, layers=[0]),
    CoverageTier(max_level=0.55, layers=[0, 1]),
    CoverageTier(max_level=1.01, layers=[0, 1, 2]),
]


class FixedModelEffect(BaseModel):
    """A solid RGB color and brightness applied to one model for the whole song."""

    color: str
    brightness: int = Field(ge=0, le=100)

    @field_validator("color")
    @classmethod
    def _rgb_hex_color(cls, color: str) -> str:
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            raise ValueError("color must be a six-digit RGB hex value like #FF0000")
        return color


class DynamicsPolicy(BaseModel):
    """Turns a loudness level into brightness, coverage, density, relay timing."""

    brightness_floor: int = Field(default=20, ge=0, le=100)
    density_floor: float = Field(default=0.5, ge=0.0, le=1.0)
    coverage_tiers: list[CoverageTier] = Field(default_factory=list)
    relay_models: list[str] = Field(default_factory=list)
    display_models: list[str] = Field(default_factory=list)
    fixed_models: dict[str, FixedModelEffect] = Field(default_factory=dict)
    relay_min_on_time_models: dict[str, float] = Field(default_factory=dict)
    relay_threshold: float = Field(default=0.35, ge=0.0, le=1.0)
    relay_hysteresis: float = Field(default=0.10, ge=0.0, le=1.0)
    relay_min_dwell_s: float = Field(default=2.0, ge=0.0)

    @field_validator("coverage_tiers")
    @classmethod
    def _tiers_ordered(cls, tiers: list[CoverageTier]) -> list[CoverageTier]:
        if any(b.max_level <= a.max_level for a, b in pairwise(tiers)):
            raise ValueError("coverage_tiers must be ordered by increasing max_level")
        return tiers

    @field_validator("relay_min_on_time_models")
    @classmethod
    def _minimum_on_times_positive(cls, models: dict[str, float]) -> dict[str, float]:
        if any(not math.isfinite(seconds) or seconds <= 0 for seconds in models.values()):
            raise ValueError("relay_min_on_time_models values must be finite and greater than zero")
        return models

    def brightness(self, level: float) -> int:
        """0..100, the floor at level 0 and 100 at level 1."""
        return round(self.brightness_floor + level * (100 - self.brightness_floor))

    def density(self, settings: dict[str, str], level: float) -> dict[str, str]:
        """Scale the density keys by ``density_floor..1``; never below 1."""
        factor = self.density_floor + (1.0 - self.density_floor) * level
        out = dict(settings)
        for key in DENSITY_KEYS:
            if key in out:
                try:
                    out[key] = str(max(1, round(int(float(out[key])) * factor)))
                except (TypeError, ValueError):
                    continue
        return out

    def coverage(self, level: float, all_models: list[str]) -> tuple[set[str], set[int]]:
        """Active models and layers at ``level``."""
        tiers = self.coverage_tiers or DEFAULT_COVERAGE_TIERS
        tier = tiers[-1]
        for candidate in tiers:
            if level < candidate.max_level:
                tier = candidate
                break
        if tier.models:
            models = set(tier.models) & set(all_models)
            if not models:
                # Every named anchor is unknown: fall back rather than go dark.
                models = set(all_models)
        else:
            models = set(all_models)
        return models, set(tier.layers)

    def relay_spans(
        self, curve: IntensityCurve, duration_s: float, step_s: float = 0.1
    ) -> list[tuple[float, float, bool]]:
        """On/off spans for the relay.

        Two-sided debounce: the desired state (with hysteresis) must hold for
        ``relay_min_dwell_s`` before the relay follows it, so a brief loud blip
        in a quiet passage never switches it on and vice versa.
        """
        if step_s <= 0 or duration_s <= 0:
            return []
        on = False
        cand = False
        cand_since = 0.0
        transitions: list[tuple[float, bool]] = []
        steps = round(duration_s / step_s)
        for i in range(steps + 1):
            t = i * step_s
            level = curve.level(t)
            if on:
                desired = level >= self.relay_threshold - self.relay_hysteresis
            else:
                desired = level >= self.relay_threshold
            if desired != cand:
                cand = desired
                cand_since = t
            if cand != on and (t - cand_since) >= self.relay_min_dwell_s:
                on = cand
                transitions.append((cand_since, on))

        # The sequence is pre-rendered, so back-date a confirmed change to when
        # the new state began: the relay clicks at the boundary, not a dwell later.
        spans: list[tuple[float, float, bool]] = []
        start = 0.0
        state = False
        for change_at, new_state in transitions:
            if change_at > start:
                spans.append((start, change_at, state))
            start = max(start, change_at)
            state = new_state
        if duration_s > start:
            spans.append((start, duration_s, state))
        return spans


def build_policy(dynamics: dict | None) -> DynamicsPolicy | None:
    """Parse a ``dynamics`` request into a policy, or ``None`` for legacy output."""
    if not dynamics:
        return None
    data = dict(dynamics)
    preset = data.pop("preset", None)
    if preset == "flat":
        return None
    return DynamicsPolicy.model_validate(data)
