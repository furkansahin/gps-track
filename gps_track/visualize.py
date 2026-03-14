"""Visualize GPS tracks on interactive maps using Folium."""

import colorsys

import folium

from .model import GPSPoint, Track

# Max time gap in seconds before splitting into a new segment
MAX_GAP_SECONDS = 3.0

# Color palette for laps
LAP_COLORS = [
    "#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4",
    "#42d4f4", "#f032e6", "#bfef45", "#fabebe", "#469990",
    "#e6beff", "#9A6324", "#800000", "#aaffc3", "#808000",
]


def _split_at_gaps(points: list[GPSPoint]) -> list[list[GPSPoint]]:
    """Split a list of GPS points into segments at large time gaps."""
    if not points:
        return []
    segments = [[points[0]]]
    for i in range(1, len(points)):
        dt = (points[i].timestamp - points[i - 1].timestamp).total_seconds()
        if dt > MAX_GAP_SECONDS:
            segments.append([points[i]])
        else:
            segments[-1].append(points[i])
    return segments


def _speed_color(speed: float, min_speed: float, max_speed: float) -> str:
    """Map a speed value to a green-yellow-red color."""
    if max_speed <= min_speed:
        return "#3388ff"
    frac = (speed - min_speed) / (max_speed - min_speed)
    frac = max(0.0, min(1.0, frac))
    # Hue: 0.33 (green) -> 0.16 (yellow) -> 0.0 (red)
    hue = 0.33 * (1 - frac)
    r, g, b = colorsys.hls_to_rgb(hue, 0.5, 0.9)
    return f"#{int(r*255):02x}{int(g*255):02x}{int(b*255):02x}"


def create_map(
    track: Track,
    output_path: str = "track_map.html",
    speed_colors: bool = False,
) -> str:
    """Create an interactive HTML map of the track with lap overlays.

    Returns the path to the saved HTML file.
    """
    if not track.points:
        raise ValueError("No GPS points to visualize")

    # Center the map
    lats = [p.latitude for p in track.points]
    lons = [p.longitude for p in track.points]
    center_lat = sum(lats) / len(lats)
    center_lon = sum(lons) / len(lons)

    m = folium.Map(
        location=[center_lat, center_lon],
        zoom_start=16,
        tiles="OpenStreetMap",
    )

    # Add satellite tile layer option
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr="Esri",
        name="Satellite",
    ).add_to(m)

    if track.laps:
        # Draw each lap in a different color, splitting at GPS gaps
        for lap in track.laps:
            if not lap.points:
                continue
            color = LAP_COLORS[(lap.number - 1) % len(LAP_COLORS)]
            for seg in _split_at_gaps(lap.points):
                coords = [(p.latitude, p.longitude) for p in seg]
                if len(coords) >= 2:
                    folium.PolyLine(
                        coords,
                        color=color,
                        weight=4,
                        opacity=0.85,
                        tooltip=f"Lap {lap.number}: {lap.duration_str}",
                    ).add_to(m)

        # Mark start/finish
        start = track.laps[0].points[0] if track.laps[0].points else track.points[0]
        folium.Marker(
            [start.latitude, start.longitude],
            popup="Start / Finish",
            icon=folium.Icon(color="green", icon="flag", prefix="fa"),
        ).add_to(m)

    elif speed_colors:
        # Color-code by speed
        speeds = [p.speed_2d for p in track.points]
        min_speed = min(speeds)
        max_speed = max(speeds)

        for i in range(len(track.points) - 1):
            p1 = track.points[i]
            p2 = track.points[i + 1]
            color = _speed_color(p1.speed_2d, min_speed, max_speed)
            folium.PolyLine(
                [(p1.latitude, p1.longitude), (p2.latitude, p2.longitude)],
                color=color,
                weight=4,
                opacity=0.85,
            ).add_to(m)
    else:
        # Simple blue track — split at time gaps so we don't draw lines across dropouts
        for seg in _split_at_gaps(track.points):
            coords = [(p.latitude, p.longitude) for p in seg]
            if len(coords) >= 2:
                folium.PolyLine(coords, color="#3388ff", weight=4, opacity=0.85).add_to(m)

    # Start marker
    folium.Marker(
        [track.points[0].latitude, track.points[0].longitude],
        popup="Start",
        icon=folium.Icon(color="green", icon="play", prefix="fa"),
    ).add_to(m)

    # End marker
    folium.Marker(
        [track.points[-1].latitude, track.points[-1].longitude],
        popup="End",
        icon=folium.Icon(color="red", icon="stop", prefix="fa"),
    ).add_to(m)

    # Lap times info box
    if track.laps:
        best = min(track.laps, key=lambda l: l.duration)
        rows = ""
        for lap in track.laps:
            delta = lap.duration - best.duration
            if delta.total_seconds() == 0:
                delta_str = "best"
            else:
                delta_str = f"+{delta.total_seconds():.3f}s"
            rows += f"<tr><td>{lap.number}</td><td>{lap.duration_str}</td><td>{delta_str}</td></tr>"

        html = f"""
        <div style="
            position: fixed; bottom: 20px; left: 20px; z-index: 1000;
            background: white; padding: 12px 16px; border-radius: 8px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.3); font-family: monospace; font-size: 13px;
        ">
            <b>Lap Times</b>
            <table style="margin-top: 6px; border-collapse: collapse;">
                <tr style="border-bottom: 1px solid #ccc;">
                    <th style="padding: 2px 8px;">Lap</th>
                    <th style="padding: 2px 8px;">Time</th>
                    <th style="padding: 2px 8px;">Delta</th>
                </tr>
                {rows}
            </table>
        </div>
        """
        m.get_root().html.add_child(folium.Element(html))

    folium.LayerControl().add_to(m)
    m.save(output_path)
    return output_path
