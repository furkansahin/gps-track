"""Lap detection from GPS data."""

from datetime import datetime, timedelta

from shapely.geometry import LineString, Point

from .geo import bearing, destination_point, haversine
from .model import GPSPoint, Lap

# Minimum time between valid crossings to avoid double-counting from GPS jitter
MIN_LAP_SECONDS = 15.0

# Width of the virtual start/finish line (meters on each side of center)
FINISH_LINE_HALF_WIDTH = 25.0

# For auto-detect: distance threshold to consider "near start" (meters)
AUTO_DETECT_PROXIMITY = 30.0


def _build_finish_line(
    lat: float, lon: float, heading_deg: float
) -> LineString:
    """Build a short line segment perpendicular to the track at the given point."""
    perp_left = (heading_deg + 90) % 360
    perp_right = (heading_deg - 90) % 360

    p1 = destination_point(lat, lon, perp_left, FINISH_LINE_HALF_WIDTH)
    p2 = destination_point(lat, lon, perp_right, FINISH_LINE_HALF_WIDTH)

    # Shapely uses (x=lon, y=lat)
    return LineString([(p1[1], p1[0]), (p2[1], p2[0])])


def _estimate_heading(points: list[GPSPoint], near_lat: float, near_lon: float) -> float:
    """Estimate track heading near a given coordinate."""
    # Find the closest point
    min_dist = float("inf")
    closest_idx = 0
    for i, p in enumerate(points):
        d = haversine(p.latitude, p.longitude, near_lat, near_lon)
        if d < min_dist:
            min_dist = d
            closest_idx = i

    # Use a few points around it to get a stable heading
    start = max(0, closest_idx - 3)
    end = min(len(points) - 1, closest_idx + 3)
    if start == end:
        return 0.0

    return bearing(
        points[start].latitude, points[start].longitude,
        points[end].latitude, points[end].longitude,
    )


def _find_crossings(
    points: list[GPSPoint], finish_line: LineString
) -> list[datetime]:
    """Find timestamps where the GPS track crosses the finish line."""
    crossings = []

    for i in range(len(points) - 1):
        p1 = points[i]
        p2 = points[i + 1]

        segment = LineString([
            (p1.longitude, p1.latitude),
            (p2.longitude, p2.latitude),
        ])

        if segment.intersects(finish_line):
            # Interpolate exact crossing time
            intersection = segment.intersection(finish_line)
            if intersection.is_empty:
                continue

            # Get the intersection point (take centroid if multi-point)
            if intersection.geom_type == "Point":
                ix = intersection
            else:
                ix = intersection.centroid

            # Fraction along the segment
            seg_length = segment.length
            if seg_length > 0:
                dist_to_cross = Point(p1.longitude, p1.latitude).distance(ix)
                frac = dist_to_cross / seg_length
            else:
                frac = 0.0

            dt = p2.timestamp - p1.timestamp
            cross_time = p1.timestamp + dt * frac
            crossings.append(cross_time)

    # Filter out crossings that are too close together
    filtered = []
    for ct in crossings:
        if not filtered or (ct - filtered[-1]).total_seconds() >= MIN_LAP_SECONDS:
            filtered.append(ct)

    return filtered


def _snap_to_track(
    points: list[GPSPoint], lat: float, lon: float
) -> tuple[float, float]:
    """Snap a coordinate to the closest point on the GPS track."""
    min_dist = float("inf")
    closest = (lat, lon)
    for p in points:
        d = haversine(p.latitude, p.longitude, lat, lon)
        if d < min_dist:
            min_dist = d
            closest = (p.latitude, p.longitude)
    return closest


def detect_laps(
    points: list[GPSPoint],
    start_lat: float,
    start_lon: float,
) -> list[Lap]:
    """Detect laps given a user-specified start/finish coordinate."""
    if len(points) < 10:
        return []

    # Snap the finish line to the nearest point on the actual GPS track
    # so that small coordinate offsets don't cause the line to miss
    snapped_lat, snapped_lon = _snap_to_track(points, start_lat, start_lon)

    heading = _estimate_heading(points, snapped_lat, snapped_lon)
    finish_line = _build_finish_line(snapped_lat, snapped_lon, heading)
    crossings = _find_crossings(points, finish_line)

    if len(crossings) < 2:
        return []

    laps = []
    for i in range(len(crossings) - 1):
        start_time = crossings[i]
        end_time = crossings[i + 1]

        # Collect points within this lap
        lap_points = [
            p for p in points
            if start_time <= p.timestamp <= end_time
        ]

        laps.append(Lap(
            number=i + 1,
            start_time=start_time,
            end_time=end_time,
            points=lap_points,
        ))

    return laps


