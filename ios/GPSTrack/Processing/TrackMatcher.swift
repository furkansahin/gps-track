import CoreLocation
import Foundation

/// Map-matches noisy GPS points to a known track layout using sequential projection
enum TrackMatcher {

    // Scale factors: approximate meters per degree at ~52° latitude
    private static let mPerDegLat = 111_320.0
    private static let mPerDegLon = 68_600.0
    private static let maxCarSpeed = 100.0  // m/s
    private static let maxGap = 5.0         // seconds

    struct ScaledPoint {
        let x: Double  // scaled longitude (meters)
        let y: Double  // scaled latitude (meters)
    }

    /// Load track coordinates from a bundled JSON resource
    static func loadBundledTrack(named name: String = "zandvoort_track") -> [(Double, Double)]? {
        guard let url = Bundle.main.url(forResource: name, withExtension: "json"),
              let data = try? Data(contentsOf: url),
              let coords = try? JSONDecoder().decode([[Double]].self, from: data) else {
            return nil
        }
        return coords.map { ($0[0], $0[1]) }
    }

    /// Precomputed track polyline for efficient projection
    struct TrackLine {
        let segments: [(ScaledPoint, ScaledPoint)]  // pairs of consecutive points
        let cumulativeDistances: [Double]            // cumulative distance at each vertex
        let totalLength: Double

        init(coords: [(Double, Double)]) {
            var segs: [(ScaledPoint, ScaledPoint)] = []
            var cumDist: [Double] = [0]
            var total = 0.0

            let scaled = coords.map { ScaledPoint(x: $0.1 * mPerDegLon, y: $0.0 * mPerDegLat) }

            for i in 0..<scaled.count - 1 {
                segs.append((scaled[i], scaled[i + 1]))
                let dx = scaled[i + 1].x - scaled[i].x
                let dy = scaled[i + 1].y - scaled[i].y
                total += sqrt(dx * dx + dy * dy)
                cumDist.append(total)
            }

            self.segments = segs
            self.cumulativeDistances = cumDist
            self.totalLength = total
        }

        /// Project a point onto the track line, returning (distance along track, perpendicular distance)
        func project(_ point: ScaledPoint) -> (trackDist: Double, perpDist: Double) {
            var bestTrackDist = 0.0
            var bestPerpDist = Double.infinity

            for (i, seg) in segments.enumerated() {
                let (a, b) = seg
                let dx = b.x - a.x
                let dy = b.y - a.y
                let segLen = sqrt(dx * dx + dy * dy)
                guard segLen > 0 else { continue }

                // Project point onto segment
                var t = ((point.x - a.x) * dx + (point.y - a.y) * dy) / (segLen * segLen)
                t = max(0, min(1, t))

                let projX = a.x + t * dx
                let projY = a.y + t * dy
                let perpDist = sqrt(pow(point.x - projX, 2) + pow(point.y - projY, 2))

                if perpDist < bestPerpDist {
                    bestPerpDist = perpDist
                    bestTrackDist = cumulativeDistances[i] + t * segLen
                }
            }

            return (bestTrackDist, bestPerpDist)
        }
    }

