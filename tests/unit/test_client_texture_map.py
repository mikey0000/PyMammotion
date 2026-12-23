"""``MammotionClient.fetch_texture_map`` — "no texture" is an answer, a failure never is.

A host drops the picture it holds on ``None``, so every failure must raise instead.
"""

from __future__ import annotations

from http import HTTPStatus
from unittest.mock import MagicMock, create_autospec

import pytest

from pymammotion.auth.token_manager import TokenManager
from pymammotion.client import MammotionClient
from pymammotion.data.model.texture_map import TextureMapError
from pymammotion.device.handle import DeviceNotRegisteredError
from pymammotion.http.http import MammotionHTTP
from pymammotion.http.model.http import Response, UnauthorizedExceptionError
from pymammotion.http.model.texture_layer import TextureLayer
from tests._helpers import make_account_session, make_bare_client, make_mock_handle
from tests.unit._helpers import TEXTURE_JPEG, make_texture_archive

ACCOUNT = "acct@example.com"
DEVICE = "Luba-VAXXXXXX"
URL = "https://files.example/texture.tar.gz"
FOUND = Response(code=0, msg="success", data=TextureLayer(DEVICE, URL))


async def _client(*replies: Response[TextureLayer] | Exception) -> tuple[MammotionClient, MagicMock, MagicMock]:
    """A client whose one account owns *DEVICE*; consecutive lookups answer with *replies*."""
    http = create_autospec(MammotionHTTP, instance=True)
    http.login_info = MagicMock(access_token="tok")
    http.find_texture_layer.side_effect = replies
    http.download_texture_archive.return_value = make_texture_archive()
    token_manager = create_autospec(TokenManager, instance=True)
    client = make_bare_client(make_account_session(ACCOUNT, http=http, token_manager=token_manager))
    await client._device_registry.register(make_mock_handle(device_name=DEVICE), account_id=ACCOUNT)
    return client, http, token_manager


async def test_it_downloads_and_reads_the_archive_the_lookup_names() -> None:
    client, http, _ = await _client(FOUND)

    texture = await client.fetch_texture_map(DEVICE)

    assert texture is not None and texture.image == TEXTURE_JPEG
    http.find_texture_layer.assert_awaited_once_with(DEVICE)
    http.download_texture_archive.assert_awaited_once_with(URL)


async def test_it_returns_none_when_the_cloud_holds_no_texture() -> None:
    client, http, _ = await _client(Response(code=0, msg="success", data=None))

    assert await client.fetch_texture_map(DEVICE) is None
    http.download_texture_archive.assert_not_awaited()


async def test_a_server_error_raises_rather_than_reading_as_no_texture() -> None:
    client, _, _ = await _client(Response(code=HTTPStatus.INTERNAL_SERVER_ERROR.value, msg="boom", data=None))

    with pytest.raises(TextureMapError, match="boom"):
        await client.fetch_texture_map(DEVICE)


async def test_a_rejected_token_is_refreshed_once_and_the_lookup_retried() -> None:
    client, _, token_manager = await _client(UnauthorizedExceptionError("expired"), FOUND)

    assert await client.fetch_texture_map(DEVICE) is not None
    token_manager.refresh_invoke_token.assert_awaited_once_with(stale_token="tok")


async def test_a_token_still_rejected_after_the_refresh_raises() -> None:
    client, http, _ = await _client(UnauthorizedExceptionError("expired"), UnauthorizedExceptionError("expired"))

    with pytest.raises(UnauthorizedExceptionError):
        await client.fetch_texture_map(DEVICE)

    assert http.find_texture_layer.await_count == 2


async def test_it_returns_none_when_the_archive_says_the_texture_was_deleted() -> None:
    client, http, _ = await _client(FOUND)
    http.download_texture_archive.return_value = make_texture_archive(deleted=True)

    assert await client.fetch_texture_map(DEVICE) is None


async def test_a_failed_download_raises() -> None:
    client, http, _ = await _client(FOUND)
    http.download_texture_archive.side_effect = TextureMapError("status 403")

    with pytest.raises(TextureMapError, match="403"):
        await client.fetch_texture_map(DEVICE)


async def test_a_device_without_a_cloud_account_raises() -> None:
    client = make_bare_client()
    await client._device_registry.register(make_mock_handle(device_name=DEVICE), account_id="__ble__")

    with pytest.raises(TextureMapError, match="no cloud login"):
        await client.fetch_texture_map(DEVICE)


async def test_an_unregistered_device_raises() -> None:
    client, _, _ = await _client()

    with pytest.raises(DeviceNotRegisteredError):
        await client.fetch_texture_map("Luba-UNKNOWN")
