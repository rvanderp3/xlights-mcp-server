import time
from pathlib import Path

from xlights_mcp.sequencer.preserve import find_previous, merge_timing_tracks, read_preserved
from xlights_mcp.xlights.models import LightModel, ShowConfig
from xlights_mcp.xlights.palettes import ColorPalette
from xlights_mcp.xlights.xsq_writer import (
    EffectPlacement,
    SequenceSpec,
    TimingTrack,
    TimingTrackLabel,
    write_xsq,
)


def _write_seq(path: Path, effects, tracks=()):
    show = ShowConfig(show_path=str(path.parent), show_name="t",
                      models=[LightModel(name="Matrix", display_as="Matrix", pixel_count=1),
                              LightModel(name="Tree 1", display_as="Tree", pixel_count=1)])
    spec = SequenceSpec(song_title="song", media_file="song.mp3", duration_ms=8000,
                        timing_ms=25, effects=list(effects), timing_tracks=list(tracks))
    write_xsq(spec, show, path)


def test_find_previous_picks_newest_matching_song(tmp_path):
    (tmp_path / "song.xsq").write_text("<x/>")
    time.sleep(0.01)
    newest = tmp_path / "song (generated 1).xsq"
    newest.write_text("<x/>")
    (tmp_path / "other.xsq").write_text("<x/>")
    assert find_previous(tmp_path, "song") == newest


def test_find_previous_none_when_absent(tmp_path):
    assert find_previous(tmp_path, "song") is None


def test_reads_display_model_effects_with_resolved_settings_and_palette(tmp_path):
    pal = ColorPalette(colors=["#FF0000"], active_colors=[1], brightness=40)
    _write_seq(tmp_path / "song.xsq", [
        EffectPlacement(model_name="Matrix", layer=0, effect_name="Pictures",
                        start_time_ms=1000, end_time_ms=4000,
                        settings={"E_FILEPICKER_Pictures_Filename": "a.gif"}, palette=pal),
        EffectPlacement(model_name="Tree 1", layer=0, effect_name="Twinkle",
                        start_time_ms=0, end_time_ms=8000),
    ])
    got = read_preserved(tmp_path / "song.xsq", {"Matrix"})
    assert len(got.effects) == 1
    e = got.effects[0]
    assert (e.model_name, e.effect_name) == ("Matrix", "Pictures")
    assert e.settings == {"E_FILEPICKER_Pictures_Filename": "a.gif"}
    assert e.palette == pal


def test_reads_timing_tracks(tmp_path):
    _write_seq(tmp_path / "song.xsq", [], tracks=[
        TimingTrack(name="Lyrics", labels=[[
            TimingTrackLabel(label="hi", start_time_ms=0, end_time_ms=500)]])])
    got = read_preserved(tmp_path / "song.xsq", {"Matrix"})
    assert [t.name for t in got.timing_tracks] == ["Lyrics"]
    assert got.timing_tracks[0].labels[0][0].label == "hi"


def test_no_display_models_reads_nothing(tmp_path):
    _write_seq(tmp_path / "song.xsq", [
        EffectPlacement(model_name="Matrix", layer=0, effect_name="Pictures",
                        start_time_ms=0, end_time_ms=1000)])
    got = read_preserved(tmp_path / "song.xsq", set())
    assert got.effects == [] and got.timing_tracks == []


def test_find_previous_handles_glob_metacharacters(tmp_path):
    target = tmp_path / "Song [Official Audio].xsq"
    target.write_text("<x/>")
    assert find_previous(tmp_path, "Song [Official Audio]") == target


def test_find_previous_ignores_a_song_whose_name_starts_with_the_base(tmp_path):
    (tmp_path / "songbird.xsq").write_text("<x/>")
    (tmp_path / "song 2.xsq").write_text("<x/>")
    assert find_previous(tmp_path, "song") is None


def test_merge_keeps_generated_tracks_and_adds_new_preserved_ones():
    generated = [TimingTrack(name="Drums", labels=[[]])]
    preserved = [TimingTrack(name="Drums", labels=[[]]),
                 TimingTrack(name="Lyrics", labels=[[]])]
    merged = merge_timing_tracks(generated, preserved)
    assert [t.name for t in merged] == ["Drums", "Lyrics"]
    assert merged[0] is generated[0]
