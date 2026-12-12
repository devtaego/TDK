"""KIWOOM AIR 와이어프레임 → air-wireframe.svg (Figma에 드래그하면 편집 가능한 레이어로 열림)
실행: python wireframe/make_wireframe.py
- 화면마다 <g id="화면이름">  → Figma 레이어 이름
- 스타일은 인라인 속성만 사용 (Figma SVG 가져오기 호환)
"""
from pathlib import Path
from xml.sax.saxutils import escape

FONT = "Pretendard, Apple SD Gothic Neo, sans-serif"
W, H = 390, 844          # iPhone 15 Pro
WW, WH = 198, 242        # Apple Watch 45mm
GAP, LABEL = 90, 70
INK, SUB, LINE, FILL, BG, ACC, PINK = "#1a1a1a", "#8a8a8a", "#cfcfcf", "#ececec", "#ffffff", "#5b5bd6", "#e4007f"


class Frame:
    def __init__(self, name, x, y, w=W, h=H, dark=False):
        self.name, self.x, self.y, self.w, self.h, self.dark = name, x, y, w, h, dark
        self.out = []
        self.ink = "#ffffff" if dark else INK
        self.dy = 0

    def rect(self, x, y, w, h, r=12, fill=FILL, stroke=None, name=None, dash=False):
        s = f' stroke="{stroke}" stroke-width="1.5"' if stroke else ""
        d = ' stroke-dasharray="6 4"' if dash else ""
        n = f' id="{escape(name)}"' if name else ""
        self.out.append(f'<rect{n} x="{self.x+x}" y="{self.y+self.dy+y}" width="{w}" height="{h}" rx="{r}" fill="{fill}"{s}{d}/>')

    def circle(self, cx, cy, r, fill=FILL, stroke=None):
        s = f' stroke="{stroke}" stroke-width="1.5"' if stroke else ""
        self.out.append(f'<circle cx="{self.x+cx}" cy="{self.y+self.dy+cy}" r="{r}" fill="{fill}"{s}/>')

    def text(self, x, y, s, size=15, weight=400, color=None, anchor="start"):
        self.out.append(f'<text x="{self.x+x}" y="{self.y+self.dy+y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" '
                        f'fill="{color or self.ink}" text-anchor="{anchor}">{escape(s)}</text>')

    def line(self, x1, y1, x2, y2, color=LINE):
        self.out.append(f'<line x1="{self.x+x1}" y1="{self.y+self.dy+y1}" x2="{self.x+x2}" y2="{self.y+self.dy+y2}" stroke="{color}" stroke-width="1"/>')

    def img(self, x, y, w, h, label):  # 이미지 자리(X 표시) — 키워바라 등
        self.rect(x, y, w, h, 14, fill="none", stroke=SUB, dash=True, name=label)
        self.line(x, y, x + w, y + h, SUB); self.line(x + w, y, x, y + h, SUB)
        self.text(x + w / 2, y + h / 2 + 5, label, 12, 600, SUB, "middle")

    def note(self, x, y, n, s):  # 주석 번호 (기획 설명용, 분홍)
        self.circle(x, y, 11, "#ff4f8b")
        self.text(x, y + 4, str(n), 12, 700, "#fff", "middle")
        self.text(x + 16, y + 4, s, 11, 500, "#ff4f8b")

    # --- 공통 부품 ---
    def phone(self, dy=0):
        self.dy = 0
        self.rect(0, 0, self.w, self.h, 44, "#111" if self.dark else BG, stroke="#9a9a9a", name="frame")
        self.text(32, 34, "9:41", 15, 600)
        self.rect(self.w / 2 - 60, 11, 120, 34, 17, "#222")
        self.text(self.w - 32, 34, "▮▮▮", 12, 600, anchor="end")
        self.rect(self.w / 2 - 67, self.h - 13, 134, 5, 3, "#fff" if self.dark else "#bbb")
        self.dy = dy

    def title(self, s, y=110):
        pass  # AIR 화면 제목은 상단 헤더가 대신함

    def card(self, y, h, name=None):
        self.rect(16, y, self.w - 32, h, 18, FILL, name=name)

    def row(self, y, t, sub=None, icon=True, chev=True, toggle=None):
        if icon: self.rect(32, y + 12, 28, 28, 8, "#d6d6d6")
        tx = 72 if icon else 32
        self.text(tx, y + (24 if sub else 31), t, 16, 600)
        if sub: self.text(tx, y + 43, sub, 12, 400, SUB)
        if chev: self.text(self.w - 34, y + 32, "›", 22, 400, SUB, "end")
        if toggle is not None:
            self.rect(self.w - 82, y + 12, 50, 30, 15, ACC if toggle else "#cfcfcf")
            self.circle(self.w - (47 if toggle else 67), y + 27, 12, "#fff")

    def tabbar(self, active, fab=True):
        self.dy = 0
        self.rect(1, 50, self.w - 2, 98, 0, BG, name="AIR 헤더")
        self.text(24, 84, "‹", 26, 400); self.text(46, 84, "AIR", 18, 800)
        self.rect(84, 70, 34, 18, 4, PINK); self.text(101, 83, "음성", 10, 700, "#fff", "middle")
        self.circle(self.w - 72, 78, 12, "#f8d3e7"); self.text(self.w - 30, 84, "≡", 20, 700, anchor="end")
        tabs = ["홈", "대화", "브리핑", "알림", "설정"]
        step = (self.w - 12) / 5
        for i, t in enumerate(tabs):
            cx = 6 + step * i + step / 2
            self.text(cx, 128, t, 14, 700, INK if t == active else SUB, "middle")
            if t == active: self.rect(cx - 20, 144, 40, 3, 2, PINK)
        self.line(0, 148, self.w, 148)
        if fab: self.fab()

    def fab(self, y=None):
        y = y or self.h - 96
        self.rect(self.w - 196, y + 2, 112, 30, 15, BG, stroke=LINE); self.text(self.w - 140, y + 22, "말로 물어보세요", 11, 600, anchor="middle")
        self.img(self.w - 76, y - 14, 60, 60, "키워바라")

    def button(self, y, s, fill="#333", color="#fff", h=52):
        self.rect(16, y, self.w - 32, h, 14, fill)
        self.text(self.w / 2, y + h / 2 + 6, s, 16, 600, color, "middle")

    def svg(self, num, desc):
        head = (f'<text x="{self.x}" y="{self.y-38}" font-family="{FONT}" font-size="20" font-weight="800" fill="{INK}">{num}. {escape(self.name)}</text>'
                f'<text x="{self.x}" y="{self.y-14}" font-family="{FONT}" font-size="13" fill="{SUB}">{escape(desc)}</text>')
        return f'<g id="{escape(f"{num}. {self.name}")}">{head}{"".join(self.out)}</g>'


