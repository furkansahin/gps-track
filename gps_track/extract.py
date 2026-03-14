"""Extract GPS data from GoPro MP4 files by parsing the GPMF telemetry stream."""

import json
import struct
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .model import GPSPoint

# GPMF type codes
TYPE_CONTAINER = 0x00
TYPE_INT8 = ord("b")
TYPE_UINT8 = ord("B")
TYPE_INT16 = ord("s")
TYPE_UINT16 = ord("S")
TYPE_INT32 = ord("l")
TYPE_UINT32 = ord("L")
TYPE_FLOAT32 = ord("f")
TYPE_FLOAT64 = ord("d")
TYPE_FOURCC = ord("F")
TYPE_UTC = ord("U")
TYPE_ASCII = ord("c")

# struct format characters for numeric types (big-endian)
STRUCT_FORMATS = {
    TYPE_INT8: "b",
    TYPE_UINT8: "B",
    TYPE_INT16: ">h",
    TYPE_UINT16: ">H",
    TYPE_INT32: ">i",
    TYPE_UINT32: ">I",
    TYPE_FLOAT32: ">f",
    TYPE_FLOAT64: ">d",
}


@dataclass
class KLV:
    key: str
    type_byte: int
    struct_size: int = 0
    repeat: int = 0
    data: bytes = b""
    children: list["KLV"] = field(default_factory=list)


def _check_ffmpeg():
    """Check that ffmpeg and ffprobe are available."""
    for cmd in ("ffmpeg", "ffprobe"):
        try:
            subprocess.run([cmd, "-version"], capture_output=True, check=True)
        except FileNotFoundError:
            raise RuntimeError(
                f"{cmd} not found. Install ffmpeg: https://ffmpeg.org/download.html"
            )


def _find_gpmd_stream(mp4_path: str) -> int:
    """Find the stream index of the GoPro metadata (gpmd) track."""
    result = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", mp4_path],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {result.stderr}")

    streams = json.loads(result.stdout).get("streams", [])
    for s in streams:
        if s.get("codec_tag_string") == "gpmd":
            return int(s["index"])

    raise ValueError(
        "No GoPro metadata (gpmd) stream found. "
        "Make sure GPS was enabled on your GoPro."
    )


