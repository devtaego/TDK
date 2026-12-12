// 애플워치용 키바 (시연용, 워치 단독 앱). 아이폰 키바 앱과 따로 설치되고 서로 영향 없음.
// 워치에서 말로 질문 → 맥 서버 /v1/chat → 답을 글자 + 음성으로. 주문은 하지 않음 (CLAUDE.md 규칙).
// "시리야, 키바에게 물어보기"도 워치 시리에서 바로 됨 (앱을 열지 않고 시리가 답을 읽어 줌).
import SwiftUI
import AVFoundation
import AppIntents

enum KibaAPI {
    static var root: URL {
        let base = (Bundle.main.object(forInfoDictionaryKey: "KIBABaseURL") as? String) ?? ""
        var c = URLComponents(string: base.isEmpty || base.hasPrefix("$(") ? "https://node.taila69fc5.ts.net/" : base)!
        c.path = ""; c.query = nil
        return c.url!
    }
    static var token: String {
        let t = (Bundle.main.object(forInfoDictionaryKey: "KIBAToken") as? String) ?? ""
        return t.hasPrefix("$(") ? "" : t
    }

    struct Reply: Decodable { let session_id: String; let reply: String }

    static func ask(_ q: String, session: String? = nil) async throws -> Reply {
        var r = URLRequest(url: root.appendingPathComponent("v1/chat"), timeoutInterval: 25)
        r.httpMethod = "POST"
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if !token.isEmpty { r.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        var body: [String: Any] = ["user_id": "demo", "message": q, "device": "applewatch"]
        if let session { body["session_id"] = session }
        r.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (data, resp) = try await URLSession.shared.data(for: r)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard code == 200 else { throw URLError(.badServerResponse, userInfo: ["code": code]) }
        return try JSONDecoder().decode(Reply.self, from: data)
    }

    static func failText(_ e: Error) -> String {
        if let u = e as? URLError, let c = u.userInfo["code"] as? Int {
            if c == 429 { return "질문이 너무 많아요. 잠깐 뒤에 다시 물어봐 주세요." }
            if c == 401 { return "서버 인증이 안 돼요." }
        }
        return "지금은 키바 서버에 연결이 안 돼요."
    }
}

@MainActor
final class Talk: ObservableObject {
    @Published var question = ""
    @Published var answer = ""
    @Published var busy = false
    private var session: String?
    private let tts = AVSpeechSynthesizer()

    func ask(_ text: String) {
        let q = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty, !busy else { return }
        question = q; answer = ""; busy = true
        tts.stopSpeaking(at: .immediate)
        Task {
            do {
                let r = try await KibaAPI.ask(q, session: session)
                session = r.session_id
                answer = r.reply
            } catch {
                answer = KibaAPI.failText(error)
            }
            busy = false
            speak(answer)
        }
    }

    func speak(_ s: String) {
        guard !s.isEmpty else { return }
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .voicePrompt)
        try? AVAudioSession.sharedInstance().setActive(true)
        let u = AVSpeechUtterance(string: s)
        u.voice = AVSpeechSynthesisVoice(language: "ko-KR")
        u.rate = AVSpeechUtteranceDefaultSpeechRate
        tts.speak(u)
    }
}

struct ContentView: View {
    @StateObject private var talk = Talk()
    @State private var input = ""

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 8) {
                Text("키바").font(.headline).foregroundStyle(.yellow)
                TextField("말로 묻기", text: $input)
                    .onSubmit { talk.ask(input); input = "" }
                if !talk.question.isEmpty {
                    Text(talk.question).font(.footnote).foregroundStyle(.secondary)
                }
                if talk.busy {
                    ProgressView().frame(maxWidth: .infinity)
                } else if !talk.answer.isEmpty {
                    Text(talk.answer).font(.body)
                    Button("다시 듣기") { talk.speak(talk.answer) }
                }
            }
        }
    }
}

@main
struct KibaWatchApp: App {
    var body: some Scene { WindowGroup { ContentView() } }
}

// ---------- 워치 시리: "시리야, 키바에게 물어보기" → "무엇을 물어볼까요?" → 시리가 키바의 답을 읽어 줌
struct AskKibaWatchIntent: AppIntent {
    static var title: LocalizedStringResource = "키바에게 물어보기"
    static var description = IntentDescription("키바에게 질문하고 답을 듣습니다")
    @Parameter(title: "질문", requestValueDialog: IntentDialog("무엇을 물어볼까요?"))
    var question: String

    func perform() async throws -> some IntentResult & ProvidesDialog {
        let text: String
        do { text = try await KibaAPI.ask(question).reply } catch { text = KibaAPI.failText(error) }
        return .result(dialog: "\(text)")
    }
}

struct KibaWatchShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: AskKibaWatchIntent(), phrases: [
            "\(.applicationName)에게 물어보기",
            "\(.applicationName)에게 물어봐",
            "\(.applicationName)야",
            "Ask \(.applicationName)"
        ], shortTitle: "키바에게 물어보기", systemImageName: "waveform")
    }
}
