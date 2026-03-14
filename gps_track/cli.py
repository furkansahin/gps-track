"""CLI entry point for gps-track."""

import argparse
import sys
from datetime import timedelta
from pathlib import Path

from .extract import extract_gps
from .laps import auto_detect_laps, detect_laps, detect_laps_by_track_distance
from .model import Track
from .track_match import get_bundled_track, match_points
from .visualize import create_map


def format_duration(td: timedelta) -> str:
    total = td.total_seconds()
    hours = int(total // 3600)
    minutes = int((total % 3600) // 60)
    seconds = int(total % 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def main():
    parser = argparse.ArgumentParser(
        prog="gps-track",
        description="Extract GPS data from GoPro videos, draw circuits and calculate lap times.",
    )
    parser.add_argument("video", nargs="+", help="GoPro MP4 video file(s) — multiple files are combined in order")
    parser.add_argument("--start-lat", type=float, help="Start/finish line latitude")
    parser.add_argument("--start-lon", type=float, help="Start/finish line longitude")
    parser.add_argument(
        "--track", "-t",
        help="Track layout JSON file (list of [lat, lon] pairs). "
             "Uses bundled Zandvoort layout if not specified.",
    )
    parser.add_argument(
        "--no-match",
        action="store_true",
        help="Disable map matching (use raw GPS coordinates)",
    )
    parser.add_argument(
        "--output", "-o",
        default="track_map.html",
        help="Output HTML map file (default: track_map.html)",
    )
    parser.add_argument(
        "--speed-colors",
        action="store_true",
        help="Color-code track by speed instead of uniform color",
    )
    parser.add_argument(
        "--min-lap",
        type=float,
        default=15.0,
        help="Minimum lap time in seconds to filter false crossings (default: 15)",
    )

    args = parser.parse_args()

    video_paths = [Path(v) for v in args.video]
    for vp in video_paths:
        if not vp.exists():
            print(f"Error: file not found: {vp}", file=sys.stderr)
            sys.exit(1)

    # Extract GPS from all files and combine
    points = []
    for vp in video_paths:
        print(f"Extracting GPS data from {vp.name}...")
        try:
            file_points = extract_gps(str(vp))
            print(f"  {len(file_points):,} points")
            points.extend(file_points)
        except Exception as e:
            print(f"Error extracting {vp.name}: {e}", file=sys.stderr)
            sys.exit(1)

    # Sort combined points by timestamp
    points.sort(key=lambda p: p.timestamp)

    if not points:
        print("No GPS data found in the video(s).", file=sys.stderr)
        sys.exit(1)

    names = ", ".join(vp.name for vp in video_paths)
    print(f"\n  {len(points):,} raw GPS points from {names}")

    # Map matching
    track_coords = None
    if not args.no_match:
        try:
            if args.track:
                from .track_match import load_track
                track_coords = load_track(args.track)
                print(f"  Loaded track layout from {args.track}")
            else:
                track_coords = get_bundled_track()
                print("  Using bundled Zandvoort track layout")

            raw_count = len(points)
            points = match_points(points, track_coords)
            print(f"  Map-matched: {len(points):,} points ({raw_count - len(points)} dropped as off-track)")
        except FileNotFoundError:
            print("  No track layout available, using raw GPS")

    track = Track(points=points)

    print(f"  Duration: {format_duration(track.total_duration)}")
    print(f"  Distance: {track.total_distance_km:.1f} km")
    print()

    # Detect laps
    if track_coords is not None:
        print("Detecting laps by track distance...")
        track.laps = detect_laps_by_track_distance(points, track_coords)
    elif args.start_lat is not None and args.start_lon is not None:
        print(f"Detecting laps at ({args.start_lat}, {args.start_lon})...")
        track.laps = detect_laps(points, args.start_lat, args.start_lon)
    else:
        print("Auto-detecting laps...")
        track.laps = auto_detect_laps(points)

    if track.laps:
        best = min(track.laps, key=lambda l: l.duration)

        print()
        print(f"  {'Lap':<5} {'Time':<12} {'Delta to Best'}")
        print(f"  {'---':<5} {'----------':<12} {'-------------'}")
        for lap in track.laps:
            delta = lap.duration - best.duration
            if delta.total_seconds() == 0:
                delta_str = "best"
            else:
                delta_str = f"+{delta.total_seconds():.3f}s"
            print(f"  {lap.number:<5} {lap.duration_str:<12} {delta_str}")
        print()
    else:
        print("  No laps detected.")
        print("  Tip: try --no-match if map matching is too aggressive.")
        print()

    # Generate map
    print("Generating map...")
    output = create_map(track, args.output, speed_colors=args.speed_colors)
    print(f"  Map saved to: {output}")


if __name__ == "__main__":
    main()
