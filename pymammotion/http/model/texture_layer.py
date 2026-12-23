"""Model for ``/device-server/v1/texture-layer/find`` (the app's ``TextureLayer`` bean)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from mashumaro.config import BaseConfig
from mashumaro.mixins.orjson import DataClassORJSONMixin
from mashumaro.types import Alias


@dataclass
class TextureLayer(DataClassORJSONMixin):
    """Where the mower's latest texture archive can be downloaded."""

    device_name: Annotated[str | None, Alias("deviceName")] = None
    layer_file_path: Annotated[str | None, Alias("layerFilePath")] = None

    class Config(BaseConfig):
        allow_deserialization_not_by_alias = True
