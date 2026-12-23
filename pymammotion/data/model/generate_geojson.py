"""Build styled GeoJSON ``FeatureCollection`` output from a ``HashList``.

Styling convention
------------------
Every feature's ``properties`` dict carries **Leaflet Path options**
(https://leafletjs.com/reference.html#path) so a frontend can pipe
``feature.properties`` straight into ``L.Path.setStyle()`` / a
``L.geoJSON(data, {style: f => f.properties})`` call.

Supported keys (stroke + fill, Leaflet spelling):

* ``color`` — stroke colour (string)
* ``weight`` — stroke width in px
* ``opacity`` — stroke opacity (0..1)
* ``dashArray`` — dash pattern, e.g. ``"8, 6"``
* ``lineCap`` / ``lineJoin`` — ``"round"`` etc.
* ``fillColor`` — fill colour (polygon / ``CircleMarker``).  Leaflet's
  ``fill`` key is a *boolean*, so fill colour **must** be ``fillColor``
  — earlier versions of this module emitted ``fill: "<color>"`` which
  Leaflet silently ignored, falling back to ``color`` for the fill.
* ``fillOpacity`` — fill opacity (0..1)
* ``radius`` — ``CircleMarker`` radius in px (station / point features)

``simplestyle-spec`` (``stroke``, ``stroke-width``, ``fill``,
``fill-opacity`` … — hyphenated) is **not** used.  Consumers that want
that spec can map the keys themselves.

Icon features (RTK, dock) additionally carry ``iconImage`` /
``iconSize`` / ``iconAnchor`` / ``iconUrl`` — a Mapbox-GL-style symbol
layer shape that the HA-Mammotion-Assets icon pack consumes.
"""

import json
import logging
import math
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from shapely.geometry import Point

from pymammotion.data.model.coordinates import CoordinateConverter
from pymammotion.data.model.hash_list import (
    AreaHashNameList,
    CommDataCouple,
    FrameList,
    HashList,
    MowPath,
    MowPathPacket,
    NavGetCommData,
    SvgMessage,
)
from pymammotion.data.model.location import Dock, LocationPoint
from pymammotion.data.model.texture_map import TextureMapMeta
from pymammotion.utility.constant.poll_policy import MOWING_ACTIVE_MODES

if TYPE_CHECKING:
    from pymammotion.data.model.device import MowerDevice

logger = logging.getLogger(__name__)


GEOMETRY_TYPES: list[str] = ["Polygon", "Polygon", "LineString", "Point"]
MAP_OBJECT_TYPES: list[str] = ["area", "path", "obstacle", "dump"]

image_path = "/hacsfiles/ha-mammotion-assets/dist/assets/map/"

RTK_IMAGE = {
    "iconImage": "map_icon_base_station_rtk.webp",
    "iconSize": [30, 30],
    "iconAnchor": [15, 30],
    "iconUrl": f"{image_path}map_icon_base_station_rtk.webp",
}

DOCK_IMAGE = {
    "iconImage": "icon_map_recharge.webp",
    "iconSize": [30, 30],
    "iconAnchor": [15, 15],
    "iconUrl": f"{image_path}icon_map_recharge.webp",
}

#############################
# STYLE CONFIGURATION
#############################

DOCK_STYLE = {
    "color": "lightgray",
    "fillColor": "lightgray",
    "weight": 2,
    "opacity": 1.0,
    "fillOpacity": 0.7,
    "radius": 10,
}

RTK_STYLE = {
    "color": "purple",
    "fillColor": "purple",
    "weight": 2,
    "opacity": 1.0,
    "fillOpacity": 0.7,
    "radius": 7,
}

AREA_STYLE = {
    "color": "green",
    "fillColor": "darkgreen",
    "weight": 3,
    "opacity": 0.8,
    "fillOpacity": 0.3,
    "dashArray": "",
    "lineCap": "round",
    "lineJoin": "round",
}

OBSTACLE_STYLE = {
    "color": "#FF4D00",
    "fillColor": "darkorange",
    "weight": 2,
    "opacity": 0.9,
    "fillOpacity": 0.4,
    "dashArray": "",
    "lineCap": "round",
    "lineJoin": "round",
}

PATH_STYLE = {
    "color": "#ffffff",
    "weight": 8,
    "opacity": 1.0,
    "dashArray": "",
    "lineCap": "round",
    "lineJoin": "round",
}

DUMP_STYLE = {
    "color": "#14b8a6",
    "fillColor": "#14b8a6",
    "weight": 2,
    "opacity": 1.0,
    "fillOpacity": 0.8,
    "radius": 6,
}

POINT_STYLE = {
    "color": "blue",
    "fillColor": "lightblue",
    "weight": 2,
    "opacity": 1.0,
    "fillOpacity": 0.7,
    "radius": 5,
}

DYNAMICS_LINE_STYLE = {
    "color": "#FFD700",  # gold — visually distinct from the planned green mow path
    "weight": 3,
    "opacity": 0.9,
    "dashArray": "",
    "lineCap": "round",
    "lineJoin": "round",
}

MOW_PROGRESS_STYLE = {
    "color": "#00FF7F",  # spring green — overlaid on the planned path to show completed portion
    "weight": 3,
    "opacity": 0.9,
    "dashArray": "",
    "lineCap": "round",
    "lineJoin": "round",
}

# path_type=0: main mow stripes (弓 arch pattern)
MOW_STRIPE_STYLE = {
    "color": "green",
    "weight": 2,
    "opacity": 0.9,
    "dashArray": "",
    "lineCap": "round",
    "lineJoin": "round",
}

# path_type=2: border/perimeter passes (回 circular pattern) — APK renders these on
# a separate TRACK_ANAMORPHOSIS_SOURCE1 layer with a different visual treatment
BORDER_PASS_STYLE = {
    "color": "#00BFFF",  # deep sky blue — distinguishable from mow stripes
    "weight": 2,
    "opacity": 0.9,
    "dashArray": "6, 4",
    "lineCap": "round",
    "lineJoin": "round",
}

# PathType 19 — MN231 corridor line between zones.
# APK uses MapColorTag.Map_Color_Corridor_231 = #145FF2,
# with lineWidth 14 at max zoom.
CORRIDOR_LINE_STYLE = {
    "color": "#145FF2",
    "weight": 5,
    "opacity": 0.9,
    "dashArray": "",
    "lineCap": "round",
    "lineJoin": "round",
}

