# AIR 움짤

| 파일 | 배경 | 쓰는 곳 |
|---|---|---|
| `kiwoobara_<상태>.gif` | 흰색 | 카톡·PPT·노션 |
| `kiwoobara_<상태>.webp` | 투명 | 앱·웹·Figma |
| `air-orb_<상태>.gif` | 흰색 | 기본(캐릭터 없는) 버전 |
| `air-orb_<상태>.webp` | 투명 | 기본 버전 |

상태: `idle` 대기 · `greet` 인사 · `listening` 듣는 중 · `thinking` 생각 중 · `working` 조회 중 · `speaking` 말하는 중 · `alert` 알림 · `sleep` 잠자기 · `showcase` 전체 흐름(약 20초)

다시 만들기 (서버 실행 중):
```
node mascot/tools/record.mjs
python mascot/tools/build_gif.py
```
`frames/` 폴더는 녹화 원본이라 지워도 됩니다.
