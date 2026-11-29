"""Amplitude-driven sequence dynamics.

Turns the per-song loudness curve into effect decisions: which models and
layers are active (coverage), how dense each effect is, how bright it is, and
when an optional relay is on. Nothing here knows a model name — the show's
roles and anchor tiers arrive as data.
"""

from __future__ import annotations

import numpy as np
from pydantic import BaseModel, Field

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
    ) -> "IntensityCurve":
        """Normalize the RMS curve per song (p5 -> 0, p95 -> 1), then smooth."""
        raw = np.asarray(spectrum.rms_energy, dtype=float)
        if raw.size == 0:
            return cls(times=[], levels=[])
        lo, hi = np.percentile(raw, [5, 95])
        norm = np.clip((raw - lo) / (hi - lo + 1e-8), 0.0, 1.0)
        if smooth_seconds > 0 and len(spectrum.rms_times) > 1:
            spacing = spectrum.rms_times[1] - spectrum.rms_times[0]
            if spacing > 0:
                norm = _smooth(norm, max(1, round(smooth_seconds / spacing)))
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

    max_level: float
    models: list[str] | None = None
    layers: list[int] = Field(default_factory=lambda: [0])


DEFAULT_COVERAGE_TIERS: list[CoverageTier] = [
    CoverageTier(max_level=0.25, layers=[0]),
    CoverageTier(max_level=0.55, layers=[0, 1]),
    CoverageTier(max_level=1.01, layers=[0, 1, 2]),
]


class DynamicsPolicy(BaseModel):
    """Turns a loudness level into brightness, coverage, density, relay timing."""

    brightness_floor: int = 20
    density_floor: float = 0.5
    coverage_tiers: list[CoverageTier] = Field(default_factory=list)
    relay_models: list[str] = Field(default_factory=list)
    display_models: list[str] = Field(default_factory=list)
    relay_threshold: float = 0.35
    relay_hysteresis: float = 0.10
    relay_min_dwell_s: float = 2.0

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
        spans: list[list] = []
        steps = int(round(duration_s / step_s))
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
            if not spans or spans[-1][2] != on:
                spans.append([t, t, on])
            else:
                spans[-1][1] = t
        return [(a, b, state) for a, b, state in spans]


def build_policy(dynamics: dict | None) -> DynamicsPolicy | None:
    """Parse a ``dynamics`` request into a policy, or ``None`` for legacy output."""
    if not dynamics:
        return None
    data = dict(dynamics)
    preset = data.pop("preset", None)
    if preset == "flat":
        return None
    return DynamicsPolicy.model_validate(data)
