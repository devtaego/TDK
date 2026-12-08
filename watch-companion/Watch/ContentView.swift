// 알림 목록 화면. Watch 앱 타깃에 추가한다.
import SwiftUI

struct ContentView: View {
    @EnvironmentObject var store: WatchStore

    var body: some View {
        NavigationStack {
            List {
                if store.alerts.isEmpty {
                    Text("새 알림이 없어요")
                        .foregroundStyle(.secondary)
                }
                ForEach(store.alerts) { item in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(item.title)
                            .font(.headline)
                        Text(item.speech)
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .navigationTitle("KIBA")
        }
    }
}