def auto_detect_laps(points: list[GPSPoint]) -> list[Lap]:
    """Automatically detect laps by finding where the track revisits its starting area.

    Uses the first few points as a reference and detects when the track
    comes back close to the start.
    """
    if len(points) < 50:
        return []

    # Use the average of the first few points as the reference start location
    n_ref = min(10, len(points))
    ref_lat = sum(p.latitude for p in points[:n_ref]) / n_ref
    ref_lon = sum(p.longitude for p in points[:n_ref]) / n_ref

    # Compute distances from the reference point
    distances = [
        haversine(p.latitude, p.longitude, ref_lat, ref_lon)
        for p in points
    ]

    # Find crossing events: transitions from "far" to "near" the start
    # We look for points where distance drops below threshold after being above it
    crossings_indices = []
    was_far = False
    min_dist_idx = -1
    min_dist_val = float("inf")

    for i, d in enumerate(distances):
        if d > AUTO_DETECT_PROXIMITY * 2:
            # We're far from start
            if not was_far and min_dist_idx >= 0:
                # We just left the start area — record the closest approach
                crossings_indices.append(min_dist_idx)
            was_far = True
            min_dist_val = float("inf")
            min_dist_idx = -1
        elif d < AUTO_DETECT_PROXIMITY and was_far:
            # We've returned near the start
            if d < min_dist_val:
                min_dist_val = d
                min_dist_idx = i
        elif d < AUTO_DETECT_PROXIMITY and not was_far and min_dist_idx < 0:
            # Still near start at the very beginning
            if d < min_dist_val:
                min_dist_val = d
                min_dist_idx = i

    # Capture the last approach if we ended near the start
    if min_dist_idx >= 0 and (not crossings_indices or min_dist_idx != crossings_indices[-1]):
        crossings_indices.append(min_dist_idx)

    if len(crossings_indices) < 2:
        # Fall back: try using the estimated heading to build a finish line
        heading = _estimate_heading(points, ref_lat, ref_lon)
        finish_line = _build_finish_line(ref_lat, ref_lon, heading)
        crossing_times = _find_crossings(points, finish_line)

        if len(crossing_times) < 2:
            return []

        laps = []
        for i in range(len(crossing_times) - 1):
            start_time = crossing_times[i]
            end_time = crossing_times[i + 1]
            lap_points = [p for p in points if start_time <= p.timestamp <= end_time]
            laps.append(Lap(number=i + 1, start_time=start_time, end_time=end_time, points=lap_points))
        return laps

    # Build laps from crossing indices
    laps = []
    for i in range(len(crossings_indices) - 1):
        idx_start = crossings_indices[i]
        idx_end = crossings_indices[i + 1]
        lap_points = points[idx_start : idx_end + 1]

        duration = points[idx_end].timestamp - points[idx_start].timestamp
        if duration.total_seconds() < MIN_LAP_SECONDS:
            continue

        laps.append(Lap(
            number=len(laps) + 1,
            start_time=points[idx_start].timestamp,
            end_time=points[idx_end].timestamp,
            points=lap_points,
        ))

    return laps


def detect_laps_by_track_distance(
    points: list[GPSPoint],
    track_coords: list[tuple[float, float]],
    start_distance: float | None = None,
) -> list[Lap]:
    """Detect laps using distance-along-track.

    Projects GPS points onto the reference track and detects when the car
    wraps around past the start/finish distance. Much more robust with
    noisy GPS data than line-crossing methods.

    Args:
        points: GPS points (already map-matched to the track).
        track_coords: Reference track coordinates.
        start_distance: Distance along track for start/finish line (meters).
                       If None, uses 0 (track start point).
    """
    from .track_match import compute_track_distances, get_track_length

    if len(points) < 20:
        return []

    track_length = get_track_length(track_coords)
    distances = compute_track_distances(points, track_coords)

    if start_distance is None:
        start_distance = 0.0

    # Normalize distances relative to start/finish
    normalized = [(d - start_distance) % track_length for d in distances]

    # Detect lap completions: look for wraps where distance jumps from
    # near track_length back to near 0 (i.e., a large negative delta)
    crossings = []  # indices where the car crosses start/finish

    for i in range(1, len(normalized)):
        d_prev = normalized[i - 1]
        d_curr = normalized[i]

        # A lap completion: the car was near the end of track and is now near the start
        delta = d_curr - d_prev
        if delta < -(track_length * 0.5):
            # Interpolate exact crossing time
            dist_before = track_length - d_prev
            dist_after = d_curr
            total_dist = dist_before + dist_after

            if total_dist > 0:
                frac = dist_before / total_dist
            else:
                frac = 0.5

            dt = points[i].timestamp - points[i - 1].timestamp
            cross_time = points[i - 1].timestamp + dt * frac
            crossings.append((i, cross_time))

    # Filter crossings too close together
    filtered_crossings = []
    for idx, ct in crossings:
        if not filtered_crossings or (ct - filtered_crossings[-1][1]).total_seconds() >= MIN_LAP_SECONDS:
            filtered_crossings.append((idx, ct))

    if len(filtered_crossings) < 2:
        return []

    laps = []
    for j in range(len(filtered_crossings) - 1):
        idx_start, start_time = filtered_crossings[j]
        idx_end, end_time = filtered_crossings[j + 1]

        lap_points = [
            p for p in points
            if start_time <= p.timestamp <= end_time
        ]

        duration = end_time - start_time
        if duration.total_seconds() < MIN_LAP_SECONDS:
            continue

        laps.append(Lap(
            number=len(laps) + 1,
            start_time=start_time,
            end_time=end_time,
            points=lap_points,
        ))

    return laps
