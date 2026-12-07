// Watch 앱 타깃에 추가한다. 아이폰이 보낸 알림을 받아 화면 상태로 올린다.
import Foundation
import WatchConnectivity
import Combine

final class WatchStore: NSObject, ObservableObject, WCSessionDelegate {
    @Published var alerts: [BriefingItem] = []
    @Published var generatedAt: Date?

    override init() {
        super.init()
        guard WCSession.isSupported() else { return }
        WCSession.default.delegate = self
        WCSession.default.activate()
    }

    // 워치 앱이 꺼져 있다가 켜질 때 마지막으로 받은 값이 남아 있다
    func session(_ session: WCSession, activationDidCompleteWith state: WCSessionActivationState, error: Error?) {
        if let data = session.receivedApplicationContext["payload"] as? Data {
            apply(data)
        }
    }

    func session(_ session: WCSession, didReceiveApplicationContext applicationContext: [String: Any]) {
        if let data = applicationContext["payload"] as? Data {
            apply(data)
        }
    }

    private func apply(_ data: Data) {
        guard let response = try? AIRCoding.decoder().decode(AlertsResponse.self, from: data) else {
            print("워치: 알림 디코딩 실패")
            return
        }
        DispatchQueue.main.async {
            self.alerts = response.alerts
            self.generatedAt = response.generatedAt
        }
    }
}
