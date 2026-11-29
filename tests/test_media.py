"""Media staging: copy source audio into the show folder.

xLights on macOS is App-Sandboxed and can only read files inside its own
container, so a sequence whose media lives outside the show folder renders
silent/fails. Staging copies the source into <show>/Audio/ so the sequence
stays renderable.
"""

from __future__ import annotations

from pathlib import Path

from xlights_mcp.audio.analyzer import SongAnalysis
from xlights_mcp.audio.beats import BeatMap
from xlights_mcp.audio.structure import SongSection
from xlights_mcp.sequencer import engine
from xlights_mcp.sequencer.media import stage_media_in_show
from xlights_mcp.xlights.models import LightModel, ShowConfig


def _write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_copies_media_outside_show_into_audio_dir(tmp_path: Path) -> None:
    # Arrange: media sits in a "cloud" dir outside the show folder
    show = tmp_path / "show"
    show.mkdir()
    src = _write(tmp_path / "cloud" / "song.mp3", b"audio-bytes")

    # Act
    result = stage_media_in_show(src, show)

    # Assert: copied under show/Audio with same bytes; source untouched
    assert result == show / "Audio" / "song.mp3"
    assert result.read_bytes() == b"audio-bytes"
    assert src.exists()


def test_leaves_media_already_in_show_folder_untouched(tmp_path: Path) -> None:
    # Arrange
    show = tmp_path / "show"
    src = _write(show / "Audio" / "song.mp3", b"audio-bytes")

    # Act
    result = stage_media_in_show(src, show)

    # Assert: same path, no duplicate copy
    assert result == src
    assert list(show.rglob("song*")) == [src]


def test_does_not_overwrite_different_file_with_same_name(tmp_path: Path) -> None:
    # Arrange: a different "song.mp3" already exists in the show
    show = tmp_path / "show"
    _write(show / "Audio" / "song.mp3", b"existing")
    src = _write(tmp_path / "cloud" / "song.mp3", b"new-audio")

    # Act
    result = stage_media_in_show(src, show)

    # Assert: existing preserved, new copy under a distinct name
    assert (show / "Audio" / "song.mp3").read_bytes() == b"existing"
    assert result != show / "Audio" / "song.mp3"
    assert result.read_bytes() == b"new-audio"


def test_reuses_identical_existing_media(tmp_path: Path) -> None:
    # Arrange: an identical "song.mp3" already exists in the show
    show = tmp_path / "show"
    _write(show / "Audio" / "song.mp3", b"same-bytes")
    src = _write(tmp_path / "cloud" / "song.mp3", b"same-bytes")

    # Act
    result = stage_media_in_show(src, show)

    # Assert: reuses the existing file, no " (2)" duplicate
    assert result == show / "Audio" / "song.mp3"
    assert sorted(p.name for p in (show / "Audio").iterdir()) == ["song.mp3"]


def test_missing_source_is_returned_unchanged(tmp_path: Path) -> None:
    # Arrange
    show = tmp_path / "show"
    show.mkdir()
    missing = tmp_path / "cloud" / "nope.mp3"

    # Act
    result = stage_media_in_show(missing, show)

    # Assert: no crash, no copy
    assert result == missing
    assert not (show / "Audio").exists()


def test_generate_auto_stages_media_inside_show(tmp_path: Path, monkeypatch) -> None:
    # Arrange: media lives outside the show folder
    show_dir = tmp_path / "show"
    show_dir.mkdir()
    song = _write(tmp_path / "cloud" / "song.mp3", b"audio")
    analysis = SongAnalysis(
        file_path=str(song),
        file_name="song.mp3",
        duration_seconds=8.0,
        beats=BeatMap(tempo=120.0, beat_times=[0.0, 0.5, 1.0], downbeat_times=[0.0, 1.0]),
        sections=[SongSection(label="chorus", start_time=0.0, end_time=8.0, energy_level=0.7)],
    )
    show = ShowConfig(
        show_path=str(show_dir),
        show_name="test",
        models=[LightModel(name="Tree", display_as="Tree", pixel_count=100)],
    )
    captured: dict[str, object] = {}
    monkeypatch.setattr(engine, "write_xsq", lambda spec, *_: captured.setdefault("spec", spec))

    # Act
    engine._generate_auto(analysis, show, song, None, "christmas")

    # Assert: the written spec points at media inside the show folder
    media = Path(captured["spec"].media_file)  # type: ignore[attr-defined]
    assert media == show_dir / "Audio" / "song.mp3"
    assert media.exists()
