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


def _run_sections(tmp_path, monkeypatch, sections, effect_profile, models=None, policy=None):
    analysis = SongAnalysis(
        file_path="song.mp3", file_name="song.mp3", duration_seconds=32.0,
        beats=BeatMap(tempo=120.0, beat_times=BEATS, downbeat_times=DOWNBEATS),
        sections=sections,
    )
    show = ShowConfig(show_path=str(tmp_path), show_name="test",
                      models=models or [LightModel(name="Tree", display_as="Tree", pixel_count=100)])
    captured = {}
    monkeypatch.setattr(engine, "write_xsq", lambda spec, *_: captured.setdefault("spec", spec))
    profile = build_profile(effect_profile, known_keys=set(engine.EFFECT_VARIANTS))
    engine._generate_auto(analysis, show, Path(tmp_path) / "song.mp3", None, "christmas",
                          effect_profile=profile, policy=policy)
    return captured["spec"].effects


def test_signature_is_stamped_on_the_first_two_bars_of_the_chorus_only(tmp_path, monkeypatch):
    sections = [
        SongSection(label="intro", start_time=0.0, end_time=8.0, energy_level=0.2),
        SongSection(label="chorus", start_time=8.0, end_time=24.0, energy_level=0.9),
        SongSection(label="outro", start_time=24.0, end_time=32.0, energy_level=0.2),
    ]
    effects = _run_sections(tmp_path, monkeypatch, sections,
                            {"lean": ["spiral"], "signature": "Pinwheel_sweep"})
    # Downbeats every 2 s: the stamp is the two bars starting at 8 s and 10 s.
    # (The same effect may recur later by the normal variant cycle; the intro and
    # outro are calm, so nothing runs before the chorus.)
    pins = sorted(e.start_time_ms for e in effects if e.effect_name == "Pinwheel")
    assert pins[:2] == [8000, 10000]
    assert all(t >= 8000 for t in pins)


def test_display_model_never_receives_the_signature(tmp_path, monkeypatch):
    from xlights_mcp.sequencer.dynamics import DynamicsPolicy
    sections = [SongSection(label="chorus", start_time=0.0, end_time=32.0, energy_level=0.9)]
    models = [
        LightModel(name="Tree", display_as="Tree", pixel_count=100),
        LightModel(name="Matrix", display_as="Matrix", pixel_count=3072),
    ]
    effects = _run_sections(tmp_path, monkeypatch, sections,
                            {"lean": ["spiral"], "signature": "Pinwheel_sweep"},
                            models=models, policy=DynamicsPolicy(display_models=["Matrix"]))
    assert all(e.model_name != "Matrix" for e in effects)


def _run_singing(tmp_path, monkeypatch, effect_profile):
    """Run the singing-face branch (vocal tracks faked) for one Matrix model."""
    from xlights_mcp.audio.lyrics import LyricTrack, LyricWord, PhonemeEvent

    track = LyricTrack(
        track_name="Vocals", available=True,
        words=[LyricWord(word="frosty", start_time=0.0, end_time=1.0)],
        phonemes=[PhonemeEvent(phoneme="FV", start_time_ms=0, end_time_ms=1000)],
    )
    monkeypatch.setattr(engine, "_try_extract_vocal_tracks", lambda *_: [track])

    analysis = SongAnalysis(
        file_path="song.mp3", file_name="song.mp3", duration_seconds=32.0,
        beats=BeatMap(tempo=120.0, beat_times=BEATS, downbeat_times=DOWNBEATS),
        sections=[SongSection(label="chorus", start_time=0.0, end_time=32.0, energy_level=0.9)],
    )
    model = LightModel(name="Matrix", display_as="Matrix", pixel_count=3072,
                       face_definitions=["Snowman"])
    show = ShowConfig(show_path=str(tmp_path), show_name="test", models=[model])
    captured = {}
    monkeypatch.setattr(engine, "write_xsq", lambda spec, *_: captured.setdefault("spec", spec))
    profile = build_profile(effect_profile, known_keys=set(engine.EFFECT_VARIANTS))
    engine._generate_auto(analysis, show, Path(tmp_path) / "song.mp3", None, "christmas",
                          effect_profile=profile, vocal_assignments={"all": "Vocals"})
    return captured["spec"].effects


def test_singing_bed_brightness_dims_the_face_background(tmp_path, monkeypatch):
    # The layer-0 bed under the Face is halved so the mouth reads against it.
    effects = _run_singing(tmp_path, monkeypatch,
                           {"lean": ["ribbon"], "bed_brightness": 50})
    beds = [e for e in effects if e.model_name == "Matrix" and e.layer == 0]
    assert beds and all(e.palette.brightness == 50 for e in beds)
    faces = [e for e in effects if e.effect_name == "Faces"]
    assert faces and all(e.palette.brightness == 100 for e in faces)


def test_singing_bed_brightness_defaults_to_full(tmp_path, monkeypatch):
    effects = _run_singing(tmp_path, monkeypatch, {"lean": ["ribbon"]})
    beds = [e for e in effects if e.model_name == "Matrix" and e.layer == 0]
    assert beds and all(e.palette.brightness == 100 for e in beds)
