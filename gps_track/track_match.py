"""Map-match noisy GPS points to a known track layout."""

import json
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, Point

from .geo import haversine
from .model import GPSPoint

# Approximate meters per degree at mid-latitudes (for coordinate scaling)
_M_PER_DEG_LAT = 111_320.0
_M_PER_DEG_LON_52 = 68_600.0  # at ~52° latitude (Zandvoort)

# Maximum realistic car speed for constraining sequential projection (m/s)
_MAX_CAR_SPEED = 100.0  # ~360 km/h

# Max time gap before resetting the sequential constraint (seconds)
_MAX_GAP = 5.0


def load_track(path: str | Path) -> list[tuple[float, float]]:
    """Load a track layout from a JSON file (list of [lat, lon] pairs)."""
    with open(path) as f:
        return [tuple(p) for p in json.load(f)]


def _track_linestring(track_coords: list[tuple[float, float]]) -> LineString:
    """Build a Shapely LineString from track coordinates.

    Uses scaled coordinates (approximate meters) for accurate projection.
    """
    scaled = [
        (lon * _M_PER_DEG_LON_52, lat * _M_PER_DEG_LAT)
        for lat, lon in track_coords
    ]
    return LineString(scaled)


def _to_scaled(lat: float, lon: float) -> tuple[float, float]:
    return (lon * _M_PER_DEG_LON_52, lat * _M_PER_DEG_LAT)


def _from_scaled(x: float, y: float) -> tuple[float, float]:
    return (y / _M_PER_DEG_LAT, x / _M_PER_DEG_LON_52)


def match_points(
    points: list[GPSPoint],
    track_coords: list[tuple[float, float]],
    max_distance_m: float = 500.0,
) -> list[GPSPoint]:
    """Snap GPS points to the nearest position on the reference track.

    Uses sequential projection: each point is constrained to be within
    a plausible distance from the previous projection, preventing the
    projection from jumping to the wrong side of the track where it
    loops back on itself.

    Points farther than max_distance_m from the track are dropped.
    Returns new GPSPoint objects with corrected lat/lon.
    """
    track_ls = _track_linestring(track_coords)
    track_length = track_ls.length

    matched = []
    prev_track_dist = None  # distance along the track for the previous point
    prev_time = None

    for p in points:
        px, py = _to_scaled(p.latitude, p.longitude)
        gps_point = Point(px, py)

        # Unconstrained projection
        unconstrained_dist = track_ls.project(gps_point)
        nearest = track_ls.interpolate(unconstrained_dist)
        perp_dist = gps_point.distance(nearest)

        if perp_dist > max_distance_m:
            continue

        # Apply sequential constraint
        if prev_track_dist is not None and prev_time is not None:
            dt = (p.timestamp - prev_time).total_seconds()

            if dt <= _MAX_GAP and dt > 0:
                max_travel = _MAX_CAR_SPEED * dt
                # Allow forward movement (with wrapping) plus some backward tolerance
                backward_tolerance = 50.0  # allow 50m backward for GPS jitter

                # Candidate distances: the unconstrained projection and
                # also check if wrapping gives a closer match
                candidates = [unconstrained_dist]
                # If track wraps, also consider shifted version
                if unconstrained_dist < prev_track_dist:
                    candidates.append(unconstrained_dist + track_length)
                else:
                    candidates.append(unconstrained_dist - track_length)

                best_dist = None
                best_cost = float("inf")

                for cand in candidates:
                    delta = cand - prev_track_dist
                    # Forward travel within speed limit or small backward jitter
                    if -backward_tolerance <= delta <= max_travel:
                        # Cost: prefer the candidate closest to expected position
                        cost = abs(delta - p.speed_2d * dt)  # speed-based expectation
                        if cost < best_cost:
                            best_cost = cost
                            best_dist = cand % track_length

                if best_dist is not None:
                    track_dist = best_dist
                else:
                    # No candidate within constraint — use unconstrained
                    track_dist = unconstrained_dist
            else:
                # Time gap too large — reset constraint
                track_dist = unconstrained_dist
        else:
            track_dist = unconstrained_dist

        # Get snapped coordinates from the chosen track distance
        snapped = track_ls.interpolate(track_dist)
        snapped_lat, snapped_lon = _from_scaled(snapped.x, snapped.y)

        matched.append(GPSPoint(
            latitude=snapped_lat,
            longitude=snapped_lon,
            elevation=p.elevation,
            speed_2d=p.speed_2d,
            speed_3d=p.speed_3d,
            timestamp=p.timestamp,
        ))

        prev_track_dist = track_dist
        prev_time = p.timestamp

    return matched


def compute_track_distances(
    points: list[GPSPoint],
    track_coords: list[tuple[float, float]],
) -> list[float]:
    """Compute each point's distance along the track (in meters).

    Uses the same sequential projection as match_points for consistency.
    """
    track_ls = _track_linestring(track_coords)
    track_length = track_ls.length

    distances = []
    prev_dist = None
    prev_time = None

    for p in points:
        px, py = _to_scaled(p.latitude, p.longitude)
        gps_point = Point(px, py)
        unconstrained = track_ls.project(gps_point)

        if prev_dist is not None and prev_time is not None:
            dt = (p.timestamp - prev_time).total_seconds()
            if dt <= _MAX_GAP and dt > 0:
                max_travel = _MAX_CAR_SPEED * dt
                backward_tolerance = 50.0

                candidates = [unconstrained]
                if unconstrained < prev_dist:
                    candidates.append(unconstrained + track_length)
                else:
                    candidates.append(unconstrained - track_length)

                best = None
                best_cost = float("inf")
                for cand in candidates:
                    delta = cand - prev_dist
                    if -backward_tolerance <= delta <= max_travel:
                        cost = abs(delta - p.speed_2d * dt)
                        if cost < best_cost:
                            best_cost = cost
                            best = cand % track_length
                if best is not None:
                    track_dist = best
                else:
                    track_dist = unconstrained
            else:
                track_dist = unconstrained
        else:
            track_dist = unconstrained

        distances.append(track_dist)
        prev_dist = track_dist
        prev_time = p.timestamp

    return distances


def get_track_length(track_coords: list[tuple[float, float]]) -> float:
    """Return the total track length in meters."""
    track_ls = _track_linestring(track_coords)
    return track_ls.length


def get_bundled_track() -> list[tuple[float, float]]:
    """Load the bundled Zandvoort track layout."""
    track_file = Path(__file__).parent / "zandvoort_track.json"
    if not track_file.exists():
        raise FileNotFoundError(
            "No bundled track file found. Run with a track JSON file."
        )
    return load_track(track_file)
