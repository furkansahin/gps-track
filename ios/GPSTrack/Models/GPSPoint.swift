import Foundation
import CoreLocation

struct GPSPoint: Identifiable {
    let id = UUID()
    let coordinate: CLLocationCoordinate2D
    let elevation: Double   // meters
    let speed2D: Double     // m/s
    let speed3D: Double     // m/s
    let timestamp: Date

    var latitude: Double { coordinate.latitude }
    var longitude: Double { coordinate.longitude }
    var speedKmh: Double { speed2D * 3.6 }
}

struct Lap: Identifiable {
    let id = UUID()
    let number: Int
    let startTime: Date
    let endTime: Date
    let points: [GPSPoint]

    var duration: TimeInterval { endTime.timeIntervalSince(startTime) }

    var durationString: String {
        let minutes = Int(duration) / 60
        let seconds = duration.truncatingRemainder(dividingBy: 60)
        return String(format: "%d:%06.3f", minutes, seconds)
    }
}

struct TrackSession {
    var points: [GPSPoint] = []
    var laps: [Lap] = []

    var totalDuration: TimeInterval {
        guard let first = points.first, let last = points.last else { return 0 }
        return last.timestamp.timeIntervalSince(first.timestamp)
    }

    var totalDistanceKm: Double {
        var dist = 0.0
        for i in 1..<points.count {
            dist += GeoUtils.haversine(
                lat1: points[i-1].latitude, lon1: points[i-1].longitude,
                lat2: points[i].latitude, lon2: points[i].longitude
            )
        }
        return dist / 1000.0
    }

    var bestLap: Lap? {
        laps.min(by: { $0.duration < $1.duration })
    }
}
