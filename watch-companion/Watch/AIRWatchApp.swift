// Watch 앱 진입점. Watch 앱 타깃에 추가한다.
import SwiftUI

@main
struct AIRWatchApp: App {
    @StateObject private var store = WatchStore()

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environmentObject(store)
        }
    }
}
