import Foundation

/// Cleans noisy GoPro GPS data by removing teleports and applying smoothing
enum GPSCleaner {

    private static let maxSpeed = 100.0    // m/s (~360 km/h)
    private static let smoothWindow = 5
    private static let maxGap = 2.0        // seconds

    /// Remove GPS outliers that imply impossible speeds
    static func removeOutliers(_ points: [GPSPoint]) -> [GPSPoint] {
        guard points.count >= 3 else { return points }

        var cleaned = [points[0]]
        for i in 1..<points.count {
            let dt = points[i].timestamp.timeIntervalSince(points[i-1].timestamp)
            guard dt > 0 else { continue }
            let dist = GeoUtils.haversine(
                lat1: points[i-1].latitude, lon1: points[i-1].longitude,
                lat2: points[i].latitude, lon2: points[i].longitude
            )
            if dist / dt <= maxSpeed {
                cleaned.append(points[i])
            }
        }

        return cleaned
    }

    /// Apply Gaussian-weighted moving average to smooth GPS coordinates.
    /// Does not smooth across time gaps.
    static func smooth(_ points: [GPSPoint]) -> [GPSPoint] {
        let w = smoothWindow
        guard points.count >= w * 2 + 1 else { return points }

        let n = points.count
        var lats = points.map(\.latitude)
        var lons = points.map(\.longitude)
        var elevs = points.map(\.elevation)

        // Gaussian kernel
        let kernel: [Double] = (-w...w).map { i in
            exp(-0.5 * pow(Double(i) / (Double(w) / 2.0), 2))
        }

        // Gap mask
        var hasGap = [Bool](repeating: false, count: n)
        for i in 1..<n {
            if points[i].timestamp.timeIntervalSince(points[i-1].timestamp) > maxGap {
                hasGap[i] = true
            }
        }

        let origLats = lats, origLons = lons, origElevs = elevs

        for i in w..<(n - w) {
            // Skip smoothing if any gap in the window
            let windowSlice = hasGap[(i - w + 1)...(i + w)]
            if windowSlice.contains(true) { continue }

            let totalWeight = kernel.reduce(0, +)
            var sLat = 0.0, sLon = 0.0, sElev = 0.0
            for j in 0..<kernel.count {
                let idx = i - w + j
                sLat += kernel[j] * origLats[idx]
                sLon += kernel[j] * origLons[idx]
                sElev += kernel[j] * origElevs[idx]
            }
            lats[i] = sLat / totalWeight
            lons[i] = sLon / totalWeight
            elevs[i] = sElev / totalWeight
        }

        return points.enumerated().map { i, p in
            GPSPoint(
                coordinate: .init(latitude: lats[i], longitude: lons[i]),
                elevation: elevs[i],
                speed2D: p.speed2D,
                speed3D: p.speed3D,
                timestamp: p.timestamp
            )
        }
    }

    /// Full cleaning pipeline: remove outliers then smooth
    static func clean(_ points: [GPSPoint]) -> [GPSPoint] {
        smooth(removeOutliers(points))
    }
}
