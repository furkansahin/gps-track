from dataclasses import dataclass, field
from datetime import datetime, timedelta


@dataclass
class GPSPoint:
    latitude: float
    longitude: float
    elevation: float  # meters
    speed_2d: float  # m/s
    speed_3d: float  # m/s
    timestamp: datetime


@dataclass
class Lap:
    number: int
    start_time: datetime
    end_time: datetime
    points: list[GPSPoint] = field(default_factory=list)

    @property
    def duration(self) -> timedelta:
        return self.end_time - self.start_time

    @property
    def duration_str(self) -> str:
        total_seconds = self.duration.total_seconds()
        minutes = int(total_seconds // 60)
        seconds = total_seconds % 60
        return f"{minutes}:{seconds:06.3f}"


@dataclass
class Track:
    points: list[GPSPoint] = field(default_factory=list)
    laps: list[Lap] = field(default_factory=list)

    @property
    def total_duration(self) -> timedelta:
        if not self.points:
            return timedelta(0)
        return self.points[-1].timestamp - self.points[0].timestamp

    @property
    def total_distance_km(self) -> float:
        from .geo import haversine
        dist = 0.0
        for i in range(1, len(self.points)):
            p1, p2 = self.points[i - 1], self.points[i]
            dist += haversine(p1.latitude, p1.longitude, p2.latitude, p2.longitude)
        return dist / 1000.0
