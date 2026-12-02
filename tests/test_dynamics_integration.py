"""Integration tests: amplitude dynamics inside auto sequence generation."""

from __future__ import annotations

from pathlib import Path

from xlights_mcp.audio.analyzer import SongAnalysis
from xlights_mcp.audio.beats import BeatMap
from xlights_mcp.audio.spectrum import SpectrumAnalysis
from xlights_mcp.audio.structure import SongSection
from xlights_mcp.sequencer import engine
from xlights_mcp.sequencer.dynamics import CoverageTier, DynamicsPolicy
from xlights_mcp.xlights.models import LightModel, ModelGroup, ShowConfig
from xlights_mcp.xlights.xsq_writer import EffectPlacement

BEAT = 0.5
BEATS = [round(i * BEAT, 3) for i in range(64)]
DOWNBEATS = BEATS[::4]


def _analysis(rms) -> SongAnalysis:
    return SongAnalysis(
        file_path="song.mp3",
        file_name="song.mp3",
        duration_seconds=32.0,
        beats=BeatMap(tempo=120.0, beat_times=BEATS, downbeat_times=DOWNBEATS),
        sections=[SongSection(label="chorus", start_time=0.0, end_time=32.0, energy_level=0.7)],
        spectrum=SpectrumAnalysis(
            duration_seconds=32.0,
            rms_energy=list(rms),
            rms_times=[float(i) for i in range(len(rms))],
        ),
    )


def _run(tmp_path, monkeypatch, models, rms, policy=None, groups=None):
    show = ShowConfig(show_path=str(tmp_path), show_name="test", models=models,
                      model_groups=groups or [])
    captured = {}
    monkeypatch.setattr(engine, "write_xsq", lambda spec, *_: captured.setdefault("spec", spec))
    engine._generate_auto(_analysis(rms), show, Path(tmp_path) / "song.mp3", None, "christmas",
                          policy=policy)
    return captured["spec"].effects


def test_flat_default_matches_legacy(tmp_path, monkeypatch):
    # Arrange: a flat mid-level song, no policy
    models = [LightModel(name="Tree", display_as="Tree", pixel_count=100)]
    # Act
    effects = _run(tmp_path, monkeypatch, models, [0.5] * 32, policy=None)
    # Assert: today's shape — one bed for the whole section, all three layers present
    beds = [e for e in effects if e.layer == 0]
    assert len(beds) == 1
    assert (beds[0].start_time_ms, beds[0].end_time_ms) == (0, 32000)
    assert {e.layer for e in effects} == {0, 1, 2}


def test_unknown_relay_name_is_ignored(tmp_path, monkeypatch):
    # Arrange: a relay name that is not in the show
    models = [LightModel(name="Tree", display_as="Tree", pixel_count=100)]
    policy = DynamicsPolicy(relay_models=["Typo"])
    # Act
    effects = _run(tmp_path, monkeypatch, models, [0.9] * 32, policy=policy)
    # Assert: no phantom model element
    assert all(e.model_name != "Typo" for e in effects)


def test_generate_sequence_returns_error_for_bad_dynamics(tmp_path):
    # Arrange
    show_dir = tmp_path / "show"
    show_dir.mkdir()
    (show_dir / "xlights_rgbeffects.xml").write_text(
        '<xrgb><models><model name="Tree" DisplayAs="Tree" NumStrings="1" NodesPerString="10"/></models></xrgb>'
    )
    song = tmp_path / "song.mp3"
    song.write_bytes(b"not really audio")
    # Act
    result = engine.generate_sequence(song, show_dir, dynamics={"brightness_floor": 150})
    # Assert: a clean error dict, no exception and no audio analysis
    assert "error" in result


def test_tiles_fall_back_to_default_when_no_downbeats():
    # Arrange
    section = SongSection(label="verse", start_time=0.0, end_time=5.0, energy_level=0.5)
    # Act
    tiles = engine._tiles(section, [])
    # Assert
    assert tiles == [(0, 2000), (2000, 4000), (4000, 5000)]