    /// Snap GPS points to the nearest position on the reference track using sequential projection
    static func matchPoints(
        _ points: [GPSPoint],
        to trackCoords: [(Double, Double)],
        maxDistance: Double = 500.0
    ) -> [GPSPoint] {
        let trackLine = TrackLine(coords: trackCoords)

        var matched: [GPSPoint] = []
        var prevTrackDist: Double?
        var prevTime: Date?

        for p in points {
            let sp = ScaledPoint(x: p.longitude * mPerDegLon, y: p.latitude * mPerDegLat)
            let (unconstrainedDist, perpDist) = trackLine.project(sp)

            guard perpDist <= maxDistance else { continue }

            var trackDist = unconstrainedDist

            // Apply sequential constraint
            if let prevDist = prevTrackDist, let prevT = prevTime {
                let dt = p.timestamp.timeIntervalSince(prevT)
                if dt > 0 && dt <= maxGap {
                    let maxTravel = maxCarSpeed * dt
                    let backwardTolerance = 50.0

                    let candidates = [unconstrainedDist, unconstrainedDist + trackLine.totalLength,
                                      unconstrainedDist - trackLine.totalLength]

                    var bestCost = Double.infinity
                    var bestDist: Double?

                    for cand in candidates {
                        let delta = cand - prevDist
                        if delta >= -backwardTolerance && delta <= maxTravel {
                            let cost = abs(delta - p.speed2D * dt)
                            if cost < bestCost {
                                bestCost = cost
                                bestDist = cand.truncatingRemainder(dividingBy: trackLine.totalLength)
                                if bestDist! < 0 { bestDist! += trackLine.totalLength }
                            }
                        }
                    }

                    if let bd = bestDist {
                        trackDist = bd
                    }
                }
            }

            // Interpolate position on track at trackDist
            let snapped = interpolateTrackPosition(trackLine: trackLine, distance: trackDist)

            matched.append(GPSPoint(
                coordinate: .init(latitude: snapped.y / mPerDegLat, longitude: snapped.x / mPerDegLon),
                elevation: p.elevation, speed2D: p.speed2D, speed3D: p.speed3D,
                timestamp: p.timestamp
            ))

            prevTrackDist = trackDist
            prevTime = p.timestamp
        }

        return matched
    }

    /// Compute distance along track for each point (using sequential projection)
    static func computeTrackDistances(
        _ points: [GPSPoint],
        trackCoords: [(Double, Double)]
    ) -> [Double] {
        let trackLine = TrackLine(coords: trackCoords)

        var distances: [Double] = []
        var prevDist: Double?
        var prevTime: Date?

        for p in points {
            let sp = ScaledPoint(x: p.longitude * mPerDegLon, y: p.latitude * mPerDegLat)
            let (unconstrained, _) = trackLine.project(sp)

            var trackDist = unconstrained

            if let pd = prevDist, let pt = prevTime {
                let dt = p.timestamp.timeIntervalSince(pt)
                if dt > 0 && dt <= maxGap {
                    let maxTravel = maxCarSpeed * dt
                    let candidates = [unconstrained, unconstrained + trackLine.totalLength,
                                      unconstrained - trackLine.totalLength]
                    var bestCost = Double.infinity
                    for cand in candidates {
                        let delta = cand - pd
                        if delta >= -50 && delta <= maxTravel {
                            let cost = abs(delta - p.speed2D * dt)
                            if cost < bestCost {
                                bestCost = cost
                                var d = cand.truncatingRemainder(dividingBy: trackLine.totalLength)
                                if d < 0 { d += trackLine.totalLength }
                                trackDist = d
                            }
                        }
                    }
                }
            }

            distances.append(trackDist)
            prevDist = trackDist
            prevTime = p.timestamp
        }

        return distances
    }

    static func trackLength(for coords: [(Double, Double)]) -> Double {
        TrackLine(coords: coords).totalLength
    }

    // MARK: - Private

    private static func interpolateTrackPosition(trackLine: TrackLine, distance: Double) -> ScaledPoint {
        let d = max(0, min(distance, trackLine.totalLength))
        for (i, seg) in trackLine.segments.enumerated() {
            let segStart = trackLine.cumulativeDistances[i]
            let segEnd = trackLine.cumulativeDistances[i + 1]
            if d >= segStart && d <= segEnd {
                let segLen = segEnd - segStart
                let t = segLen > 0 ? (d - segStart) / segLen : 0
                return ScaledPoint(
                    x: seg.0.x + t * (seg.1.x - seg.0.x),
                    y: seg.0.y + t * (seg.1.y - seg.0.y)
                )
            }
        }
        return trackLine.segments.last?.1 ?? ScaledPoint(x: 0, y: 0)
    }
}
