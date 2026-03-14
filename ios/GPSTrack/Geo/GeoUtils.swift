import Foundation
import CoreLocation

enum GeoUtils {
    /// Distance in meters between two GPS coordinates (Haversine formula)
    static func haversine(lat1: Double, lon1: Double, lat2: Double, lon2: Double) -> Double {
        let R = 6_371_000.0
        let dLat = (lat2 - lat1) * .pi / 180
        let dLon = (lon2 - lon1) * .pi / 180
        let a = sin(dLat / 2) * sin(dLat / 2) +
                cos(lat1 * .pi / 180) * cos(lat2 * .pi / 180) *
                sin(dLon / 2) * sin(dLon / 2)
        return R * 2 * atan2(sqrt(a), sqrt(1 - a))
    }

    /// Bearing in degrees from point 1 to point 2
    static func bearing(lat1: Double, lon1: Double, lat2: Double, lon2: Double) -> Double {
        let dLon = (lon2 - lon1) * .pi / 180
        let lat1r = lat1 * .pi / 180
        let lat2r = lat2 * .pi / 180
        let x = sin(dLon) * cos(lat2r)
        let y = cos(lat1r) * sin(lat2r) - sin(lat1r) * cos(lat2r) * cos(dLon)
        return (atan2(x, y) * 180 / .pi + 360).truncatingRemainder(dividingBy: 360)
    }

    /// Destination point given start, bearing (degrees), and distance (meters)
    static func destinationPoint(lat: Double, lon: Double, bearing: Double, distance: Double) -> CLLocationCoordinate2D {
        let R = 6_371_000.0
        let d = distance / R
        let brng = bearing * .pi / 180
        let lat1 = lat * .pi / 180
        let lon1 = lon * .pi / 180

        let lat2 = asin(sin(lat1) * cos(d) + cos(lat1) * sin(d) * cos(brng))
        let lon2 = lon1 + atan2(sin(brng) * sin(d) * cos(lat1), cos(d) - sin(lat1) * sin(lat2))

        return CLLocationCoordinate2D(latitude: lat2 * 180 / .pi, longitude: lon2 * 180 / .pi)
    }
}
