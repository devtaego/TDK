// iPhone 앱 타깃에 추가한다. 아이폰이 백엔드를 호출하고, 결과를 워치로 넘긴다.
// 워치는 토큰이나 네트워크를 직접 다루지 않는다.
import Foundation
import WatchConnectivity

struct AIRAPI {
    let baseURL: URL   // 예: http://192.168.0.10:8000 (실서버 주소로 바꾼다)
    let token: String  // 서버 API_TOKEN. 코드에 하드코딩하지 말고 Keychain이나 설정에서 읽는다

    func alerts(userId: String = "demo", mark: Bool = true) async throws -> AlertsResponse {
        var comps = URLComponents(url: baseURL.appendingPathComponent("v1/alerts"), resolvingAgainstBaseURL: false)!
        comps.queryItems = [URLQueryItem(name: "user_id", value: userId),
                            URLQueryItem(name: "mark", value: mark ? "true" : "false")]
        var req = URLRequest(url: comps.url!)
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        let (data, resp) = try await URLSession.shared.data(for: req)
        guard (resp as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
        return try AIRCoding.decoder().decode(AlertsResponse.self, from: data)
    }
}

final class WatchSync: NSObject, WCSessionDelegate {
    private let api: AIRAPI

    init(api: AIRAPI) {
        self.api = api
        super.init()
        guard WCSession.isSupported() else { return }
        WCSession.default.delegate = self
        WCSession.default.activate()
    }

    /// 백엔드에서 알림을 받아 워치로 보낸다. 앱이 켜질 때와 주기 타이머에서 호출한다.
    func refresh() async {
        do {
            let response = try await api.alerts()
            push(response)
        } catch {
            print("알림 동기화 실패: \(error)")
        }
    }

    private func push(_ response: AlertsResponse) {
        let session = WCSession.default
        // 워치가 페어링돼 있고 워치 앱이 설치된 경우에만 보낸다
        guard session.activationState == .activated, session.isPaired, session.isWatchAppInstalled else { return }
        do {
            let data = try AIRCoding.encoder().encode(response)
            // applicationContext는 가장 최근 값 하나만 전달된다. 알림 목록 전체를 덮어쓰기에 맞다.
            try session.updateApplicationContext(["payload": data])
        } catch {
            print("워치 전송 실패: \(error)")
        }
    }

    // MARK: WCSessionDelegate (iOS 필수 구현)
    func session(_ session: WCSession, activationDidCompleteWith state: WCSessionActivationState, error: Error?) {
        if let error { print("WCSession 활성화 실패: \(error)") }
    }

    func sessionDidBecomeInactive(_ session: WCSession) {}

    func sessionDidDeactivate(_ session: WCSession) {
        // 워치 전환 후 다시 활성화해야 한다
        WCSession.default.activate()
    }
}
