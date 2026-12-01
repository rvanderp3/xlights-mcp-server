"""Effect families, layer pools, lean expansion, and profile validation."""

import pytest

from xlights_mcp.sequencer.profile import (
    MOTION_LAYER_KEYS, EffectProfile, build_profile, lean_pool,
)


def test_lean_pool_expands_a_category_to_the_whole_layer():
    # Plasma is not in a single line's category pool but is in the motion layer pool.
    profile = EffectProfile(lean=["plasma"])
    assert lean_pool(["Chase_left"], MOTION_LAYER_KEYS, profile) == [
        "Plasma_fast", "Warp_mirror", "Warp_wavy",
    ]


def test_lean_pool_falls_back_when_the_family_has_no_layer_keys():
    # sparkle (Twinkle) has no motion keys at all.
    profile = EffectProfile(lean=["sparkle"])
    assert lean_pool(["Marquee_default"], MOTION_LAYER_KEYS, profile) == ["Marquee_default"]


def test_lean_pool_passes_the_category_pool_through_without_a_profile():
    assert lean_pool(["Chase_left"], MOTION_LAYER_KEYS, None) == ["Chase_left"]


def test_build_profile_rejects_unknown_family():
    with pytest.raises(ValueError):
        build_profile({"lean": ["nope"]}, known_keys=set())


def test_build_profile_rejects_unknown_signature():
    with pytest.raises(ValueError):
        build_profile({"signature": "Nope_hit"}, known_keys={"Shockwave_hit"})


def test_build_profile_rejects_a_signature_outside_the_lean():
    with pytest.raises(ValueError):
        build_profile({"lean": ["sparkle"], "signature": "Pinwheel_sweep"},
                      known_keys={"Pinwheel_sweep"})


def test_build_profile_accepts_a_signature_in_the_lean():
    profile = build_profile({"lean": ["spiral"], "signature": "Pinwheel_sweep"},
                            known_keys={"Pinwheel_sweep"})
    assert profile.signature == "Pinwheel_sweep"


def test_build_profile_is_none_when_absent():
    assert build_profile(None, known_keys=set()) is None