def test_interior_bed_runs_do_not_fade_to_black(tmp_path, monkeypatch):
    # Arrange: quiet then loud, so the bed forms two runs
    models = [LightModel(name="Tree", display_as="Tree", pixel_count=100)]
    policy = DynamicsPolicy(coverage_tiers=[CoverageTier(max_level=1.01, layers=[0, 1, 2])])
    # Act
    beds = sorted([e for e in _run(tmp_path, monkeypatch, models, [0.1] * 16 + [1.0] * 16,
                                   policy=policy) if e.layer == 0],
                  key=lambda e: e.start_time_ms)
    # Assert: runs merged, and interior boundaries do not fade to black
    assert len(beds) == 2
    assert "T_TEXTCTRL_Fadeout" not in beds[0].settings
    assert "T_TEXTCTRL_Fadein" not in beds[-1].settings


def test_quiet_tier_lights_only_anchor_and_layer0(tmp_path, monkeypatch):
    # Arrange
    models = [LightModel(name="Star", display_as="Star", pixel_count=50),
              LightModel(name="Tree", display_as="Tree", pixel_count=100)]
    policy = DynamicsPolicy(coverage_tiers=[
        CoverageTier(max_level=0.2, models=["Star"], layers=[0]),
        CoverageTier(max_level=1.01, models=None, layers=[0, 1, 2]),
    ])
    # Act
    effects = _run(tmp_path, monkeypatch, models, [0.05] * 32, policy=policy)
    # Assert
    assert {e.model_name for e in effects} == {"Star"}
    assert {e.layer for e in effects} == {0}


def test_flat_song_still_lights_anchors(tmp_path, monkeypatch):
    # Arrange: a song with zero dynamic range, and a graduated anchor set
    models = [LightModel(name="Star", display_as="Star", pixel_count=50),
              LightModel(name="Tree", display_as="Tree", pixel_count=100)]
    policy = DynamicsPolicy(coverage_tiers=[
        CoverageTier(max_level=0.2, models=["Star"], layers=[0]),
        CoverageTier(max_level=1.01, models=None, layers=[0, 1, 2]),
    ])
    # Act: constant RMS means percentile normalization collapses to level 0
    effects = _run(tmp_path, monkeypatch, models, [0.5] * 32, policy=policy)
    # Assert: the anchor is lit, the show is not dead
    assert {e.model_name for e in effects} == {"Star"}


def test_brightness_tracks_envelope(tmp_path, monkeypatch):
    # Arrange: quiet first half, loud second half
    models = [LightModel(name="Tree", display_as="Tree", pixel_count=100)]
    policy = DynamicsPolicy(brightness_floor=20)
    # Act
    beds = [e for e in _run(tmp_path, monkeypatch, models, [0.1] * 16 + [1.0] * 16, policy=policy)
            if e.layer == 0]
    # Assert: an early tile is dimmer than a late tile
    early = min(beds, key=lambda e: e.start_time_ms).palette.brightness
    late = max(beds, key=lambda e: e.start_time_ms).palette.brightness
    assert early < late


def test_relay_off_when_quiet_on_when_loud(tmp_path, monkeypatch):
    # Arrange: quiet first half, loud second half; Border is the relay
    models = [LightModel(name="Border", display_as="Single Line", pixel_count=1),
              LightModel(name="Tree", display_as="Tree", pixel_count=100)]
    policy = DynamicsPolicy(relay_models=["Border"], relay_threshold=0.5, relay_min_dwell_s=1.0)
    # Act
    border = [e for e in _run(tmp_path, monkeypatch, models, [0.05] * 16 + [1.0] * 16, policy=policy)
              if e.model_name == "Border"]
    # Assert: an Off span before an On span
    names = [e.effect_name for e in sorted(border, key=lambda e: e.start_time_ms)]
    assert "Off" in names and "On" in names
    assert names.index("Off") < names.index("On")


