import SwiftUI
import UniformTypeIdentifiers

struct ContentView: View {
    @State private var session: TrackSession?
    @State private var isImporting = false
    @State private var isProcessing = false
    @State private var errorMessage: String?
    @State private var statusMessage: String?

    var body: some View {
        NavigationStack {
            ZStack {
                if let session = session {
                    VStack(spacing: 0) {
                        TrackMapView(session: session)
                            .ignoresSafeArea(edges: .horizontal)

                        LapTimesView(session: session)
                            .frame(maxHeight: 280)
                    }
                } else {
                    emptyState
                }

                if isProcessing {
                    processingOverlay
                }
            }
            .navigationTitle("GPS Track")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        isImporting = true
                    } label: {
                        Image(systemName: "plus.circle.fill")
                            .font(.title3)
                    }
                }
            }
            .fileImporter(
                isPresented: $isImporting,
                allowedContentTypes: [UTType.movie, UTType.mpeg4Movie],
                allowsMultipleSelection: true
            ) { result in
                handleImport(result)
            }
            .alert("Error", isPresented: .init(
                get: { errorMessage != nil },
                set: { if !$0 { errorMessage = nil } }
            )) {
                Button("OK") { errorMessage = nil }
            } message: {
                Text(errorMessage ?? "")
            }
        }
    }

    // MARK: - Subviews

    private var emptyState: some View {
        VStack(spacing: 20) {
            Image(systemName: "location.circle")
                .font(.system(size: 72))
                .foregroundStyle(.secondary)

            Text("Import GoPro Video")
                .font(.title2.bold())

            Text("Select a GoPro MP4 file to extract\nGPS data and calculate lap times")
                .font(.subheadline)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)

            Button {
                isImporting = true
            } label: {
                Label("Import Video", systemImage: "square.and.arrow.down")
                    .font(.headline)
                    .padding(.horizontal, 24)
                    .padding(.vertical, 12)
            }
            .buttonStyle(.borderedProminent)
        }
        .padding()
    }

    private var processingOverlay: some View {
        ZStack {
            Color.black.opacity(0.4)
                .ignoresSafeArea()

            VStack(spacing: 16) {
                ProgressView()
                    .controlSize(.large)
                Text(statusMessage ?? "Processing...")
                    .font(.headline)
                    .foregroundStyle(.white)
            }
            .padding(32)
            .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 16))
        }
    }

    // MARK: - Logic

    private func handleImport(_ result: Result<[URL], Error>) {
        switch result {
        case .success(let urls):
            processVideos(urls)
        case .failure(let error):
            errorMessage = error.localizedDescription
        }
    }

    private func processVideos(_ urls: [URL]) {
        isProcessing = true
        statusMessage = "Extracting GPS data..."

        Task {
            do {
                var allPoints: [GPSPoint] = []

                for (i, url) in urls.enumerated() {
                    let accessing = url.startAccessingSecurityScopedResource()
                    defer { if accessing { url.stopAccessingSecurityScopedResource() } }

                    await MainActor.run {
                        statusMessage = "Reading file \(i + 1)/\(urls.count)..."
                    }

                    let points = try await GPSExtractor.extract(from: url)
                    allPoints.append(contentsOf: points)
                }

                allPoints.sort(by: { $0.timestamp < $1.timestamp })

                await MainActor.run { statusMessage = "Cleaning GPS data..." }
                allPoints = GPSCleaner.clean(allPoints)

                // Try map matching with bundled track
                var laps: [Lap] = []
                if let trackCoords = TrackMatcher.loadBundledTrack() {
                    await MainActor.run { statusMessage = "Map matching..." }
                    allPoints = TrackMatcher.matchPoints(allPoints, to: trackCoords)

                    await MainActor.run { statusMessage = "Detecting laps..." }
                    laps = LapDetector.detectLaps(
                        points: allPoints,
                        trackCoords: trackCoords
                    )
                }

                await MainActor.run {
                    session = TrackSession(points: allPoints, laps: laps)
                    isProcessing = false
                }

            } catch {
                await MainActor.run {
                    errorMessage = error.localizedDescription
                    isProcessing = false
                }
            }
        }
    }
}
