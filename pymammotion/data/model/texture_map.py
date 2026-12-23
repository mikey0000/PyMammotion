"""The mower's texture map: the app's "Real View", a top-down photo of the lawn.

The mower uploads a ``.tar.gz`` of :data:`_IMAGE_NAME` and :data:`_META_NAME`; the
corners in the metadata are RTK-local metres, the frame the map geometry uses.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import gzip
import io
from pathlib import PurePosixPath
import tarfile
from typing import Any, Self
import zlib

from mashumaro.exceptions import InvalidFieldValue
from mashumaro.mixins.orjson import DataClassORJSONMixin

_IMAGE_NAME = "texture_map.jpg"
_META_NAME = "texture_map_meta.json"
_JPEG_MAGIC = b"\xff\xd8\xff"

#: Ceiling for the archive, both as downloaded and unpacked.
MAX_TEXTURE_ARCHIVE_BYTES = 32 * 1024 * 1024


class TextureMapError(Exception):
    """The texture map could not be fetched or read; says nothing about whether one exists."""


@dataclass
class TextureMapMeta(DataClassORJSONMixin):
    """``texture_map_meta.json``: where the image lies, as [x, y] in RTK-local metres."""

    origin_x: float = 0.0
    origin_y: float = 0.0
    #: Metres per pixel.
    resolution: float = 0.0
    top_left: list[float] = field(default_factory=list)
    top_right: list[float] = field(default_factory=list)
    bottom_right: list[float] = field(default_factory=list)
    bottom_left: list[float] = field(default_factory=list)
    hash: int = 0
    deleted: bool = False

    @classmethod
    def __pre_deserialize__(cls, d: dict[Any, Any]) -> dict[Any, Any]:
        """Read a null as an absent field, as the app does."""
        return {key: value for key, value in d.items() if value is not None}

    @property
    def corners(self) -> tuple[list[float], list[float], list[float], list[float]]:
        """The image's corners clockwise from the top left, the order map image layers take."""
        return self.top_left, self.top_right, self.bottom_right, self.bottom_left


@dataclass(frozen=True)
class TextureMap:
    """A JPEG of the lawn and the metadata that places it."""

    image: bytes = field(repr=False)
    meta: TextureMapMeta

    @classmethod
    def from_archive(cls, archive: bytes) -> Self | None:
        """Read a downloaded archive in memory; ``None`` when it says the mower has no texture.

        As in the app, that is metadata marked ``deleted`` or either file missing.

        Raises:
            TextureMapError: The archive is oversized or malformed.

        """
        files = _read_archive(archive)
        if not (meta_json := files.get(_META_NAME)):
            return None
        try:
            meta = TextureMapMeta.from_json(meta_json)
        except (InvalidFieldValue, ValueError, TypeError, AttributeError) as exc:
            msg = f"{_META_NAME} is malformed"
            raise TextureMapError(msg) from exc
        if meta.deleted or not (image := files.get(_IMAGE_NAME)):
            return None
        if not image.startswith(_JPEG_MAGIC):
            msg = f"{_IMAGE_NAME} is not a JPEG"
            raise TextureMapError(msg)
        if any(len(corner) != 2 for corner in meta.corners):
            msg = f"{_META_NAME} does not place the image"
            raise TextureMapError(msg)
        return cls(image, meta)


def _read_archive(archive: bytes) -> dict[str, bytes]:
    """Return the archive's two known files; nothing is written to disk, so entry paths cannot escape."""
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(archive)) as unpacked:
            tar_bytes = unpacked.read(MAX_TEXTURE_ARCHIVE_BYTES + 1)
        if len(tar_bytes) > MAX_TEXTURE_ARCHIVE_BYTES:
            msg = "texture archive unpacks past the size limit"
            raise TextureMapError(msg)
        files: dict[str, bytes] = {}
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:") as tar:
            for member in tar:
                name = str(PurePosixPath(member.name))
                # A sparse entry can declare far more data than the archive holds.
                if name not in (_IMAGE_NAME, _META_NAME) or not member.isreg() or member.size > len(tar_bytes):
                    continue
                if (entry := tar.extractfile(member)) is not None:
                    files[name] = entry.read()
    except (OSError, EOFError, zlib.error, tarfile.TarError) as exc:
        msg = "texture archive is malformed"
        raise TextureMapError(msg) from exc
    return files
