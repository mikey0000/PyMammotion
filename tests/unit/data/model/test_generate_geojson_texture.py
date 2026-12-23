"""``texture_map_corners`` — the texture image lands on the lawn the map GeoJSON draws."""

from __future__ import annotations

import math

import pytest

from pymammotion.data.model.generate_geojson import apply_area_geojson, texture_map_corners
from pymammotion.data.model.hash_list import CommDataCouple, FrameList, HashList, NavGetCommData
from pymammotion.data.model.location import Dock, LocationPoint
from pymammotion.data.model.texture_map import TextureMapMeta
from tests.unit._helpers import make_texture_meta

_META = TextureMapMeta.from_dict(make_texture_meta())


def _rtk(yaw: float = 0.0) -> LocationPoint:
    return LocationPoint(latitude=math.radians(45.0), longitude=math.radians(9.0), yaw=yaw)


@pytest.mark.parametrize("yaw", [0.0, 0.6, -2.0])
def test_the_corners_match_an_area_drawn_over_the_same_points(yaw: float) -> None:
    """An area with the image's outline is the reference: same metres, same RTK, same yaw."""
    outline = [CommDataCouple(x=x, y=y) for x, y in _META.corners]
    frame = NavGetCommData(hash=7, type=0, total_frame=1, current_frame=1, data_couple=outline)
    hash_list = HashList(area={7: FrameList(total_frame=1, sub_cmd=1, data=[frame])})
    apply_area_geojson(hash_list, _rtk(yaw), Dock())
    polygon = next(f for f in hash_list.generated_geojson["features"] if f["geometry"]["type"] == "Polygon")
    drawn = polygon["geometry"]["coordinates"][0]

    corners = texture_map_corners(_META, _rtk(yaw))

    assert len(corners) == 4
    for corner in corners:
        assert any(corner == pytest.approx(point, abs=1e-9) for point in drawn)


def test_an_unrotated_image_has_its_top_left_in_the_north_west() -> None:
    top_left, top_right, bottom_right, bottom_left = texture_map_corners(_META, _rtk())

    assert top_left[0] == pytest.approx(bottom_left[0]) and top_left[0] < top_right[0]
    assert top_left[1] == pytest.approx(top_right[1]) and top_left[1] > bottom_right[1]


def test_a_quarter_turn_of_yaw_turns_the_image_anticlockwise() -> None:
    top_left, top_right, _, _ = texture_map_corners(_META, _rtk(math.pi / 2))

    assert top_right[1] > top_left[1], "device +x points north"
    assert top_right[0] == pytest.approx(top_left[0])


def test_there_are_no_corners_until_the_rtk_position_is_known() -> None:
    assert texture_map_corners(_META, LocationPoint()) == []