# ---------------- iPhone 화면 ----------------
def mts(f):
    f.phone()
    f.text(20, 86, "키움", 22, 900, PINK); f.text(72, 86, "영웅문S#", 15, 700, "#1d1f5e")
    for i in range(3): f.circle(f.w - 100 + i * 38, 80, 11, "#d6d6d6")
    for i, t in enumerate(["주식", "커뮤니티", "상품", "혜택"]): f.text(20 + [0, 50, 132, 180][i], 130, t, 17, 700, INK if i == 0 else SUB)
    f.rect(20, 140, 36, 3, 2, INK); f.line(0, 146, f.w, 146)
    f.card(160, 96, "계좌 카드"); f.text(32, 186, "위탁종합 · 평가금액", 12, 400, SUB)
    f.text(32, 220, "479,778,800원", 24, 800); f.text(32, 242, "오늘 -10,669,575원 (-2.18%)", 13, 600, "#2f6bff")
    f.rect(16, 268, f.w - 32, 86, 14, "#3b1a6e", name="AIR 배너"); f.img(26, 276, 70, 70, "키워바라")
    f.text(108, 302, "AIR 음성 비서", 17, 800, "#fff"); f.rect(232, 288, 38, 18, 4, "#fff"); f.text(251, 301, "NEW", 10, 800, PINK, "middle")
    f.text(108, 326, "키워바라가 내 투자를 말로 알려드려요", 12, 400, "#e8d9ff")
    f.card(366, 160, "메뉴 그리드")
    menus = ["주식주문", "현재가", "관심종목", "잔고", "AIR", "이벤트", "커뮤니티", "전체"]
    for i, t in enumerate(menus):
        cx = 16 + (f.w - 32) / 8 * (2 * (i % 4) + 1); cy = 386 + (i // 4) * 72
        f.rect(cx - 20, cy, 40, 40, 12, "#fde6f2" if t == "AIR" else "#e3e3e3")
        f.text(cx, cy + 58, t, 12, 600 if t == "AIR" else 500, PINK if t == "AIR" else INK, "middle")
    f.text(20, 560, "보유종목", 18, 700)
    f.card(574, 150, "보유종목")
    for i, (n, p, r) in enumerate([("SK하이닉스", "1,253,000", "-5.16%"), ("삼성전자", "188,800", "-5.02%"), ("KT&G", "141,500", "+0.95%")]):
        y = 574 + i * 50
        if i: f.line(32, y, f.w - 32, y)
        f.text(32, y + 30, n, 15, 600); f.text(f.w - 32, y + 24, p, 14, 700, "#e8344e" if r[0] == "+" else "#2f6bff", "end")
        f.text(f.w - 32, y + 41, r, 11, 500, "#e8344e" if r[0] == "+" else "#2f6bff", "end")
    f.rect(1, f.h - 98, f.w - 2, 72, 0, BG, name="영웅문 하단 메뉴"); f.line(0, f.h - 98, f.w, f.h - 98)
    for i, t in enumerate(["홈", "관심종목", "현재가", "주문", "메뉴"]):
        cx = (f.w / 5) * (i + 0.5); f.rect(cx - 11, f.h - 86, 22, 22, 6, INK if i == 0 else "#c4c4c4")
        f.text(cx, f.h - 48, t, 11, 600, INK if i == 0 else SUB, "middle")
    f.fab(f.h - 190)
    f.note(108, 555, 0, "배너·AIR 메뉴 → AIR 홈 / 키워바라 → 라이브 대화")



def home(f):
    f.phone(40)
    f.title("홈")
    f.text(f.w / 2, 158, "AIR에 오신 것을 환영합니다", 22, 800, anchor="middle")
    f.text(f.w / 2, 182, "애플워치나 이어폰으로 내 투자를 듣고 물어보세요", 12, 400, SUB, "middle")
    f.rect(84, 204, 104, 124, 30, "#2a2a2a"); f.img(104, 226, 64, 70, "키워바라")
    f.rect(206, 196, 100, 160, 22, "#2a2a2a")
    for i, (x, w) in enumerate([(250, 48), (214, 70), (258, 40)]):
        f.rect(x, 222 + i * 34, w, 24, 10, ACC if i != 1 else "#555")
    f.text(136, 346, "워치", 11, 400, SUB, "middle"); f.text(256, 372, "iPhone", 11, 400, SUB, "middle")
    f.card(386, 84, "라이브 대화 카드"); f.rect(32, 400, 56, 56, 16, ACC)
    f.text(102, 422, "라이브 대화", 18, 700); f.text(102, 444, "키워바라에게 말로 물어보세요", 12, 400, SUB)
    f.card(482, 72, "다음 브리핑 카드"); f.circle(54, 518, 20, "#bdbdbd")
    f.text(86, 512, "내일 07:00 아침 브리핑", 16, 700); f.text(86, 532, "해외 증시 · 보유 종목 · 오늘 일정", 12, 400, SUB)
    f.text(20, 588, "내 자산", 19, 700)
    f.card(602, 110, "자산 요약"); f.text(32, 636, "4.80억 원", 24, 800); f.text(f.w - 32, 636, "오늘 -2.18%", 14, 600, "#2f6bff", "end")
    for i in range(2): f.line(32, 656 + i * 26, f.w - 32, 656 + i * 26); f.text(32, 676 + i * 26, ["SK하이닉스", "삼성전자"][i], 13)
    f.note(330, 430, 1, "탭 → 라이브")
    f.tabbar("홈")


def chat_list(f):
    f.phone(40)
    f.rect(16, 132, f.w - 32, 44, 22, "#e3e3e3"); f.rect(19, 135, (f.w - 38) / 2, 38, 19, "#fff")
    f.text(f.w / 4 + 8, 160, "대화", 14, 600, anchor="middle"); f.text(f.w * 3 / 4 - 8, 160, "Watch에서", 14, 600, anchor="middle")
    f.card(192, 84, "라이브 대화 카드"); f.rect(32, 206, 56, 56, 16, ACC)
    f.text(102, 228, "라이브 대화", 18, 700); f.text(102, 250, "말하고 즉시 답변을 들어요", 12, 400, SUB)
    f.text(20, 304, "대화는 이 기기에만 저장돼요. ＋로 새 대화", 12, 400, SUB)
    f.card(322, 216, "대화 기록")
    for i, (t, s) in enumerate([("내 종목 어때?", "오늘 17:26 · 4개 메시지"), ("네이버 공시 있어?", "어제 08:12 · 2개 메시지"), ("미국 증시 어땠어", "12/4 07:03 · 6개 메시지"), ("라이브 대화", "12/3 23:01 · 8개 메시지")]):
        if i: f.line(72, 322 + i * 54, f.w - 16, 322 + i * 54)
        f.row(322 + i * 54, t, s)
    f.note(40, 580, 2, "기록 없으면: 말풍선 아이콘 + ‘대화 없음’")
    f.tabbar("대화")


def chat_thread(f):
    f.phone(100); f.circle(44, 78, 22); f.rect(110, 56, 170, 44, 22); f.text(195, 83, "설명: 일반 ▾", 14, 600, ACC, "middle"); f.circle(f.w - 44, 78, 22)
    f.card(116, 70, "라이브 대화 카드"); f.rect(30, 128, 46, 46, 13, ACC); f.text(90, 150, "라이브 대화", 16, 700); f.text(90, 170, "말하고 즉시 답변을 들어요", 12, 400, SUB)
    f.rect(f.w - 196, 206, 180, 44, 20, ACC); f.text(f.w - 30, 233, "내 종목 어때?", 15, 500, "#fff", "end")
    f.rect(16, 266, 290, 110, 20, "#e6e6e6")
    for i, s in enumerate(["총 평가금액은 약 4억 8천만 원이고,", "오늘 1,060만 원 내렸어요. 가장 많이", "오른 종목은 KT&G로, 0.95% 올랐어요."]):
        f.text(32, 296 + i * 24, s, 14)
    f.text(20, 400, "키움 데이터 · 조회: get_portfolio · 설명: 일반", 11, 500, ACC)
    f.rect(0, f.h - 170, f.w, 72, 0, "#f4f4f4", name="입력창")
    f.circle(40, f.h - 134, 23, ACC); f.rect(72, f.h - 157, f.w - 144, 46, 23, "#e3e3e3"); f.text(92, f.h - 128, "메시지…", 15, 400, SUB); f.circle(f.w - 40, f.h - 134, 23, "#9a9a9a")
    f.note(30, f.h - 186, 3, "마이크 → 라이브 대화로 전환")
    f.tabbar("대화", fab=False)


def watch_tab(f):
    f.phone(40)
    f.rect(16, 132, f.w - 32, 44, 22, "#e3e3e3"); f.rect(f.w / 2, 135, (f.w - 38) / 2, 38, 19, "#fff")
    f.text(f.w / 4 + 8, 160, "대화", 14, 600, anchor="middle"); f.text(f.w * 3 / 4 - 8, 160, "Watch에서", 14, 600, anchor="middle")
    f.rect(100, 200, 190, 228, 52, "#2a2a2a"); f.rect(109, 209, 172, 210, 44, "#000")
    f.text(130, 236, "AIR", 12, 700, "#ff4f8b"); f.text(260, 236, "9:41", 12, 600, "#fff", "end")
    f.img(145, 246, 100, 110, "키워바라"); f.text(195, 376, "무엇이 궁금하세요?", 12, 600, "#fff", "middle")
    f.rect(165, 388, 60, 22, 11, "#e33"); f.text(195, 403, "■ 중지", 10, 600, "#fff", "middle")
    f.text(f.w / 2, 456, "워치에서 탭하거나 동작 버튼을 누르면 바로 들어요", 12, 400, SUB, "middle")
    f.rect(16, 472, f.w - 32, 38, 19, "#e3e3e3")
    for i, s in enumerate(["대기", "듣기", "생각", "말하기", "알림"]): f.text(52 + i * 72, 496, s, 13, 600, anchor="middle")
    f.card(526, 56); f.row(526, "워치에서 한 대화", "워치 대화도 여기에 함께 기록돼요", chev=False)
    f.note(30, 600, 4, "키워바라 상태 미리보기")
    f.tabbar("대화")


def brief(f):
    f.phone(40)
    f.rect(16, 132, f.w - 32, 44, 22, "#e3e3e3"); f.rect(19, 135, (f.w - 38) / 2, 38, 19, "#fff")
    f.text(f.w / 4 + 8, 160, "평일", 14, 600, anchor="middle"); f.text(f.w * 3 / 4 - 8, 160, "주말", 14, 600, anchor="middle")
    f.card(192, 280, "알람 목록")
    for i, (t, n, d, on) in enumerate([("07:00", "아침 브리핑", "해외 증시 · 보유 종목 · 일정", True), ("12:10", "점심 브리핑", "오전 시장 · 자산 변동", True),
                                       ("18:30", "장 마감 브리핑", "장 마감 · 오늘 투자 결과", True), ("23:00", "취침 전 브리핑", "미국 증시 · 관심 종목", False)]):
        y = 192 + i * 70
        if i: f.line(32, y, f.w - 32, y)
        f.text(32, y + 44, t, 24, 700); f.text(124, y + 32, n, 15, 600); f.text(124, y + 51, d, 11, 400, SUB)
        f.rect(f.w - 82, y + 20, 50, 30, 15, ACC if on else "#cfcfcf"); f.circle(f.w - (47 if on else 67), y + 35, 12, "#fff")
    f.rect(16, 488, 210, 52, 14, "#333"); f.text(121, 520, "▶ 지금 브리핑 듣기", 15, 600, "#fff", "middle")
    f.rect(236, 488, f.w - 252, 52, 14, "#ddd"); f.text(236 + (f.w - 252) / 2, 520, "알람 미리보기", 14, 600, anchor="middle")
    f.text(20, 580, "아침 브리핑", 19, 700)
    f.card(596, 150, "브리핑 항목")
    for i, (tag, t) in enumerate([("자산 영향", "SK하이닉스 -5.16%, 자산 -820만 원"), ("공시", "삼성전자 자기주식 취득 결정"), ("해외", "나스닥100 +0.4%")]):
        y = 596 + i * 50
        if i: f.line(32, y, f.w - 32, y)
        f.rect(32, y + 15, 58, 22, 6, "#ddd"); f.text(61, y + 30, tag, 10, 700, anchor="middle"); f.text(100, y + 31, t, 13)
        f.circle(f.w - 48, y + 26, 15, "#e0ddfb")
    f.note(30, 470, 5, "항목은 중요도 순 · ▶ 개별 재생")
    f.tabbar("브리핑")


def alerts(f):
    f.phone(40)
    f.card(132, 70); f.row(140, "중요 변화 알림", "이상 변동·주요 공시 시 워치 진동", chev=False, toggle=True)
    f.text(20, 244, "지금 확인된 변화", 19, 700)
    f.card(260, 300, "알림 목록")
    for i, (tag, t, d) in enumerate([("이상 변동", "SK하이닉스 평소보다 크게 하락", "평소 하루 변동의 3배 · -5.16%"),
                                     ("공시", "네이버 타법인주식 취득", "보유 종목 관련 주요 공시"),
                                     ("뉴스", "반도체 업황 관련 보도", "보유 비중 18% 종목 관련")]):
        y = 260 + i * 100
        if i: f.line(32, y, f.w - 32, y)
        f.rect(32, y + 18, 64, 22, 6, "#ddd"); f.text(64, y + 33, tag, 10, 700, anchor="middle")
        f.text(108, y + 34, t, 15, 600); f.text(108, y + 56, d, 12, 400, SUB)
        f.rect(108, y + 68, 150, 22, 11, "#e0ddfb"); f.text(183, y + 83, "음성으로 자세히 듣기", 11, 600, ACC, "middle")
    f.text(20, 590, "평소 움직임과 비교해 크게 움직인 종목,", 12, 400, SUB)
    f.text(20, 608, "내 자산에 영향 주는 뉴스·공시만 골라요.", 12, 400, SUB)
    f.note(30, 640, 6, "이미 알린 건 다시 안 알림")
    f.tabbar("알림")


def settings(f):
    f.phone(40)
    f.card(116, 110, "지원 기기"); f.text(32, 146, "AIR는 이런 기기에서 들을 수 있어요", 15, 700)
    for i in range(3): f.rect(32 + i * 54, 162, 38, 38, 10, "#d6d6d6")
    f.card(238, 60, "계좌 연결"); f.circle(50, 268, 16, "#c9b6f2"); f.text(78, 264, "영웅문 계좌 연결됨", 15, 700); f.text(78, 283, "실시간 키움 데이터", 11, 400, SUB)
    f.text(32, 330, "빠른 접근", 13, 500, SUB)
    f.card(342, 216, "빠른 접근")
    for i, (t, s) in enumerate([("시계 페이스에 추가", "시계 화면에서 바로 대화"), ("Ultra 동작 버튼", "한 번 눌러 키워바라 부르기"), ("워치 글자 크기", "특대 · 크게 · 중간 · 작게"), ("워치 대화 시작 방식", "새로 · 이어서 · 바로 질문")]):
        if i: f.line(72, 342 + i * 54, f.w - 16, 342 + i * 54)
        f.row(342 + i * 54, t, s)
    f.text(32, 584, "듣는 방식", 13, 500, SUB)
    f.card(596, 150, "듣는 방식")
    f.text(32, 622, "설명 방식", 15, 600)
    f.rect(32, 634, f.w - 64, 34, 17, "#e3e3e3"); f.rect(32 + (f.w - 64) / 3, 636, (f.w - 64) / 3, 30, 15, "#fff")
    for i, s in enumerate(["쉬움", "일반", "투자자"]): f.text(32 + (f.w - 64) / 6 * (2 * i + 1), 656, s, 13, 600, anchor="middle")
    f.line(32, 684, f.w - 32, 684); f.text(32, 712, "목소리", 15, 600); f.rect(f.w - 152, 694, 120, 30, 8, "#e3e3e3")
    f.text(32, 738, "말하기 속도 · 알람 시간 · 관심 종목 ↓", 11, 400, SUB)
    f.note(150, 326, 7, "스마트홈·카플레이 제외")
    f.tabbar("설정")


def live(f, mode):
    f.phone()
    f.circle(40, 84, 18, "#333"); f.circle(f.w - 40, 84, 18, "#ccc"); f.text(f.w - 40, 90, "✕", 16, 700, INK, "middle")
    label = {"listen": "듣는 중", "speak": "말하는 중", "brief": "아침 브리핑 2/5"}[mode]
    f.text(f.w / 2 - 20, 136, label, 20, 600, anchor="middle"); f.rect(f.w / 2 + 50, 128, 80, 6, 3, "#444"); f.rect(f.w / 2 + 50, 128, 44, 6, 3, "#b9a2ff")
    f.img(f.w / 2 - 66, 160, 132, 128, "키워바라")
    lines = {
        "listen": [("ai", "안녕하세요, 키워바라예요. 무엇이 궁금하세요?"), ("me", "삼성전자 지금 얼마야")],
        "speak": [("me", "삼성전자 지금 얼마야"), ("ai", "삼성전자는 지금 7만 1천300 원, 오늘 1.2%"), ("ai2", "올랐어요. 보유하신 30주 기준 수익률은"), ("ai2", "3.4% 수익이에요.")],
        "brief": [("ai", "좋은 아침이에요. 밤사이 나스닥은 0.4%"), ("ai2", "올랐어요."), ("ai", "보유 종목 중 SK하이닉스가 어제 5.2%"), ("ai2", "내려 자산이 820만 원 줄었어요.")],
    }[mode]
    y = 330
    for role, s in lines:
        if role == "me": f.text(f.w - 22, y, s, 16, 400, "#9a9a9a", "end"); y += 40
        else: f.text(22, y, s, 17, 400, "#fff"); y += 26 if role in ("ai", "ai2") else 40
    f.text(f.w / 2, f.h - 196, "00:18", 16, 500, "#9a9a9a", "middle")
    f.button(f.h - 170, {"listen": "■ 말하기 끝", "speak": "▶▶ 답변 건너뛰기", "brief": "▶▶ 다음 소식"}[mode], "#474761")
    f.button(f.h - 106, "■ 정지", "#a52a2a")
    f.note(24, f.h - 240, 8 if mode == "listen" else 9, {"listen": "음성 인식 중간 결과 표시 · 마이크 없으면 입력창",
                                                         "speak": "말 걸면 끼어들기(추가 구현)", "brief": "브리핑 중 언제든 질문 · ‘그만’으로 종료"}[mode])


def call(f):
    f.phone()
    f.text(f.w / 2, 120, "AIR 브리핑", 15, 400, "#bbb", "middle"); f.text(f.w / 2, 162, "아침 브리핑", 32, 600, "#fff", "middle")
    f.text(f.w / 2, 190, "키워바라가 전화했어요", 14, 400, "#bbb", "middle")
    f.img(f.w / 2 - 75, 250, 150, 150, "키워바라 (알림)")
    f.circle(100, f.h - 150, 38, "#ff3b30"); f.circle(f.w - 100, f.h - 150, 38, "#34c759")
    f.text(100, f.h - 94, "나중에", 13, 500, "#fff", "middle"); f.text(f.w - 100, f.h - 94, "받기", 13, 500, "#fff", "middle")
    f.note(24, f.h - 230, 10, "나중에 → 10분 뒤 다시 · 근무 중엔 진동만")


# ---------------- Apple Watch 화면 ----------------
def watch(f, state):
    f.rect(0, 0, f.w, f.h, 52, "#000", stroke="#9a9a9a", name="frame")
    f.text(24, 30, "AIR", 12, 700, "#ff4f8b"); f.text(f.w - 24, 30, "9:41", 12, 600, "#fff", "end")
    f.img(f.w / 2 - 52, 42, 104, 108, "키워바라")
    cap = {"idle": "무엇이 궁금하세요?", "listen": "듣는 중…", "answer": "삼성전자 +1.2%", "alert": "새 공시가 있어요!"}[state]
    f.text(f.w / 2, 172, cap, 14, 700, "#fff", "middle")
    btn = {"idle": ("탭해서 말하기", "#5b5bd6"), "listen": ("■ 중지", "#e33"), "answer": ("더 물어보기", "#5b5bd6"), "alert": ("듣기", "#34c759")}[state]
    f.rect(f.w / 2 - 54, 192, 108, 30, 15, btn[1]); f.text(f.w / 2, 212, btn[0], 12, 600, "#fff", "middle")


PHONES = [
    ("영웅문S# 메인", mts, "AIR 진입점: 배너 · 메뉴 · 키워바라 플로팅 버튼"),
    ("홈", home, "라이브 대화 · 다음 브리핑 · 내 자산 · 제안 질문"),
    ("대화 목록", chat_list, "대화 기록 · Watch 탭 전환"),
    ("대화 스레드", chat_thread, "텍스트로 묻고 답 보기 · 설명 방식 전환"),
    ("Watch에서", watch_tab, "워치 화면 미리보기 · 워치 대화 기록"),
    ("브리핑", brief, "평일/주말 알람 · 지금 듣기 · 항목"),
    ("알림", alerts, "이상 변동 · 공시 · 뉴스"),
    ("설정", settings, "빠른 접근 · 알람 · 설명 방식 · 목소리"),
    ("라이브 대화 - 듣기", lambda f: live(f, "listen"), "STT 듣는 중"),
    ("라이브 대화 - 답변", lambda f: live(f, "speak"), "TTS 답변 중"),
    ("라이브 대화 - 브리핑", lambda f: live(f, "brief"), "예약 브리핑 재생"),
    ("전화형 알람", call, "설정 시간에 전화처럼 울림"),
]
WATCHES = [("워치 - 대기", "idle"), ("워치 - 듣기", "listen"), ("워치 - 답변", "answer"), ("워치 - 알림", "alert")]
DARK = {"라이브 대화 - 듣기", "라이브 대화 - 답변", "라이브 대화 - 브리핑", "전화형 알람"}

COLS = 6  # 12개 → 2줄
parts, x0, y0 = [], 60, 200
for i, (name, fn, desc) in enumerate(PHONES):
    f = Frame(name, x0 + (i % COLS) * (W + GAP), y0 + (i // COLS) * (H + LABEL + GAP), dark=name in DARK)
    fn(f); parts.append(f.svg(i, desc))
wy = y0 + 2 * (H + LABEL + GAP) + 20
for j, (name, st) in enumerate(WATCHES):
    f = Frame(name, x0 + j * (WW + GAP), wy, WW, WH, dark=True)
    watch(f, st); parts.append(f.svg(len(PHONES) + j, "Apple Watch 45mm"))

TW, TH = x0 * 2 + COLS * W + (COLS - 1) * GAP, wy + WH + 80
title = (f'<text x="{x0}" y="70" font-family="{FONT}" font-size="34" font-weight="800" fill="{INK}">KIWOOM AIR 와이어프레임</text>'
         f'<text x="{x0}" y="102" font-family="{FONT}" font-size="15" fill="{SUB}">영웅문S# 음성 비서 · iPhone 12화면 + Apple Watch 4화면 · 분홍 번호는 기획 주석 · 점선 X는 키워바라 이미지 자리</text>')
svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{TW}" height="{TH}" viewBox="0 0 {TW} {TH}">'
       f'<rect width="{TW}" height="{TH}" fill="#f7f7f8"/>{title}{"".join(parts)}</svg>')
out = Path(__file__).with_name("air-wireframe.svg")
out.write_text(svg, encoding="utf-8")
print(out, TW, TH, len(parts), "frames")
