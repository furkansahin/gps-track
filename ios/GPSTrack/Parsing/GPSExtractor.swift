import AVFoundation
import Foundation

/// Extracts GPS data from GoPro MP4 files using AVAssetReader to read the
/// GPMF metadata track, then parses the binary GPMF stream for GPS telemetry.
enum GPSExtractor {

    enum ExtractionError: LocalizedError {
        case noMetadataTrack
        case readerFailed(String)
        case noGPSData

        var errorDescription: String? {
            switch self {
            case .noMetadataTrack:
                return "No GoPro metadata track found. Make sure GPS was enabled."
            case .readerFailed(let msg):
                return "Failed to read video: \(msg)"
            case .noGPSData:
                return "No GPS data found in the metadata."
            }
        }
    }

    /// Extract GPS points from a GoPro MP4 file URL
    static func extract(from url: URL) async throws -> [GPSPoint] {
        let asset = AVURLAsset(url: url)

        // Find the metadata track (GoPro stores GPMF as a timed metadata track)
        let tracks = try await asset.loadTracks(withMediaType: .metadata)

        // Also check for "gpmd" coded tracks in muxed data
        var metadataTrack: AVAssetTrack?
        for track in tracks {
            let descriptions = try await track.load(.formatDescriptions)
            for desc in descriptions {
                let mediaSubType = CMFormatDescriptionGetMediaSubType(desc as! CMFormatDescription)
                let fourCC = fourCCToString(mediaSubType)
                if fourCC == "gpmd" {
                    metadataTrack = track
                    break
                }
            }
            if metadataTrack != nil { break }
        }

        // Fallback: try timed metadata tracks
        if metadataTrack == nil {
            let timedTracks = try await asset.loadTracks(withMediaType: .timecode)
            metadataTrack = timedTracks.first
        }

        // Last fallback: any metadata track
        if metadataTrack == nil {
            metadataTrack = tracks.first
        }

        guard let track = metadataTrack else {
            throw ExtractionError.noMetadataTrack
        }

        // Read all sample buffers from the metadata track
        guard let reader = try? AVAssetReader(asset: asset) else {
            throw ExtractionError.readerFailed("Cannot create asset reader")
        }

        let outputSettings: [String: Any]? = nil
        let output = AVAssetReaderTrackOutput(track: track, outputSettings: outputSettings)
        output.alwaysCopiesSampleData = false
        reader.add(output)

        guard reader.startReading() else {
            throw ExtractionError.readerFailed(reader.error?.localizedDescription ?? "Unknown error")
        }

        // Collect all GPMF payloads
        var allPoints: [GPSPoint] = []
        var lastTime: Date?

        while let sampleBuffer = output.copyNextSampleBuffer() {
            guard let dataBuffer = CMSampleBufferGetDataBuffer(sampleBuffer) else { continue }

            var length = 0
            var dataPointer: UnsafeMutablePointer<Int8>?
            CMBlockBufferGetDataPointer(dataBuffer, atOffset: 0, lengthAtOffsetOut: nil,
                                         totalLengthOut: &length, dataPointerOut: &dataPointer)

            guard let ptr = dataPointer, length > 0 else { continue }
            let data = Data(bytes: ptr, count: length)

            // Parse GPMF payload
            let entries = GPMFParser.parse(data: data)
            let (points, updatedTime) = extractGPSFromEntries(entries, baseTime: lastTime)
            allPoints.append(contentsOf: points)
            if let t = updatedTime { lastTime = t }
        }

        reader.cancelReading()

        guard !allPoints.isEmpty else {
            throw ExtractionError.noGPSData
        }

        allPoints.sort(by: { $0.timestamp < $1.timestamp })
        return allPoints
    }

    // MARK: - Private

    private static func extractGPSFromEntries(_ entries: [KLVEntry], baseTime: Date?) -> ([GPSPoint], Date?) {
        var allPoints: [GPSPoint] = []
        var currentTime = baseTime

        for entry in entries {
            guard entry.key == "DEVC" else { continue }

            // Check for GPSU at device level
            if let gpsu = GPMFParser.findChild(in: entry.children, key: "GPSU") {
                if let parsed = GPMFParser.parseGPSU(gpsu.data) {
                    currentTime = parsed
                }
            }

            // Process each stream
            for child in entry.children where child.key == "STRM" {
                let points = extractGPSFromStream(child, baseTime: currentTime)
                allPoints.append(contentsOf: points)
            }

            // Advance time for next DEVC
            if let t = currentTime {
                currentTime = t.addingTimeInterval(1.0)
            }
        }

        return (allPoints, currentTime)
    }

