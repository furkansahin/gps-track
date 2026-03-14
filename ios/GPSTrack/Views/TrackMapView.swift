import MapKit
import SwiftUI

struct TrackMapView: View {
    let session: TrackSession

    @State private var mapPosition: MapCameraPosition = .automatic

    private let lapColors: [Color] = [
        .red, .green, .blue, .orange, .purple,
        .cyan, .pink, .yellow, .mint, .teal,
    ]

    var body: some View {
        Map(position: $mapPosition) {
            if session.laps.isEmpty {
                // Draw full track as single polyline
                MapPolyline(coordinates: session.points.map(\.coordinate))
                    .stroke(.blue, lineWidth: 3)
            } else {
                // Draw each lap in a different color
                ForEach(session.laps) { lap in
                    MapPolyline(coordinates: lap.points.map(\.coordinate))
                        .stroke(lapColors[(lap.number - 1) % lapColors.count], lineWidth: 4)
                }
            }

            // Start marker
            if let first = session.points.first {
                Annotation("Start", coordinate: first.coordinate) {
                    Image(systemName: "flag.fill")
                        .foregroundStyle(.green)
                        .font(.title2)
                }
            }

            // Finish marker
            if let last = session.points.last {
                Annotation("End", coordinate: last.coordinate) {
                    Image(systemName: "flag.checkered")
                        .foregroundStyle(.red)
                        .font(.title2)
                }
            }
        }
        .mapStyle(.imagery(elevation: .realistic))
        .mapControls {
            MapCompass()
            MapScaleView()
        }
    }
}