def _extract_raw_gpmf(mp4_path: str, stream_index: int) -> bytes:
    """Extract the raw GPMF binary stream from the MP4."""
    with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as tmp:
        tmp_path = tmp.name

    try:
        result = subprocess.run(
            [
                "ffmpeg", "-y", "-i", mp4_path,
                "-codec", "copy", "-map", f"0:{stream_index}",
                "-f", "rawvideo", tmp_path,
            ],
            capture_output=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg extraction failed: {result.stderr.decode()}")
        return Path(tmp_path).read_bytes()
    finally:
        Path(tmp_path).unlink(missing_ok=True)


def parse_klv(data: bytes, offset: int = 0, end: int | None = None) -> list[KLV]:
    """Parse GPMF binary data into a list of KLV entries."""
    if end is None:
        end = len(data)
    entries = []
    pos = offset
    while pos + 8 <= end:
        fourcc = data[pos : pos + 4]
        try:
            key = fourcc.decode("ascii")
        except UnicodeDecodeError:
            break

        # Skip padding / null entries
        if key == "\x00\x00\x00\x00":
            pos += 4
            continue

        type_byte = data[pos + 4]
        struct_size = data[pos + 5]
        repeat = struct.unpack(">H", data[pos + 6 : pos + 8])[0]
        pos += 8

        if struct_size == 0 and repeat == 0:
            entries.append(KLV(key=key, type_byte=type_byte))
            continue

        data_len = struct_size * repeat
        padded_len = (data_len + 3) & ~3

        if pos + padded_len > end:
            break

        if type_byte == TYPE_CONTAINER:
            children = parse_klv(data, pos, pos + padded_len)
            entries.append(KLV(key=key, type_byte=type_byte, children=children))
        else:
            raw = data[pos : pos + data_len]
            entries.append(
                KLV(
                    key=key,
                    type_byte=type_byte,
                    struct_size=struct_size,
                    repeat=repeat,
                    data=raw,
                )
            )

        pos += padded_len
    return entries


def _find_child(entries: list[KLV], key: str) -> KLV | None:
    for e in entries:
        if e.key == key:
            return e
    return None


def _decode_values(klv: KLV) -> list:
    """Decode a KLV entry's data into a list of values or tuples."""
    fmt_char = STRUCT_FORMATS.get(klv.type_byte)
    if fmt_char is None:
        if klv.type_byte == TYPE_UTC:
            return [klv.data]
        if klv.type_byte == TYPE_ASCII:
            return [klv.data.decode("ascii", errors="replace").rstrip("\x00")]
        return [klv.data]

    elem_size = struct.calcsize(fmt_char)
    elems_per_sample = klv.struct_size // elem_size

    values = []
    pos = 0
    for _ in range(klv.repeat):
        if elems_per_sample == 1:
            val = struct.unpack_from(fmt_char, klv.data, pos)[0]
            values.append(val)
        else:
            sample = []
            for j in range(elems_per_sample):
                val = struct.unpack_from(fmt_char, klv.data, pos + j * elem_size)[0]
                sample.append(val)
            values.append(tuple(sample))
        pos += klv.struct_size
    return values


def _parse_gpsu(data: bytes) -> datetime | None:
    """Parse a GPSU (GPS UTC timestamp) entry."""
    try:
        text = data.decode("ascii").rstrip("\x00")
    except UnicodeDecodeError:
        return None

    # Format: YYMMDDHHMMSSsss or YYMMDDHHMMSS.sss
    text = text.replace(".", "")
    if len(text) < 12:
        return None

    try:
        year = 2000 + int(text[0:2])
        month = int(text[2:4])
        day = int(text[4:6])
        hour = int(text[6:8])
        minute = int(text[8:10])
        second = int(text[10:12])
        millisecond = int(text[12:15]) if len(text) >= 15 else 0
        return datetime(year, month, day, hour, minute, second, millisecond * 1000, tzinfo=timezone.utc)
    except (ValueError, IndexError):
        return None


def _extract_gps_from_stream(strm: KLV, base_time: datetime | None) -> list[GPSPoint]:
    """Extract GPS points from a single STRM container."""
    children = strm.children

    # Check for GPS5 or GPS9
    gps5 = _find_child(children, "GPS5")
    gps9 = _find_child(children, "GPS9")

    if gps5 is None and gps9 is None:
        return []

    # Check fix quality - skip if no fix
    gpsf = _find_child(children, "GPSF")
    if gpsf is not None:
        fix_values = _decode_values(gpsf)
        if fix_values and fix_values[0] == 0:
            return []

    # Check precision - skip if too poor
    gpsp = _find_child(children, "GPSP")
    if gpsp is not None:
        precision_values = _decode_values(gpsp)
        if precision_values and precision_values[0] > 500:
            return []

    # Get scale factors
    scal = _find_child(children, "SCAL")
    scales = None
    if scal is not None:
        scales = _decode_values(scal)

    # Get stream-level timestamp if available
    stmp = _find_child(children, "GPSU")
    if stmp is not None:
        stream_time = _parse_gpsu(stmp.data)
        if stream_time is not None:
            base_time = stream_time

    points = []

    if gps9 is not None:
        # GPS9: lat, lon, alt, speed2d, speed3d, days, secs, DOP, fix
        raw_samples = _decode_values(gps9)
        for sample in raw_samples:
            if not isinstance(sample, tuple) or len(sample) < 9:
                continue

            vals = list(sample)
            if scales:
                for i in range(min(len(vals), len(scales))):
                    s = scales[i] if isinstance(scales[i], (int, float)) else scales[i]
                    if s != 0:
                        vals[i] = vals[i] / s

            lat, lon, alt, speed2d, speed3d = vals[0], vals[1], vals[2], vals[3], vals[4]
            days_since_2000 = int(vals[5])
            secs_since_midnight = vals[6]
            fix = int(vals[8]) if len(vals) > 8 else 3

            if fix == 0:
                continue

            # Compute timestamp from days + seconds
            ts = datetime(2000, 1, 1, tzinfo=timezone.utc) + timedelta(
                days=days_since_2000, seconds=secs_since_midnight
            )

            points.append(GPSPoint(
                latitude=lat,
                longitude=lon,
                elevation=alt,
                speed_2d=speed2d,
                speed_3d=speed3d,
                timestamp=ts,
            ))

    elif gps5 is not None:
        # GPS5: lat, lon, alt, speed2d, speed3d
        raw_samples = _decode_values(gps5)
        n_samples = len(raw_samples)

        for i, sample in enumerate(raw_samples):
            if not isinstance(sample, tuple) or len(sample) < 5:
                continue

            vals = list(sample)
            if scales:
                for j in range(min(len(vals), len(scales))):
                    s = scales[j] if isinstance(scales[j], (int, float)) else scales[j]
                    if s != 0:
                        vals[j] = vals[j] / s

            lat, lon, alt, speed2d, speed3d = vals[0], vals[1], vals[2], vals[3], vals[4]

            # Skip zero coordinates (no fix)
            if lat == 0.0 and lon == 0.0:
                continue

            # Interpolate timestamp within the sample group
            if base_time is not None:
                # Assume ~1 second per DEVC payload, distribute samples evenly
                frac = i / max(n_samples, 1)
                ts = base_time + timedelta(seconds=frac)
            else:
                ts = datetime(2000, 1, 1, tzinfo=timezone.utc)

            points.append(GPSPoint(
                latitude=lat,
                longitude=lon,
                elevation=alt,
                speed_2d=speed2d,
                speed_3d=speed3d,
                timestamp=ts,
            ))

    return points


def extract_gps(mp4_path: str) -> list[GPSPoint]:
    """Extract all GPS points from a GoPro MP4 file.

    Returns a time-sorted list of GPSPoint.
    """
    _check_ffmpeg()
    mp4_path = str(Path(mp4_path).resolve())
    stream_index = _find_gpmd_stream(mp4_path)
    raw = _extract_raw_gpmf(mp4_path, stream_index)

    if not raw:
        raise ValueError("Empty GPMF stream extracted")

    top_level = parse_klv(raw)

    all_points: list[GPSPoint] = []
    last_time: datetime | None = None

    for entry in top_level:
        if entry.key != "DEVC":
            continue

        # Look for GPSU at the device level
        gpsu = _find_child(entry.children, "GPSU")
        if gpsu is not None:
            parsed = _parse_gpsu(gpsu.data)
            if parsed is not None:
                last_time = parsed

        # Process each stream in this device
        for child in entry.children:
            if child.key == "STRM":
                points = _extract_gps_from_stream(child, last_time)
                all_points.extend(points)

        # Advance base time for next DEVC (assume ~1 second intervals)
        if last_time is not None:
            last_time = last_time + timedelta(seconds=1)

    # Sort by timestamp
    all_points.sort(key=lambda p: p.timestamp)

    # Clean GPS data: remove teleports / outlier jumps, then smooth
    all_points = _clean_gps(all_points)
    all_points = _smooth_gps(all_points)

    return all_points


# Maximum realistic speed in m/s (~350 km/h) for outlier filtering
_MAX_SPEED = 100.0

# Smoothing window size (number of points on each side)
_SMOOTH_WINDOW = 5

# Max time gap before breaking a smoothing segment (seconds)
_SMOOTH_GAP = 2.0


def _clean_gps(points: list[GPSPoint]) -> list[GPSPoint]:
    """Remove GPS outliers: points that require impossible speed from the previous point."""
    if len(points) < 3:
        return points

    from .geo import haversine

    cleaned = [points[0]]
    for i in range(1, len(points)):
        dt = (points[i].timestamp - points[i - 1].timestamp).total_seconds()
        if dt <= 0:
            continue
        dist = haversine(
            points[i - 1].latitude, points[i - 1].longitude,
            points[i].latitude, points[i].longitude,
        )
        implied_speed = dist / dt
        if implied_speed <= _MAX_SPEED:
            cleaned.append(points[i])

    return cleaned


def _smooth_gps(points: list[GPSPoint]) -> list[GPSPoint]:
    """Apply a weighted moving average to smooth GPS coordinates.

    Smooths lat/lon/elevation using a Gaussian-weighted window.
    Does NOT smooth across time gaps to avoid connecting disconnected segments.
    """
    if len(points) < _SMOOTH_WINDOW * 2 + 1:
        return points

    import numpy as np

    n = len(points)
    lats = np.array([p.latitude for p in points])
    lons = np.array([p.longitude for p in points])
    elevs = np.array([p.elevation for p in points])

    # Build Gaussian weights
    w = _SMOOTH_WINDOW
    kernel = np.exp(-0.5 * (np.arange(-w, w + 1) / (w / 2)) ** 2)

    # Find gap boundaries (indices where we should NOT smooth across)
    gap_mask = np.zeros(n, dtype=bool)
    for i in range(1, n):
        dt = (points[i].timestamp - points[i - 1].timestamp).total_seconds()
        if dt > _SMOOTH_GAP:
            gap_mask[i] = True

    smoothed_lats = lats.copy()
    smoothed_lons = lons.copy()
    smoothed_elevs = elevs.copy()

    for i in range(w, n - w):
        # Check if any gap falls within our window
        if np.any(gap_mask[i - w + 1 : i + w + 1]):
            continue  # Don't smooth across gaps

        weights = kernel.copy()
        window_lats = lats[i - w : i + w + 1]
        window_lons = lons[i - w : i + w + 1]
        window_elevs = elevs[i - w : i + w + 1]

        total_w = weights.sum()
        smoothed_lats[i] = np.dot(weights, window_lats) / total_w
        smoothed_lons[i] = np.dot(weights, window_lons) / total_w
        smoothed_elevs[i] = np.dot(weights, window_elevs) / total_w

    result = []
    for i, p in enumerate(points):
        result.append(GPSPoint(
            latitude=float(smoothed_lats[i]),
            longitude=float(smoothed_lons[i]),
            elevation=float(smoothed_elevs[i]),
            speed_2d=p.speed_2d,
            speed_3d=p.speed_3d,
            timestamp=p.timestamp,
        ))
    return result
