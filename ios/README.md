# 키바 iOS 앱 (시연용 껍데기)

고정 주소의 키바 웹 화면(`/app/voice/?app=1&native=1`)을 WKWebView로 띄우는 앱. 화면 코드는 `web/voice`를 그대로 쓴다.

- 마이크: 앱을 처음 열 때 한 번만 묻고, 웹의 마이크 요청은 자동 허용 (Safari 허용 창 없음)
- 화면 꺼짐 방지, 세로 고정, 서버 연결이 끊기면 "서버에 연결하는 중…" 화면 후 4초마다 다시 시도
- 키바 대화는 주문을 하지 않는다 (CLAUDE.md 규칙 그대로)

## 빌드 (맥, Xcode 16 이상)
1. `ios/Secrets.xcconfig` 를 만들고 한 줄: `KIBA_TOKEN = <서버 .env의 API_TOKEN>` (커밋 안 됨)
2. `open ios/KIBA.xcodeproj` → KIBA 타깃 › Signing & Capabilities › Team에 본인 Apple ID(Personal Team) 선택
3. 아이폰 연결(이 컴퓨터 신뢰, 개발자 모드 켜기) 후 ▶ 실행
4. 처음 실행 때 아이폰 설정 › 일반 › VPN 및 기기 관리에서 개발자 앱 신뢰

명령줄: `xcodebuild -project ios/KIBA.xcodeproj -scheme KIBA -destination 'generic/platform=iOS' -allowProvisioningUpdates DEVELOPMENT_TEAM=<팀ID> build`

무료 계정 서명은 7일 동안 유효하다.