# PathType 20 — MN231 corridor waypoints. APK renders these as circular markers.
CORRIDOR_POINT_STYLE = {
    "color": "#145FF2",
    "fillColor": "#145FF2",
    "weight": 2,
    "opacity": 1.0,
    "fillOpacity": 0.8,
    "radius": 5,
}

# PathType 21 — user-drawn virtual fence / keep-out line.
# The APK uses an image line-pattern (icon_virtual_machine_line),
# which does not translate cleanly to GeoJSON.
# Render it as a red dashed line to signal "keep out".
VIRTUAL_WALL_STYLE = {
    "color": "#FF4D00",
    "weight": 3,
    "opacity": 0.95,
    "dashArray": "8, 6",
    "lineCap": "round",
    "lineJoin": "round",
}

# PathType 25 — vision-detected safety zone (Luba 2 Vision / Pro).
# The APK uses map_no_stop_zone #007AFF with reduced fill alpha,
# representing a safety buffer around obstacles.
VISUAL_SAFETY_ZONE_STYLE = {
    "color": "#007AFF",
    "fillColor": "#007AFF",
    "weight": 2,
    "opacity": 0.9,
    "fillOpacity": 0.3,
    "dashArray": "",
    "lineCap": "round",
    "lineJoin": "round",
}

# PathType 26 — vision-detected obstacle zone (Luba 2 Vision / Pro).
# The colour #CC7700 comes from the Android app's
# Map_Color_Fill_CC7700 tag for vision-picked obstacles.
VISUAL_OBSTACLE_ZONE_STYLE = {
    "color": "#CC7700",
    "fillColor": "#CC7700",
    "weight": 2,
    "opacity": 0.9,
    "fillOpacity": 0.4,
    "dashArray": "",
    "lineCap": "round",
    "lineJoin": "round",
}

# PathType 13 — SVG map tile overlay.  Enabled tiles use a solid purple
# outline with a light fill; disabled (hide_svg=True) tiles are drawn with
# a dashed outline and no fill so they remain visible but clearly inactive.
SVG_ENABLED_STYLE = {
    "color": "#9B59B6",
    "fillColor": "#9B59B6",
    "weight": 2,
    "opacity": 0.9,
    "fillOpacity": 0.2,
    "dashArray": "",
    "lineCap": "round",
    "lineJoin": "round",
}

SVG_DISABLED_STYLE = {
    "color": "#9B59B6",
    "fillColor": "none",
    "weight": 2,
    "opacity": 0.6,
    "fillOpacity": 0.0,
    "dashArray": "6, 5",
    "lineCap": "round",
    "lineJoin": "round",
}

geojson_metadata = {"name": "Lawn Areas", "description": "Generated from Mammotion diagnostics data"}

# Map type IDs — these match PathType enum values from NavGetCommData.type
TYPE_MOWING_ZONE: int = 0
TYPE_OBSTACLE: int = 1
TYPE_PATH: int = 2
TYPE_DUMP: int = 12
TYPE_CORRIDOR_LINE: int = 19
TYPE_CORRIDOR_POINT: int = 20
TYPE_VIRTUAL_WALL: int = 21
TYPE_SVG: int = 13
TYPE_VISUAL_SAFETY_ZONE: int = 25
TYPE_VISUAL_OBSTACLE_ZONE: int = 26

#: Type ids rendered as GeoJSON Polygons in ``_create_feature_geometry``.  Their
#: device frames are closed rings but usually do NOT repeat the first point, so
#: stats must include the implicit closing segment (perimeter) and the enclosed area.
POLYGON_TYPE_IDS: frozenset[int] = frozenset(
    {TYPE_MOWING_ZONE, TYPE_OBSTACLE, TYPE_VISUAL_SAFETY_ZONE, TYPE_VISUAL_OBSTACLE_ZONE}
)

# Coordinate conversion constants
METERS_PER_DEGREE: int = 111320

# Type aliases
Coordinate = tuple[float, float]
CoordinateList = list[list[float]]
GeoJSONFeature = dict[str, Any]
GeoJSONCollection = dict[str, Any]
LocationDict = dict[str, Coordinate]

# Path to mammotion integration diagnostics file
geometry_types: list[str] = GEOMETRY_TYPES


