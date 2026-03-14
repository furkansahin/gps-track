from math import radians, sin, cos, sqrt, atan2, degrees

EARTH_RADIUS = 6_371_000  # meters


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return distance in meters between two GPS coordinates."""
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return EARTH_RADIUS * 2 * atan2(sqrt(a), sqrt(1 - a))


def bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return bearing in degrees from point 1 to point 2."""
    dlon = radians(lon2 - lon1)
    x = sin(dlon) * cos(radians(lat2))
    y = cos(radians(lat1)) * sin(radians(lat2)) - sin(radians(lat1)) * cos(radians(lat2)) * cos(dlon)
    return (degrees(atan2(x, y)) + 360) % 360


def destination_point(lat: float, lon: float, bearing_deg: float, distance_m: float) -> tuple[float, float]:
    """Return (lat, lon) of a point at a given bearing and distance from a start point."""
    d = distance_m / EARTH_RADIUS
    brng = radians(bearing_deg)
    lat1 = radians(lat)
    lon1 = radians(lon)

    lat2 = atan2(
        sin(lat1) * cos(d) + cos(lat1) * sin(d) * cos(brng),
        sqrt((cos(lat1) * cos(d) - sin(lat1) * sin(d) * cos(brng)) ** 2
             + (sin(d) * sin(brng)) ** 2)
    )
    # Simplified Vincenty formula for longitude
    lon2 = lon1 + atan2(sin(brng) * sin(d) * cos(lat1), cos(d) - sin(lat1) * sin(lat2))

    return degrees(lat2), degrees(lon2)
