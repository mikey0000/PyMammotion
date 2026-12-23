"""The texture ("Real View") endpoint and the download of the archive it names.

The request mirrors ``MapApiService.getTextureLayer`` in the 2.3.28.31 APK.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from http import HTTPStatus
from unittest.mock import MagicMock

from aiohttp import ClientResponse, StreamReader
import pytest

from pymammotion.data.model.texture_map import TextureMapError
from pymammotion.http import http as http_module
from pymammotion.http.http import MammotionHTTP
from pymammotion.http.model.http import UnauthorizedExceptionError
from tests.unit._helpers import make_http_posting

DEVICE = "Luba-VAXXXXXX"
URL = "https://files.example/texture.tar.gz?signature=secret"


def _http_downloading(*chunks: bytes, status: int = HTTPStatus.OK.value) -> tuple[MammotionHTTP, MagicMock]:
    """An HTTP client whose GET streams *chunks*."""
    http, session = make_http_posting(HTTPStatus.OK.value, {})

    async def _iter_chunked(_size: int) -> AsyncIterator[bytes]:
        for chunk in chunks:
            yield chunk

    response = MagicMock(spec=ClientResponse, status=status)
    response.content = MagicMock(spec=StreamReader)
    response.content.iter_chunked = _iter_chunked

    @asynccontextmanager
    async def _get(*_args: object, **_kwargs: object) -> AsyncIterator[MagicMock]:
        yield response

    session.get = MagicMock(side_effect=_get)
    return http, session


async def test_the_request_is_the_one_the_app_sends() -> None:
    body = {"code": 0, "msg": "success", "data": {"deviceName": DEVICE, "layerFilePath": URL}}
    http, session = make_http_posting(HTTPStatus.OK.value, body)

    response = await http.find_texture_layer(DEVICE)

    assert session.post.await_args.args[0].endswith("/device-server/v1/texture-layer/find")
    assert session.post.await_args.kwargs["json"] == {"deviceName": DEVICE}
    assert response.data is not None and response.data.layer_file_path == URL


async def test_a_device_without_a_texture_has_null_data() -> None:
    http, _ = make_http_posting(HTTPStatus.OK.value, {"code": 0, "msg": "success", "data": None})

    response = await http.find_texture_layer(DEVICE)

    assert (response.code, response.data) == (0, None)


async def test_a_rejected_token_raises() -> None:
    http, _ = make_http_posting(HTTPStatus.OK.value, {"code": 401, "msg": "expired", "data": None})

    with pytest.raises(UnauthorizedExceptionError):
        await http.find_texture_layer(DEVICE)


async def test_the_download_joins_the_chunks_and_never_sends_the_account_token() -> None:
    http, session = _http_downloading(b"ab", b"cd")

    assert await http.download_texture_archive(URL) == b"abcd"
    assert session.get.call_args.args == (URL,)
    assert "headers" not in session.get.call_args.kwargs


async def test_a_download_of_exactly_the_limit_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_module, "MAX_TEXTURE_ARCHIVE_BYTES", 4)
    http, _ = _http_downloading(b"ab", b"cd")

    assert await http.download_texture_archive(URL) == b"abcd"


async def test_a_download_over_the_limit_is_abandoned(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_module, "MAX_TEXTURE_ARCHIVE_BYTES", 3)
    http, _ = _http_downloading(b"ab", b"cd")

    with pytest.raises(TextureMapError, match="size limit"):
        await http.download_texture_archive(URL)


async def test_a_refused_download_raises_without_leaking_the_signed_url() -> None:
    http, _ = _http_downloading(status=HTTPStatus.FORBIDDEN.value)

    with pytest.raises(TextureMapError, match="403") as raised:
        await http.download_texture_archive(URL)

    assert "secret" not in str(raised.value)


@pytest.mark.parametrize("url", ["", "file:///etc/passwd"])
async def test_a_url_that_is_not_http_is_never_requested(url: str) -> None:
    http, session = _http_downloading(b"ab")

    with pytest.raises(TextureMapError):
        await http.download_texture_archive(url)

    session.get.assert_not_called()
