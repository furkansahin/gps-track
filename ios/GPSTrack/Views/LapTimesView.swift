import SwiftUI

struct LapTimesView: View {
    let session: TrackSession

    var body: some View {
        VStack(spacing: 0) {
            // Header
            HStack {
                Text("Lap Times")
                    .font(.headline)
                Spacer()
                if !session.laps.isEmpty {
                    Text("\(session.laps.count) laps")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                }
            }
            .padding(.horizontal)
            .padding(.vertical, 12)
            .background(.ultraThinMaterial)

            if session.laps.isEmpty {
                VStack(spacing: 8) {
                    Text("No laps detected")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                    Text("\(session.points.count) GPS points | \(String(format: "%.1f", session.totalDistanceKm)) km")
                        .font(.caption)
                        .foregroundStyle(.tertiary)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .padding()
            } else {
                // Column headers
                HStack {
                    Text("Lap")
                        .frame(width: 40, alignment: .center)
                    Text("Time")
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Text("Delta")
                        .frame(width: 90, alignment: .trailing)
                }
                .font(.caption.bold())
                .foregroundStyle(.secondary)
                .padding(.horizontal)
                .padding(.vertical, 6)

                Divider()

                ScrollView {
                    LazyVStack(spacing: 0) {
                        ForEach(session.laps) { lap in
                            lapRow(lap)
                            Divider().padding(.leading)
                        }
                    }
                }
            }
        }
        .background(.ultraThinMaterial)
    }

    @ViewBuilder
    private func lapRow(_ lap: Lap) -> some View {
        let isBest = session.bestLap?.id == lap.id

        HStack {
            Text("\(lap.number)")
                .frame(width: 40, alignment: .center)
                .font(.body.monospacedDigit())

            Text(lap.durationString)
                .frame(maxWidth: .infinity, alignment: .leading)
                .font(.body.monospacedDigit().bold())

            if isBest {
                Text("best")
                    .foregroundStyle(.green)
                    .font(.body.monospacedDigit())
                    .frame(width: 90, alignment: .trailing)
            } else if let best = session.bestLap {
                let delta = lap.duration - best.duration
                Text(String(format: "+%.3fs", delta))
                    .foregroundStyle(.red)
                    .font(.body.monospacedDigit())
                    .frame(width: 90, alignment: .trailing)
            }
        }
        .padding(.horizontal)
        .padding(.vertical, 10)
        .background(isBest ? Color.green.opacity(0.1) : Color.clear)
    }
}
