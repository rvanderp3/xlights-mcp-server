"""A profile's lean expands the effect pools across the layer, never going dark."""

from __future__ import annotations

from pathlib import Path

from xlights_mcp.audio.analyzer import SongAnalysis
from xlights_mcp.audio.beats import BeatMap
from xlights_mcp.audio.structure import SongSection
from xlights_mcp.sequencer import engine
from xlights_mcp.sequencer.profile import build_profile
from xlights_mcp.xlights.models import LightModel, ShowConfig

BEAT = 0.5
BEATS = [round(i * BEAT, 3) for i in range(64)]
DOWNBEATS = BEATS[::4]


def _run(tmp_path, monkeypatch, model, effect_profile, energy=0.7):
    analysis = SongAnalysis(
        file_path="song.mp3", file_name="song.mp3", duration_seconds=32.0,
        beats=BeatMap(tempo=120.0, beat_times=BEATS, downbeat_times=DOWNBEATS),
        sections=[SongSection(label="chorus", start_time=0.0, end_time=32.0, energy_level=energy)],
    )
    show = ShowConfig(show_path=str(tmp_path), show_name="test", models=[model])
    captured = {}
    monkeypatch.setattr(engine, "write_xsq", lambda spec, *_: captured.setdefault("spec", spec))
    profile = build_profile(effect_profile, known_keys=set(engine.EFFECT_VARIANTS))
    engine._generate_auto(analysis, show, Path(tmp_path) / "song.mp3", None, "christmas",
                          effect_profile=profile)
    return captured["spec"].effects


def test_lean_expands_motion_beyond_the_category_pool(tmp_path, monkeypatch):
    model = LightModel(name="Eaves", display_as="Single Line", pixel_count=47)
    effects = _run(tmp_path, monkeypatch, model, {"lean": ["plasma"]})
    motions = [e for e in effects if e.layer == 1]
    assert motions and {e.effect_name for e in motions} <= {"Plasma", "Warp"}


def test_lean_restricts_the_bed_pool(tmp_path, monkeypatch):
    model = LightModel(name="Eaves", display_as="Single Line", pixel_count=47)
    effects = _run(tmp_path, monkeypatch, model, {"lean": ["sparkle"]})
    beds = [e for e in effects if e.layer == 0]
    assert beds and {e.effect_name for e in beds} == {"Twinkle"}


def test_lean_with_no_matching_key_falls_back_and_never_goes_dark(tmp_path, monkeypatch):
    # A roofline leaning on 'rain' has no Meteors key in any pool it can use.
    model = LightModel(name="Eaves", display_as="Single Line", pixel_count=47)
    effects = _run(tmp_path, monkeypatch, model, {"lean": ["rain"]})
    assert [e for e in effects if e.layer == 1]


def test_no_profile_keeps_the_category_motion_pool(tmp_path, monkeypatch):
    model = LightModel(name="Eaves", display_as="Single Line", pixel_count=47)
    effects = _run(tmp_path, monkeypatch, model, None)
    motions = [e for e in effects if e.layer == 1]
    assert motions and {e.effect_name for e in motions} == {"SingleStrand"}


def test_generate_sequence_returns_error_for_bad_effect_profile(tmp_path):
    show_dir = tmp_path / "show"
    show_dir.mkdir()
    (show_dir / "xlights_rgbeffects.xml").write_text(
        '<xrgb><models><model name="Tree" DisplayAs="Tree" NumStrings="1"'
        ' NodesPerString="10"/></models></xrgb>'
    )
    song = tmp_path / "song.mp3"
    song.write_bytes(b"not really audio")
    result = engine.generate_sequence(song, show_dir, effect_profile={"lean": ["nope"]})
    assert "error" in result
