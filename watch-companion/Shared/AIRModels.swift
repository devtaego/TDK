// iPhone 앱과 Watch 앱이 함께 쓰는 모델. 두 타깃 모두에 추가한다.
// 백엔드 /v1/alerts 응답(app/schemas.py AlertsResponse)과 맞춘다.
import Foundation

struct BriefingItem: Codable, Identifiable, Hashable {
    let key: String      // 백엔드 중복 판단용 키
    let kind: String     // anomaly / disclosure / news / ...
    let title: String    // 워치 화면에 띄우는 짧은 제목
    let speech: String   // 음성으로 읽을 문장 (워치에서는 보조 설명으로 쓴다)
    let score: Double

    var id: String { key }
}

struct AlertsResponse: Codable {
    let generatedAt: Date
    let alerts: [BriefingItem]

    enum CodingKeys: String, CodingKey {
        case generatedAt = "generated_at"
        case alerts
    }
}

enum AIRCoding {
    // 백엔드는 초 단위 ISO8601(+09:00)로 보낸다. .iso8601 전략이 오프셋을 읽는다.
    static func decoder() -> JSONDecoder {
        let d = JSONDecoder()
        d.dateDecodingStrategy = .iso8601
        return d
    }

    static func encoder() -> JSONEncoder {
        let e = JSONEncoder()
        e.dateEncodingStrategy = .iso8601
        return e
    }
}
