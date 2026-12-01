"""An explicit palette applies song-wide instead of rotating theme palettes."""

from __future__ import annotations

from pathlib import Path

from xlights_mcp.audio.analyzer import SongAnalysis
from xlights_mcp.audio.beats import BeatMap
from xlights_mcp.audio.structure import SongSection
from xlights_mcp.sequencer import engine
from xlights_mcp.xlights.models import LightModel, ShowConfig

BEAT = 0.5
BEATS = [round(i * BEAT, 3) for i in range(64)]
DOWNBEATS = BEATS[::4]
SECTIONS = [
    SongSection(label="chorus", start_time=float(i) * 8, end_time=float(i + 1) * 8, energy_level=0.7)
    for i in range(4)
]


def _run(tmp_path, monkeypatch, palette):
    analysis = SongAnalysis(
        file_path="song.mp3", file_name="song.mp3", duration_seconds=32.0,
        beats=BeatMap(tempo=120.0, beat_times=BEATS, downbeat_times=DOWNBEATS),
        sections=SECTIONS,
    )
    show = ShowConfig(show_path=str(tmp_path), show_name="test",
                      models=[LightModel(name="Tree", display_as="Tree", pixel_count=100)])
    captured = {}
    monkeypatch.setattr(engine, "write_xsq", lambda spec, *_: captured.setdefault("spec", spec))
    engine._generate_auto(analysis, show, Path(tmp_path) / "song.mp3", None, "christmas",
                          palette=palette)
    spec = captured["spec"]
    return spec.effects, spec.palettes


def test_explicit_palette_is_the_only_palette(tmp_path, monkeypatch):
    effects, palettes = _run(tmp_path, monkeypatch, ["#112233", "#445566", "#778899"])
    assert len(palettes) == 1
    assert palettes[0].colors[:3] == ["#112233", "#445566", "#778899"]
    assert palettes[0].active_colors == [1, 2, 3]


def test_no_palette_keeps_the_theme_palette_pool(tmp_path, monkeypatch):
    _, palettes = _run(tmp_path, monkeypatch, None)
    assert len(palettes) > 1
