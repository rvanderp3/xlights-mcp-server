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
