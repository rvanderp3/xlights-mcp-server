"""The create_sequence MCP tool forwards its dynamics parameter to the engine."""

from __future__ import annotations

from typing import ClassVar

from xlights_mcp import server


def test_create_sequence_forwards_dynamics(tmp_path, monkeypatch):
    # Arrange
    song = tmp_path / "song.mp3"
    song.write_bytes(b"x")
    show_dir = tmp_path / "show"
    show_dir.mkdir()
    (show_dir / "xlights_rgbeffects.xml").write_text("<xrgb><models/></xrgb>")
    captured = {}

    class _Cfg:
        audio = None
        show_folders: ClassVar[dict] = {"christmas": str(show_dir)}

        def get_show_path(self, name):
            return show_dir

        def list_shows(self):
            return list(self.show_folders)

    monkeypatch.setattr(server, "get_config", lambda: _Cfg())
    monkeypatch.setattr(
        "xlights_mcp.sequencer.engine.generate_sequence",
        lambda **kw: captured.update(kw) or {"ok": True},
    )
    # Act
    server.create_sequence(str(song), show_name="christmas", dynamics={"preset": "dynamic"})
    # Assert
    assert captured["dynamics"] == {"preset": "dynamic"}


def test_create_sequence_forwards_palette_and_effect_profile(tmp_path, monkeypatch):
    # Arrange
    song = tmp_path / "song.mp3"
    song.write_bytes(b"x")
    show_dir = tmp_path / "show"
    show_dir.mkdir()
    (show_dir / "xlights_rgbeffects.xml").write_text("<xrgb><models/></xrgb>")
    captured = {}

    class _Cfg:
        audio = None

        def get_show_path(self, name):
            return show_dir

        def list_shows(self):
            return ["christmas"]

    monkeypatch.setattr(server, "get_config", lambda: _Cfg())
    monkeypatch.setattr(
        "xlights_mcp.sequencer.engine.generate_sequence",
        lambda **kw: captured.update(kw) or {"ok": True},
    )
    profile = {"lean": ["ribbon"], "signature": "Chase_bounce"}
    # Act
    server.create_sequence(str(song), show_name="christmas",
                           palette=["#112233", "#445566"], effect_profile=profile)
    # Assert
    assert captured["palette"] == ["#112233", "#445566"]
    assert captured["effect_profile"] == profile