    private static func extractGPSFromStream(_ strm: KLVEntry, baseTime: Date?) -> [GPSPoint] {
        let children = strm.children

        let gps5 = GPMFParser.findChild(in: children, key: "GPS5")
        let gps9 = GPMFParser.findChild(in: children, key: "GPS9")

        guard gps5 != nil || gps9 != nil else { return [] }

        // Check fix quality
        if let gpsf = GPMFParser.findChild(in: children, key: "GPSF") {
            let fix = gpsf.data.withUnsafeBytes { $0.load(as: UInt32.self).bigEndian }
            if fix == 0 { return [] }
        }

        // Check precision
        if let gpsp = GPMFParser.findChild(in: children, key: "GPSP") {
            let precision = gpsp.data.withUnsafeBytes { $0.load(as: UInt16.self).bigEndian }
            if precision > 500 { return [] }
        }

        // Get scale factors
        var scales: [Double] = []
        if let scal = GPMFParser.findChild(in: children, key: "SCAL") {
            scales = GPMFParser.decodeScales(scal)
        }

        // Get stream-level timestamp
        var time = baseTime
        if let gpsu = GPMFParser.findChild(in: children, key: "GPSU") {
            if let parsed = GPMFParser.parseGPSU(gpsu.data) {
                time = parsed
            }
        }

        if let gps5 = gps5 {
            return decodeGPS5(gps5, scales: scales, baseTime: time)
        } else if let gps9 = gps9 {
            return decodeGPS9(gps9, scales: scales)
        }

        return []
    }

    private static func decodeGPS5(_ entry: KLVEntry, scales: [Double], baseTime: Date?) -> [GPSPoint] {
        let samples = GPMFParser.decodeInt32Tuples(entry)
        let nSamples = samples.count
        var points: [GPSPoint] = []

        for (i, sample) in samples.enumerated() {
            guard sample.count >= 5 else { continue }

            var vals = sample.map { Double($0) }
            for j in 0..<min(vals.count, scales.count) {
                if scales[j] != 0 { vals[j] /= scales[j] }
            }

            let lat = vals[0], lon = vals[1], alt = vals[2], speed2d = vals[3], speed3d = vals[4]

            // Skip zero coordinates (no fix)
            if lat == 0 && lon == 0 { continue }

            let timestamp: Date
            if let base = baseTime {
                let frac = Double(i) / Double(max(nSamples, 1))
                timestamp = base.addingTimeInterval(frac)
            } else {
                timestamp = Date(timeIntervalSince1970: 0)
            }

            points.append(GPSPoint(
                coordinate: .init(latitude: lat, longitude: lon),
                elevation: alt, speed2D: speed2d, speed3D: speed3d,
                timestamp: timestamp
            ))
        }

        return points
    }

    private static func decodeGPS9(_ entry: KLVEntry, scales: [Double]) -> [GPSPoint] {
        // GPS9: 9 values per sample — lat, lon, alt, speed2d, speed3d, days, secs, DOP, fix
        let samples = GPMFParser.decodeInt32Tuples(entry)
        var points: [GPSPoint] = []

        for sample in samples {
            guard sample.count >= 9 else { continue }

            var vals = sample.map { Double($0) }
            for j in 0..<min(vals.count, scales.count) {
                if scales[j] != 0 { vals[j] /= scales[j] }
            }

            let fix = Int(vals[8])
            if fix == 0 { continue }

            let daysSince2000 = Int(vals[5])
            let secsSinceMidnight = vals[6]

            // Jan 1, 2000 00:00:00 UTC
            let epoch2000 = DateComponents(calendar: .init(identifier: .gregorian),
                                            timeZone: .init(identifier: "UTC"),
                                            year: 2000, month: 1, day: 1).date!
            let timestamp = epoch2000
                .addingTimeInterval(Double(daysSince2000) * 86400)
                .addingTimeInterval(secsSinceMidnight)

            points.append(GPSPoint(
                coordinate: .init(latitude: vals[0], longitude: vals[1]),
                elevation: vals[2], speed2D: vals[3], speed3D: vals[4],
                timestamp: timestamp
            ))
        }

        return points
    }

    private static func fourCCToString(_ code: FourCharCode) -> String {
        let chars: [Character] = [
            Character(UnicodeScalar((code >> 24) & 0xFF)!),
            Character(UnicodeScalar((code >> 16) & 0xFF)!),
            Character(UnicodeScalar((code >> 8) & 0xFF)!),
            Character(UnicodeScalar(code & 0xFF)!),
        ]
        return String(chars)
    }
}
