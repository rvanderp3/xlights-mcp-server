"""A rebuild carries the Matrix display effects and its timing track forward."""

from __future__ import annotations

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
RMS = [0.5] * 32


def _models() -> list[LightModel]:
    return [
        LightModel(name="Matrix", display_as="Matrix", pixel_count=100),
        LightModel(name="Tree", display_as="Tree", pixel_count=100),
    ]


def _write_prior(show_dir: Path) -> None:
    show = ShowConfig(show_path=str(show_dir), show_name="test", models=_models())
    spec = SequenceSpec(
        song_title="song", media_file="song.mp3", duration_ms=32000, timing_ms=25,
        effects=[EffectPlacement(
            model_name="Matrix", layer=0, effect_name="Pictures",
            start_time_ms=1000, end_time_ms=4000,
            settings={"E_FILEPICKER_Pictures_Filename": "a.gif"},
            palette=ColorPalette(colors=["#FF0000"], active_colors=[1]))],
        timing_tracks=[TimingTrack(name="Lyrics", labels=[[
            TimingTrackLabel(label="hi", start_time_ms=0, end_time_ms=500)]])],
    )
    write_xsq(spec, show, show_dir / "song.xsq")


def _run(tmp_path: Path, monkeypatch, policy: DynamicsPolicy):
    analysis = SongAnalysis(
        file_path="song.mp3", file_name="song.mp3", duration_seconds=32.0,
        beats=BeatMap(tempo=120.0, beat_times=BEATS, downbeat_times=DOWNBEATS),
        sections=[SongSection(label="chorus", start_time=0.0, end_time=32.0, energy_level=0.7)],
        spectrum=SpectrumAnalysis(duration_seconds=32.0, rms_energy=list(RMS),
                                  rms_times=[float(i) for i in range(len(RMS))]),
    )
    show = ShowConfig(show_path=str(tmp_path), show_name="test", models=_models())
    captured: dict[str, object] = {}
    monkeypatch.setattr(engine, "write_xsq", lambda spec, *_: captured.setdefault("spec", spec))
    engine._generate_auto(analysis, show, Path(tmp_path) / "song.mp3", None, "christmas",
                          policy=policy)
    return captured["spec"]


def test_rebuild_carries_matrix_effects_and_timing_track(tmp_path, monkeypatch):
    _write_prior(tmp_path)
    spec = _run(tmp_path, monkeypatch, DynamicsPolicy(display_models=["Matrix"]))
    pictures = [e for e in spec.effects
                if e.model_name == "Matrix" and e.effect_name == "Pictures"]
    assert len(pictures) == 1
    assert (pictures[0].start_time_ms, pictures[0].end_time_ms) == (1000, 4000)
    assert pictures[0].settings == {"E_FILEPICKER_Pictures_Filename": "a.gif"}
    assert [t.name for t in spec.timing_tracks].count("Lyrics") == 1


def test_no_prior_sequence_adds_nothing(tmp_path, monkeypatch):
    spec = _run(tmp_path, monkeypatch, DynamicsPolicy(display_models=["Matrix"]))
    assert [e for e in spec.effects if e.effect_name == "Pictures"] == []
    assert spec.timing_tracks == []
