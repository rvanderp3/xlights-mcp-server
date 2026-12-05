"""Per-song effect identity: effect families, the layer pools they draw from,
and the set of families + signature motif one song leans on.

Nothing here knows a model name or a song name — profiles arrive as data.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

# ---------------------------------------------------------------------------
# Effect families — a song leans on a few of these instead of every effect
# ---------------------------------------------------------------------------

EFFECT_FAMILIES: dict[str, list[str]] = {
    "sparkle": ["Twinkle_ambient", "Twinkle_dense"],
    "ribbon": ["Chase_left", "Chase_right", "Chase_from_middle", "Chase_bounce"],
    "spiral": ["Spirals_slow", "Spirals_fast", "Spirals_reverse", "Pinwheel_sweep"],
    "plasma": ["Plasma_slow", "Plasma_fast", "Warp_mirror", "Warp_wavy"],
    "rain": ["Meteors_rain", "Meteors_explode"],
    "wash": ["ColorWash_slow", "ColorWash_fast", "ColorWash_cycling", "Butterfly_gentle"],
    "hit": ["Shockwave_hit", "Morph_quick"],
}

KEY_TO_FAMILY: dict[str, str] = {
    key: family for family, keys in EFFECT_FAMILIES.items() for key in keys
}

# ---------------------------------------------------------------------------
# Model role assignments — what role each model type plays in the show
# ---------------------------------------------------------------------------

# Background bed effects per model category (Layer 0)
BED_EFFECTS: dict[str, list[str]] = {
    "arch": ["ColorWash_slow", "Twinkle_ambient"],
    "tree": ["Spirals_slow", "Plasma_slow", "ColorWash_cycling"],
    "single_line": ["ColorWash_slow", "Twinkle_ambient"],
    "poly_line": ["ColorWash_slow", "Twinkle_ambient"],
    "window": ["ColorWash_slow", "On_solid"],
    "custom": ["Twinkle_ambient", "ColorWash_slow", "Butterfly_gentle"],
    "other": ["ColorWash_slow", "Twinkle_ambient"],
}

# Mid-layer motion effects per model category (Layer 1) — synced to bars/downbeats
MOTION_EFFECTS: dict[str, list[str]] = {
    "arch": ["Chase_from_middle", "Chase_left", "Chase_right", "Chase_bounce"],
    "tree": ["Spirals_fast", "Spirals_reverse", "Pinwheel_sweep", "Meteors_rain"],
    "single_line": ["Chase_left", "Chase_right", "Chase_bounce"],
    "poly_line": ["Chase_left", "Chase_right", "Chase_from_middle"],
    "window": ["Marquee_default"],
    "custom": ["Plasma_fast", "Warp_mirror", "Warp_wavy"],
    "other": ["Chase_from_middle", "ColorWash_fast"],
}


def _layer_keys(catalog: dict[str, list[str]]) -> list[str]:
    """Every key in a catalog, in order, without duplicates."""
    seen: dict[str, None] = {}
    for keys in catalog.values():
        for key in keys:
            seen.setdefault(key, None)
    return list(seen)


BED_LAYER_KEYS: list[str] = _layer_keys(BED_EFFECTS)
MOTION_LAYER_KEYS: list[str] = _layer_keys(MOTION_EFFECTS)


class EffectProfile(BaseModel):
    """The effect families one song leans on, and its signature motif."""

    lean: list[str] = Field(default_factory=list)
    signature: str | None = None
    # Brightness (0-100) of the layer-0 bed placed under a singing face. A face
    # has to read against it, so a song can dim the bed without touching the
    # face itself, which stays at full brightness.
    bed_brightness: int = Field(default=100, ge=0, le=100)

    @field_validator("lean")
    @classmethod
    def _known_families(cls, lean: list[str]) -> list[str]:
        unknown = [family for family in lean if family not in EFFECT_FAMILIES]
        if unknown:
            raise ValueError(f"unknown effect families: {unknown}")
        return lean


def build_profile(effect_profile: dict | None, known_keys: set[str]) -> EffectProfile | None:
    """Parse an ``effect_profile`` request, or ``None`` when absent.

    Raises ``ValueError`` for an unknown family, an unknown signature key, or a
    signature whose family is not in the lean (which would leave it unreachable).
    """
    if not effect_profile:
        return None
    profile = EffectProfile.model_validate(effect_profile)
    if profile.signature:
        if profile.signature not in known_keys:
            raise ValueError(f"unknown signature effect: {profile.signature}")
        if KEY_TO_FAMILY.get(profile.signature) not in profile.lean:
            raise ValueError(
                f"signature {profile.signature} is not in the lean {profile.lean}"
            )
    return profile


def lean_pool(
    category_pool: list[str],
    layer_pool: list[str],
    profile: EffectProfile | None,
) -> list[str]:
    """The pool a song draws from for one layer.

    With no profile (or no lean) the category's own pool is returned unchanged.
    Otherwise the whole layer's pool is filtered to the lean families and in
    order — so the same lean reaches every prop, not only the categories that
    already list those effects. When the lean matches nothing for the layer, the
    category pool is returned so the model is never left dark.
    """
    if profile is None or not profile.lean:
        return category_pool
    families = set(profile.lean)
    keys = [key for key in layer_pool if KEY_TO_FAMILY.get(key) in families]
    return keys or category_pool
