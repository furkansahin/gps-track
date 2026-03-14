import Foundation

/// Parsed GPMF Key-Length-Value entry
struct KLVEntry {
    let key: String
    let typeByte: UInt8
    let structSize: UInt8
    let repeatCount: UInt16
    let data: Data
    let children: [KLVEntry]

    var isContainer: Bool { typeByte == 0 }
}

/// Parser for GoPro GPMF (General Purpose Metadata Format) binary data.
///
/// GPMF is a TLV (Type-Length-Value) format with 8-byte headers:
///   - 4 bytes: FourCC key (ASCII)
///   - 1 byte:  Type (0 = container, 'l' = int32, 'f' = float32, etc.)
///   - 1 byte:  Size of each element
///   - 2 bytes: Repeat count (big-endian)
///   - Data follows, padded to 4-byte boundary
enum GPMFParser {

    /// Parse a sequence of KLV entries from raw GPMF binary data
    static func parse(data: Data, range: Range<Int>? = nil) -> [KLVEntry] {
        let start = range?.lowerBound ?? 0
        let end = range?.upperBound ?? data.count
        var entries: [KLVEntry] = []
        var pos = start

        while pos + 8 <= end {
            // Read 4-byte FourCC key
            guard let key = String(data: data[pos..<pos+4], encoding: .ascii) else { break }

            // Skip null padding
            if key == "\0\0\0\0" {
                pos += 4
                continue
            }

            let typeByte = data[pos + 4]
            let structSize = data[pos + 5]
            let repeatCount = UInt16(data[pos + 6]) << 8 | UInt16(data[pos + 7])
            pos += 8

            if structSize == 0 && repeatCount == 0 {
                entries.append(KLVEntry(key: key, typeByte: typeByte, structSize: 0,
                                        repeatCount: 0, data: Data(), children: []))
                continue
            }

            let dataLen = Int(structSize) * Int(repeatCount)
            let paddedLen = (dataLen + 3) & ~3

            guard pos + paddedLen <= end else { break }

            if typeByte == 0 {
                // Container — recurse
                let children = parse(data: data, range: pos..<(pos + paddedLen))
                entries.append(KLVEntry(key: key, typeByte: typeByte, structSize: structSize,
                                        repeatCount: repeatCount, data: Data(), children: children))
            } else {
                let entryData = data[pos..<(pos + dataLen)]
                entries.append(KLVEntry(key: key, typeByte: typeByte, structSize: structSize,
                                        repeatCount: repeatCount, data: Data(entryData), children: []))
            }

            pos += paddedLen
        }

        return entries
    }

    /// Find a child entry by key
    static func findChild(in entries: [KLVEntry], key: String) -> KLVEntry? {
        entries.first(where: { $0.key == key })
    }

    /// Decode a KLV entry's data into an array of Int32 tuples
    static func decodeInt32Tuples(_ entry: KLVEntry) -> [[Int32]] {
        let elemSize = 4
        let elemsPerSample = Int(entry.structSize) / elemSize
        guard elemsPerSample > 0 else { return [] }

        var result: [[Int32]] = []
        var offset = 0

        for _ in 0..<Int(entry.repeatCount) {
            var sample: [Int32] = []
            for _ in 0..<elemsPerSample {
                guard offset + 4 <= entry.data.count else { break }
                let value = entry.data.withUnsafeBytes { ptr -> Int32 in
                    Int32(bigEndian: ptr.load(fromByteOffset: offset, as: Int32.self))
                }
                sample.append(value)
                offset += 4
            }
            if sample.count == elemsPerSample {
                result.append(sample)
            }
        }

        return result
    }

    /// Decode scale values (SCAL entry) — can be int16 or int32
    static func decodeScales(_ entry: KLVEntry) -> [Double] {
        let elemSize: Int
        switch entry.typeByte {
        case 0x6C: // 'l' — int32
            elemSize = 4
        case 0x73: // 's' — int16
            elemSize = 2
        default:
            elemSize = Int(entry.structSize)
        }

        let count = entry.data.count / elemSize
        var scales: [Double] = []

        for i in 0..<count {
            let offset = i * elemSize
            if elemSize == 4 && offset + 4 <= entry.data.count {
                let raw = entry.data.withUnsafeBytes { ptr -> Int32 in
                    Int32(bigEndian: ptr.load(fromByteOffset: offset, as: Int32.self))
                }
                scales.append(Double(raw))
            } else if elemSize == 2 && offset + 2 <= entry.data.count {
                let raw = entry.data.withUnsafeBytes { ptr -> Int16 in
                    Int16(bigEndian: ptr.load(fromByteOffset: offset, as: Int16.self))
                }
                scales.append(Double(raw))
            }
        }

        return scales
    }

    /// Parse GPSU timestamp (GPS UTC) — format: "YYMMDDHHMMSSsss"
    static func parseGPSU(_ data: Data) -> Date? {
        guard let text = String(data: data, encoding: .ascii)?.trimmingCharacters(in: .controlCharacters) else {
            return nil
        }

        let cleaned = text.replacingOccurrences(of: ".", with: "")
        guard cleaned.count >= 12 else { return nil }

        let chars = Array(cleaned)
        guard let year = Int(String(chars[0..<2])),
              let month = Int(String(chars[2..<4])),
              let day = Int(String(chars[4..<6])),
              let hour = Int(String(chars[6..<8])),
              let minute = Int(String(chars[8..<10])),
              let second = Int(String(chars[10..<12])) else {
            return nil
        }

        let millisecond = cleaned.count >= 15 ? (Int(String(chars[12..<15])) ?? 0) : 0

        var components = DateComponents()
        components.year = 2000 + year
        components.month = month
        components.day = day
        components.hour = hour
        components.minute = minute
        components.second = second
        components.nanosecond = millisecond * 1_000_000
        components.timeZone = TimeZone(identifier: "UTC")

        return Calendar(identifier: .gregorian).date(from: components)
    }
}