def test_display_and_relay_excluded_from_rhythmic(tmp_path, monkeypatch):
    # Arrange
    models = [LightModel(name="Matrix", display_as="Matrix", pixel_count=3072),
              LightModel(name="Border", display_as="Single Line", pixel_count=1),
              LightModel(name="Tree", display_as="Tree", pixel_count=100)]
    policy = DynamicsPolicy(display_models=["Matrix"], relay_models=["Border"])
    # Act
    effects = _run(tmp_path, monkeypatch, models, [0.9] * 32, policy=policy)
    # Assert: Matrix has no effects at all
    assert [e for e in effects if e.model_name == "Matrix"] == []


def test_group_stays_synchronized(tmp_path, monkeypatch):
    # Arrange: a two-member group; only one member is named in the low tier
    models = [LightModel(name="Cane 1", display_as="Single Line", pixel_count=100),
              LightModel(name="Cane 2", display_as="Single Line", pixel_count=100)]
    groups = [ModelGroup(name="Canes", members=["Cane 1", "Cane 2"])]
    policy = DynamicsPolicy(coverage_tiers=[
        CoverageTier(max_level=0.5, models=["Cane 1"], layers=[0]),
        CoverageTier(max_level=1.01, models=None, layers=[0, 1, 2]),
    ])
    # Act
    effects = _run(tmp_path, monkeypatch, models, [0.05] * 32, policy=policy, groups=groups)
    names = {e.model_name for e in effects}
    # Assert: both members or neither
    assert names in ({"Cane 1", "Cane 2"}, set())


def test_fixed_model_effect_covers_full_song_independent_of_coverage(tmp_path, monkeypatch):
    # Arrange: a quiet tier excludes the nose while keeping the tree active
    models = [LightModel(name="Rudolph Nose", display_as="Single Line", pixel_count=1),
              LightModel(name="Tree", display_as="Tree", pixel_count=100)]
    policy = DynamicsPolicy(
        fixed_models={"Rudolph Nose": {"color": "#FF0000", "brightness": 100}},
        coverage_tiers=[CoverageTier(max_level=1.01, models=["Tree"], layers=[0])],
    )
    # Act
    effects = _run(tmp_path, monkeypatch, models, [0.1] * 32, policy=policy)
    nose = [e for e in effects if e.model_name == "Rudolph Nose"]
    # Assert: one static full-song effect keeps its exact color and brightness
    assert len(nose) == 1
    assert (nose[0].effect_name, nose[0].layer) == ("On", 0)
    assert (nose[0].start_time_ms, nose[0].end_time_ms) == (0, 32000)
    assert nose[0].palette.colors == ["#FF0000"]
    assert nose[0].palette.brightness == 100
    assert all(e.model_name == "Tree" for e in effects if e.model_name != "Rudolph Nose")


def test_fixed_model_effect_wins_over_display_and_relay_roles(tmp_path, monkeypatch):
    # Arrange: the same model is deliberately configured as both relay and display
    models = [LightModel(name="Rudolph Nose", display_as="Single Line", pixel_count=1),
              LightModel(name="Tree", display_as="Tree", pixel_count=100)]
    policy = DynamicsPolicy(
        fixed_models={"Rudolph Nose": {"color": "#DCEBFF", "brightness": 50}},
        relay_models=["Rudolph Nose"], display_models=["Rudolph Nose"],
    )
    # Act
    effects = _run(tmp_path, monkeypatch, models, [0.1] * 32, policy=policy)
    nose = [e for e in effects if e.model_name == "Rudolph Nose"]
    # Assert: no duplicate relay timeline or rhythmic effect
    assert len(nose) == 1
    assert (nose[0].effect_name, nose[0].start_time_ms, nose[0].end_time_ms) == ("On", 0, 32000)
    assert nose[0].palette.colors == ["#DCEBFF"]
    assert nose[0].palette.brightness == 50


def test_unknown_fixed_model_name_is_ignored_with_warning(tmp_path, monkeypatch, caplog):
    # Arrange: the configured fixed model is missing from the show
    models = [LightModel(name="Tree", display_as="Tree", pixel_count=100)]
    policy = DynamicsPolicy(fixed_models={"Typo": {"color": "#FF0000", "brightness": 100}})
    # Act
    effects = _run(tmp_path, monkeypatch, models, [0.1] * 32, policy=policy)
    # Assert: no phantom effect is created and the mistake is visible
    assert all(e.model_name != "Typo" for e in effects)
    assert "unknown fixed model 'Typo'" in caplog.text


