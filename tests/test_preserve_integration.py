"""A rebuild carries the Matrix display effects and its timing track forward."""

from __future__ import annotations

import logging
from pathlib import Path

from xlights_mcp.audio.analyzer import SongAnalysis
from xlights_mcp.audio.beats import BeatMap
from xlights_mcp.audio.spectrum import SpectrumAnalysis
from xlights_mcp.audio.structure import SongSection
from xlights_mcp.sequencer import engine
from xlights_mcp.sequencer.dynamics import DynamicsPolicy
from xlights_mcp.xlights.models import LightModel, ShowConfig
from xlights_mcp.xlights.palettes import ColorPalette
from xlights_mcp.xlights.xsq_writer import (
    EffectPlacement,
    SequenceSpec,
    TimingTrack,
    TimingTrackLabel,
    write_xsq,
)

BEAT = 0.5
BEATS = [round(i * BEAT, 3) for i in range(64)]
DOWNBEATS = BEATS[::4]


def _models(with_face: bool = False) -> list[LightModel]:
    return [
        LightModel(name="Matrix", display_as="Matrix", pixel_count=100,
                   face_definitions=["MatrixFace"] if with_face else []),
        LightModel(name="Tree", display_as="Tree", pixel_count=100),
    ]


def _write_prior(show_dir: Path, duration_ms: int = 32000) -> None:
    show = ShowConfig(show_path=str(show_dir), show_name="test", models=_models())
    spec = SequenceSpec(
        song_title="song", media_file="song.mp3", duration_ms=duration_ms, timing_ms=25,
        effects=[EffectPlacement(
            model_name="Matrix", layer=0, effect_name="Pictures",
            start_time_ms=1000, end_time_ms=4000,
            settings={"E_FILEPICKER_Pictures_Filename": "a.gif"},
            palette=ColorPalette(colors=["#FF0000"], active_colors=[1]))],
        timing_tracks=[TimingTrack(name="Lyrics", labels=[[
            TimingTrackLabel(label="hi", start_time_ms=0, end_time_ms=500)]])],
    )
    write_xsq(spec, show, show_dir / "song.xsq")


def _analysis(duration: float = 32.0) -> SongAnalysis:
    n = max(1, int(duration))
    return SongAnalysis(
        file_path="song.mp3", file_name="song.mp3", duration_seconds=duration,
        beats=BeatMap(tempo=120.0, beat_times=BEATS, downbeat_times=DOWNBEATS),
        sections=[SongSection(label="chorus", start_time=0.0, end_time=duration, energy_level=0.7)],
        spectrum=SpectrumAnalysis(duration_seconds=duration, rms_energy=[0.5] * n,
                                  rms_times=[float(i) for i in range(n)]),
    )


def _run_full(tmp_path: Path, monkeypatch, *, with_face: bool = False, duration: float = 32.0):
    show = ShowConfig(show_path=str(tmp_path), show_name="test", models=_models(with_face))
    captured: dict[str, object] = {}
    monkeypatch.setattr(engine, "write_xsq", lambda spec, *_: captured.setdefault("spec", spec))
    policy = DynamicsPolicy(display_models=["Matrix"])
    result = engine._generate_auto(_analysis(duration), show, Path(tmp_path) / "song.mp3",
                                   None, "christmas", policy=policy)
    return captured["spec"], result


def test_rebuild_carries_matrix_effects_and_timing_track(tmp_path, monkeypatch):
    _write_prior(tmp_path)
    spec, _ = _run_full(tmp_path, monkeypatch)
    pictures = [e for e in spec.effects
                if e.model_name == "Matrix" and e.effect_name == "Pictures"]
    assert len(pictures) == 1
    assert (pictures[0].start_time_ms, pictures[0].end_time_ms) == (1000, 4000)
    assert pictures[0].settings == {"E_FILEPICKER_Pictures_Filename": "a.gif"}
    assert [t.name for t in spec.timing_tracks].count("Lyrics") == 1


def test_no_prior_sequence_adds_nothing(tmp_path, monkeypatch):
    spec, _ = _run_full(tmp_path, monkeypatch)
    assert [e for e in spec.effects if e.effect_name == "Pictures"] == []
    assert spec.timing_tracks == []


def test_display_model_with_a_face_gets_no_generator_effects(tmp_path, monkeypatch):
    # Critical: a Matrix that has a face definition must still be left alone.
    spec, _ = _run_full(tmp_path, monkeypatch, with_face=True)
    assert [e for e in spec.effects if e.model_name == "Matrix"] == []


def test_duration_change_is_warned_and_times_kept(tmp_path, monkeypatch, caplog):
    _write_prior(tmp_path, duration_ms=32000)
    with caplog.at_level(logging.WARNING):
        spec, _ = _run_full(tmp_path, monkeypatch, duration=8.0)
    assert any("song length" in r.message.lower() or "duration" in r.message.lower()
               for r in caplog.records)
    pictures = next(e for e in spec.effects if e.effect_name == "Pictures")
    assert (pictures.start_time_ms, pictures.end_time_ms) == (1000, 4000)


def test_result_reports_preserved_source_and_counts(tmp_path, monkeypatch):
    _write_prior(tmp_path)
    _, result = _run_full(tmp_path, monkeypatch)
    assert result["preserved_from"] == "song.xsq"
    assert result["preserved_effects"] == 1


def test_generate_sequence_errors_on_missing_preserve_from(tmp_path):
    show_dir = tmp_path / "show"
    show_dir.mkdir()
    (show_dir / "xlights_rgbeffects.xml").write_text(
        '<xrgb><models><model name="Tree" DisplayAs="Tree" NumStrings="1" NodesPerString="10"/>'
        "</models></xrgb>"
    )
    song = tmp_path / "song.mp3"
    song.write_bytes(b"not really audio")
    result = engine.generate_sequence(song, show_dir, preserve_from=tmp_path / "nope.xsq")
    assert "error" in result and "preserve_from" in result["error"]