class GeojsonGenerator:
    """Class for logging GeoJSON data."""

    @staticmethod
    def is_overlapping(p: Point, placed_points: list[Point], min_distance: float = 0.00005) -> bool:
        """Check if point p is too close to any previously placed label."""
        return any(p.distance(existing) < min_distance for existing in placed_points)

    @staticmethod
    def apply_meter_offsets(lon: float, lat: float, lon_offset: float, lat_offset: float) -> list[float]:
        """Apply meter-based offsets to coordinates (in degrees)."""
        new_lon = lon + (lon_offset / (METERS_PER_DEGREE * math.cos(math.radians(lat))))
        new_lat = lat + (lat_offset / METERS_PER_DEGREE)
        return [new_lon, new_lat]

    @staticmethod
    def generate_geojson(
        hash_list: HashList, rtk_location: Point, dock_location: Point, dock_rotation: int, yaw: float = 0.0
    ) -> GeoJSONCollection:
        """Generate GeoJSON from hash list data.

        Args:
            hash_list: HashList object containing map data
            rtk_location: Tuple of (longitude, latitude) for rtk position
            :param hash_list:
            :param rtk_location:
            :param dock_rotation:
            :param dock_location:

        """
        area_names = GeojsonGenerator._build_area_name_lookup(hash_list.computed_areas)

        geo_json: GeoJSONCollection = {"type": "FeatureCollection", "name": "Lawn Areas", "features": []}
        GeojsonGenerator._add_rtk_and_dock(rtk_location, dock_location, dock_rotation, geo_json)
        GeojsonGenerator._process_map_objects(hash_list, rtk_location, area_names, geo_json, yaw=yaw)
        GeojsonGenerator._process_svg_map_objects(hash_list, rtk_location, geo_json, yaw=yaw)

        # _save_geojson(geo_json)
        return geo_json

    @staticmethod
    def generate_mow_path_geojson(hash_list: HashList, rtk_location: Point, yaw: float = 0.0) -> GeoJSONCollection:
        """Generate GeoJSON from hash list data."""
        geo_json: GeoJSONCollection = {"type": "FeatureCollection", "name": "Mowing Lawn Areas", "features": []}

        GeojsonGenerator._process_mow_map_objects(hash_list, rtk_location, geo_json, yaw=yaw)
        return geo_json

    @staticmethod
    def generate_dynamics_line_geojson(
        dynamics_line: list[CommDataCouple], rtk_location: Point, yaw: float = 0.0
    ) -> GeoJSONCollection:
        """Generate a GeoJSON FeatureCollection from the live mow-progress path.

        Converts the raw ``list[CommDataCouple]`` (device-local x/y metres) to
        a single GeoJSON ``LineString`` feature in WGS-84 lon/lat, using the
        same RTK-origin coordinate transform used for all other map objects.

        The resulting feature has ``type_name = "dynamics_line"`` and is styled
        in gold so it is visually distinct from the planned mow-path (green).

        Args:
            dynamics_line: Assembled path points from ``HashList.dynamics_line``.
            rtk_location:  Shapely ``Point(latitude, longitude)`` for the RTK
                           base station — the origin of the device coordinate
                           system.

        Returns:
            GeoJSON FeatureCollection with zero or one LineString features.
            Zero features when *dynamics_line* has fewer than two points.

        """
        geo_json: GeoJSONCollection = {
            "type": "FeatureCollection",
            "name": "Mow Progress Path",
            "features": [],
        }

        if len(dynamics_line) < 2:
            return geo_json

        # Convert local x/y → lon/lat.  Unlike polygon boundaries the dynamics
        # line must NOT be reversed — point order encodes time (start → current).
        lonlat_coords: CoordinateList = [
            list(GeojsonGenerator.lon_lat_delta(rtk_location, pt.x, pt.y, yaw)) for pt in dynamics_line
        ]
        length, _ = GeojsonGenerator.map_object_stats(dynamics_line)

        properties: dict[str, Any] = {
            "type_name": "dynamics_line",
            "point_count": len(dynamics_line),
            "length": length,
            **DYNAMICS_LINE_STYLE,
        }

        geo_json["features"].append(
            {
                "type": "Feature",
                "properties": properties,
                "geometry": {"type": "LineString", "coordinates": lonlat_coords},
            }
        )
        return geo_json

    @staticmethod
    def generate_mow_progress_geojson(  # noqa: PLR0917
        hash_list: HashList,
        now_index: int,
        rtk_location: Point,
        ub_path_hash: int = 0,
        path_pos: tuple[float, float] | None = None,
        yaw: float = 0.0,
    ) -> GeoJSONCollection:
        """Generate a GeoJSON FeatureCollection showing the remaining mow path portion.

        Produces one feature per unique ``path_hash`` found in
        ``hash_list.current_mow_path``.  ``now_index`` is specific to the
        currently-active path segment identified by ``ub_path_hash``; other
        segments (downloaded as part of the same task but not yet started —
        ``current_mow_path`` is cleared on hash change) are shown in full.

        When ``path_pos`` is provided (ENU metres decoded from
        ``report_data.work.path_pos_x/y``) it is prepended as the precise
        starting coordinate for the active segment — matching APK behaviour
        where the current device position begins the remaining-path line.

        Args:
            hash_list:    HashList containing ``current_mow_path`` data.
            now_index:    Current point index within the active path segment
                          (``report_data.work.now_index``).  Applied only to
                          the segment whose ``path_hash == ub_path_hash``.
            rtk_location: Shapely ``Point(latitude, longitude)`` for the RTK
                          base station.
            ub_path_hash: Active path hash from ``report_data.work.ub_path_hash``.
                          Selects which segment gets ``now_index`` applied.
                          Pass 0 to treat all segments as active (fallback).
            path_pos:     Optional ``(x_metres, y_metres)`` ENU position of the
                          device (``report_data.work.path_pos_x / 10000``, same
                          for y).  Prepended to the active segment's remaining
                          points when non-zero.

        Returns:
            GeoJSON FeatureCollection with one LineString feature per path hash.

        """
        geo_json: GeoJSONCollection = {
            "type": "FeatureCollection",
            "name": "Mow Progress",
            "features": [],
        }

        if now_index < 0 or not hash_list.current_mow_path:
            return geo_json

        # Build ordered path-hash list from root_hash_lists sub_cmd=3.
        # This list reflects the mowing order the device will follow.
        ordered_hashes: list[int] = []
        for rhl in hash_list.root_hash_lists:
            if rhl.sub_cmd == 3:
                for entry in rhl.data:
                    ordered_hashes.extend(entry.data_couple)
                break

        # Determine which hashes are still remaining (active or not yet started).
        # Hashes that appear before ub_path_hash in the ordered list are already
        # completed and should not be shown.
        if ub_path_hash and ordered_hashes:
            try:
                active_idx = ordered_hashes.index(ub_path_hash)
            except ValueError:
                active_idx = 0
            visible_hashes: set[int] = set(ordered_hashes[active_idx:])
        else:
            visible_hashes = set()  # empty = no filtering when no order info

        # Collect packets per path_hash, grouped by path_cur for correct ordering.
        # path_cur is the packet's sequence number within its path_hash stream.
        packets_by_hash: dict[int, dict[int, MowPathPacket]] = {}  # hash → {path_cur: packet}
        type_by_hash: dict[int, int] = {}
        for transaction_id in sorted(hash_list.current_mow_path.keys()):
            frames = hash_list.current_mow_path[transaction_id]
            for frame_idx in sorted(frames.keys()):
                mow_path = frames[frame_idx]
                for packet in mow_path.path_packets:
                    if visible_hashes and packet.path_hash not in visible_hashes:
                        continue
                    packets_by_hash.setdefault(packet.path_hash, {})[packet.path_cur] = packet
                    type_by_hash.setdefault(packet.path_hash, packet.path_type)

        # Assemble points per hash in path_cur order.
        points_by_hash: dict[int, list[CommDataCouple]] = {}
        for path_hash, cur_map in packets_by_hash.items():
            pts: list[CommDataCouple] = []
            for cur in sorted(cur_map.keys()):
                pts.extend(cur_map[cur].data_couple)
            points_by_hash[path_hash] = pts

        def _hash_order(h: int) -> int:
            try:
                return ordered_hashes.index(h)
            except ValueError:
                return len(ordered_hashes)

        # One feature per path_hash, emitted in mowing order.
        for path_hash in sorted(points_by_hash.keys(), key=_hash_order):
            all_points = points_by_hash[path_hash]
            total = len(all_points)
            is_active = ub_path_hash in (0, path_hash)

            if is_active:
                if path_pos is not None and (path_pos[0] != 0.0 or path_pos[1] != 0.0):
                    remaining: list[CommDataCouple] = [
                        CommDataCouple(x=path_pos[0], y=path_pos[1]),
                        *all_points[now_index:],
                    ]
                else:
                    remaining = all_points[max(0, now_index - 1) :]
                applied_index = now_index
            else:
                remaining = all_points
                applied_index = 0

            if len(remaining) < 2:
                continue

            lonlat_coords: CoordinateList = GeojsonGenerator._convert_to_lonlat_coords(remaining, rtk_location, yaw=yaw)
            length, _ = GeojsonGenerator.map_object_stats(remaining)

            geo_json["features"].append(
                {
                    "type": "Feature",
                    "properties": {
                        "type_name": "mow_progress",
                        "path_hash": path_hash,
                        "path_type": type_by_hash[path_hash],
                        "is_active": is_active,
                        "point_count": len(remaining),
                        "now_index": applied_index,
                        "total_points": total,
                        "length": length,
                        **MOW_PROGRESS_STYLE,
                    },
                    "geometry": {"type": "LineString", "coordinates": lonlat_coords},
                }
            )
        return geo_json

    @staticmethod
    def _add_rtk_and_dock(
        rtk_location: Point, dock_location: Point, dock_rotation: int, geo_json: GeoJSONCollection
    ) -> None:
        geo_json["features"].append(
            {
                "type": "Feature",
                "properties": {
                    "title": "RTK Base",
                    "Name": "RTK Base",
                    "description": "RTK Base Station location",
                    "type_name": "station",
                    **RTK_STYLE,
                    **RTK_IMAGE,
                },
                "geometry": {"type": "Point", "coordinates": [rtk_location.y, rtk_location.x]},
            }
        )

        geo_json["features"].append(
            {
                "type": "Feature",
                "properties": {
                    "title": "Dock",
                    "Name": "Dock",
                    "description": "Charging dock location",
                    "type_name": "station",
                    "rotation": dock_rotation,
                    **DOCK_STYLE,
                    **DOCK_IMAGE,
                },
                "geometry": {"type": "Point", "coordinates": [dock_location.y, dock_location.x]},
            }
        )

    @staticmethod
    def _build_area_name_lookup(area_names: list[AreaHashNameList]) -> dict[int, str]:
        """Build a hash lookup table for area names.

        Args:
            area_names: List of AreaHashNameList objects

        Returns:
            Dictionary mapping hash to area name

        """
        return {item.hash: item.name for item in area_names}

    @staticmethod
    def _process_map_objects(
        hash_list: HashList,
        rtk_location: Point,
        area_names: dict[int, str],
        geo_json: GeoJSONCollection,
        yaw: float = 0.0,
    ) -> int:
        """Process all map objects and add them to GeoJSON.

        ``type_mapping`` is the dispatch table from logical map object names to
        their corresponding ``HashList`` buckets. The keys are informational;
        geometry and styling are chosen later from each frame's ``type`` field.
        Adding a bucket here enables GeoJSON output for that ``PathType``, while
        omitting one silently drops that object type from the generated output.

        Args:
            hash_list: HashList object containing map data
            rtk_location: Tuple of (longitude, latitude) for rtk position
            area_names: Dictionary mapping hash to area name
            geo_json: GeoJSON collection to add features to

        Returns:
            Total number of frames processed

        """
        total_frames = 0

        type_mapping: dict[str, dict[int, FrameList]] = {
            "area": hash_list.area,
            "path": hash_list.path,
            "obstacle": hash_list.obstacle,
            "dump": hash_list.dump,
            "corridor_line": hash_list.corridor_line,
            "corridor_point": hash_list.corridor_point,
            "virtual_wall": hash_list.virtual_wall,
            "visual_safety_zone": hash_list.visual_safety_zone,
            "visual_obstacle_zone": hash_list.visual_obstacle_zone,
        }

        for type_name, map_objects in type_mapping.items():
            # Sort by hash so the per-type index is stable across runs.
            # That keeps fallback names like "Virtual Wall 1"
            # from flipping between invocations.
            index = 0
            for hash_key, frame_list in sorted(map_objects.items()):
                if not GeojsonGenerator._validate_frame_list(frame_list, hash_key, area_names):
                    continue

                index += 1
                local_coords = GeojsonGenerator._collect_frame_coordinates(frame_list)
                total_frames += len(frame_list.data)

                lonlat_coords = GeojsonGenerator._convert_to_lonlat_coords(local_coords, rtk_location, yaw=yaw)
                is_polygon = frame_list.data[0].type in POLYGON_TYPE_IDS
                length, area = GeojsonGenerator.map_object_stats(local_coords, closed=is_polygon)

                feature = GeojsonGenerator._create_feature(
                    hash_key,
                    frame_list,
                    type_name,
                    lonlat_coords,
                    length,
                    area,
                    index=index,
                    area_names=area_names,
                )
                if feature:
                    geo_json["features"].append(feature)

        return total_frames

    @staticmethod
    def _process_mow_map_objects(
        hash_list: HashList, rtk_location: Point, geo_json: GeoJSONCollection, yaw: float = 0.0
    ) -> int:
        """Process all mow path objects and add them to GeoJSON.

        Each transaction_id in current_mow_path represents a separate mowing path
        consisting of multiple frames. A feature is generated only when all
        frames for that transaction_id have been received.

        Key findings:
        - path_type=2 = border/edge paths, path_type=0 = main mow stripes
        - Order is zone 1 first (border then mow paths), then zone 2 (border then mow paths) — matching the zone order we passed in one_hashs
        - total_paths=125 but only valid_path_num=2 per frame — the device sends a subset of paths per frame, across 5 frames total
        """
        total_frames = 0

        for frames_by_index in hash_list.current_mow_path.values():
            if not frames_by_index:
                continue

            # Use any frame to determine total_frame and other metadata
            any_mow_path = next(iter(frames_by_index.values()))
            total_frame = any_mow_path.total_frame

            if total_frame == 0:
                continue

            # Only generate features when we have all frames for this transaction
            if len(frames_by_index) != total_frame:
                continue

            ordered_mow_paths = [frames_by_index[i] for i in sorted(frames_by_index.keys())]
            total_frames += 1

            # Group coordinates by path_type so each type becomes a separate feature.
            # path_type=0: main mow stripes (弓 arch), path_type=2: border passes (回 circular).
            coords_by_path_type: dict[int, list[CommDataCouple]] = {}
            for mow_frame in ordered_mow_paths:
                for packet in mow_frame.path_packets:
                    coords_by_path_type.setdefault(packet.path_type, []).extend(packet.data_couple)

            for path_type, local_coords in coords_by_path_type.items():
                lonlat_coords = GeojsonGenerator._convert_to_lonlat_coords(local_coords, rtk_location, yaw=yaw)
                length, area = GeojsonGenerator.map_object_stats(local_coords)

                feature = GeojsonGenerator._create_mow_path_feature(
                    any_mow_path, path_type, lonlat_coords, length, area
                )
                if feature:
                    geo_json["features"].append(feature)

        return total_frames

    @staticmethod
    def _svg_bounding_box(svg: SvgMessage, _yaw: float) -> list[CommDataCouple]:
        """Return the four corners of an SVG tile's rotated bounding box in device-local ENU metres.

        The box is centred at (x_move, y_move), has physical dimensions
        (base_width_m × scale, base_height_m × scale), and is rotated by
        ``svg.svg_message.rotate`` within the device frame.  The map yaw is
        NOT applied here — ``_convert_to_lonlat_coords`` handles that.
        """
        msg = svg.svg_message
        scale = msg.scale if msg.scale > 0 else 1.0
        hw = msg.base_width_m * scale / 2
        hh = msg.base_height_m * scale / 2
        r = msg.rotate
        cos_r = math.cos(r)
        sin_r = math.sin(r)

        # Unrotated corners (CCW from bottom-left)
        raw = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
        return [
            CommDataCouple(
                x=cx * cos_r - cy * sin_r + msg.x_move,
                y=cx * sin_r + cy * cos_r + msg.y_move,
            )
            for cx, cy in raw
        ]

    @staticmethod
    def _process_svg_map_objects(
        hash_list: HashList, rtk_location: Point, geo_json: GeoJSONCollection, yaw: float = 0.0
    ) -> None:
        """Convert SVG tile overlays to GeoJSON Polygon features.

        Each SVG is represented as its rotated bounding box.  The style
        reflects whether the tile is currently enabled or hidden:

        - ``hide_svg=False`` → solid outline + light fill (enabled)
        - ``hide_svg=True``  → dashed outline, no fill (disabled)
        """
        for hash_key, frame_list in hash_list.svg.items():
            # Use the last frame; there is typically only one.
            svg_frame: SvgMessage | None = None
            for frame in frame_list.data:
                if isinstance(frame, SvgMessage):
                    svg_frame = frame

            if svg_frame is None:
                continue

            corners = GeojsonGenerator._svg_bounding_box(svg_frame, yaw)
            lonlat_coords = GeojsonGenerator._convert_to_lonlat_coords(corners, rtk_location, yaw=yaw)
            # Close the polygon ring
            if lonlat_coords and lonlat_coords[0] != lonlat_coords[-1]:
                lonlat_coords.append(lonlat_coords[0])

            style = SVG_DISABLED_STYLE if svg_frame.svg_message.hide_svg else SVG_ENABLED_STYLE
            properties: dict[str, Any] = {
                "hash": hash_key,
                "type_name": "svg",
                "type_id": TYPE_SVG,
                "title": svg_frame.svg_message.svg_file_name or f"SVG {hash_key}",
                "Name": svg_frame.svg_message.svg_file_name or f"SVG {hash_key}",
                "description": "SVG map tile overlay",
                "parent_hash_a": svg_frame.paternal_hash_a,
                "hide_svg": svg_frame.svg_message.hide_svg,
                "scale": svg_frame.svg_message.scale,
                "rotate": svg_frame.svg_message.rotate,
                **style,
            }
            geo_json["features"].append(
                {
                    "type": "Feature",
                    "properties": properties,
                    "geometry": {"type": "Polygon", "coordinates": [lonlat_coords]},
                }
            )

    @staticmethod
    def _validate_frame_list(frame_list: FrameList, hash_key: int, area_names: dict[int, str] | None = None) -> bool:
        """Validate that frame list has complete frame data.

        Args:
            frame_list: FrameList object to validate
            hash_key: Hash key for the area
            area_names: Dictionary mapping hash to area name

        Returns:
            True if valid, False otherwise

        """
        if len(frame_list.data) != frame_list.total_frame:
            area_name = area_names.get(hash_key, "Unknown") if area_names else "Unknown"
            logger.debug(f"Error: full coord data not available for area: '{area_name}' - '{hash_key}'")
            return False
        return True

    @staticmethod
    def _collect_frame_coordinates(frame_list: FrameList) -> list[CommDataCouple]:
        """Collect coordinates from all frames in a FrameList.

        Args:
            frame_list: FrameList containing frame data

        Returns:
            List of coordinate dictionaries with 'x' and 'y' keys

        """
        local_coords: list[CommDataCouple] = []
        for frame in frame_list.data:
            if isinstance(frame, NavGetCommData):
                local_coords.extend(frame.data_couple)
            # TODO svg message needs different transform
            # elif isinstance(frame, SvgMessage):
            #     local_coords.extend(frame.)
        return local_coords

    @staticmethod
    def _convert_to_lonlat_coords(
        local_coords: list[CommDataCouple],
        rtk_location: Point,
        x_offset: int = 0,
        y_offset: int = 0,
        yaw: float = 0.0,
    ) -> CoordinateList:
        """Convert local x,y coordinates to lon,lat coordinates.

        Args:
            local_coords: List of coordinate dictionaries with 'x' and 'y' keys
            rtk_location: Tuple of (longitude, latitude) for rtk position
            yaw: RTK heading in radians (rotates device frame to geographic ENU).

        Returns:
            List of [longitude, latitude] coordinate pairs

        """
        lonlat_coords: CoordinateList = [
            list(GeojsonGenerator.lon_lat_delta(rtk_location, xy.x + x_offset, xy.y + y_offset, yaw))
            for xy in local_coords
        ]
        lonlat_coords.reverse()  # GeoJSON polygons go clockwise
        return lonlat_coords

    @staticmethod
    def _create_feature(  # noqa: PLR0917
        hash_key: int,
        frame_list: FrameList,
        type_name: str,
        lonlat_coords: CoordinateList,
        length: float,
        area: float,
        index: int = 1,
        area_names: dict[int, str] | None = None,
    ) -> GeoJSONFeature | None:
        """Create a GeoJSON feature from frame list data.

        Args:
            hash_key: Hash identifier for the feature
            frame_list: FrameList containing frame data
            type_name: Type name of the map object
            lonlat_coords: List of [longitude, latitude] coordinate pairs
            length: Calculated length of the feature
            area: Calculated area of the feature
            index: 1-based sequence number within *type_name* — used for
                fallback names like "Virtual Wall 2" when the device has
                not stored a user label for this type.
            area_names: hash → name lookup built from ``HashList.computed_areas``.
                Used to name area features and to qualify obstacles with
                their parent zone.

        Returns:
            GeoJSON feature dictionary or None if invalid

        """
        first_frame = frame_list.data[0]
        type_id = first_frame.type
        user_label = ""
        if isinstance(first_frame, NavGetCommData):
            user_label = first_frame.name_time.name

        object_name = GeojsonGenerator._build_feature_name(
            type_name=type_name,
            hash_key=hash_key,
            index=index,
            user_label=user_label,
            area_names=area_names or {},
        )
        description = GeojsonGenerator._build_feature_description(
            type_name=type_name,
            first_frame=first_frame,
            area_names=area_names or {},
        )

        properties = GeojsonGenerator._create_feature_properties(
            hash_key,
            type_id,
            type_name,
            first_frame,
            length,
            area,
            object_name,
            description,
        )
        geometry = GeojsonGenerator._create_feature_geometry(type_id, lonlat_coords, properties)

        if geometry is None:
            return None

        return {"type": "Feature", "properties": properties, "geometry": geometry}

    # Human-readable title template per PathType.
    # ``{n}`` is the 1-based index within the type.
    # It is used when the device has no user label for this hash.
    _NAME_TEMPLATES: ClassVar[dict[str, str]] = {
        "area": "Area {n}",
        "path": "Path {n}",
        "obstacle": "Obstacle {n}",
        "dump": "Dump zone {n}",
        "corridor_line": "Corridor {n}",
        "corridor_point": "Corridor waypoint {n}",
        "virtual_wall": "Virtual wall {n}",
        "visual_safety_zone": "Safety zone {n}",
        "visual_obstacle_zone": "Obstacle zone {n}",
    }

    # Short description per PathType.
    # For obstacles, append " in <area>"
    # when a parent hash is known.
    _DESCRIPTION_TEMPLATES: ClassVar[dict[str, str]] = {
        "area": "Mowing zone",
        "path": "Planned path",
        "obstacle": "Obstacle",
        "dump": "Clippings dump zone",
        "corridor_line": "Corridor line between zones (MN231)",
        "corridor_point": "Corridor waypoint between zones (MN231)",
        "virtual_wall": "User-drawn virtual fence",
        "visual_safety_zone": "Vision-detected safety zone",
        "visual_obstacle_zone": "Vision-detected obstacle zone",
    }

    @staticmethod
    def _build_feature_name(
        *,
        type_name: str,
        hash_key: int,
        index: int,
        user_label: str,
        area_names: dict[int, str],
    ) -> str:
        """Return a non-empty display name for a feature.

        Priority: user label from ``name_time`` → area-name lookup (covers
        areas whose name is held in ``HashList.area_name`` rather than on the
        frame itself) → synthesized "Type N" fallback.
        """
        if user_label:
            return user_label
        if type_name == "area":
            looked_up = area_names.get(hash_key)
            if looked_up:
                return looked_up
        template = GeojsonGenerator._NAME_TEMPLATES.get(type_name, "{type} {n}")
        return template.format(n=index, type=type_name)

    @staticmethod
    def _build_feature_description(
        *,
        type_name: str,
        first_frame: Any,
        area_names: dict[int, str],
    ) -> str:
        """Return a short human-readable description for a feature.

        For obstacles the parent area (via ``paternal_hash_a`` / ``_b``) is
        appended when it maps to a known area name — this matches how the
        APK tags obstacles "Obstacle in Front Lawn".
        """
        base = GeojsonGenerator._DESCRIPTION_TEMPLATES.get(type_name, type_name.replace("_", " "))
        if type_name == "obstacle":
            parent_hash = getattr(first_frame, "paternal_hash_a", 0) or getattr(first_frame, "paternal_hash_b", 0)
            parent_name = area_names.get(parent_hash) if parent_hash else None
            if parent_name:
                return f"{base} in {parent_name}"
        return base

    @staticmethod
    def _create_mow_path_feature(
        path_packet_list: MowPath, path_type: int, lonlat_coords: CoordinateList, length: float, _area: float
    ) -> GeoJSONFeature | None:
        """Create a GeoJSON feature for a mow path, styled by path_type.

        path_type=0 produces main mow stripes (弓 arch pattern).
        path_type=2 produces border/perimeter passes (回 circular pattern).
        """
        if len(lonlat_coords) < 2:
            return None

        style = BORDER_PASS_STYLE if path_type == 2 else MOW_STRIPE_STYLE
        type_label = "border_pass" if path_type == 2 else "mow_path"

        properties: dict[str, Any] = {
            "transaction_id": path_packet_list.transaction_id,
            "type_name": type_label,
            "path_type": path_type,
            "total_path_num": path_packet_list.total_path_num,
            "length": length,
            "area": path_packet_list.area,
            "time": path_packet_list.time,
            **style,
        }
        return {
            "type": "Feature",
            "properties": properties,
            "geometry": {"type": "LineString", "coordinates": lonlat_coords},
        }

    @staticmethod
    def _create_feature_properties(  # noqa: PLR0917
        hash_key: int,
        type_id: int,
        type_name: str,
        first_frame: Any,
        length: float,
        area: float,
        object_name: str = "",
        description: str = "",
    ) -> dict[str, Any]:
        """Create properties dictionary for GeoJSON feature.

        Args:
            hash_key: Hash identifier
            type_id: Type ID of the feature
            type_name: Type name of the feature
            first_frame: First frame from the FrameList
            length: Calculated length
            area: Calculated area
            object_name: Display name (from device or synthesized)
            description: Human-readable description

        Returns:
            Properties dictionary

        """
        return {
            "hash": hash_key,
            "title": object_name,
            "Name": object_name,
            "description": description,
            "type_id": type_id,
            "type_name": type_name,
            "parent_hash_a": first_frame.paternal_hash_a,
            "parent_hash_b": first_frame.paternal_hash_b,
            "length": length,
            "area": area,
        }

    @staticmethod
    def _create_feature_geometry(
        type_id: int, lonlat_coords: CoordinateList, properties: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Create geometry dictionary for GeoJSON feature based on type.

        Args:
            type_id: Type ID determining geometry type
            lonlat_coords: List of [longitude, latitude] coordinate pairs
            properties: Properties dictionary to modify with style information

        Returns:
            Geometry dictionary or None if invalid type

        """
        if type_id == TYPE_MOWING_ZONE:
            properties.update(AREA_STYLE)
            return {"type": "Polygon", "coordinates": [lonlat_coords]}
        if type_id == TYPE_OBSTACLE:
            properties.update(OBSTACLE_STYLE)
            return {"type": "Polygon", "coordinates": [lonlat_coords]}
        if type_id == TYPE_PATH and len(lonlat_coords) > 1:
            properties.update(PATH_STYLE)
            return {"type": "LineString", "coordinates": lonlat_coords}
        if type_id == TYPE_DUMP:
            if not lonlat_coords:
                return None
            properties.update(DUMP_STYLE)
            return {"type": "Point", "coordinates": lonlat_coords[0]}
        if type_id == TYPE_CORRIDOR_LINE and len(lonlat_coords) > 1:
            properties.update(CORRIDOR_LINE_STYLE)
            return {"type": "LineString", "coordinates": lonlat_coords}
        if type_id == TYPE_CORRIDOR_POINT:
            # Corridor waypoints are separate markers in the APK.
            # Emit a MultiPoint so each waypoint renders at its own location.
            if not lonlat_coords:
                return None
            properties.update(CORRIDOR_POINT_STYLE)
            return {"type": "MultiPoint", "coordinates": lonlat_coords}
        if type_id == TYPE_VIRTUAL_WALL and len(lonlat_coords) > 1:
            properties.update(VIRTUAL_WALL_STYLE)
            return {"type": "LineString", "coordinates": lonlat_coords}
        if type_id == TYPE_VISUAL_SAFETY_ZONE:
            properties.update(VISUAL_SAFETY_ZONE_STYLE)
            return {"type": "Polygon", "coordinates": [lonlat_coords]}
        if type_id == TYPE_VISUAL_OBSTACLE_ZONE:
            properties.update(VISUAL_OBSTACLE_ZONE_STYLE)
            return {"type": "Polygon", "coordinates": [lonlat_coords]}
        return None  # Unknown type — drop.

    @staticmethod
    def _save_geojson(geoJSON: GeoJSONCollection) -> None:
        """Save GeoJSON data to file.

        Args:
            geoJSON: GeoJSON collection to save

        """
        with Path("areas.json").open("w") as json_file:
            json.dump(geoJSON, json_file, indent=2)

    @staticmethod
    def lon_lat_delta(rtk: Point, x: float, y: float, yaw: float = 0.0) -> Coordinate:
        """Convert device-local ENU offset (metres) to lon/lat.

        Device coordinates are in the RTK's local frame, which is rotated by
        *yaw* radians from geographic ENU.  Applying the yaw rotation first
        converts them to geographic East/North before the flat-earth projection.

        Args:
            rtk: Shapely Point(latitude_deg, longitude_deg) for the RTK origin.
            x: X offset in metres (device local frame).
            y: Y offset in metres (device local frame).
            yaw: RTK heading in radians (from buffer index 13).  0 = device X
                 aligns with geographic East.

        Returns:
            Tuple of (new_longitude, new_latitude).

        """
        # Rotate device-local (x, y) to geographic (East, North) using the RTK yaw.
        # Matches APK GeoTransformUtil.ENUToLLA yaw rotation (lines 60-61).
        east = math.cos(yaw) * x - math.sin(yaw) * y
        north = math.sin(yaw) * x + math.cos(yaw) * y
        new_lon = rtk.y + (east / (METERS_PER_DEGREE * math.cos(math.radians(rtk.x))))
        new_lat = rtk.x + (north / METERS_PER_DEGREE)
        return new_lon, new_lat

    @staticmethod
    def map_object_stats(coords: list[CommDataCouple], closed: bool = False) -> Coordinate:
        """Calculate length and area statistics for map object coordinates.

        Args:
            coords: List of coordinate dictionaries with 'x' and 'y' keys
            closed: Treat *coords* as a closed ring even when the device did not
                repeat the first point (Polygon-type map objects).  The implicit
                closing segment is then included in the perimeter and the
                enclosed area is computed.

        Returns:
            Tuple of (length, area) in meters and square meters

        """
        # Point Object
        if len(coords) < 2:
            return 0.0, 0.0

        def distance(p1: CommDataCouple, p2: CommDataCouple) -> float:
            """Calculate Euclidean distance between two points."""
            return math.sqrt((p2.x - p1.x) ** 2 + (p2.y - p1.y) ** 2)

        length = sum(distance(coords[i], coords[i + 1]) for i in range(len(coords) - 1))

        ring = coords
        if coords[0] != coords[-1]:
            # Open line — only a closed ring (explicit or declared) has an area.
            if not closed:
                return length, 0.0
            length += distance(coords[-1], coords[0])
            ring = [*coords, coords[0]]

        # Closed Polygon - Calculate area using shoelace formula
        area = 0.5 * abs(sum(ring[i].x * ring[i + 1].y - ring[i + 1].x * ring[i].y for i in range(len(ring) - 1)))

        return length, area

    @staticmethod
    def is_point_in_polygon(x: float, y: float, poly: list[list[float]]) -> bool:
        """Test if a point is inside a polygon using ray casting algorithm.

        Args:
            x: X coordinate of the point
            y: Y coordinate of the point
            poly: Polygon as list of [x, y] coordinate pairs

        Returns:
            True if point is inside polygon, False otherwise

        """
        return (
            sum(
                (y > poly[i][1]) != (y > poly[(i + 1) % len(poly)][1])
                and (
                    x
                    < (poly[(i + 1) % len(poly)][0] - poly[i][0])
                    * (y - poly[i][1])
                    / (poly[(i + 1) % len(poly)][1] - poly[i][1])
                    + poly[i][0]
                )
                for i in range(len(poly))
            )
            % 2
            == 1
        )


# ---------------------------------------------------------------------------
# Applying generated GeoJSON onto a HashList
#
# These were methods on HashList, which meant the model had to import this module
# — and this module imports the model, so the import had to be made inside each
# method body to dodge the cycle.  As functions here the dependency runs one way:
# generate_geojson -> hash_list.
# ---------------------------------------------------------------------------


def apply_area_geojson(hash_list: HashList, rtk: LocationPoint, dock: Dock) -> None:
    """Rebuild ``hash_list.generated_geojson`` from the cached frames."""
    coordinator_converter = CoordinateConverter(rtk.latitude, rtk.longitude)
    rtk_real_loc = coordinator_converter.enu_to_lla(0, 0)

    dock_location = coordinator_converter.enu_to_lla(dock.latitude, dock.longitude)
    dock_rotation = coordinator_converter.get_transform_yaw_with_yaw(dock.rotation) + 180

    hash_list.generated_geojson = GeojsonGenerator.generate_geojson(
        hash_list,
        Point(rtk_real_loc.latitude, rtk_real_loc.longitude),
        Point(dock_location.latitude, dock_location.longitude),
        int(dock_rotation),
        yaw=rtk.yaw,
    )
    hash_list.record_geojson_state(rtk.yaw)


def texture_map_corners(meta: TextureMapMeta, rtk: LocationPoint) -> list[list[float]]:
    """Place a texture map: its [lon, lat] corners clockwise from the top left, empty while the RTK is unset.

    Goes through ``lon_lat_delta``, so the image lines up with the map GeoJSON.
    """
    if rtk.latitude == 0.0:
        return []
    origin = CoordinateConverter(rtk.latitude, rtk.longitude).enu_to_lla(0, 0)
    origin_point = Point(origin.latitude, origin.longitude)
    return [list(GeojsonGenerator.lon_lat_delta(origin_point, x, y, rtk.yaw)) for x, y in meta.corners]


def apply_mowing_geojson(hash_list: HashList, rtk: LocationPoint) -> Any:
    """Rebuild ``hash_list.generated_mow_path_geojson`` from the cached mow-path frames."""
    coordinator_converter = CoordinateConverter(rtk.latitude, rtk.longitude)
    rtk_real_loc = coordinator_converter.enu_to_lla(0, 0)

    hash_list.generated_mow_path_geojson = GeojsonGenerator.generate_mow_path_geojson(
        hash_list,
        Point(rtk_real_loc.latitude, rtk_real_loc.longitude),
        yaw=rtk.yaw,
    )
    return hash_list.generated_mow_path_geojson


def apply_mow_progress_geojson(  # noqa: PLR0917
    hash_list: HashList,
    rtk: LocationPoint,
    now_index: int,
    ub_path_hash: int,
    path_pos_x: int,
    path_pos_y: int,
) -> None:
    """Slice ``current_mow_path`` to *now_index* and store as progress GeoJSON.

    No-op when RTK isn't fixed (``latitude == 0``), ``now_index`` is negative, or no
    mow path is cached.  ``path_pos_x``/``path_pos_y`` are device-side integers
    scaled by 1e4.
    """
    # "Unset" RTK is the exact-0.0 default (radians).  Compare to 0.0, NOT round(lat, 0):
    # rounding to 0 decimals collapses everything within ~0.5 rad (~28°) of the equator to
    # 0 and would skip real fixes.
    if rtk.latitude == 0.0 or now_index < 0 or not hash_list.current_mow_path:
        return

    raw_x = path_pos_x / 10000.0
    raw_y = path_pos_y / 10000.0
    path_pos = (raw_x, raw_y) if (raw_x != 0.0 or raw_y != 0.0) else None

    conv = CoordinateConverter(rtk.latitude, rtk.longitude)
    rtk_ll = conv.enu_to_lla(0, 0)
    hash_list.generated_mow_progress_geojson = GeojsonGenerator.generate_mow_progress_geojson(
        hash_list,
        now_index,
        Point(rtk_ll.latitude, rtk_ll.longitude),
        ub_path_hash=ub_path_hash,
        path_pos=path_pos,
        yaw=rtk.yaw,
    )


def apply_device_mow_progress_geojson(device: "MowerDevice") -> None:
    """Rebuild mow progress from *device*'s latest report while a job is in progress.

    Paused and returning count as in progress: the mower keeps its place in the
    route, and the cover path often lands after it has already stopped moving.
    """
    if device.report_data.dev.sys_status not in MOWING_ACTIVE_MODES:
        return
    work = device.report_data.work
    apply_mow_progress_geojson(
        device.map,
        device.location.RTK,
        work.now_index,
        work.ub_path_hash,
        work.path_pos_x,
        work.path_pos_y,
    )


def apply_dynamics_line_geojson(hash_list: HashList, rtk: LocationPoint) -> None:
    """Convert ``dynamics_line`` to a WGS-84 LineString GeoJSON.

    Clears the GeoJSON when fewer than two points remain; no-op when RTK isn't fixed.
    """
    if len(hash_list.dynamics_line) < 2:
        hash_list.generated_dynamics_line_geojson = {}
        return
    if rtk.latitude == 0.0:
        return

    conv = CoordinateConverter(rtk.latitude, rtk.longitude)
    rtk_ll = conv.enu_to_lla(0, 0)
    hash_list.generated_dynamics_line_geojson = GeojsonGenerator.generate_dynamics_line_geojson(
        hash_list.dynamics_line,
        Point(rtk_ll.latitude, rtk_ll.longitude),
        yaw=rtk.yaw,
    )
