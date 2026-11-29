"""Stage source audio inside the show folder so xLights can read it.

xLights on macOS is App-Sandboxed: it can only read files inside its own
container (where the show folder lives). A sequence whose ``mediaFile`` points
outside — e.g. at Google Drive — loads with no audio and will not render.

Copying the source into ``<show>/Audio/`` keeps every generated sequence
renderable from inside the sandbox.
"""

from __future__ import annotations

import filecmp
import logging
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

MEDIA_SUBDIR = "Audio"


def stage_media_in_show(media_path: Path, show_path: Path) -> Path:
    """Return a path to ``media_path`` inside ``show_path``, copying if needed.

    - Media already inside the show folder is returned unchanged.
    - Media outside the show folder is copied to ``<show>/Audio/<name>``.
    - An existing destination is reused when byte-identical; otherwise the copy
      is given an incremented ``name (n).ext`` so nothing is clobbered.
    - A missing source is returned unchanged (nothing to stage).
    """
    media = Path(media_path)
    show = Path(show_path)

    if not media.exists():
        return media

    if _is_within(media, show):
        return media

    dest_dir = show / MEDIA_SUBDIR
    dest = dest_dir / media.name
    if dest.exists():
        if filecmp.cmp(media, dest, shallow=False):
            return dest
        dest = _unused_path(dest_dir, media.name)

    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(media, dest)
    logger.info("Staged media %s -> %s", media, dest)
    return dest


def _is_within(path: Path, folder: Path) -> bool:
    """True when ``path`` resolves inside ``folder``."""
    try:
        path.resolve().relative_to(folder.resolve())
    except ValueError:
        return False
    return True


def _unused_path(directory: Path, name: str) -> Path:
    """First non-existent ``name`` / ``name (n).ext`` under ``directory``."""
    stem, suffix = Path(name).stem, Path(name).suffix
    counter = 1
    while True:
        candidate = directory / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
        counter += 1