def test_generate_sequence_returns_error_for_invalid_fixed_model_color(tmp_path):
    # Arrange: invalid dynamics should be rejected before audio analysis
    show_dir = tmp_path / "show"
    show_dir.mkdir()
    (show_dir / "xlights_rgbeffects.xml").write_text(
        '<xrgb><models><model name="Tree" DisplayAs="Tree" NumStrings="1" NodesPerString="10"/></models></xrgb>'
    )
    song = tmp_path / "song.mp3"
    song.write_bytes(b"not really audio")
    # Act
    result = engine.generate_sequence(
        song, show_dir,
        dynamics={"fixed_models": {"Nose": {"color": "not-hex", "brightness": 100}}},
    )
    # Assert: the tool boundary returns an error result rather than raising
    assert result["error"].startswith("Invalid dynamics config:")


def test_minimum_relay_on_time_extends_and_merges_short_windows():
    # Arrange: two brief triggers collapse into one >=1s pulse; a later trigger stays separate
    effects = [
        EffectPlacement(model_name="Deer 1", layer=1, effect_name="SingleStrand",
                        start_time_ms=200, end_time_ms=250),
        EffectPlacement(model_name="Deer 1", layer=2, effect_name="Shockwave",
                        start_time_ms=400, end_time_ms=450),
        EffectPlacement(model_name="Deer 1", layer=1, effect_name="SingleStrand",
                        start_time_ms=1700, end_time_ms=1750),
        EffectPlacement(model_name="Tree", layer=0, effect_name="Color Wash",
                        start_time_ms=0, end_time_ms=3000),
    ]
    # Act
    output = engine._apply_relay_min_on_time(effects, {"Deer 1": 1.0}, duration_ms=3000)
    deer = [e for e in output if e.model_name == "Deer 1"]
    # Assert: output is binary and each active relay window lasts at least 1s
    assert [(e.effect_name, e.start_time_ms, e.end_time_ms) for e in deer] == [
        ("Off", 0, 200), ("On", 200, 1400), ("Off", 1400, 1700),
        ("On", 1700, 2700), ("Off", 2700, 3000),
    ]
    assert [e for e in output if e.model_name == "Tree"] == [effects[-1]]
    assert all(e.palette.colors == ["#FFFFFF"] for e in deer if e.effect_name == "On")


def test_minimum_relay_on_time_replaces_rhythmic_deer_effects(tmp_path, monkeypatch):
    # Arrange: Deer 1 is a one-channel relay model in the normal rhythmic pipeline
    models = [LightModel(name="Deer 1", display_as="Channel Block", pixel_count=0)]
    policy = DynamicsPolicy(relay_min_on_time_models={"Deer 1": 1.0})
    # Act
    effects = _run(tmp_path, monkeypatch, models, [0.5] * 32, policy=policy)
    deer = [e for e in effects if e.model_name == "Deer 1"]
    # Assert: no rhythmic effect families remain on the relay output
    assert deer
    assert {e.effect_name for e in deer} <= {"On", "Off"}
    assert all(e.end_time_ms - e.start_time_ms >= 1000 for e in deer if e.effect_name == "On")


def test_fixed_relay_model_is_on_for_the_full_song(tmp_path, monkeypatch):
    # Arrange: Deer 1 is both a fixed model and a relay minimum-on model
    models = [LightModel(name="Deer 1", display_as="Channel Block", pixel_count=0)]
    policy = DynamicsPolicy(
        fixed_models={"Deer 1": {"color": "#FFFFFF", "brightness": 100}},
        relay_min_on_time_models={"Deer 1": 1.0},
    )
    # Act
    effects = _run(tmp_path, monkeypatch, models, [0.5] * 32, policy=policy)
    deer = [e for e in effects if e.model_name == "Deer 1"]
    # Assert: the fixed effect wins over the relay minimum-on window
    assert len(deer) == 1
    assert (deer[0].effect_name, deer[0].start_time_ms, deer[0].end_time_ms) == ("On", 0, 32000)
