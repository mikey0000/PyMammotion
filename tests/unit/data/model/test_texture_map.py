"""``TextureMap.from_archive`` — reading the untrusted archive a mower uploads."""

from __future__ import annotations

import gzip
import io
import json
from pathlib import Path
import tarfile

import pytest

from pymammotion.data.model import texture_map
from pymammotion.data.model.texture_map import TextureMap, TextureMapError
from tests.unit._helpers import TEXTURE_JPEG, make_tar_gz, make_texture_archive, make_texture_meta


def _meta_json(**overrides: object) -> bytes:
    return json.dumps(make_texture_meta(**overrides)).encode()


def test_an_archive_yields_the_image_and_its_placement() -> None:
    texture = TextureMap.from_archive(make_texture_archive())

    assert texture is not None
    assert texture.image == TEXTURE_JPEG
    assert texture.meta.resolution == 0.025
    assert texture.meta.hash == 12345678901234567890
    assert texture.meta.corners == ([-10.0, 15.0], [30.0, 15.0], [30.0, -5.0], [-10.0, -5.0])


def test_entries_under_the_current_directory_are_read() -> None:
    archive = make_tar_gz({"./texture_map.jpg": TEXTURE_JPEG, "./texture_map_meta.json": _meta_json()})

    assert TextureMap.from_archive(archive) is not None


def test_null_metadata_reads_as_absent() -> None:
    """The app's ``TextureMapMeta.fromJson`` reads a null ``deleted`` as false and a null ``hash`` as 0."""
    texture = TextureMap.from_archive(make_texture_archive(deleted=None, hash=None))

    assert texture is not None
    assert (texture.meta.deleted, texture.meta.hash) == (False, 0)


@pytest.mark.parametrize(
    "archive",
    [
        pytest.param(make_texture_archive(deleted=True), id="deleted"),
        pytest.param(make_tar_gz({"texture_map_meta.json": _meta_json(deleted=True)}), id="deleted-without-image"),
        pytest.param(make_tar_gz({"texture_map_meta.json": _meta_json()}), id="no-image"),
        pytest.param(make_tar_gz({"texture_map.jpg": TEXTURE_JPEG}), id="no-metadata"),
        pytest.param(make_tar_gz({}), id="empty"),
    ],
)
def test_a_deleted_or_incomplete_texture_is_no_texture(archive: bytes) -> None:
    assert TextureMap.from_archive(archive) is None


@pytest.mark.parametrize(
    "archive",
    [
        pytest.param(b"", id="empty-download"),
        pytest.param(b"<html>expired</html>", id="not-gzip"),
        pytest.param(gzip.compress(b"not a tar" * 200), id="not-tar"),
        pytest.param(make_texture_archive()[:-20], id="truncated"),
        pytest.param(
            make_tar_gz({"texture_map.jpg": b"<svg/>", "texture_map_meta.json": _meta_json()}), id="not-a-jpeg"
        ),
        pytest.param(
            make_tar_gz({"texture_map.jpg": TEXTURE_JPEG, "texture_map_meta.json": b"{oops"}), id="not-json"
        ),
        pytest.param(
            make_tar_gz({"texture_map.jpg": TEXTURE_JPEG, "texture_map_meta.json": b"[1]"}), id="not-an-object"
        ),
        pytest.param(make_texture_archive(top_left=[]), id="missing-corner"),
        pytest.param(make_texture_archive(top_left=["x", 1.0]), id="corner-not-a-number"),
    ],
)
def test_an_unusable_archive_raises(archive: bytes) -> None:
    with pytest.raises(TextureMapError):
        TextureMap.from_archive(archive)


def test_an_archive_unpacking_past_the_limit_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """A small download can unpack to any size, so the limit is on the unpacked bytes too."""
    monkeypatch.setattr(texture_map, "MAX_TEXTURE_ARCHIVE_BYTES", 64 * 1024)
    bomb = make_tar_gz({"padding": bytes(1024 * 1024)})
    assert len(bomb) < 64 * 1024

    with pytest.raises(TextureMapError, match="size limit"):
        TextureMap.from_archive(bomb)


def test_escaping_and_linked_entries_are_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the two root entries are read, and nothing is ever written."""
    monkeypatch.chdir(tmp_path)
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tar:
        escaping = tarfile.TarInfo("../texture_map.jpg")
        escaping.size = len(TEXTURE_JPEG)
        tar.addfile(escaping, io.BytesIO(TEXTURE_JPEG))
        link = tarfile.TarInfo("texture_map.jpg")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/hostname"
        tar.addfile(link)
        meta = tarfile.TarInfo("texture_map_meta.json")
        meta.size = len(_meta_json())
        tar.addfile(meta, io.BytesIO(_meta_json()))

    assert TextureMap.from_archive(archive.getvalue()) is None
    assert not list(tmp_path.iterdir())


def test_a_sparse_entry_declaring_more_than_the_archive_holds_is_ignored() -> None:
    """A sparse entry expands to its declared size on reading, past the limit on the unpacked bytes."""
    sparse = tarfile.TarInfo("texture_map.jpg")
    sparse.type, sparse.size = tarfile.GNUTYPE_SPARSE, 512
    header = bytearray(sparse.tobuf(tarfile.GNU_FORMAT))
    header[386:410] = b"%011o\x00%011o\x00" % (0, 512)  # one real chunk
    header[483:495] = b"%011o\x00" % (64 * 1024 * 1024)  # the size it expands to
    header[148:156] = b"%06o\x00 " % (sum(header[:148]) + 8 * 32 + sum(header[156:512]))
    meta = gzip.decompress(make_tar_gz({"texture_map_meta.json": _meta_json()}))
    archive = gzip.compress(bytes(header) + TEXTURE_JPEG.ljust(512, b"\0") + meta)

    assert TextureMap.from_archive(archive) is None
