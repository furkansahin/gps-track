import Foundation

/// Detects laps by tracking distance-along-track and finding wrap-arounds
enum LapDetector {

    private static let minLapSeconds = 15.0

    /// Detect laps using distance-along-track wrapping
    static func detectLaps(
        points: [GPSPoint],
        trackCoords: [(Double, Double)],
        startDistance: Double = 0.0
    ) -> [Lap] {
        guard points.count >= 20 else { return [] }

        let trackLength = TrackMatcher.trackLength(for: trackCoords)
        let distances = TrackMatcher.computeTrackDistances(points, trackCoords: trackCoords)

        // Normalize relative to start/finish
        let normalized = distances.map { d -> Double in
            var n = (d - startDistance).truncatingRemainder(dividingBy: trackLength)
            if n < 0 { n += trackLength }
            return n
        }

        // Find wrap-arounds (large negative jumps = lap completions)
        var crossings: [(index: Int, time: Date)] = []

        for i in 1..<normalized.count {
            let delta = normalized[i] - normalized[i - 1]
            if delta < -(trackLength * 0.5) {
                // Interpolate crossing time
                let distBefore = trackLength - normalized[i - 1]
                let distAfter = normalized[i]
                let totalDist = distBefore + distAfter
                let frac = totalDist > 0 ? distBefore / totalDist : 0.5

                let dt = points[i].timestamp.timeIntervalSince(points[i - 1].timestamp)
                let crossTime = points[i - 1].timestamp.addingTimeInterval(dt * frac)
                crossings.append((i, crossTime))
            }
        }

        // Filter crossings too close together
        var filtered: [(Int, Date)] = []
        for crossing in crossings {
            if let last = filtered.last {
                if crossing.time.timeIntervalSince(last.1) >= minLapSeconds {
                    filtered.append(crossing)
                }
            } else {
                filtered.append(crossing)
            }
        }

        guard filtered.count >= 2 else { return [] }

        // Build laps
        var laps: [Lap] = []
        for j in 0..<(filtered.count - 1) {
            let startTime = filtered[j].1
            let endTime = filtered[j + 1].1

            let lapPoints = points.filter { $0.timestamp >= startTime && $0.timestamp <= endTime }

            let duration = endTime.timeIntervalSince(startTime)
            guard duration >= minLapSeconds else { continue }

            laps.append(Lap(
                number: laps.count + 1,
                startTime: startTime,
                endTime: endTime,
                points: lapPoints
            ))
        }

        return laps
    }
}
