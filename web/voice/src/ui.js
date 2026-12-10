{
const A = window.Air, SL = A.SLOTS;
// 말투: 설명 방식 '쉽게'는 올랐어요·떨어졌어요, 그 외는 상승했어요·하락했어요 (서버 speech.tone과 같은 규칙)
const TONE = [['올랐어요', '상승했어요'], ['떨어졌어요', '하락했어요'], ['내렸어요', '하락했어요'], ['올랐고', '상승했고'], ['떨어졌고', '하락했고'], ['내렸고', '하락했고'], ['올랐습니다', '상승했습니다'], ['떨어졌습니다', '하락했습니다'], ['내렸습니다', '하락했습니다'], ['올랐는데', '상승했는데'], ['떨어졌는데', '하락했는데'], ['올랐지만', '상승했지만'], ['떨어졌지만', '하락했지만'], ['% 올라 ', '% 상승해 '], ['% 떨어져 ', '% 하락해 '], ['% 내려 ', '% 하락해 ']];
function toneC(t) { if (!t || (typeof S !== 'undefined' && S.mode === 'easy')) return t; for (const [x, y] of TONE) t = t.split(x).join(y); return t; }
{ const c0 = A.converse, b0 = A.briefing; A.converse = function () { const r = c0.apply(this, arguments); if (r && r.say) r.say = toneC(r.say); return r; }; A.briefing = function () { const b = b0.apply(this, arguments); if (b && b.segs) b.segs.forEach(g => { g.t = toneC(g.t); }); return b; }; }
const ORDER = ['morning', 'commute', 'work', 'lunch', 'evening', 'night', 'sat', 'sun'];
const ML = { easy: '쉽게', normal: '자세히' };  // 설명 방식 두 가지: 쉽게(전문 용어 없이 일상적인 말로) / 자세히(퍼센트·평균 단가까지 자연스러운 문장). 예전 '투자자'는 '자세히'로
const INFO = [['overseas', '해외 증시'], ['hold', '보유 종목'], ['watch', '관심 종목'], ['news', '뉴스·공시'], ['sched', '경제 일정']];
const WL = [['035720', '카카오'], ['012450', '한화에어로스페이스'], ['엔비디아', '엔비디아'], ['테슬라', '테슬라']];
const DAYS = ['월', '화', '수', '목', '금', '토', '일'];
window.KIBA_S = () => S;  // 점검 스크립트용 (상태 읽기)
const S = {
  screen: 'home', slot: 'commute', clock: { day: '평일', time: '08:20' }, mode: 'normal', sound: true,
  set: {
    alarms: { morning: { on: true, t: '06:30' }, lunch: { on: true, t: '12:20' }, evening: { on: true, t: '18:40' }, night: { on: true, t: '23:00' }, sat: { on: true, t: '11:00' }, sun: { on: true, t: '20:00' } },
    days: ['월', '화', '수', '목', '금'], info: { overseas: true, hold: true, watch: true, news: true, sched: true },
    watchList: ['035720', '012450', '엔비디아', '테슬라'], voice: 'b:', rate: 1.0, alertOn: true, handsfree: true, voiceBarge: true, workQuiet: true, followSilent: true, quietType: true, workFrom: '09:00', workTo: '18:00'
  },
  delivered: {}, history: [], ring: null, noti: null, talk: null, rows: null,
  listening: false, interim: '', note: '', speaking: false, autoMiss: 0, auto: false
};
let SAMPLE = null, DICT = null, TTSC = null;
const CV = [['buttery', '부드러운'], ['airy', '산뜻한'], ['glassy', '맑은'], ['rounded', '차분한']];
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const $ = id => document.getElementById(id);
// 화면 글자에서 비속어 가리기 (12/10: 받아쓰기가 '두 호가'를 비속어로 적음). '시발점'·'1조까지'·'영향을 미친' 같은 말은 그대로
const PROF = /(좆\s?까|좃\s?까|좆|좃|씨발|씨빨|씨바|시발(?!점)|시빨|ㅅㅂ|ㅆㅂ|병신|븅신|빙신|개새끼|개새|새끼|지랄|존나|졸라|엿\s?먹|(?<![0-9일이삼사오육칠팔구십백천만억\d])조까(?!지))/g;
const unprof = s => s.replace(PROF, w => '○'.repeat(w.replace(/\s/g, '').length));
const esc = s => unprof(String(s == null ? '' : s)).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const snap = () => SL[S.slot].snap;
const opts = () => ({ mode: S.mode, info: S.set.info, hold: S.set.info.hold, watch: S.set.info.watch, news: S.set.info.news, watchList: S.set.watchList.concat(S.set.watchList.map(wlName)) });
// 관심 종목: 이 기기에 저장(kiba-wl) + 서버 설정 watchlist에도 보냄 (브리핑·대화가 같은 종목을 보게)
const WL_US = { '엔비디아': 'NVDA', '테슬라': 'TSLA' };
function wlName(c) { const w = WL.find(x => x[0] === c); return (S.set.wlNames || {})[c] || (w ? w[1] : c); }
function wlSrv(c) { return /^\d[0-9A-Z]{5}$/.test(c) ? c : WL_US[c] || (/^[A-Z][A-Z.]{0,5}$/.test(c) ? c : null); }
function keepWlq() { const i = $('wlq'); if (i && document.activeElement !== i) { i.focus(); try { i.setSelectionRange(i.value.length, i.value.length); } catch (e) { } } }
function wlSave() {
  try { localStorage.setItem('kiba-wl', JSON.stringify({ list: S.set.watchList, names: S.set.wlNames || {} })); } catch (e) { }
  if (!API.on) return;
  fetch('/v1/users/' + API.user + '/settings', { headers: apiH() }).then(r => r.ok ? r.json() : null).then(cur => {
    if (!cur) return; cur.watchlist = [...new Set(S.set.watchList.map(wlSrv).filter(Boolean))];
    return fetch('/v1/users/' + API.user + '/settings', { method: 'PUT', headers: apiH(), body: JSON.stringify(cur) });
  }).then(() => { Object.keys(PV).forEach(k => { if (/^brief/.test(k)) delete PV[k]; }); }).catch(() => { });
}
try { const w = JSON.parse(localStorage.getItem('kiba-wl') || 'null'); if (w && Array.isArray(w.list)) { S.set.watchList = w.list.slice(0, 10); S.set.wlNames = w.names || {}; } } catch (e) { }
const sign = (v, f) => (v > 0 ? '+' : v < 0 ? '−' : '') + f(Math.abs(v));
const cls = v => v > 0 ? 'up' : v < 0 ? 'dn' : '';
const MICSVG = '<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true"><path d="M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM5 11a7 7 0 0 0 14 0M12 18v3"/></svg>';
const PH = '<svg width="28" height="28" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M6.6 10.8a15 15 0 0 0 6.6 6.6l2.2-2.2a1 1 0 0 1 1-.25 11.4 11.4 0 0 0 3.6.57 1 1 0 0 1 1 1V20a1 1 0 0 1-1 1A17 17 0 0 1 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1c0 1.25.2 2.45.57 3.57a1 1 0 0 1-.25 1z"/></svg>';

// ---------- 소리
let AC = null, ringT = null;
function ac() { if (!AC) AC = new (window.AudioContext || window.webkitAudioContext)(); AC.resume && AC.resume(); return AC; }
function tone(f, t0, d, v) { const c = AC, o = c.createOscillator(), g = c.createGain(); o.frequency.value = f; g.gain.setValueAtTime(0, t0); g.gain.linearRampToValueAtTime(v || .1, t0 + .02); g.gain.setValueAtTime(v || .1, t0 + d - .05); g.gain.linearRampToValueAtTime(0, t0 + d); o.connect(g); g.connect(c.destination); o.start(t0); o.stop(t0 + d); }
function startRing() { stopRing(); if (!S.sound) return; try { ac(); const once = () => { const t = AC.currentTime; [0, .45].forEach(o => { tone(880, t + o, .32); tone(1320, t + o, .32, .05); }); }; once(); ringT = setInterval(once, 2000); } catch (e) { } }
function stopRing() { clearInterval(ringT); ringT = null; }
// 알림 진동: 앱은 진짜 진동(앱 7판, 옛 앱은 묵직한 톡), 웹은 navigator.vibrate. quiet(근무 중·무음 모드)면 '삐삐' 소리 없이 진동만
// 무음 모드에서 소리 대신 짧은 '톡' 진동 (호출어 알아들음·답 나옴). 진동 모터 패턴(buzz)보다 짧고 약함
function tick() { try { if (NATIVE && window.webkit.messageHandlers.haptic) window.webkit.messageHandlers.haptic.postMessage('medium'); else if (navigator.vibrate) navigator.vibrate(40); } catch (e) { } }
function buzz(quiet) { try { if (NATIVE && window.webkit.messageHandlers.haptic) window.webkit.messageHandlers.haptic.postMessage(window.KIBA_APPV >= 7 ? 'vibrate' : 'heavy'); else if (navigator.vibrate) navigator.vibrate([180, 90, 180]); } catch (e) { } if (quiet || !S.sound || silentNow()) return; try { ac(); const t = AC.currentTime; tone(150, t, .16, .25); tone(150, t + .26, .16, .25); } catch (e) { } }

// ---------- 파형: 소리가 있을 때만 움직임
let pulseT = null, spkT = null;
function pulse(strong) {
  if (MIC.on && strong !== false && (S.listening || S.awake)) return;
  const bars = document.querySelectorAll('#scr .wave i');
  bars.forEach((b, i) => { const c = 1 - Math.abs(i - bars.length / 2) / (bars.length / 1.6); b.style.transform = 'scaleY(' + Math.max(.15, Math.min(1, (.25 + Math.random() * .75) * (.55 + c * .6) * (strong === false ? .6 : 1))).toFixed(2) + ')'; });
  clearTimeout(pulseT); pulseT = setTimeout(() => bars.forEach(b => { b.style.transform = 'scaleY(.15)'; }), 260);
}
function speakPulse(on) { clearInterval(spkT); spkT = null; if (on) spkT = setInterval(() => { if (S.speaking) pulse(false); else { clearInterval(spkT); spkT = null; } }, 150); }

// ---------- 내가 말할 때 잘 듣고 있는지 보여주기: 목소리 크기 표시 + 받아쓰는 글자를 실시간으로 크게
function hearText() {
  if (S.interim) return '<i class="dot ok"></i>받아쓰는 중';
  if (!MIC.on || MIC.floor == null) return '<i class="dot"></i>듣고 있어요';
  const d = MIC.db - MIC.floor;
  return d > 9 ? '<i class="dot ok"></i>잘 들려요' : d > 4 ? '<i class="dot low"></i>조금 더 크게 말해 주세요' : '<i class="dot"></i>듣고 있어요 · 말씀하세요';
}
function hearTick(lv) {
  const m = document.querySelector('#scr .mic, #scr .kact.on'); if (m) m.style.setProperty('--lv', lv.toFixed(2)); const hz = document.querySelector('#scr .hearing'); if (hz) hz.style.setProperty('--lv', lv.toFixed(2));
  const h = document.getElementById('hearst'); if (h && Date.now() - (hearTick.t || 0) > 150) { hearTick.t = Date.now(); const x = hearText(); if (h.innerHTML !== x) h.innerHTML = x; }
}

// ---------- 말로 끼어들기: 키바가 말하는 동안 마이크 레벨이 키바 목소리(스피커 울림) 수준보다 확 커지면 멈추고 듣기
// 이어폰(에어팟)이면 울림이 거의 없어 잘 맞고, 스피커면 울림 기준을 따라 올라가서 조금 크게 말해야 해요.
function bargeTick(db) {
  MIC.echo = MIC.echo || []; MIC.echo.push(db); if (MIC.echo.length > 40) MIC.echo.shift();
  if (Date.now() - (S.saidAt || 0) < 700 || MIC.echo.length < 10) return;
  const so = MIC.echo.slice().sort((a, b) => a - b), base = so[Math.floor(so.length * 0.5)];
  const hot = db > Math.max(MIC.floor + 15, base + 10) && db > -55;
  MIC.hot = hot ? (MIC.hot || 0) + 1 : Math.max(0, (MIC.hot || 0) - 1);
  if (MIC.hot >= 6) { MIC.hot = 0; MIC.echo = []; voiceBarge(); }
}
// 말소리 감지 시 잠깐 낮추기: 키바가 말하는 중 마이크 소리가 키바 목소리 울림보다 확 커지면 1.6초 동안 소리를 줄이거나 멈춰서
// 받아쓰기가 "키바야"를 깨끗하게 듣게 함. 그 사이 "키바야"가 안 들리면 그대로 이어서 말함 (아이폰은 소리·마이크 충돌이 있어 제외)
// iOS 앱 껍데기(ios/)로 열면 ?native=1: 마이크는 앱 권한으로 받았으니 웹의 허용 안내를 건너뜀
const NATIVE = window.KIBA_NATIVE = /[?&]native=1/.test(location.search) && !!(window.webkit && window.webkit.messageHandlers);
// 앱은 마이크 권한을 window.KIBA_MIC('granted'|'denied'|'undetermined')로 알려 주고, 바뀌면 kibaMic(state)를 부름
window.kibaMic = st => { window.KIBA_MIC = st; try { st = micOk() ? 'granted' : micDen() ? 'denied' : 'undetermined'; if (st !== 'granted') { contStop(); if (S.wakeOn) wakeOff(''); if (S.listening) { S.listening = false; try { DICT && DICT.stop().catch(() => { }); } catch (x) { } } } if (S.micGuide && st === 'granted') { S.micGuide = null; S.note = '마이크가 켜졌어요. “키바야”라고 불러 보세요.'; setTimeout(() => { S.note = ''; renderPhone(); }, 3000); setTimeout(standbyOn, 50); } else if (st === 'denied' && S.micGuide === 'ask') S.micGuide = 'deny'; render(); } catch (e) { } };
const nativeMsg = (n, v) => { try { window.webkit.messageHandlers[n].postMessage(v || ''); return true; } catch (e) { return false; } };
// 앱(새 버전)은 마이크와 아이폰 음성 인식을 둘 다 허용해야 키바를 쓸 수 있음. 하나라도 거절이면 설정으로 안내
const nsrNeed = () => NATIVE && !!(window.webkit.messageHandlers.stt) && !!window.KIBA_SR;
function micDen() { return window.KIBA_MIC === 'denied' || (nsrNeed() && window.KIBA_SR === 'denied'); }
function micOk() { if (NATIVE && window.KIBA_MIC) return window.KIBA_MIC === 'granted' && (!nsrNeed() || window.KIBA_SR === 'granted'); try { return localStorage.getItem('kiba-micok') === '1'; } catch (e) { return false; } }
const IOS = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
const STANDALONE = !!(navigator.standalone || (window.matchMedia && matchMedia('(display-mode: standalone)').matches));  // 홈 화면 아이콘으로 연 경우 (주소창 가가 버튼이 없음)
function duckTick(db) {
  MIC.echo = MIC.echo || []; MIC.echo.push(db); if (MIC.echo.length > 40) MIC.echo.shift();
  if (S.ducked || Date.now() - (S.saidAt || 0) < 500 || MIC.echo.length < 8 || MIC.floor == null) return;
  const so = MIC.echo.slice().sort((a, b) => a - b), base = so[Math.floor(so.length * 0.5)];
  const hot = db > Math.max(MIC.floor + 12, base + 7) && db > -58;
  MIC.hot = hot ? (MIC.hot || 0) + 1 : Math.max(0, (MIC.hot || 0) - 1);
  if (MIC.hot >= 3) { MIC.hot = 0; duck(true); }
}
function duck(on) {
  clearTimeout(S.duckT); S.ducked = on;
  const aus = [typeof TTSA !== 'undefined' && TTSA.au, REC.au].filter(Boolean);
  if (on) { aus.forEach(a => { a._v = a.volume; a.volume = 0.12; }); try { if (speechSynthesis.speaking) speechSynthesis.pause(); } catch (e) { } S.duckT = setTimeout(() => duck(false), 1600); }
  else { aus.forEach(a => { a.volume = a._v != null ? a._v : 1; }); try { if (speechSynthesis.paused) speechSynthesis.resume(); } catch (e) { } }
}
function voiceBarge() {
  if (!S.talk || S.listening || S.wakeOn) return;
  S.talk.cap = '말소리가 들려서 잠깐 멈췄어요. 말씀하세요. 아니면 "이어서"라고 해 주세요.'; S.barged = Date.now(); listen();
}

// ---------- 잡음 체크: 마이크 레벨로 주변 소음 바닥값을 재고, 실제 말소리가 있을 때만 파형·인식을 받음
// 아이폰(앱·사파리)은 에코 제거를 켜면 '통화 모드'가 돼서 볼륨 버튼이 통화 음량을 조절하고 키바 목소리가 작아짐 → 일반 녹음으로 엶
const micAudio = () => ({ audio: IOS || NATIVE ? { echoCancellation: false, noiseSuppression: false, autoGainControl: false } : { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
const MIC = { echo: [], hot: 0, on: false, blocked: false, db: -90, floor: null, hist: [], voiced: false, peak: -90, t: null, st: null, ctx: null, an: null, buf: null, lastUi: 0 };
const noiseLv = f => f == null ? '' : f < -58 ? '조용함' : f < -46 ? '보통' : '시끄러움';
function micStart(manual) {
  if (IOS && !manual) return Promise.resolve(false);  // 아이폰: 소리 크기 재기용 마이크를 따로 열지 않음 (허용 창이 한 번 더 뜨고, 받아쓰기와 마이크를 다퉈 끊기는 원인)
  if (MIC.on) { if (manual) { MIC.hist = []; MIC.floor = null; S.note = '주변 소음을 다시 재고 있어요. 2초만 조용히 계세요.'; render(); setTimeout(() => { S.note = ''; render(); }, 2500); } return Promise.resolve(true); }
  if (MIC.blocked && !manual) return Promise.resolve(false);
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { MIC.blocked = true; return Promise.resolve(false); }
  return navigator.mediaDevices.getUserMedia(micAudio()).then(st => {
    MIC.st = st; MIC.ctx = new (window.AudioContext || window.webkitAudioContext)(); const src = MIC.ctx.createMediaStreamSource(st);
    MIC.an = MIC.ctx.createAnalyser(); MIC.an.fftSize = 1024; MIC.buf = new Float32Array(MIC.an.fftSize); src.connect(MIC.an);
    MIC.on = true; MIC.blocked = false; MIC.t = setInterval(micTick, 50);
    if (manual) { S.note = '주변 소음을 재고 있어요. 2초만 조용히 계세요.'; render(); setTimeout(() => { S.note = ''; render(); }, 2500); }
    return true;
  }).catch(() => { MIC.blocked = true; if (manual) { S.note = '이 화면에서는 마이크 레벨을 잴 수 없어요. 인식 보정은 그대로 작동해요.'; render(); } return false; });
}
function micTick() {
  MIC.an.getFloatTimeDomainData(MIC.buf); let sum = 0; for (let i = 0; i < MIC.buf.length; i++) sum += MIC.buf[i] * MIC.buf[i];
  const db = Math.max(-90, 10 * Math.log10(sum / MIC.buf.length + 1e-12)); MIC.db = db;
  if (!S.speaking) { MIC.hist.push(db); if (MIC.hist.length > 80) MIC.hist.shift(); MIC.echo = []; MIC.hot = 0; }
  else if (S.set.voiceBarge && S.talk && !IOS) duckTick(db);

  if (MIC.hist.length >= 30) { const so = MIC.hist.slice().sort((a, b) => a - b); MIC.floor = so[Math.floor(so.length * 0.2)]; }
  const fl = MIC.floor == null ? -60 : MIC.floor, gate = db > fl + 9 && db > -62;
  if (gate && !S.speaking) { MIC.vframes = MIC.vframes || []; MIC.vframes.push({ t: Date.now(), v: vpFrame() }); if (MIC.vframes.length > 120) MIC.vframes.shift(); }
  if ((S.listening || S.awake) && !S.speaking) {
    if (gate) { MIC.voiced = true; MIC.peak = Math.max(MIC.peak, db); }
    const bars = document.querySelectorAll('#scr .wave i'), lv = gate ? Math.min(1, (db - fl - 6) / 28) : 0;
    hearTick(lv);
    bars.forEach((b, i) => { const c = 1 - Math.abs(i - bars.length / 2) / (bars.length / 1.6); b.style.transform = 'scaleY(' + Math.max(.15, Math.min(1, lv * (.5 + Math.random() * .5) * (.55 + c * .6))).toFixed(2) + ')'; });
  }
  if (Date.now() - MIC.lastUi > 700) { MIC.lastUi = Date.now(); const e = document.getElementById('noise'); if (e) e.innerHTML = noiseHtml(); }
}
function noiseHtml() {
  if (!MIC.on) return MIC.blocked ? '<b>잴 수 없음</b> <span style="color:var(--mut)">(마이크 레벨 접근이 막혀 있어요)</span>' : '<b>아직 안 잼</b>';
  const f = MIC.floor; if (f == null) return '<b>재는 중…</b>';
  if (!micAlive()) return '<b>신호 없음</b> <span style="color:var(--mut)">(마이크 소리가 들어오지 않아 잡음 판단은 끄고 인식만 해요)</span>';
  const lv = noiseLv(f), col = lv === '시끄러움' ? 'var(--up)' : lv === '보통' ? '#ffb020' : 'var(--acc)';
  return `<b style="color:${col}">${lv}</b> · 바닥 ${Math.round(f)}dB · 지금 ${Math.round(MIC.db)}dB${lv === '시끄러움' ? ' <span style="color:var(--mut)">휴대폰을 입 가까이 대고 말하면 잘 알아들어요. 호출어도 끝까지 들은 뒤에만 반응해요.</span>' : ''}`;
}
const noisy = () => micAlive() && MIC.floor >= -46;
function micAlive() { if (!MIC.on || MIC.floor == null || MIC.hist.length < 30) return false; const mx = Math.max.apply(null, MIC.hist); return MIC.floor > -85 && mx - MIC.floor > 1.5; }
function heardVoice() { if (!micAlive()) return true; return MIC.voiced; }
window.KIBA_MICLV = MIC;  // 디버그용 마이크 레벨 (KIBA_MIC는 앱이 알려 주는 권한 상태라 이름을 나눔)
function utterStart() { MIC.voiced = false; MIC.peak = -90; }
// ---------- 억양: 문장·구절마다 높낮이와 빠르기를 다르게 줘서 평평하게 들리지 않게
function prosody(text) {
  const out = [];
  text.split(/(?<=[.?!])\s+/).filter(Boolean).forEach((sen, si, all) => {
    const q = /[?]$|(까요|나요|세요)[.?]?$/.test(sen), first = si === 0, last = si === all.length - 1;
    const num = /\d/.test(sen), dn = /(내렸|떨어|하락|급락|손실|손해|잃|줄었|빠졌|마이너스)/.test(sen), excl = !dn && /(좋은|축하|수고|반가)/.test(sen);  // 내림·손실 문장은 낮고 고르게 (들뜬 말투 금지)
    // 긴 문장은 쉼표에서 끊어 숨 쉬는 틈을 만든다
    const cl = sen.length > 34 ? sen.split(/(?<=,)\s+/) : [sen];
    cl.forEach((c, ci) => {
      const end = ci === cl.length - 1, j = (Math.random() - .5) * .06;
      let p = 1 + (first && !dn ? .06 : .02) + (excl ? .05 : 0) - (dn ? .08 : 0) - ci * .04 + (dn ? 0 : j), r = (num ? .94 : 1.0) + (ci ? .03 : 0) - (dn ? .03 : 0);
      if (end && q) { p += .14; r -= .05; }
      if (end && last && !q) { p -= .05; r -= .04; }
      out.push({ t: c, p: Math.max(.8, Math.min(1.35, p)), r });
    });
  });
  return out.length ? out : [{ t: text, p: 1, r: 1 }];
}
// ---------- 음성 합성
let tok = 0;
const vscore = v => { const n = v.name; return (/sunhi|injoon|hyunsu/i.test(n) && /natural|online/i.test(n) ? 50 : 0) + (/natural|neural/i.test(n) ? 30 : 0) + (/premium|enhanced|siri/i.test(n) ? 25 : 0) + (/yuna|google/i.test(n) ? 15 : 0) + (/online/i.test(n) ? 10 : 0) + (v.localService ? 0 : 2); };
const kvoices = () => { try { return speechSynthesis.getVoices().filter(v => /^ko/i.test(v.lang)).sort((a, b) => vscore(b) - vscore(a)); } catch (e) { return []; } };
const pickV = () => { const vs = kvoices(); return vs.find(x => 'b:' + x.name === S.set.voice) || vs[0] || null; };
const SAYW = [[/SK하이닉스/g, '에스케이하이닉스'], [/NAVER/g, '네이버'], [/HBM/g, '에이치비엠'], [/S&P 500/g, '에스앤피 오백'], [/FOMC/g, '에프오엠씨'], [/CPI/g, '씨피아이'], [/ISM/g, '아이에스엠'], [/\bAI\b/g, '에이아이'], [/원·달러/g, '원 달러']];
const wonKo = n => { n = Math.round(n); const e = Math.floor(n / 1e8), m = Math.floor((n % 1e8) / 1e4), r = n % 1e4; return [e ? e + '억' : '', m ? m + '만' : '', r ? String(r) : ''].filter(Boolean).join(' ') || '0'; };
const clean = t => { t = t.replace(/\(가상\)/g, '').replace(/\d{1,3}(,\d{3})+(?=\s?원)/g, x => wonKo(+x.replace(/,/g, ''))); SAYW.forEach(([r, w]) => { t = t.replace(r, w); }); return t.replace(/−\s?/g, '마이너스 ').replace(/\+(?=\d)/g, '플러스 ').replace(/%p/g, '퍼센트포인트').replace(/(\d)%/g, '$1퍼센트').replace(/(\d)\.(\d+)배/g, '$1점$2배').replace(/·/g, ', ').replace(/[“”"]/g, ''); };
const useC = () => TTSC && S.sound && !S.wakeOn && S.set.voice.indexOf('c:') === 0;
const copt = () => ({ voice: S.set.voice.slice(2), rate: S.set.rate, language: 'ko' });

// ---------- 서버 연결: KIWOOM AIR 백엔드(/v1)에서 띄우면 실데이터 브리핑·대화·클로바 목소리를 씀. 아니면 이 안의 가상 데이터 엔진.
// 휴대폰에서는 콘솔을 못 여니, 처음 한 번 주소 뒤 ?token=… 으로 받은 토큰을 저장하고 주소에서 지움
try { const u = new URL(location.href), tk = u.searchParams.get('token'); if (tk) { localStorage.setItem('air-token', tk); u.searchParams.delete('token'); history.replaceState(null, '', u.pathname + u.search + u.hash); } } catch (e) { }
const API = { wasEleven: (() => { try { return localStorage.getItem('kiba-eleven') === '1'; } catch (e) { return false; } })(), on: false, tts: false, sid: null, user: 'demo', token: (() => { try { return localStorage.getItem('air-token') || ''; } catch (e) { return ''; } })(), src: {} };
const apiH = () => Object.assign({ 'Content-Type': 'application/json' }, API.token ? { Authorization: 'Bearer ' + API.token } : {});
const API_SLOT = { morning: 'morning', commute: 'morning', work: 'lunch', lunch: 'lunch', evening: 'close', night: 'night', sat: 'weekend', sun: 'weekend' };
const API_MODE = { easy: 'easy', normal: 'normal', pro: 'investor' };
// 서버가 다시 켜지는 동안 앱이 켜졌거나 음성이 503이었으면: 15초마다 /health를 다시 보고 서버 목소리로 돌아감
function healthRetry() { if (healthRetry.t || location.protocol.indexOf('http') !== 0) return; healthRetry.t = setTimeout(() => { healthRetry.t = null; fetch('/health').then(r => r.ok ? r.json() : null).then(h => { if (!h || h.status !== 'ok') { healthRetry(); return; } if (!API.on) { location.reload(); return; } API.src = h.sources || API.src; API.tts = /^(eleven|clova|macos)/.test(API.src.tts || ''); diag('health back tts=' + API.tts); if (!API.tts) healthRetry(); }).catch(healthRetry); }, 15000); }
if (location.protocol.indexOf('http') === 0) {
  fetch('/health').then(r => r.ok ? r.json() : null).then(h => {
    if (!h || h.status !== 'ok') { API.noServer = true; render(); healthRetry(); return; }
    API.on = true; API.src = h.sources || {}; try { localStorage.setItem('kiba-eleven', /^eleven/.test(API.src.tts || '') ? '1' : '0'); } catch (e) { } if (h.wake_thr) Object.assign(WAKE_THR, h.wake_thr); API.spk = h.spk || null; if (h.diag_text) DIAG_TXT = true; API.ui = h.ui || ''; API.bud = h.budget || null; API.tts = /^(eleven|clova|macos)/.test(API.src.tts || '');
    if (/^eleven/.test(API.src.tts || '')) { try { const v = localStorage.getItem('kiba-ev'); if (v) S.set.voice = v; } catch (e) { } fetch('/v1/tts/voices', { headers: apiH() }).then(r => r.ok ? r.json() : null).then(j => { if (j && j.voices) { API.evs = j.voices; API.evDef = j.default; if (S.screen === 'setup') render(); } }).catch(() => { }); }
    if (NATIVE) diag('boot ns=' + !!NSTT + ' sr=' + window.KIBA_SR + ' stt=' + API.src.stt + ' gum=' + !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia) + ' SR=' + !!SR + ' mic=' + window.KIBA_MIC + ' sound=' + S.sound + ' barge=' + S.set.voiceBarge);
    if (NATIVE && !DICT && NSTT) { DICT = nativeDict(); wireDict(); setTimeout(standbyOn, 1500); }  // 아이폰 앱: 아이폰 자체 음성 인식
    else if (NATIVE && !DICT && API.src.stt === 'whisper' && navigator.mediaDevices && navigator.mediaDevices.getUserMedia) { DICT = whisperDict(); wireDict(); setTimeout(standbyOn, 300); }  // 예전 앱(음성 인식 없음)·권한 거절: Whisper로 받아쓰기
    const live = ['kiwoom', 'dart', 'naver_news'].filter(k => API.src[k] === 'real').length;
    const d = document.getElementById('discT'); if (d) d.textContent = '기획 검증용 프로토타입이에요. 키바 서버에 연결돼 있어서 브리핑과 대화는 서버가 만든 내용이에요' + (live ? '(실데이터 소스 ' + live + '개 연결).' : '(지금은 연결된 실데이터 키가 없어요).') + ' 음성 주문과 자동매매는 기획 범위에서 제외했어요.';
    apiFetch('/v1/users/' + API.user + '/settings', {}).then(r => r.ok ? r.json() : null).then(st => {
      if (st) { try { const mine = [...new Set(S.set.watchList.map(wlSrv).filter(Boolean))].sort().join(','); if (mine !== (st.watchlist || []).slice().sort().join(',')) wlSave(); } catch (e) { }  /* 설정 화면의 관심 종목을 서버에도 맞춤: 서버 기본값(LG에너지솔루션)이 브리핑에 나오던 것 (12/10) */ S.mode = 'normal'; if (st.mode && st.mode !== 'normal') apiMode('normal');  /* 말투는 하나(자세히)로 통일 (12/10). 예전 '쉽게'·'투자자'로 저장된 값도 되돌림 */ if (st.speech_rate) S.set.rate = st.speech_rate; S.set.handsfree = st.handsfree !== false; }
      if (st && st.ui) uiRestore(st.ui);
      render();
    }).catch(() => render());
    if (API.src.kiwoom === 'real') { livePoll(); liveStream(); } else { API.pf = true; render(); }
  }).catch(() => { API.noServer = true; render(); });
  // 서버로 열면 가상 자산(4.8억)을 잠깐이라도 보여 주지 않음: 지난번 실제 잔고를 먼저 쓰고, 없으면 받을 때까지 '불러오는 중'
  try { const hc = JSON.parse(localStorage.getItem('kiba-hold') || 'null'); if (hc && A.setHoldings(hc)) API.pf = true; } catch (e) { }
  try { S.rawLog = JSON.parse(localStorage.getItem('kiba-raw') || '[]').slice(0, 5); } catch (e) { }
}
/* 잔고·금액은 앱을 열 때·다시 볼 때·↻ 버튼으로만 받는다 (livePoll). 체결 스트림(/v1/stream, 키움 웹소켓 0B)은 장중 이상 변동 알림에만 쓴다 */
const LIVE = { on: false, es: null, raf: 0 };
function liveStream() {
  if (!window.EventSource || LIVE.es) return;
  const es = new EventSource('/v1/stream?user_id=' + API.user + (API.token ? '&token=' + encodeURIComponent(API.token) : ''));
  LIVE.es = es;
  es.addEventListener('status', e => { try { LIVE.on = JSON.parse(e.data).status === 'live'; } catch (x) { } liveDraw(); });
  es.addEventListener('quote', e => {
    let q; try { q = JSON.parse(e.data); } catch (x) { return; }
    LIVE.on = true;  // 금액은 새로고침 버튼으로만 바꿈 (숫자가 혼자 움직이지 않게). 스트림은 장중 이상 변동 알림용
    void q;
  });
  es.addEventListener('alert', e => { let a; try { a = JSON.parse(e.data); } catch (x) { return; } liveAlert(a); });
  es.onerror = () => { LIVE.on = false; };
}
function liveDraw() {
  if (LIVE.raf) return;
  LIVE.raf = setTimeout(() => {
    LIVE.raf = 0;
    if (S.screen !== 'talk' && S.screen !== 'call') renderPhone(); else renderWatch();
  }, 250);
}
// 시연용 알림: 실제 이상 변동이 없을 때 알림이 어떻게 오는지 보여 줌. 값은 지금 실제 등락률, '시연용' 표시를 붙임
function demoAlert() {
  const sn = snap(), hs = A.HOLD.filter(h => h.qty);
  if (!hs.length) return;
  const h = hs.slice().sort((x, y) => Math.abs(A.chgAt(y, sn)) - Math.abs(A.chgAt(x, sn)))[0], c = A.chgAt(h, sn);
  const a = { code: h.code, name: h.name, change_rate: c, z: 0, demo: true, date: 'demo' + Date.now(),
    speech: '알림 예시예요. 갖고 계신 종목이 평소보다 크게 움직이면 이렇게 바로 알려 드려요. 지금 ' + h.name + '은 ' + (Math.abs(c) < 0.05 ? '거의 그대로예요.' : Math.abs(c).toFixed(1) + '퍼센트 ' + (c > 0 ? '올랐어요.' : '떨어졌어요.')) };
  liveAlert(a);
}
// 키바 홈 '오늘 한눈에': 내 계좌 오늘 변화, 다음 브리핑, 가장 최근 알림 (키바가 먼저 챙겨 준다는 걸 첫 화면에서 보여 줌)
/* 홈 '내 계좌 오늘'을 키바가 읽어 줌: 홈 카드와 같은 값(같은 시세)으로 만들어 숫자가 어긋나지 않게 */
function acctBrief() {
  const sn = snap(), P = A.portfolio(sn), ez = S.mode === 'easy', d = Math.round(P.d);
  const hs = A.HOLD.filter(h => h.qty);
  const mv = hs.map(s => ({ s, c: A.chgAt(s, sn) })).filter(x => isFinite(x.c) && Math.abs(x.c) >= 0.05).sort((x, y) => Math.abs(y.c) - Math.abs(x.c)).slice(0, 3);
  const dir = (c, n) => ez ? (c >= 0 ? '올랐어요' : '떨어졌어요') : (c >= 0 ? '상승' : '하락') + (n ? '했어요' : '');
  // 매번 같은 네 문장 틀로 들리지 않게 (12/9 피드백): 들을 때마다 여는 말·순서·덧붙이는 정보를 돌림
  const k = S.acctN = ((S.acctN || 0) + 1) % 3, say = [], top = mv[0];
  const ret = `${P.ret >= 0 ? '플러스' : '마이너스'} ${A.pct(P.ret, 2)}`;
  const flat = Math.abs(d) < 1000;
  const open = flat ? ['오늘 계좌는 어제와 거의 같아요.', '오늘은 계좌에 큰 변화가 없어요.', '오늘 계좌는 거의 그대로예요.'][k]
    : [`오늘 계좌는 어제보다 ${A.kmoney(d)} ${d >= 0 ? '늘었어요' : '줄었어요'}.`, `오늘 평가 손익은 ${d >= 0 ? '플러스' : '마이너스'} ${A.kmoney(Math.abs(d))}, ${A.pct(P.dp, 2)} ${dir(P.dp, true)}.`, `오늘 하루 ${A.pct(P.dp, 2)} ${dir(P.dp, true)}. 금액으로는 ${A.kmoney(d)}이에요.`][k];
  say.push(open);
  if (top && !flat) say.push(k === 1 ? `가장 크게 움직인 건 ${top.s.name}, ${A.pct(top.c)} ${dir(top.c, true)}.` : '많이 움직인 종목은 ' + mv.map(x => `${x.s.name} ${A.pct(x.c)} ${ez ? (x.c >= 0 ? '오름' : '내림') : (x.c >= 0 ? '상승' : '하락')}`).join(', ') + '이에요.');
  say.push([`평가금액은 ${A.kmoney(P.val)}, 산 값과 비교한 전체 수익률은 ${ret}예요.`, `지금 평가금액은 ${A.kmoney(P.val)}이에요.`, `전체 수익률은 ${ret}, 평가금액은 ${A.kmoney(P.val)}이에요.`][k]);
  const best = hs.slice().sort((a, b) => (A.priceAt(b, sn) / b.avg) - (A.priceAt(a, sn) / a.avg));
  if (best.length >= 2 && k !== 2) { const b = best[0], w = best[best.length - 1], br = (A.priceAt(b, sn) / b.avg - 1) * 100, wr = (A.priceAt(w, sn) / w.avg - 1) * 100; say.push(k === 0 ? `산 값 대비로는 ${iga(b.name)} ${br >= 0 ? '플러스' : '마이너스'} ${A.pct(br)}로 가장 좋고, ${iga(w.name)} ${wr >= 0 ? '플러스' : '마이너스'} ${A.pct(wr)}로 가장 낮아요.` : (br >= 0 ? `산 값보다 가장 많이 오른 건 ${b.name}이에요.` : `산 값 대비 가장 덜 내린 건 ${b.name}이에요.`)); }
  const view = { kind: 'pf', total: P.val, pr: P.ret, pnl: P.pl, day: d, dp: P.dp, rows: hs.map(h => ({ name: h.name, pr: (A.priceAt(h, sn) / h.avg - 1) * 100 })).sort((a, b) => b.pr - a.pr) };
  return { text: say.join(' '), view };
}
/* 말로 주문 화면 열기: 화면을 바로 열고, 그 화면에서 짧게 안내한 뒤 이어서 들음 (말이 끝날 때까지 기다리지 않음). 주문은 넣지 않음 */
function orderGo(T, r) {
    T.resumeAt = null; T.miss = 0; T.log.push({ a: r.say }); openOrder(r.code, r.side, r.fill, r.confirm);
    const o = S.order, st = o && A.find(o.code); if (!o || !st) { answer(r.say); return; }
    const sell = o.side === 'sell', ez = isEasy();
    const line = o.sheet === 'confirm' ? '확인 창을 열었어요. 내용을 보고 확인 버튼을 직접 눌러 주세요.'
      : o.qty > 0 ? `${st.name} ${o.qty}주 ${sell ? (ez ? '팔기' : '매도') : (ez ? '사기' : '매수')}로 채워 뒀어요. 맞으면 "주문해 줘"라고 말씀해 주세요.`
      : `${st.name} 주문 화면이에요. 몇 주 ${sell ? '팔지' : '살지'} 말씀해 주세요.`;
    o.say = line; renderPhone(); say(line, orderListen); orderEar();
}
/* 키바 홈 맨 위: 내 계좌 (총액 크게, 오늘 손익 색으로, 많이 움직인 종목, 키바에게 듣기) */
/* 브리핑 재생 버튼 하나로: 듣기 전 '지금 듣기' → 재생 중 '정지' → 들은 뒤 '다시 듣기' */
function bplayBtn(slot, c, sz) {
  const T = S.talk, on = T && T.slot === slot && T.playing && T.segs.length;
  if (on) return `<button class="${c} kfill" data-act="bstop"${S.speaking ? fillAttr() : ''}>${ki('pause', sz)} 정지</button>`;
  return `<button class="${c}" data-replay="${slot}">${ki('play', sz)} ${S.bHeard && S.bHeard[slot] ? '다시 듣기' : '지금 듣기'}</button>`;
}
function homeAcct() {
  const sn = snap(), P = A.portfolio(sn), wt = pfWait(), hide = false;  // 영웅문 홈의 '금액 숨기기'는 영웅문 화면에만 (키바 안은 그대로 보임, 12/9 오너)
  if (wt) return `<div class="card kacct"><div class="klbl">내 계좌</div><div class="kat">불러오는 중…</div></div>`;
  const d = Math.round(P.d), mv = hide ? [] : A.HOLD.filter(h => h.qty).map(s => ({ s, d: A.chgAt(s, sn) })).filter(x => isFinite(x.d)).sort((x, y) => Math.abs(y.d) - Math.abs(x.d)).slice(0, 3);
  const pc = v => sign(v, x => x.toFixed(2) + '%');
  return `<div class="card kacct">
    <div class="kah"><span class="klbl">내 계좌 · 평가금액</span>${S.snapAt ? `<span class="kvat">${esc(S.snapAt.slice(0, 5))} 기준</span>` : ''}</div>
    <div class="kat">${hide ? '••••' : esc(A.won(Math.round(P.val))).replace(/원$/, '<small>원</small>')}</div>
    <div class="kad"><span>${dayW()}</span><b class="${cls(P.dp)}">${hide ? '••••' : esc((d >= 0 ? '+' : '−') + A.won(Math.abs(d)))} (${esc(pc(P.dp))})</b></div>
    <div class="kad"><span>산 값 대비</span><b class="${cls(P.ret)}">${hide ? '••••' : esc((P.pl >= 0 ? '+' : '−') + A.won(Math.abs(Math.round(P.pl))))} (${esc(pc(P.ret))})</b></div>
    ${mv.length ? `<div class="kamvl">오늘 많이 움직인 종목</div><div class="kamv">${mv.map(x => `<span><small>${esc(x.s.name)}</small><b class="${cls(x.d)}">${esc(pc(x.d))}</b></span>`).join('')}</div>` : ''}
    ${S.acctOpen ? acctHold(sn) : `<button class="kbtn w kasay" data-act="accto" aria-expanded="false">${ki('chart', 15)} 내 보유 종목 보기${A.HOLD.filter(h => h.qty).length ? ' (' + A.HOLD.filter(h => h.qty).length + '종목)' : ''}</button>`}
  </div>`;
}
// 12/10 오너: '내 계좌 소리로 듣기' 대신 먼저 보유 종목을 펼쳐 보여 주고, 그 안에 '소리로 듣기'를 따로
function acctHold(sn) {
  // 12/10 오너: 종목이 많아도 보기 편하게. 정렬 칩(평가금액·수익률·오늘) + 위 5개만, 나머지는 '더 보기'. 줄마다 비중 막대
  const all = A.HOLD.filter(h => h.qty).map(h => { const px = A.priceAt(h, sn), val = px * h.qty, r = h.avg ? (px / h.avg - 1) * 100 : 0; return { h, px, val, r, d: A.chgAt(h, sn) }; });
  const tot = all.reduce((a, x) => a + x.val, 0) || 1, so = S.acctSort || 'val';
  const H = all.slice().sort((x, y) => so === 'ret' ? y.r - x.r : so === 'day' ? Math.abs(y.d) - Math.abs(x.d) : y.val - x.val);
  const N = 5, more = H.length > N && !S.acctAll, show = more ? H.slice(0, N) : H;
  const chip = (k, t) => `<button data-act="acctsort" data-k="${k}" aria-pressed="${so === k}" style="min-height:32px;padding:0 11px;border-radius:16px;border:1px solid ${so === k ? 'var(--k-ink,#111)' : 'var(--k-line,#e3e6ea)'};background:${so === k ? 'var(--k-ink,#111)' : 'transparent'};color:${so === k ? '#fff' : 'inherit'};font-size:13px;font-weight:700">${t}</button>`;
  const row = x => { const w = Math.max(2, Math.round(x.val / tot * 100)); return `<div style="padding:9px 0;border-top:1px solid var(--k-line,#eef0f3)"><div style="display:flex;align-items:baseline;gap:10px"><b style="flex:1;min-width:0;font-size:15px;word-break:keep-all">${esc(x.h.name)}</b><b class="${cls(x.r)}" style="flex:none;font-size:15px;font-variant-numeric:tabular-nums">${esc(sign(x.r, v => v.toFixed(2) + '%'))}</b></div>
    <div style="display:flex;gap:10px;font-size:12.5px;color:var(--k-mut);margin-top:2px"><span style="flex:1">${x.h.qty}주 · 평균 ${esc(A.won(Math.round(x.h.avg)))}${so === 'day' ? ` · 오늘 <span class="${cls(x.d)}">${esc(sign(x.d, v => v.toFixed(2) + '%'))}</span>` : ''}</span><span style="flex:none;font-variant-numeric:tabular-nums">${esc(A.won(Math.round(x.val)))}</span></div>
    <div style="display:flex;align-items:center;gap:8px;margin-top:5px"><i style="display:block;height:4px;border-radius:2px;background:var(--k-acc,#e5007e);opacity:.55;width:${w}%"></i><small style="flex:none;font-size:11.5px;color:var(--k-mut)">비중 ${w}%</small></div></div>`; };
  const rows = H.length ? show.map(row).join('') : '<div class="k" style="padding:8px 0">보유 종목이 없어요.</div>';
  return `<div class="kahold" style="margin-top:10px"><div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px"><span class="kamvl" style="margin:0">보유 종목 ${H.length}개</span><button data-act="accto" aria-expanded="true" style="border:0;background:none;color:var(--k-mut);font-size:13px;min-height:36px;padding:0 4px">접기</button></div>
    ${H.length > 1 ? `<div style="display:flex;gap:6px;margin-bottom:6px" role="group" aria-label="정렬">${chip('val', '평가금액순')}${chip('ret', '수익률순')}${chip('day', '오늘 등락순')}</div>` : ''}${rows}
    ${H.length > N ? `<button data-act="acctall" style="width:100%;min-height:40px;margin-top:4px;border:0;border-top:1px solid var(--k-line,#eef0f3);background:none;color:inherit;font-size:14px;font-weight:700">${S.acctAll ? '접어서 5개만 보기' : `나머지 ${H.length - N}종목 더 보기`}</button>` : ''}</div>
    <div style="margin-top:10px">${hsayBtn('acct', '소리로 듣기', 'kbtn w kasay')}</div>${hsTxt('acct')}`;
}
/* 홈 카드의 '소리로 듣기': 화면을 옮기지 않고 그 자리에서 읽음 (12/9 오너: 듣기 버튼이 대화 화면으로 넘어가 어색).
   누르면 ■ 그만 듣기 + 진행도 채움, 다 들으면 '다시 듣기' 옆에 '이어서 물어보기'(마이크) */
const hsTxt = id => S.hsTxt && S.hsTxt.id === id ? `<p class="khstxt" role="status">${ki('mute', 13)} ${esc(S.hsTxt.t)}</p>` : '';
function hsayBtn(id, label, c, short) {
  if (S.hsay === id && S.speaking) return `<button class="${c} khp kfill on" data-hsay="${id}"${fillAttr()} aria-label="그만 듣기">${ki('stop', short ? 13 : 15)} 그만 듣기</button>`;
  const heard = S.hsHeard && S.hsHeard[id], b = `<button class="${c} khp" data-hsay="${id}" aria-label="${esc(label)}">${ki('play', short ? 13 : 15)} ${short ? '듣기' : heard ? '다시 듣기' : esc(label)}</button>`;
  return heard && !short ? `<span class="khprow">${b}<button class="${c} khask" data-act="talknow">${ki('mic', 15)} 이어서 물어보기</button></span>` : b;
}
function homeToday() {
  // '오늘 한눈에': 접지 않고 바로 보이게 (12/9 오너 요청). 지수 칸 → 오른·내린 종목 비율 + 강한 업종 → 내 종목 중 크게 움직인 것 → 실제 알림이 있을 때만 알림 → 다음 브리핑 한 줄
  const sn = snap(), al = ezAlerts()[0], g = API.glance || {}, gd = g.data || {};
  const pc = v => sign(v, x => x.toFixed(2) + '%');
  let tiles = (API.idx || []).map(x => ({ n: x.name, v: x.value, r: x.change_rate }));
  if (!tiles.length) tiles = [gd.kospi, gd.kosdaq].filter(Boolean).map(x => ({ n: x.name, v: x.value, r: x.rate }));
  if (!tiles.length && !API.on) tiles = Object.values(A.IDX || {}).slice(0, 3).map(x => ({ n: x.n, v: null, r: x.ov }));
  const tile = t => `<div class="kht"><small>${esc(t.n)}</small>${t.v ? `<b>${t.v.toLocaleString('ko-KR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</b>` : ''}<em class="${cls(t.r)}">${t.r > 0 ? '▲' : t.r < 0 ? '▼' : ''} ${esc(pc(t.r))}</em></div>`;
  const up = (gd.kospi ? gd.kospi.up : 0) + (gd.kosdaq ? gd.kosdaq.up : 0), dn = (gd.kospi ? gd.kospi.down : 0) + (gd.kosdaq ? gd.kosdaq.down : 0), upP = up + dn ? Math.round(up / (up + dn) * 100) : 0;
  const th = (gd.themes || []).slice(0, 2);
  const mine = pfWait() ? [] : A.HOLD.filter(h => h.qty).map(s => ({ s, d: A.chgAt(s, sn), h: 1 })).concat(API.on ? (API.watch || []).map(q => ({ s: q, d: q.change_rate, h: 0 })) : []).filter(x => isFinite(x.d) && Math.abs(x.d) >= 1).sort((x, y) => Math.abs(y.d) - Math.abs(x.d)).slice(0, 2);
  return `<div class="card khome khome2"><div class="khh"><span class="ksec" style="margin:0">오늘 한눈에</span>${g.speech ? hsayBtn('mkt', '오늘 시장 소리로 듣기', 'kbtn w khsay', 1) : ''}</div>${hsTxt('mkt')}
    ${tiles.length ? `<div class="khts">${tiles.slice(0, 3).map(tile).join('')}</div>` : ''}
    ${up + dn ? `<div class="khb"><div class="khbl"><span class="up">오른 종목 ${up.toLocaleString('ko-KR')}</span><span class="dn">내린 종목 ${dn.toLocaleString('ko-KR')}</span></div><div class="khbar" role="img" aria-label="오른 종목 ${upP}%, 내린 종목 ${100 - upP}%"><i style="width:${upP}%"></i></div></div>` : ''}
    ${th.length ? `<div class="khth"><small>오늘 강한 업종</small>${th.map(t => `<span>${esc(t.name)} <b class="up">${esc(pc(t.rate))}</b></span>`).join('')}</div>` : ''}
    ${mine.filter(x => !x.h).length ? `<div class="khm"><small>관심 종목 중 크게 움직인</small>${mine.filter(x => !x.h).map(x => `<span><b>${esc(x.s.name)}</b><i class="${cls(x.d)}">${esc(pc(x.d))}</i></span>`).join('')}</div>` : ''}
    ${al ? `<button class="khal" data-go="air" data-ktab="alert"><i></i><span>${esc(al.title)}</span>${ki('cr', 16)}</button>` : ''}
    <button class="khnext" data-go="air" data-ktab="brief">${ki('cal', 16)}<span>다음 브리핑 <b>${esc(nextBrief())}</b></span>${ki('cr', 16)}</button>
  </div>`;
}
// 받침에 맞는 조사 (LG에너지솔루션이 / SK하이닉스가). 한글로 안 끝나면 '가'
// 장 열기 전(평일 9시 전·주말)엔 시세 등락이 지난 거래일 것: 서버 브리핑·말 답과 같은 기준으로 부름 (실제 시세일 때만)
function dayW() { const d = new Date(); return API.on && (d.getDay() % 6 === 0 || d.getHours() < 9) ? '지난 거래일' : '오늘'; }
function iga(w) { const c = String(w).charCodeAt(String(w).length - 1); return w + (c >= 0xAC00 && c <= 0xD7A3 && (c - 0xAC00) % 28 ? '이' : '가'); }
function liveAlert(a) {
  // 서버는 다시 연결할 때마다 오늘 마지막 알림을 한 번 더 보냄: 이미 띄운 알림이면 목록만 갱신하고 다시 울리지 않음
  const key = 'kiba-al:' + (a.date || '') + ':' + a.code + ':' + (a.change_rate > 0 ? 'u' : 'd');
  let seen = false; try { seen = !!sessionStorage.getItem(key); sessionStorage.setItem(key, '1'); } catch (e) { }
  S.liveLog = [a].concat((S.liveLog || []).filter(x => x.code !== a.code)).slice(0, 5);
  if (seen) { if (S.screen !== 'talk' && S.screen !== 'call') renderPhone(); return; }
  S.live = a; buzz(workNow()); diag('alert' + (workNow() ? ' work-quiet' : ''));  // 근무 중엔 진동만 (실제 시계 기준)
  if (S.screen !== 'talk' && S.screen !== 'call') renderPhone();
  clearTimeout(liveAlert.t); liveAlert.t = setTimeout(() => { if (S.live === a) { S.live = null; renderPhone(); } }, 8000);  // 8초 뒤 닫힘 (알림 목록·종 아이콘에 남음)
}
// 잔고·금액은 자동으로 계속 받지 않음: 앱을 열 때·다시 볼 때 한 번, 그리고 ↻ 버튼을 누를 때만 (키움 호출·데이터 절약)
function livePoll(force) {
  if (API.pfBusy || (!force && API.pfAt && Date.now() - API.pfAt < 10000) || (force && API.pfAt && Date.now() - API.pfAt < 10000 && !API.pfErr)) { if (force) { API.pfBusy = true; renderPhone(); setTimeout(() => { API.pfBusy = false; renderPhone(); }, 400); } return; }
  API.pfBusy = true; if (S.screen !== 'talk') renderPhone();
  if (!API.idxAt || Date.now() - API.idxAt > 60000) { API.idxAt = Date.now(); fetch('/v1/indices', { headers: apiH() }).then(r => r.ok ? r.json() : null).then(j => { if (j && j.indices && j.indices.length) { API.idx = j.indices; if (S.screen === 'home') renderPhone(); } }).catch(() => { }); }
  if (!API.glAt || Date.now() - API.glAt > 180000) { API.glAt = Date.now(); fetch('/v1/market/glance?user_id=' + API.user, { headers: apiH() }).then(r => r.ok ? r.json() : null).then(j => { if (j) { API.glance = j; if (S.screen === 'air') renderPhone(); } }).catch(() => { }); }
  if (!API.schedAt || Date.now() - API.schedAt > 600000) { API.schedAt = Date.now(); fetch('/v1/schedule', { headers: apiH() }).then(r => r.ok ? r.json() : null).then(j => { if (j && j.events) { API.sched = j.events; if (S.screen !== 'talk') renderPhone(); } }).catch(() => { }); }
  if (!API.wAt || Date.now() - API.wAt > 60000) { API.wAt = Date.now(); fetch('/v1/watch?user_id=' + API.user, { headers: apiH() }).then(r => r.ok ? r.json() : null).then(j => { if (j && j.quotes) { API.watch = j.quotes; if (S.screen === 'home') renderPhone(); } }).catch(() => { }); }
  fetch('/v1/portfolio', { headers: apiH() }).then(r => r.ok ? r.json() : null).then(j => {
    API.pfErr = !(j && Array.isArray(j.holdings) && j.holdings.length);
    if (!API.pfErr) { API.pf = true; API.pfAt = Date.now(); try { localStorage.setItem('kiba-hold', JSON.stringify(j.holdings)); } catch (e) { } }
    // 서버가 몇 분 전에 받아 둔 잔고를 바로 준 경우: 먼저 보여 주고, 서버가 새로 받는 동안(3~5초) 기다렸다가 한 번 더 받음
    if (!API.pfErr && j.age_s > 10 && !livePoll.again) { livePoll.again = true; setTimeout(() => { API.pfAt = 0; livePoll(); }, 4500); }
    if (j && A.setHoldings(j.holdings)) { S.snapAt = new Date().toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }); S.rows = null; }
  }).catch(() => { API.pfErr = true; }).finally(() => { API.pfBusy = false; if (S.screen !== 'talk') renderPhone(); else renderWatch(); });
}
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible' && API.on && API.src.kiwoom === 'real') livePoll(); });
// 백그라운드 듣기: 꺼 두면(기본) 다른 앱으로 가거나 화면을 끄는 순간 음성 인식·말하기를 멈추고, 돌아오면 "키바야" 대기만 다시 켬
try { S.set.bgListen = localStorage.getItem('kiba-bg') === '1'; S.set.aec = localStorage.getItem('kiba-aec') === '1'; } catch (e) { S.set.bgListen = false; }
document.addEventListener('visibilitychange', () => {
  if (S.set.bgListen || NATIVE) return;  // 아이폰 앱은 kibaBg가 마이크만 끄고 소리는 계속 둠
  if (document.visibilityState === 'hidden') {
    S.bgPaused = { wake: !!S.wakeOn };
    try { if (S.listening) { S.listening = false; DICT && DICT.stop().catch(() => { }); rec && rec.stop(); } } catch (e) { }
    contStop(); if (S.wakeOn) wakeOff(''); hush();
    if (S.talk && S.talk.playing) { S.talk.playing = false; S.talk.resumeAt = S.talk.i; }
  } else if (S.bgPaused) {
    const p = S.bgPaused; S.bgPaused = null;
    S.note = '화면을 벗어나서 듣기를 멈췄어요.'; if (p.wake) wakeOn(); else { render(); setTimeout(standbyOn, 300); }
  }
});
// 키바야 듣기 켜기/끄기 (상단 표시를 눌러서). 끄면 마이크를 완전히 놓고 말하기 버튼으로만 들음. 선택은 기기에 저장
try { const v = localStorage.getItem('kiba-listen'); if (v === '0') S.set.voiceBarge = false; } catch (e) { }
function listenSet(on, say) {
  S.set.voiceBarge = !!on; S.idleOff = false;
  try { localStorage.setItem('kiba-listen', on ? '1' : '0'); } catch (e) { }
  if (!on) { contStop(); if (S.wakeOn) wakeOff(''); try { if (DICT && DICT.native) DICT.stop().catch(() => { }); } catch (e) { } }
  if (say) kToast(on ? '“키바야” 듣기를 켰어요' : '“키바야” 듣기를 껐어요. 말하기 버튼으로 물어보세요');
  render(); if (on) setTimeout(standbyOn, 200);
}
// 아이폰 앱이 화면 잠금·다른 앱으로 갈 때 알려 줌(앱 8판): 웹의 visibilitychange가 안 오는 경우까지 확실히 마이크를 놓음
// '키바야' 준비 알림 (12/10 사용자: 준비될 때까지 알려 주는 장치, 아주 간단하게): 호출어 모델 올라옴 + 마이크 듣는 중 + 서버 연결이 다 맞는 순간 한 번만 글자로. 소리·진동 없음. 앱이 앞으로 돌아올 때마다 다시
// 12/10 23:30 사용자: '가장 잘 알아들을 때' 알리기 → 모델·마이크·서버에 더해 키바가 말하지 않고, 오디오 전환(mode) 뒤 1.5초·듣기 시작 뒤 1초 지나 안정됐을 때만. 아니면 0.4초마다 다시 봄
function readyCheck() { if (!NATIVE || S.readyShown || !S.mwOk || !S.nsOn || !API.on || !(S.wakeOn || S.contOn) || S.screen === 'order') return; const now = Date.now(), wait = whTalking() || S.listening || now - (S.modeAt || 0) < 1500 || now - (S.nsOnAt || 0) < 1000; if (wait) { clearTimeout(readyCheck.t); readyCheck.t = setTimeout(readyCheck, 400); return; } S.readyShown = true; diag('ready shown'); kToast('“키바야” 준비됐어요'); }
window.kibaBg = bg => {
  diag('app bg ' + bg); if (bg) S.readyShown = false;
  // 백그라운드로 가는 순간 호출어 모델 준비가 실패함(iOS는 백그라운드에서 GPU 못 씀, 12/9 7번). 앞으로 돌아오면 바로 다시 받음
  if (!bg && S.mwFail && NSTT) { S.mwFail = false; setTimeout(() => { try { diag('ns wake model retry fg'); NSTT.postMessage({ cmd: 'wake' }); } catch (e) { } }, 500); }
  // 12/10 19:36: 앱으로 돌아온 뒤 30초쯤 모델 점수가 하나도 안 옴(다섯 번 불러도 안 깸) → 돌아올 때마다 모델을 다시 받아 새로 켬. 그동안은 받아쓰기에 '키바야'가 그대로 적히면 깸
  else if (!bg && NSTT && mwActive()) { S.fgAt = Date.now(); S.mwOk = false; setTimeout(() => { try { diag('ns wake model resume'); NSTT.postMessage({ cmd: 'wake' }); } catch (e) { } }, 800); }
  if (bg) {
    if (!S.bgPaused) S.bgPaused = { wake: !!S.wakeOn };
    try { if (S.listening) { S.listening = false; DICT && DICT.stop().catch(() => { }); } } catch (e) { }
    contStop(); if (S.wakeOn) wakeOff('');  // 마이크만 끔: 브리핑·답 소리는 주머니 속에서도 계속 (이어폰으로 듣는 장면)
  } else if (S.bgPaused) { const p = S.bgPaused; S.bgPaused = null; if (p.wake) wakeOn(); else { render(); setTimeout(standbyOn, 1500); } }  // 앱으로 돌아온 직후 탭을 먼저 받게 1.5초 뒤 (12/10)
};
// 10분 동안 말·손길이 없으면 '키바야' 대기를 쉼 (주변 소리를 계속 받아쓰지 않게). 화면을 누르면 다시 켜짐
const IDLE_OFF_MS = 10 * 60 * 1000;
setInterval(() => {
  if (!(S.contOn || S.wakeOn) || S.talk || S.listening || S.speaking) return;
  if (Date.now() - (S.actAt || 0) < IDLE_OFF_MS) return;
  diag('idle 10m -> listen pause'); contStop(); if (S.wakeOn) wakeOff(''); S.idleOff = true;
  S.note = '10분 동안 말씀이 없어서 듣기를 쉬어요. 화면을 누르면 다시 들어요.'; render();
}, 30000);
document.addEventListener('pointerdown', () => { if (S.idleOff) { S.idleOff = false; S.note = ''; } }, { capture: true, passive: true });
// 홈 화면 앱(아이폰)은 사파리와 저장소가 달라 토큰이 없을 수 있음 → 401이면 접속 코드를 한 번 물어 저장
function askToken() {
  if (askToken.busy) return false; askToken.busy = true;
  let t = ''; try { t = (window.prompt('키바 서버 접속 코드를 입력해 주세요 (주소의 token= 뒤 값)') || '').trim(); } catch (e) { }
  askToken.busy = false; if (!t) return false;
  API.token = t; try { localStorage.setItem('air-token', t); } catch (e) { } return true;
}
async function apiFetch(url, opt) {
  const hd = () => Object.assign(apiH(), (opt && opt.headers) || {});
  const t0 = Date.now();
  let r = await fetch(url, Object.assign({}, opt, { headers: hd() }));
  if (r.status === 401 && askToken()) r = await fetch(url, Object.assign({}, opt, { headers: hd() }));
  const ms = Date.now() - t0; if (ms > 1500 && !/\/v1\/(chat|tts|stt|diag)/.test(url)) diag('slow api ' + String(url).split('?')[0] + ' ' + ms + 'ms');  // 폰에서 본 느린 요청 (네트워크 포함, 12/10)
  return r;
}
// 기기별 id: 모든 폰이 같은 데모 계정을 써도 대화 횟수 제한은 기기마다 따로
function devId() { try { let v = localStorage.getItem('kiba-dev'); if (!v) { v = 'd' + Math.random().toString(36).slice(2, 12); localStorage.setItem('kiba-dev', v); } return v; } catch (e) { return undefined; } }
function kToast(t) { let el = document.getElementById('ktoast'); if (!el) { el = document.createElement('div'); el.id = 'ktoast'; el.setAttribute('role', 'status'); document.body.appendChild(el); } el.textContent = t; el.className = 'on'; clearTimeout(kToast.t); kToast.t = setTimeout(() => { el.className = ''; }, 1800); }
// 질문을 보낼 때 무음 스위치를 바로 두 번 확인 (10초마다 확인만으론 무음을 켜도 20~30초 동안 소리가 나던 것, 12/10).
// 앱의 'mic' 메시지가 권한이 이미 있으면 무음 확인(pushSilent)까지 해 줌: 앱 재설치 없이 화면 코드만으로
function silentCheckNow() { if (!NATIVE || !(window.KIBA_APPV >= 10) || S.set.followSilent === false || window.KIBA_MIC !== 'granted') return; nativeMsg('mic', 'check'); setTimeout(() => nativeMsg('mic', 'check'), 150); }
async function apiChat(text) {
  silentCheckNow();
  const ac = window.AbortController ? new AbortController() : null, to = ac && setTimeout(() => ac.abort(), 15000);  // 서버가 응답 없이 멈추면 15초 뒤 포기 (무한 대기 방지)
  let r; try { r = await apiFetch('/v1/chat', Object.assign({ method: 'POST', body: JSON.stringify({ user_id: API.user, message: text, session_id: API.sid, device: devId(), mode: apiChat.mode || undefined }) }, ac ? { signal: ac.signal } : {})); } finally { clearTimeout(to); }
  if (!r.ok) { const e = new Error('chat ' + r.status); e.status = r.status; throw e; }
  const j = await r.json(); API.sid = j.session_id; return j;
}
// 설정 › '브리핑에 넣을 내용' 스위치를 서버 브리핑에도 적용 (12/10: 서버 연결 땐 가상 엔진에만 쓰여서 눌러도 그대로였음)
const INFO_KINDS = { overseas: ['overseas'], hold: ['impact', 'anomaly'], watch: ['watch'], news: ['news', 'disclosure'], sched: ['schedule'] };
const infoOk = it => !Object.keys(INFO_KINDS).some(k => S.set.info[k] === false && INFO_KINDS[k].includes(it && it.kind));
try { const v = JSON.parse(localStorage.getItem('kiba-info') || 'null'); if (v && typeof v === 'object') Object.keys(INFO_KINDS).forEach(k => { if (typeof v[k] === 'boolean') S.set.info[k] = v[k]; }); } catch (e) { }
async function apiBrief(slot) {
  const ab = new AbortController(), to = setTimeout(() => ab.abort(), 20000);
  let r; try { r = await apiFetch('/v1/briefing?user_id=' + API.user + '&slot=' + API_SLOT[slot], { signal: ab.signal }); } finally { clearTimeout(to); }
  if (!r.ok) throw new Error('briefing ' + r.status);
  const j = await r.json();
  const KL = { summary: '자산', impact: '영향', anomaly: '이상 변동', disclosure: '공시', news: '뉴스', overseas: '미국 증시', macro: '지표', schedule: '일정', weekly: '이번 주', watch: '관심' };
  return (j.items || []).filter(infoOk).map(it => ({ k: KL[it.kind] || '소식', t: it.speech }));
}
function apiMode(m) {
  fetch('/v1/users/' + API.user + '/settings', { headers: apiH() }).then(r => r.ok ? r.json() : null).then(cur => {
    if (!cur) return; cur.mode = API_MODE[m] || 'normal'; cur.speech_rate = S.set.rate; cur.handsfree = !!S.set.handsfree; cur.wake_word = !!S.wakeOn; cur.work_quiet = !!S.set.workQuiet; cur.work_hours = [S.set.workFrom, S.set.workTo]; cur.alerts_enabled = !!S.set.alertOn;
    return fetch('/v1/users/' + API.user + '/settings', { method: 'PUT', headers: apiH(), body: JSON.stringify(cur) });
  }).catch(() => { });
}
// 화면 표시 설정은 서버에도 저장: 주소(사이트)나 기기가 바뀌어도 간편모드·끊기 설정 등이 그대로
const UI_KEYS = ['kiba-easy', 'kiba-premode', 'kiba-wh', 'kiba-bg', 'kiba-fav', 'kiba-info'];
function uiRestore(ui) {
  let ch = false;
  for (const k of UI_KEYS) { if (ui[k] == null) continue; try { if (localStorage.getItem(k) == null) { localStorage.setItem(k, ui[k]); ch = true; } } catch (e) { } }
  if (!ch) return;
  try { S.set.easy = localStorage.getItem('kiba-easy') === '1'; S.set.whisper = localStorage.getItem('kiba-wh') !== '0'; S.set.bgListen = localStorage.getItem('kiba-bg') === '1'; S.set.aec = localStorage.getItem('kiba-aec') === '1'; FAV = JSON.parse(localStorage.getItem('kiba-fav') || '{}') || {}; } catch (e) { }
  render();
}
function uiSave() {
  if (!API.on) return; clearTimeout(uiSave.t);
  uiSave.t = setTimeout(() => {
    const ui = {}; try { for (const k of UI_KEYS) { const v = localStorage.getItem(k); if (v != null && v.length < 2000) ui[k] = v; } } catch (e) { return; }
    fetch('/v1/users/' + API.user + '/settings', { headers: apiH() }).then(r => r.ok ? r.json() : null).then(cur => {
      if (!cur) return; cur.ui = ui; return fetch('/v1/users/' + API.user + '/settings', { method: 'PUT', headers: apiH(), body: JSON.stringify(cur) });
    }).catch(() => { });
  }, 800);
}
const TTSA = { au: null, url: null };
// 아이폰(특히 홈 화면 앱)은 손으로 누른 순간에 한 번 재생해 둔 오디오만 나중에 소리를 낼 수 있음 → 첫 터치 때 무음을 재생해 두고 그 오디오 하나를 계속 다시 씀
const AU = new Audio(); AU.playsInline = true; AU.setAttribute('playsinline', ''); AU.preload = 'auto';
function silentWav() { const n = 800, b = new ArrayBuffer(44 + n), v = new DataView(b), w = (o, t) => { for (let i = 0; i < t.length; i++) v.setUint8(o + i, t.charCodeAt(i)); }; w(0, 'RIFF'); v.setUint32(4, 36 + n, true); w(8, 'WAVE'); w(12, 'fmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, 8000, true); v.setUint32(28, 8000, true); v.setUint16(32, 1, true); v.setUint16(34, 8, true); w(36, 'data'); v.setUint32(40, n, true); for (let i = 0; i < n; i++) v.setUint8(44 + i, 128); return URL.createObjectURL(new Blob([b], { type: 'audio/wav' })); }
function audioUnlock() {
  if (AU.unlocked) return;
  try { if (!AU.src || AU.src.startsWith('blob:') && !AU.silent) { AU.silent = silentWav(); AU.src = AU.silent; } AU.play().then(() => { AU.unlocked = true; }).catch(() => { }); } catch (e) { }
  try { ac(); AC.resume && AC.resume(); } catch (e) { }
  try { if ('speechSynthesis' in window && !audioUnlock.ss) { const u = new SpeechSynthesisUtterance(' '); u.volume = 0; speechSynthesis.speak(u); audioUnlock.ss = true; } } catch (e) { }
}
['pointerdown', 'touchend', 'keydown'].forEach(ev => document.addEventListener(ev, audioUnlock, { capture: true, passive: true }));
// 아이폰 홈 화면 앱이 손 없이 받아쓰기를 다시 켜지 못하면: 화면 아무 데나 한 번 누르면 그 자리에서 다시 켬
/* '키바야'는 언제든: 처음 화면을 한 번 누른 뒤부터 대화 밖(홈·브리핑 탭·전화 화면)에서도 받아쓰기를 켜 두고 호출어만 기다림 */
// 아이폰은 마이크를 열 때 시스템 허용 창이 뜨므로: 사용자가 직접 허용(설정 › 마이크 허용 또는 '말하기')한 뒤에만, 그리고 키바 화면에서만 대기를 자동으로 켬
/* 앱(NATIVE): 손으로 누르는 중이거나 방금(1.2초 안) 누른 뒤엔 마이크를 켜지 않고 잠깐 미룸.
   앱을 열거나 키바 화면에 들어온 직후 0.3~1초 뒤 마이크가 켜지면서(아이폰 오디오 전환) 그때 누른 홈·브리핑·설정 탭이 씹혔음 (12/10 맥 로그: 'app bg false' 0.5~2초 뒤 'ns state listening') */
const PTR_T = { down: false, at: 0 };
document.addEventListener('pointerdown', e => { PTR_T.down = true; PTR_T.at = Date.now(); const t = e.target.closest && e.target.closest('.ktabs button,[data-ktab]'); if (t) diag('tap down ' + (t.dataset.ktab || t.dataset.go || '') + ' scr=' + S.screen + '/' + (S.ktab || '')); }, { capture: true, passive: true });
document.addEventListener('click', e => { const t = e.target.closest && e.target.closest('.ktabs button,[data-ktab]'); if (t) diag('tap click ' + (t.dataset.ktab || t.dataset.go || '')); }, { capture: true, passive: true });  // 탭 씹힘 진단 (12/10): down만 있고 click이 없으면 누른 사이 화면이 바뀐 것
['pointerup', 'pointercancel'].forEach(ev => document.addEventListener(ev, () => { PTR_T.down = false; PTR_T.at = Date.now(); }, { capture: true, passive: true }));
function standbyOn() { if ((IOS || NATIVE) && (!micOk() || !(/^(air|talk|call|setup)$/.test(S.screen) || (NATIVE && S.screen === 'home')))) return;  // 12/10 사용자: 앱을 처음 켠 영웅문 홈에서도 바로 '키바야' 대기 (탭 씹힘 때문에 켜고 1.5초 뒤는 그대로)
  if (NATIVE && (PTR_T.down || Date.now() - PTR_T.at < 1200)) { clearTimeout(standbyOn.t); standbyOn.t = setTimeout(standbyOn, PTR_T.down ? 400 : 1250 - (Date.now() - PTR_T.at)); return; } if (!S.contOn && !S.wakeOn && S.set.voiceBarge && S.sound && (SR || DICT) && S.screen !== 'order' && document.visibilityState !== 'hidden') contStart(); }
document.addEventListener('pointerup', () => { if (NATIVE) setTimeout(standbyOn, 400); }, { capture: true, passive: true });  // 앱: 손을 뗀 뒤 (standbyOn이 1.2초 조용할 때까지 미룸)
document.addEventListener('pointerdown', () => { if (NATIVE) { try { ac(); } catch (e) { } } else setTimeout(standbyOn, 0); if (S.contOn === 'sr' && brec && !S.contLive) { S.contFails = 0; clearTimeout(S.contRT); try { brec.start(); } catch (x) { } } }, { capture: true, passive: true });
const NTTS = NATIVE && window.webkit.messageHandlers.tts ? { id: 0, cb: {} } : null;
window.kibaTtsDone = (id, ok) => { const f = NTTS && NTTS.cb[id]; if (f) f(ok); };
function sayNative(text, done) {
  hush(); const my = tok; S.speaking = true; S.saidAt = Date.now(); speakPulse(true);
  const id = ++NTTS.id, wd = setTimeout(() => f(true), Math.max(3000, clean(text).length * 260 / S.set.rate) + 4000);  // 끝 신호가 안 오면 넉넉히 기다린 뒤 넘어감
  const f = ok => { clearTimeout(wd); delete NTTS.cb[id]; if (my !== tok) return; if (!ok && API.on && API.tts) { S.speaking = false; return sayServer(text, done); } S.speaking = false; S.spokeAt = Date.now(); done && done(); };
  NTTS.cb[id] = f;
  try { window.webkit.messageHandlers.tts.postMessage({ cmd: 'say', id, text: clean(text), rate: S.set.rate || 1 }); } catch (e) { f(false); }
}
function sayServer(text, done, again) {
  hush(); const my = tok; S.speaking = true; S.saidAt = Date.now(); speakPulse(true);
  const fin = () => { if (my !== tok) return; S.speaking = false; S.spokeAt = Date.now(); done && done(); };
  // 목소리 통일: 서버 목소리가 늦어도 기기(여자) 목소리로 바로 넘기지 않고 한 번 더 기다림. 두 번 다 실패할 때만 기기 음성
  const fall = () => { if (my !== tok) return; if (S.tts503) { S.tts503 = false; S.speaking = false; diag('tts 503 device'); say._noSrv = true; say(text, done); say._noSrv = false; return; }  /* 서버 음성 끝(하루 상한 등): 글자만 두지 않고 기기 목소리로 (12/9 20:09 무음 답) */ if (!again && API.tts) { diag('tts retry'); S.speaking = true; setTimeout(() => { if (my === tok) sayServer(text, done, true); }, 1500); return; }  /* 서버가 막 다시 켜지는 중일 수 있어 1.5초 뒤 */ S.speaking = false; if (S.set.voice !== 'device' && /^eleven/.test(API.src.tts || '')) { diag('tts text only'); S.textOnlyAt = Date.now(); healthRetry(); S.spokeAt = Date.now(); setTimeout(() => done && done(), 300); return; } diag('tts device fallback'); say._noSrv = true; say(text, done); say._noSrv = false; };
  const ac = typeof AbortController === 'function' ? new AbortController() : null, tmo = ac && setTimeout(() => ac.abort(), /^eleven/.test(API.src.tts || '') ? 7000 : 10000);
  fetch('/v1/tts', { method: 'POST', headers: apiH(), body: JSON.stringify(Object.assign({ text: clean(text), rate: S.set.rate }, /^e:./.test(S.set.voice) ? { speaker: S.set.voice.slice(2) } : {})), signal: ac ? ac.signal : undefined }).then(r => {
    clearTimeout(tmo);
    if (r.status === 503) { API.tts = false; S.tts503 = true; API.src.tts = 'device'; healthRetry(); }
    if (!r.ok) throw new Error('tts'); return r.blob();
  }).then(b => {
    if (my !== tok) return;
    if (TTSA.url) URL.revokeObjectURL(TTSA.url);
    if (NTTS) {  // 앱: 목소리를 앱이 직접 재생 (받아쓰기가 끊기지 않게)
      try { const u = URL.createObjectURL(b), m = new Audio(); m.preload = 'metadata'; m.onloadedmetadata = () => { if (my === tok) playFix(m.duration); URL.revokeObjectURL(u); }; m.src = u; } catch (x) { }
      const id = ++NTTS.id, wd = setTimeout(() => { if (NTTS.cb[id] && my === tok) { diag('tts watchdog'); NTTS.cb[id](true); } }, Math.max(8000, String(text).length * 260 + 6000));  // 앱이 끝 소식을 못 보내도 멈추지 않게
      NTTS.cb[id] = ok => { clearTimeout(wd); delete NTTS.cb[id]; if (ok) fin(); else fall(); };
      const fr = new FileReader(); fr.onload = () => { if (my !== tok) return; try { window.webkit.messageHandlers.tts.postMessage({ cmd: 'play', id, b64: String(fr.result).split(',')[1] || '', rate: 1 }); } catch (e) { fall(); } }; fr.onerror = fall; fr.readAsDataURL(b); return;
    }
    TTSA.url = URL.createObjectURL(b); try { const m = new Audio(); m.preload = 'metadata'; m.onloadedmetadata = () => { if (my === tok) playFix(m.duration); }; m.src = TTSA.url; } catch (x) { } const au = AU; au.onended = null; au.onerror = null; au.src = TTSA.url; au.playbackRate = 1; TTSA.au = au;
    au.onended = fin; au.onerror = fall; au.play().catch(fall);
  }).catch(fall);
}
// ---------- 녹음 음성 (클로바로 미리 만든 mp3가 있으면 브라우저와 상관없이 그 목소리로)
const fnv = t => { let h = 0x811c9dc5; for (const c of t) { h ^= c.codePointAt(0); h = Math.imul(h, 16777619) >>> 0; } return h.toString(16).padStart(8, '0'); };
const REC = { ids: null, speaker: '', au: null };
(location.protocol.indexOf('http') === 0 ? Promise.resolve({ ok: false }) : fetch('voice/manifest.json')).then(r => r.ok ? r.json() : null).then(m => { if (m && m.ids && m.ids.length) { REC.ids = new Set(m.ids); REC.speaker = m.speaker || ''; if (typeof render === 'function') render(); } }).catch(() => { });
const recId = text => { if (!REC.ids || !S.sound || S.set.voice === 'b:only') return null; const id = fnv(clean(text).trim()); return REC.ids.has(id) ? id : null; };
function sayRec(id, done) {
  hush(); const my = tok; S.speaking = true; S.saidAt = Date.now(); speakPulse(true);
  const au = AU; au.onended = null; au.onerror = null; au.src = 'voice/' + id + '.mp3'; REC.au = au; au.playbackRate = S.set.rate; try { au.preservesPitch = true; } catch (e) { }
  const fin = () => { if (my !== tok) return; S.speaking = false; S.spokeAt = Date.now(); done && done(); };
  au.onended = fin; au.onerror = () => { if (my !== tok) return; REC.ids.delete(id); S.speaking = false; say._noRec = true; say(REC.lastText || '', done); say._noRec = false; };
  au.play().catch(() => { if (my === tok) au.onerror(); });
}
function hush() { tok++; if (NTTS) { NTTS.cb = {}; try { window.webkit.messageHandlers.tts.postMessage({ cmd: 'stop' }); } catch (e) { } } if (S.ducked) { clearTimeout(S.duckT); S.ducked = false; try { speechSynthesis.resume(); } catch (e) { } } if (typeof TTSA !== 'undefined' && TTSA.au) { try { TTSA.au.pause(); } catch (e) { } TTSA.au = null; } if (REC.au) { try { REC.au.pause(); } catch (e) { } REC.au = null; } if (S.speaking) S.spokeAt = Date.now(); S.speaking = false; try { speechSynthesis.cancel(); } catch (e) { } try { if (TTSC && TTSC.active()) TTSC.stop().catch(() => { }); } catch (e) { } }
function cfail(e, my, retry, done) {
  if (my !== tok) return;
  const c = e && e.code;
  if (c === 'busy' && retry) { setTimeout(retry, 500); return; }
  if (c === 'not_granted' || c === 'unavailable') { TTSC = null; S.note = 'Claude 음성을 쓸 수 없어서 기기 음성으로 바꿨어요.'; S.set.voice = 'b:'; renderEng(); }
  if (c === 'stopped' && e.reason === 'viewer_stopped') { S.speaking = false; if (S.talk && S.talk.playing) { S.talk.playing = false; S.talk.resumeAt = S.talk.i; } render(); return; }
  if (c === 'stopped') return;
  S.speaking = false; setTimeout(() => { if (my === tok) done && done(); }, 800);
}
function sayC(text, done, tries) {
  hush(); const my = tok; S.speaking = true; S.saidAt = Date.now(); speakPulse(true);
  TTSC.speak(clean(text), copt()).then(() => { if (my !== tok) return; S.speaking = false; done && done(); })
    .catch(e => cfail(e, my, !tries ? () => { if (my === tok) sayC(text, done, 1); } : null, done));
}
// (쓰지 않음) 아이폰 홈 화면 앱은 손 없이 받아쓰기를 다시 켜지 못해서, 말하는 동안 끄면 그 뒤로 못 들음 → 받아쓰기는 계속 켜 두고, 소리 줄어듦은 소리 재기용 마이크를 안 여는 것으로 줄임
// 소리로 듣는 동안 버튼에 진행도만큼 색이 차오름 (S.play: 시작 시각·길이)
function playStart(text) { S.play = { t0: Date.now(), dur: Math.max(1.2, clean(String(text || '')).length * 0.15 / (S.set.rate || 1)) }; if (S.screen === 'talk') setTimeout(() => { if (S.speaking && S.screen === 'talk') renderPhone(); }, 0); }  // 읽기 시작하면 아래 '답변 건너뛰기'·'정지' 버튼이 바로 차오르게 (계좌 브리핑·다시 듣기)
function playFix(sec) { if (!S.play || !isFinite(sec) || sec <= 0) return; S.play = { t0: Date.now(), dur: sec }; document.querySelectorAll('#scr .kfill').forEach(b => { b.style.setProperty('--pd', sec.toFixed(2) + 's'); b.style.setProperty('--pe', '0s'); b.style.animation = 'none'; void b.offsetWidth; b.style.animation = ''; }); }
const fillAttr = () => { const P = S.play; if (!P || !S.speaking) return ''; return ` style="--pd:${P.dur.toFixed(2)}s;--pe:-${Math.min(P.dur, (Date.now() - P.t0) / 1000).toFixed(2)}s"`; };
// 아이폰 무음 모드(앱 7판이 무음 스위치를 알려 줌): 무음이면 키바도 소리 없이 글자로만 (설정 › '무음 모드 따르기', 기본 켬)
// 시리에서 넘어온 질문 (앱 9판 "시리야, 키바에게 물어보기"): 질문이 있으면 바로 묻고, 없으면 듣기 시작
window.kibaSiri = q => { try { q = String(q || '').trim(); diag('siri ' + (q ? 'ask' : 'open')); S.noti = null; if (!S.talk) openTalk(null); S.screen = 'talk'; if (q) submit(q); else { S.talk.cap = '듣고 있어요. 말씀하세요.'; listen(); } render(); } catch (e) { diag('siri err ' + e); } };
// 판정 방식 때문에 '무음 아님'(소리가 끝까지 남)은 믿을 수 있고 '무음'(바로 끝남)은 마이크가 듣는 중이면 틀릴 수 있음.
// 옛 앱(9판 이하)은 마이크가 켜져 있을 때 온 '무음'을 버리고, 새 앱도 '무음'은 두 번 연속일 때만 바꿈 (10초 간격으로 왔다 갔다 하던 것)
window.kibaSilent = v => {
  v = !!v; const was = S.silent;
  if (!v) { S.silentHits = 0; S.silent = false; }
  else {
    if (!(window.KIBA_APPV >= 10) && (S.wakeOn || S.contOn || S.listening || S.awake)) { if (!S.silent) diag('silent skip mic'); return; }
    const gated = Date.now() - (say._chkAt || 0) < 1000;  // silentGate가 말하기 직전에 물은 확인: 아직 소리가 안 나는 때라 믿을 수 있음
    if (!gated && (S.speaking || (S.talk && S.talk.playing) || Date.now() - (S.spokeAt || 0) < 2000)) { if (!S.silent) diag('silent skip tts'); return; }  // 키바 소리가 나는 중·직후 2초도 시스템 사운드가 바로 끝나 '무음'으로 잘못 나옴 (12/9 기록 6:1)
    // 12/10 18:38 테슬라 답이 소리 없이 글자로만: 마이크→재생 오디오 세션 전환('ns mode') 0.09초 뒤 온 '무음'을 믿음 → 전환 뒤 0.8초 안의 '무음'은 버림
    if (Date.now() - (S.modeAt || 0) < 800) { diag('silent skip mode'); return; }
    if (Date.now() - (S.silentHitAt || 0) > 5000) S.silentHits = 0;  // 오래전 한 번과 지금 한 번을 '두 번 연속'으로 치지 않음
    S.silentHitAt = Date.now();
    S.silentHits = (S.silentHits || 0) + 1; if (S.silentHits >= 2 || was == null) S.silent = true;
    else if (gated) setTimeout(silentCheckNow, 300);  // 한 번만 '무음'이면 0.3초 뒤 다시 물어 두 번 다 무음일 때만 글자로
  }
  if (was !== S.silent) { diag('silent ' + S.silent); renderPhone(); }
};
const silentNow = () => !!S.silent && S.set.followSilent !== false;
const workNow = () => S.set.workQuiet && (API.on ? inWork(nowHM()) : inWork(S.clock.time));
// 아이폰 무음 스위치 정리 (12/10). 판정 방식(무음 시스템 사운드가 바로 끝나면 무음)의 한계:
//  - '무음 아님'(0.3초 재생됨)은 믿을 수 있음 → 한 번이면 바로 소리로 돌아감
//  - '무음'은 키바 소리가 나는 중·직후엔 틀리게 나옴 → 그때 온 '무음'은 버림, 아닐 때 두 번 연속이면 무음으로
// 그래서 새로 말을 시작하기 직전(직전 3초 동안 말하지 않았을 때)에 확인을 먼저 하고 읽음:
//  - 켬 → 다음 말부터 글자로 (무음 답은 0.1초 안에 옴, 0.28초 기다림)
//  - 끔 → 다음 말부터 소리로 (무음 아님 답은 0.3초 뒤에 와서, 무음 상태였으면 0.45초 기다림)
//  - 말하는 도중에 켜면 그 말은 끝까지 읽음 (도중엔 판정이 틀려서), 다음 말부터 적용
// 대상: '내 계좌 소리로 듣기'·브리핑 듣기·대답 등 모든 말하기 (예전엔 10초마다 확인만 해서 20~30초 늦던 것). 그 사이 멈춤(hush)이 오면 읽지 않음
function silentGate(text, done) {
  if (!NATIVE || !(window.KIBA_APPV >= 10) || S.set.followSilent === false || window.KIBA_MIC !== 'granted' || S.speaking) return false;
  if (Date.now() - (S.spokeAt || 0) < 3000 || Date.now() - (say._chkAt || 0) < 2000) return false;
  say._chkAt = Date.now(); const my = tok, wait = S.silent ? 450 : 280; silentCheckNow();
  setTimeout(() => { if (my === tok) { say(text, done); render(); } }, wait); return true;  // 확인 뒤 말이 시작되면 다시 그려서 '듣기' 버튼 차오르기가 보이게 (12/10)
}
function say(text, done) {
  if (silentGate(text, done)) return;
  if (silentNow()) { const T = S.talk, br = T && T.playing && T.segs && T.segs.length; diag('tts silent'); if (!br || !T.i) tick(); if (!S.silentToast) { S.silentToast = 1; kToast('무음 모드라 소리 없이 글자로 보여 드려요'); }
    if (S.hsay) S.hsTxt = { id: S.hsay, t: String(text || '') };  // 홈 카드의 '소리로 듣기'(계좌·시장): 대화 화면이 아니라서 카드 아래에 글자로 보여 줌 (12/10: 무음이면 아무것도 안 나오던 것)
    if (!br) { S.textOnlyAt = Date.now(); S.actAt = Math.max(S.actAt || 0, Date.now() + Math.min(20000, clean(String(text || '')).length * 110)); }  // 무음 답은 글자로 남겨 둠: 이어 듣기 마이크를 켜지 않고(주변 소리가 새 질문으로 들어가 답이 사라지던 것, 12/10) 읽을 시간만큼 화면을 닫지 않음
    setTimeout(() => done && done(), br ? Math.min(9000, 800 + clean(String(text || '')).length * 110) : 0); return; }  // 브리핑은 읽을 시간만큼 기다렸다 다음 항목
  if (S.typedQuiet && S.set.quietType !== false) { setTimeout(() => done && done(), 0); return; }  // 글자로 물었을 때: 화면으로만 답함 (카드의 '듣기'로 읽기)
  if (S.listening || S.awake) diag('tts while listening');  // 듣는 중 키바가 말을 시작한 경우 (끊기가 막히던 상태) 추적용
  playStart(text); diag('tts start ' + hangul(String(text || '')).length + 'ch' + (S.talk && S.talk.playing ? ' brief i=' + S.talk.i : ''));
  S.echoTxt = ((S.echoTxt || '') + ' ' + String(text || '') + ' ' + clean(String(text || ''))).slice(-800);
  const rid = !say._noRec && recId(text); if (rid) { REC.lastText = text; return sayRec(rid, done); }
  if (API.on && API.tts && S.sound && !say._noSrv && /^eleven/.test(API.src.tts || '') && S.set.voice !== 'device') return sayServer(text, done);  // ElevenLabs 목소리가 있으면 앱에서도 서버 음성 (늦거나 실패하면 기기 음성)
  if (!API.on && API.wasEleven && S.set.voice !== 'device' && !say._noSrv) { diag('tts text only (server off)'); healthRetry(); setTimeout(() => done && done(), 300); return; }  // 서버 목소리를 쓰던 기기: 서버가 잠깐 꺼져도 여자(기기) 목소리로 바꾸지 않고 글자로만
  if (NTTS && window.KIBA_APPV >= 2 && S.sound && !say._noSrv) return sayNative(text, done);  // 앱: 아이폰 한국어 음성으로 바로 읽음 (서버 합성 1.2초 없음)
  if (API.on && API.tts && S.sound && !say._noSrv) return sayServer(text, done);
  if (useC()) return sayC(text, done);
  hush(); const my = tok; S.speaking = true; S.saidAt = Date.now(); speakPulse(true);
  let wd = null;
  const fin = () => { if (my !== tok) return; clearTimeout(wd); S.speaking = false; S.spokeAt = Date.now(); done && done(); };
  const tts = S.sound && 'speechSynthesis' in window;
  const est = Math.max(1200, text.length * (tts ? 200 : 60) / S.set.rate);
  wd = setTimeout(fin, tts ? est + 5000 : est);
  if (!tts) return;
  setTimeout(() => {
    if (my !== tok) return;
    try {
      const v = pickV(), ph = prosody(clean(text));
      ph.forEach((q, i) => { const u = new SpeechSynthesisUtterance(q.t); u.lang = 'ko-KR'; u.rate = Math.max(.6, Math.min(2, S.set.rate * q.r)); u.pitch = q.p; u.volume = 1; if (v) u.voice = v; if (i === ph.length - 1) { u.onend = fin; u.onerror = fin; } speechSynthesis.speak(u); });
    } catch (e) { }
  }, 60);
}

// ---------- 음성 인식
let rec = null, buf = '', bufT = null;
// 1~2글자 조각("이", "주", "왜")은 말이 잘렸거나 주변 소리라 질문으로 보내지 않음. 짧아도 뜻이 분명한 대답·명령은 받음
const SHORT_OK = /^(네|넵|응|어|예|아니|아뇨|그만|종료|꺼|꺼줘|ㄲ|다음|계속|멈춰|정지|끝|좋아|됐어|싫어|매수|매도|확인|취소|안녕|안뇽|하이|헬로)[.!?~]?$/;  // '안녕'(시연 첫 마디, 12/10)이 두 글자라 버려지던 것
// 말이 끝났는지: 침묵만 보지 않고 문장 끝 모양도 봄. "얼마야?", "어때", "사줘"처럼 끝나면 바로, "삼성전자는", "그리고"처럼 이어질 말이면 더 기다림
const END_OK = /(야|어|요|까|니|냐|지|줘|해|해요|줄래|봐|래|다|죠|나요|가요|[?？!.])\s*$/, END_MORE = /(은|는|이|가|을|를|에|에서|의|도|만|하고|랑|이랑|그리고|근데|그런데|그럼|그래서|좀|그|저|음|어떻게|얼마나|몇)\s*$/;
function endWait(t, nat) { const h = hangul(t || '').length; if (END_MORE.test(t || '')) return 1500; if (h <= 3) return 1000; if (END_OK.test(t || '')) return nat ? 150 : 450; return nat ? 500 : 750; }
// 두 글자 종목 줄임말·질문('삼전', '하닉', '환율')은 짧아도 받음 (12/9 기록: drop short 최근 1시간 6번)
const SHORT_Q = /^(삼전|하닉|엔비|현차|엔솔|삼바|셀트|바팜|테슬|기아|환율|뉴스|공시|일정|시세|잔고|금리|코스피|코스닥|나스닥|브리핑|주문|수익|손익)$/;
function shortName(h) { try { return [].concat((typeof A !== 'undefined' && A.HOLD) || [], (typeof A !== 'undefined' && A.WATCH) || [], (typeof A !== 'undefined' && A.US) || []).some(x => [x.name].concat(x.al || []).some(n => String(n || '').replace(/\s/g, '') === h)); } catch (e) { return false; } }
function tooShort(t) { const h = String(t || '').replace(/[^가-힣A-Za-z0-9]/g, ''); return h.length <= 2 && !SHORT_OK.test(String(t).trim()) && !SHORT_Q.test(h) && !shortName(h) && !endWords(t, true); }  // '종료·꺼·ㄲ' 같은 끝내는 말은 짧아도 받음
// 답 뒤 이어 묻기(8초)에 들어온 말 거르기 (12/10 19:23: 주변 대화가 질문 4번으로 들어감). 짧은 조각, 종목·금융·주문 말이 하나도 없는 말은 버리고 조용히 대기로
const FOLLOW_WORD = /(왜|이유|얼마|어때|어떻|올랐|내렸|떨어|빠졌|뉴스|공시|소식|차트|그래프|주문|매수|매도|사\s?줘|팔아|살래|팔래|(\d+|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|스무)\s?주|수익|손익|잔고|예수금|계좌|보유|종목|주식|주가|시세|증시|코스피|코스닥|나스닥|환율|금리|연준|fomc|배당|일정|브리핑|지수|미국|시장|다시|한\s?번\s?더|뭐라고|지정가|시장가|호가|상한가|하한가)/i;
function followDrop(t) { if (S.screen === 'order' || endWords(t, true) || SHORT_OK.test(String(t).trim())) return ''; const h = String(t || '').replace(/[^가-힣A-Za-z0-9]/g, ''); if (A.findStock(t)) return ''; if (h.length <= 3) return 'short'; if (!FOLLOW_WORD.test(t)) return 'nofin'; return ''; }  // '삼전은?'처럼 짧아도 종목이면 받음
function flushDict() { clearTimeout(bufT); const t = buf.trim(); if (t) S.autoMiss = 0; buf = ''; S.listening = false; S.interim = ''; clearTimeout(S.contT); if (!S.contOn) { try { DICT && DICT.stop().catch(() => { }); } catch (e) { } } if (t && !heardVoice()) { noiseOnly(); return; } if (t && tooShort(t) && !(S.screen === 'order')) { diag('drop short'); listen(); return; } if (t) submit(t); else render(); }
function noiseOnly() { const T = S.talk; if (!T) { render(); return; } S.noiseDrop = (S.noiseDrop || 0) + 1; T.cap = '주변 소리만 들리고 말소리는 잘 안 들렸어요. 휴대폰을 입 가까이 대고 다시 말씀해 주세요.'; render(); say(T.cap, render); }
function wireDict() {
  DICT.onPartial(({ text }) => { pulse(); if (S.listening && S.contOn) text = wakeStrip(text); if (S.listening && !buf.trim() && (!text || selfHeard(text) || orderEcho(text))) { if (S.interim) { S.interim = ''; renderPhone(); } return; } if (!S.listening) { if (S.wakeOn) wakeHear(text, false); else if (S.contOn) contHear(text, false); return; } S.interim = dropWake(buf + ' ' + text); renderPhone(); });
  DICT.onFinal(({ text }) => { pulse(); if (S.listening && S.contOn) { const raw = text; text = wakeStrip(text); if (!text && !buf.trim() && strongWake(raw) != null && S.talk && Date.now() - (S.wakeAt || 0) > 2500) { S.wakeAt = Date.now(); diag('relisten text'); chime(); S.talk.cap = '네, 말씀하세요.'; clearTimeout(S.contT); S.contT = setTimeout(() => { if (S.listening && !buf.trim() && !S.interim) { S.listening = false; if (S.talk) S.talk.cap = '필요하면 다시 “키바야”라고 불러 주세요.'; render(); } }, 8000); render(); return; } }  /* 듣는 중에 또 '키바야'만 말하면 조용히 버리던 것: 다시 들린다고 알리고 8초를 새로 (12/10 23:22 지하철) */ if (S.listening && !buf.trim() && (!text || selfHeard(text) || orderEcho(text))) { if (S.interim) { S.interim = ''; renderPhone(); } return; } if (!S.listening) { if (/[키기]\s?바\s?야/.test(text)) diag('heard kibaya fin wake=' + !!S.wakeOn + ' cont=' + !!S.contOn + ' awake=' + !!S.awake + ' talk=' + !!whTalking() + ' scr=' + S.screen); if (S.wakeOn) wakeHear(text, true); else if (S.contOn) contHear(text, true); else if (NATIVE && strongWake(text) != null && /^(air|talk|call|setup)$/.test(S.screen)) { diag('wake text idle'); contHear(text, true); } return; } buf += ' ' + text; S.interim = dropWake(buf); renderPhone(); clearTimeout(bufT); { const w = endWait(dropWake(buf), DICT && DICT.native); bufT = setTimeout(flushDict, nsQuick && w < 1000 ? 60 : w); } });
 DICT.onState(({ state, reason }) => { if (S.contOn === 'dict' && state === 'idle') {
    S.contOn = false; if (S.listening && !buf.trim()) { S.listening = false; S.interim = ''; render(); }
    // 받아쓰기가 저절로 멈추면(침묵·시간 제한) 대화 중인 동안 다시 켬. 사용자가 끈 경우·너무 잦으면 멈춤
    if (S.talk && S.set.voiceBarge && reason !== 'viewer_stopped' && reason !== 'not_granted' && Date.now() - (S.contRe || 0) > 2500) { S.contRe = Date.now(); setTimeout(contStart, 200); }
    return; } if (S.wakeOn && state !== 'listening' && !S.listening) { if (S.wakeStopping) { S.wakeStopping = false; return; } if (state === 'idle') rearmWake(reason); return; } if (state !== 'listening' && S.listening && !buf.trim()) { S.listening = false; S.autoMiss++; S.interim = ''; render(); } });
}
// ---------- 내 목소리만 알아듣기 (시연용 화자 확인)
// 말소리 구간의 주파수 모양(20개 대역 평균)을 '목소리 지문'으로 만들어, 등록한 목소리와 거리로 비교. 녹음 파일은 저장하지 않고 숫자 40개만 이 기기에 저장.
// 성별·음색 차이는 잘 가르지만 비슷한 목소리나 녹음 재생은 못 막음 → 인증용이 아니라 '남의 말에 반응하지 않기' 용도.
const VP = { tpl: null, thr: 0, enroll: null, test: null };
try { const v = JSON.parse(localStorage.getItem('kiba-voice') || 'null'); if (v && v.tpl) { VP.tpl = v.tpl; VP.thr = v.thr; S.set.voiceOnly = v.on !== false; } } catch (e) { }
function vpBands() {
  if (MIC.bands) return MIC.bands;
  const sr = MIC.ctx.sampleRate, n = MIC.an.frequencyBinCount, mel = f => 2595 * Math.log10(1 + f / 700), imel = m => 700 * (Math.pow(10, m / 2595) - 1);
  const lo = mel(120), hi = mel(4500), B = []; for (let i = 0; i <= 20; i++) B.push(Math.round(imel(lo + (hi - lo) * i / 20) / (sr / 2) * n));
  MIC.fbuf = new Float32Array(n); return (MIC.bands = B);
}
function vpFrame() {  // 지금 프레임의 대역별 세기 (전체 크기를 빼서 말소리 크기에 덜 흔들리게)
  const B = vpBands(); MIC.an.getFloatFrequencyData(MIC.fbuf); const v = [];
  for (let i = 0; i < 20; i++) { let s = 0, c = 0; for (let k = B[i]; k < Math.max(B[i] + 1, B[i + 1]); k++) { s += Math.max(-120, MIC.fbuf[k]); c++; } v.push(s / c); }
  const m = v.reduce((a, b) => a + b, 0) / 20; return v.map(x => x - m);
}
function vpVec(frames) {
  if (frames.length < 8) return null; const mu = Array(20).fill(0), sd = Array(20).fill(0);
  frames.forEach(f => f.forEach((x, i) => mu[i] += x / frames.length)); frames.forEach(f => f.forEach((x, i) => sd[i] += (x - mu[i]) * (x - mu[i]) / frames.length));
  return mu.concat(sd.map(x => Math.sqrt(x) * 0.5));
}
const vpDist = (a, b) => Math.sqrt(a.reduce((s, x, i) => s + (x - b[i]) * (x - b[i]), 0) / a.length);
function vpRecent(ms) { const t = Date.now() - ms; return (MIC.vframes || []).filter(f => f.t >= t).map(f => f.v); }
// 등록된 목소리인지: 판단할 말소리가 부족하면 막지 않음(마이크 레벨을 못 읽는 화면 포함)
function voiceOk() {
  if (!S.set.voiceOnly || !VP.tpl || !MIC.on) return true;
  const v = vpVec(vpRecent(2500)); if (!v) return true;
  const d = vpDist(v, VP.tpl); S.vpLast = d; return d <= VP.thr;
}
function vpReject() { S.vpRejectAt = Date.now(); const h = document.getElementById('wkheard'); if (h) h.textContent = '등록한 목소리가 아니라서 반응하지 않았어요'; if (S.talk && S.screen === 'talk') { S.talk.cap = S.talk.cap; } S.note = '등록한 목소리가 아니라서 반응하지 않았어요.'; renderPhone(); setTimeout(() => { if (Date.now() - S.vpRejectAt > 2500) { S.note = ''; renderPhone(); } }, 3000); }
function vpRecord(sec) {  // sec초 동안 말소리 프레임 모으기
  return (MIC.on ? Promise.resolve(true) : micStart(true)).then(ok => new Promise(res => { if (!ok || !MIC.on) return res(null); const t0 = Date.now(); setTimeout(() => res(vpRecent(Date.now() - t0 + 50)), sec * 1000); }));
}
async function vpEnroll() {
  VP.enroll = { step: 0, vecs: [], msg: '' }; renderPhone();
  for (let i = 0; i < 3; i++) {
    VP.enroll.step = i + 1; VP.enroll.rec = true; VP.enroll.msg = ''; renderPhone();
    const fr = await vpRecord(3); VP.enroll.rec = false;
    if (fr == null) { VP.enroll = null; S.note = '이 화면에서는 마이크 소리를 직접 읽을 수 없어서 목소리를 등록할 수 없어요. 휴대폰 홈 화면 앱이나 서버 화면에서 해 주세요.'; renderPhone(); return; }
    const v = vpVec(fr); if (!v) { VP.enroll.msg = '말소리가 잘 안 들렸어요. 조금 더 크게 다시 말해 주세요.'; i--; renderPhone(); await new Promise(r => setTimeout(r, 1200)); continue; }
    VP.enroll.vecs.push(v);
  }
  const V = VP.enroll.vecs, tpl = V[0].map((_, k) => V.reduce((s, v) => s + v[k], 0) / V.length);
  const spread = Math.max.apply(null, V.map(v => vpDist(v, tpl)));
  VP.tpl = tpl; VP.thr = Math.max(1.6, spread * 1.8 + 0.6); VP.enroll = null; S.set.voiceOnly = true;
  try { localStorage.setItem('kiba-voice', JSON.stringify({ tpl: VP.tpl.map(x => +x.toFixed(2)), thr: +VP.thr.toFixed(2), on: true })); } catch (e) { }
  S.note = '목소리를 등록했어요. 이제 호출어와 끼어들기는 이 목소리에만 반응해요.'; renderPhone();
}
async function vpTest() {
  VP.test = { rec: true }; renderPhone();
  const fr = await vpRecord(3); const v = fr && vpVec(fr);
  if (!v) { VP.test = { msg: fr == null ? '이 화면에서는 마이크 소리를 읽을 수 없어요.' : '말소리가 잘 안 들렸어요. 다시 해 주세요.' }; renderPhone(); return; }
  const d = vpDist(v, VP.tpl), ok = d <= VP.thr, sim = Math.max(0, Math.min(100, Math.round(100 - d / VP.thr * 50)));
  VP.test = { ok, msg: ok ? `등록한 목소리예요 · 일치도 ${sim}점` : `다른 목소리 같아요 · 일치도 ${sim}점 (50점 아래면 반응하지 않아요)` }; renderPhone();
}
function vpDel() { VP.tpl = null; VP.thr = 0; S.set.voiceOnly = false; VP.test = null; try { localStorage.removeItem('kiba-voice'); } catch (e) { } S.note = '등록한 목소리를 지웠어요.'; renderPhone(); }
function vpCard() {
  const E = VP.enroll, Tt = VP.test;
  const body = E ? `<div class="vpstep"><b>${E.step} / 3</b> ${E.rec ? '<span class="vprec"><i></i>듣는 중</span>' : ''}<div style="margin-top:6px">“키바야, 오늘 수익률 어때?”라고 평소처럼 말해 주세요.</div>${E.msg ? `<div class="k" style="color:#ffb020;margin-top:4px">${esc(E.msg)}</div>` : ''}</div>`
    : VP.tpl ? `<div class="row"><span>등록한 목소리에만 반응<br><span class="k">호출어 “키바야”와 말로 끼어들기에 적용돼요</span></span>${tg(!!S.set.voiceOnly, 'opt', 'voiceOnly')}</div>
      <div style="display:flex;gap:6px;margin-top:8px"><button class="btn g" style="flex:1" data-act="vptest">${Tt && Tt.rec ? '듣는 중…' : '확인'}</button><button class="btn g" style="flex:1" data-act="vpenroll">다시 등록</button><button class="btn g" style="flex:1" data-act="vpdel">지우기</button></div>
      ${Tt && Tt.msg ? `<div class="k" style="margin-top:6px;color:${Tt.ok ? '#4ade80' : '#ffb020'}">${esc(Tt.msg)}</div>` : ''}`
    : `<button class="btn" style="width:100%;margin-top:4px" data-act="vpenroll">내 목소리 등록하기</button>`;
  return `<div class="card"><h3>내 목소리만 알아듣기</h3><div class="k" style="margin-bottom:6px">“키바야, 오늘 수익률 어때?”를 세 번 말하면 목소리 특징을 숫자로만 이 기기에 저장해요. 녹음 파일은 저장하지 않아요. 주변 사람이나 TV 소리에 반응하지 않게 하는 용도이고, 본인 인증이나 주문 확인에는 쓰지 않아요.</div>${body}</div>`;
}

// ---------- 내 목소리에만 반응 (12/10, 앱 13판 + 맥 서버 화자 확인): 대기 중 '키바야'로 깨기 직전, 앱이 최근 2.5초 소리를 넘기면
// 서버(/v1/wake/verify, speechbrain ECAPA)가 설정 › 호출어 녹음 › '내 목소리 등록'으로 등록한 목소리인지 가름. 다른 사람이면 깨지 않음.
// 늦거나(1.2초) 실패하거나 서버 준비 전이면 막지 않음 (시연 중 아예 안 깨는 일은 없게). 말하는 중 끊기·말하기 버튼·글자 질문은 그대로.
const SPKC = { pend: null, n: 0 };
// 12/10 사용자: 기본은 꺼짐 (시연 때 팀장님이 직접 '키바야'를 부름). 보안 질문이 나오면 설정에서 켜서 보여 주는 장치. 예전 값과 섞이지 않게 새 키
try { S.set.spkOnly = localStorage.getItem('kiba-spk2') === '1'; } catch (e) { S.set.spkOnly = false; }
function spkOn() { return !!(NSTT && window.KIBA_APPV >= 13 && API.on && API.spk && API.spk.ready && API.spk.on !== false && S.set.spkOnly === true); }
function spkGate(go, why) {
  // 12/10 19시 버그: 꺼져 있을 때 spkPass 없이 go()를 불러 mwFire → spkGate → mwFire 무한 반복(RangeError)으로 모델 호출이 전부 조용히 실패했음
  if (S.spkPass || !spkOn()) { const p = S.spkPass; S.spkPass = true; try { go(); } finally { S.spkPass = p; } return; }
  if (Date.now() - (SPKC.rejAt || 0) < 2000) return;  // 방금 다른 목소리로 막은 같은 말의 이어지는 조각
  const P = SPKC.pend;
  if (P && Date.now() - P.at < 2500) { P.go = go; return; }  // 확인하는 동안 들어온 같은 호출: 가장 최근 것으로
  const id = 'k' + (++SPKC.n), at = Date.now(), me = { id, at, go, why };
  SPKC.pend = me;
  const done = (ok, info) => {
    if (SPKC.pend !== me) return; SPKC.pend = null; clearTimeout(me.tm);
    diag('spk ' + (ok ? 'ok' : 'reject') + ' ' + why + ' ' + info + ' ' + (Date.now() - at) + 'ms');
    if (!ok) { S.spkRej = (S.spkRej || 0) + 1; SPKC.rejAt = Date.now(); wbuf = ''; vpReject(); return; }
    S.spkPass = true; try { me.go(); } finally { S.spkPass = false; }
  };
  me.done = done;
  me.tm = setTimeout(() => done(true, 'timeout'), 1200);
  try { NSTT.postMessage({ cmd: 'clip', id, sec: 2.5 }); } catch (e) { done(true, 'noclip'); }
}
function spkClip(o) {
  const P = SPKC.pend; if (!P || P.id !== o.id || !P.done) return;
  let bin; try { bin = Uint8Array.from(atob(o.wav || ''), c => c.charCodeAt(0)); } catch (e) { P.done(true, 'badwav'); return; }
  const ctl = new AbortController(); setTimeout(() => ctl.abort(), 1100);
  fetch('/v1/wake/verify', { method: 'POST', headers: Object.assign(apiH(), { 'Content-Type': 'audio/wav' }), body: bin, signal: ctl.signal })
    .then(r => r.ok ? r.json() : null)
    .then(j => { if (j && j.score != null) S.spkLast = { s: j.score, thr: j.thr, ok: j.ok !== false, at: Date.now() }; P.done(!j || j.ok !== false, j ? (j.skipped ? 'skip=' + j.skipped : 's=' + (+j.score).toFixed(2) + '/' + j.thr) : 'http'); })
    .catch(() => P.done(true, 'err'));
}
function spkRefresh() { if (!API.on) return; fetch('/health').then(r => r.ok ? r.json() : null).then(h => { if (h) { API.spk = h.spk || null; if (S.screen === 'setup') render(); } }).catch(() => { }); fetch('/v1/wake/verify', { headers: apiH() }).then(r => r.ok ? r.json() : null).then(j => { if (j) { S.spkSt = j; if (S.screen === 'setup') render(); } }).catch(() => { }); }

// ---------- 말로 끼어들기: 키바가 말하는 동안에도 받아쓰기를 계속 켜 두고,
// 들린 말이 키바가 지금 읽는 문장(스피커 울림)과 다르면 사용자가 말한 걸로 보고 멈춘 뒤 그 말을 그대로 질문으로 받음
let brec = null;
const hangul = t => String(t || '').replace(/[^가-힣]/g, '');
// 키바 자기 목소리(브리핑) 판별: 들린 말의 80% 이상이 키바가 읽는/읽은 문장에서 세 글자 이상 그대로 이어지는 조각이면 울림으로 봄.
// 종목 이름만 겹치는 사용자 말("잠깐, 삼성전자는?")은 겹치는 비율이 낮아서 사용자 말로 남음
function echoPool() {
  const T = S.talk, segs = T && T.segs ? T.segs.map(g => g.t + ' ' + clean(g.t)).join(' ') : '';
  return hangul((S.echoTxt || '') + ' ' + segs + ' ' + (T ? T.cap + ' ' + clean(T.cap || '') : ''));
}
function isEcho(t) {
  const h = hangul(t); if (h.length < 3) return !/\d/.test(t) && S.screen !== 'order' && !/^(잠깐|멈춰|스톱|그만|정지)/.test(h);
  const e = echoPool(); if (!e) return false;
  let cov = 0, i = 0, run = 0;
  while (i < h.length) { let k = 0; for (let L = Math.min(h.length - i, 30); L >= 3; L--) if (e.includes(h.slice(i, i + L))) { k = L; break; } if (k) { cov += k; i += k; run = Math.max(run, k); } else i++; }
  return cov / h.length >= 0.8 && (run >= 7 || h.length < 7 && run === h.length && h.length >= 5);  // 키바 문장이 일곱 글자 넘게 그대로 이어져야 울림
}
const selfHeard = t => (S.speaking || (S.talk && S.talk.playing) || Date.now() - (S.spokeAt || 0) < 2500) && isEcho(t);
function contStart() {
  if (!S.set.voiceBarge || S.wakeOn || S.contOn) return;
  if (S.set.voiceOnly && VP.tpl) micStart(false);
  if (DICT) { let p; try { p = DICT.start(); } catch (e) { p = Promise.reject(e); } S.contOn = 'dict'; Promise.resolve(p).catch(() => { S.contOn = false; }); return; }
  if (SR) {
    try {
      brec = new SR(); brec.lang = 'ko-KR'; brec.continuous = true; brec.interimResults = true;
      brec.onresult = e => { if (S.micNoInput) { S.micNoInput = false; renderPhone(); } pulse(); for (let i = e.resultIndex; i < e.results.length; i++) contHear(e.results[i][0].transcript, e.results[i].isFinal); };
      brec.onstart = () => { const re = (S.contFails || 0) >= 2; S.contLive = true; S.contFails = 0; if ((re && S.listening) || S.speaking) renderPhone(); };
      brec.onerror = e => { micErr(e); if (/not-allowed|service-not-allowed/.test(e.error)) { contStop(); if (e.error === 'not-allowed' && !window.claude) micDeniedCheck(); } };
      // 아이폰 사파리는 받아쓰기가 수시로 끝나고(키바 목소리 재생, 한 문장 확정 뒤) 바로 다시 켜면 실패할 때가 많아서, 잠깐 쉬었다가 될 때까지 다시 켠다
      brec.onend = () => { S.contLive = false; S.contEndAt = Date.now(); if (S.speaking) renderPhone(); if (S.contOn === 'sr' && brec) contRestart(); };
      brec.start(); S.contOn = 'sr';
    } catch (e) { S.contOn = false; }
  }
}
function contRestart() {
  clearTimeout(S.contRT);
  const talking = S.speaking || (S.talk && S.talk.playing);  // 키바가 말하는 중엔 '키바야'를 놓치지 않게 짧게 쉬고 계속 다시 켬
  const wait = talking ? Math.min(600, 150 * (1 + (S.contFails || 0))) : Math.min(2000, 150 * Math.pow(2, S.contFails || 0));
  S.contRT = setTimeout(() => {
    if (S.contOn !== 'sr' || !brec || S.contLive) return;
    try { brec.start(); } catch (x) { S.contFails = (S.contFails || 0) + 1; if (S.contFails === 2 && S.listening) renderPhone(); if (S.contFails > (talking ? 8 : 4)) { S.contFails = 0; contStop(); contStart(); } else contRestart(); }  // 계속 안 되면 새로 만들기
  }, wait);
}
// 키바가 말을 시작할 때마다 '키바야' 듣기가 살아 있는지 확인 (두 번째·세 번째 답변 중에도 끊을 수 있게)
function contEnsure() {
  if (!S.set.voiceBarge || !S.sound || S.wakeOn) return;
  if (!S.contOn) { contStart(); return; }
  if (S.contOn === 'sr' && !S.contLive && Date.now() - (S.contEndAt || 0) > 600) { S.contFails = 0; contRestart(); }
}
// 듣기만 멈춤. 계속 받아쓰기('키바야' 대기)가 켜져 있으면 받아쓰기는 끄지 않음: 끄면 앱이 '사용자가 껐다'로 보고 대기까지 꺼짐
function quitHear() {
  if (!S.listening) return; S.listening = false; buf = ''; S.interim = ''; clearTimeout(bufT); clearTimeout(S.contT);
  if (S.contOn) return;
  try { DICT && DICT.stop().catch(() => { }); rec && rec.stop(); } catch (x) { }
}
function contStop() {
  clearTimeout(S.contRT); S.contLive = false;
  const m = S.contOn; S.contOn = false; clearTimeout(S.contT);
  if (m === 'dict') { try { DICT.stop().catch(() => { }); } catch (e) { } }
  if (m === 'sr' && brec) { const r = brec; brec = null; r.onend = null; try { r.stop(); } catch (e) { } }
}
function contListen() {  // 이미 켜져 있는 받아쓰기로 바로 듣기. 아이폰에서 키바 목소리 재생 중에 받아쓰기가 꺼졌으면 바로 다시 켬
  bargeIn(); S.listening = true; buf = ''; S.interim = ''; S.note = ''; render();
  if (S.contOn === 'sr' && !S.contLive) { S.contFails = 0; clearTimeout(S.contRT); try { brec.start(); } catch (x) { contRestart(); } }
  // 10초 동안 아무 말이 없으면 듣기를 멈추고 "키바야" 대기로 (대화 화면은 그대로)
  clearTimeout(S.contT); S.contT = setTimeout(() => {
    if (!(S.listening && !buf.trim() && !S.interim) || !S.talk) return;
    S.listening = false;
    S.autoMiss = 3; S.talk.cap = '필요하면 “키바야”라고 불러 주세요.'; render();
  }, 10000);
}
function contFlush() { const fol = S.follow; S.follow = false; clearTimeout(bufT); clearTimeout(S.contT); const t = buf.trim(); buf = ''; S.listening = false; S.interim = ''; if (t && fol) { const why = followDrop(t); if (why) { diag('follow drop len=' + t.length + ' reason=' + why); render(); return; } } if (t && tooShort(t) && S.screen !== 'order') { diag('drop short'); render(); return; } if (t) { S.autoMiss = 0; submit(t); } else render(); }
function mwActive() { return Date.now() - (S.mwSeen || 0) < 10 * 60e3 || /model ok/.test(String(S.mwStat || '')); }
function contHear(text, fin) {
  if (S.listening) { if (text && S.barged && Date.now() - S.barged < 20000) { clearTimeout(S.contT); S.contT = setTimeout(() => { if (S.listening && !buf.trim() && S.talk) { S.listening = false; S.talk.cap = '필요하면 다시 “키바야”라고 불러 주세요.'; render(); } }, 8000); } text = wakeStrip(text); if (!buf.trim() && (!text || (Date.now() - (S.barged || 0) > 10000 && selfHeard(text)))) return; S.interim = dropWake(buf + ' ' + text); if (fin) { buf += ' ' + text; clearTimeout(bufT); const w = endWait(dropWake(buf), DICT && DICT.native); bufT = setTimeout(contFlush, nsQuick && w < 1000 ? 60 : w); } renderPhone(); return; }
  const T = S.talk;
  if (!T) {  // 대화 밖 대기: "키바야"(또는 "키바야 삼성전자 얼마야")만 받음. 받아쓰기가 '기바야·키봐야·피바야'로 적어도 받음
    const q = speechWake(text); if (q == null || Date.now() - (S.wakeAt || 0) < 1500) return;
    if (mwActive() && strongWake(text) == null && !mwFuse(text)) return;  // 호출어 모델이 돌면 받아쓰기는 '키바야'가 그대로 적힌 경우만 (비슷한 말 '기분이야·피바다'로 혼자 켜지던 것)
    if (!voiceOk()) { if (fin) vpReject(); return; }
    const act = () => {
      if (wakeBlocked('cont', true)) return;
      diag('ns wake ' + (strongWake(text) != null ? 'exact' : 'jamo') + (fin ? ' final' : ' partial') + (q ? ' +q' : ''));
      S.wakeAt = Date.now(); contShow(text);
      if (S.ring) { accept(); if (S.talk) kibaBarge(q, fin); return; }
      if (S.talk) { kibaBarge(q, fin); return; }  // 확인하는 사이 대화가 열렸으면 그 대화로
      openTalk(null); S.screen = 'talk'; S.noti = null; kibaBarge(q, fin);
    };
    if (!S.spkPass && spkOn()) { spkGate(() => { if (!S.listening && !S.awake) act(); }, 'cont'); return; }  // 내 목소리에만 반응
    act(); return;
  }
  if (!(S.speaking || T.playing || Date.now() - (S.spokeAt || 0) < 400)) {  // 답이 끝난 뒤 조용할 때·끊고 8초 지난 뒤에도 '키바야'는 받음
    const q = speechWake(text); if (q == null || Date.now() - (S.wakeAt || 0) < 1500) return;
    if (mwActive() && strongWake(text) == null && !mwFuse(text)) return;
    contShow(text); if (!voiceOk()) { if (fin) vpReject(); return; }
    if (!S.spkPass && spkOn()) { spkGate(() => { if (S.listening || S.awake || !S.talk) return; S.wakeAt = Date.now(); kibaBarge(q, fin); }, 'cont2'); return; }  // 내 목소리에만 반응
    S.wakeAt = Date.now(); kibaBarge(q, fin); return;
  }
  contShow(text);
  const rest = speechWake(text, true); if (rest == null) return;   // 브리핑 중에는 "키바야"라고 불렀을 때만 멈춤
  if (!voiceOk()) { if (fin) vpReject(); return; }
  if (!fin && Date.now() - (S.wakeAt || 0) < 1500) return; S.wakeAt = Date.now();
  kibaBarge(rest, fin);
}
// 브리핑·답변 중 "키바야" → 바로 멈추고 듣기. "키바야, 삼성전자는?"처럼 이어 말하면 그 질문을 바로 받음
function kibaBarge(rest, fin) {
  if (wakeBlocked('barge', true)) return;
  const T = S.talk, wasTalk = whTalking(); S.typedQuiet = false; if (/^(air|home)$/.test(S.screen)) S.screen = 'talk';  /* 대화가 남은 채 홈에 있다 깨면 화면이 그대로라 깬 줄 몰랐음 (12/10 23:22) */ bargeIn(); chime(); S.listening = true; S.barged = Date.now(); if (DICT && DICT.kick && !S.mwKeep) setTimeout(() => DICT.kick(!wasTalk), 250); rest = dropWake(rest || ''); buf = fin && rest ? rest : ''; S.interim = rest;
  T.cap = '네, 말씀하세요.'; render();
  clearTimeout(bufT); clearTimeout(S.contT);
  if (fin && rest) bufT = setTimeout(contFlush, DICT && DICT.native ? 150 : 700);
  else S.contT = setTimeout(() => { if (S.listening && !buf.trim() && !S.interim) { S.listening = false; T.cap = '필요하면 다시 “키바야”라고 불러 주세요.'; render(); } }, 8000);
}
// ---------- '키바야' 전용 모델 (앱 4판부터): 앱이 소리 분류 모델의 '키바야' 확률을 보냄. 받아쓰기 글자보다 먼저·정확하게 잡음.
// 키바가 말하는 중엔 키바 목소리로 스스로 깨지 않게 기준을 높임. 모델로 깨면 지금 문장을 끊지 않음(이어 말한 질문이 그대로 들어옴)
// 12/10 사용자 결정: '키바야'로 키바 말 끊기 없앰 (주문 안내 중 혼자 깨서 대화 창으로 넘어간 일). 말하는 동안·직후 1초는 호출어를 듣지 않음. 정지·건너뛰기 버튼은 그대로
const NO_BARGE = true;
// 주문 화면(과 떠난 뒤 4초)에선 어떤 길로도 '키바야'로 깨지 않음: 주문 중 대화 창으로 넘어가면 안 됨
function ordLock() { return S.screen === 'order' || Date.now() - (S.ordSeen || 0) < 1500; }  // 떠난 뒤 4초→1.5초 (12/10 19:40: 대화 화면으로 넘어온 직후 '키바야'가 막힘)
function wakeBlocked(src, strong) {
  if (ordLock()) { if (Date.now() - (S.ordSkipLog || 0) > 1500) { S.ordSkipLog = Date.now(); diag('wake skip order ' + src + ' scr=' + S.screen + ' ord=' + !!S.order); } return true; }
  if (NO_BARGE && (whTalking() || Date.now() - (S.spokeAt || 0) < 1000)) {
    if (Date.now() - (S.nbLog || 0) > 1500) { S.nbLog = Date.now(); diag('wake skip talking ' + src); }
    if (strong && Date.now() - (S.nbToast || 0) > 8000) { S.nbToast = Date.now(); kToast('키바가 말을 마친 뒤에 “키바야”라고 불러 주세요. 멈추려면 정지 버튼을 눌러 주세요.'); }
    return true;
  }
  return false;
}
const WAKE_THR = { idle: 0.8, talk: 0.92 };  // 모델마다 다를 수 있어 서버 /health의 wake_thr(모델 옆 KibaWake.json)가 있으면 그 값으로 바꿈
let mwLog = 0;
function modelWake(c) {
  S.mwSeen = Date.now();
  if (wakeBlocked('model c=' + c.toFixed(2), c >= 0.9)) return;
  // 키바 목소리로 스스로 깨지 않게: 말하는 중과 말이 끝난 뒤 1초(스피커 울림·모델 지연)는 '말하는 중' 기준, 키바가 방금 "키바야"가 든 문장을 읽었으면 무시
  const talking = whTalking() || Date.now() - (S.spokeAt || 0) < 1000, thr = talking ? WAKE_THR.talk : WAKE_THR.idle;
  const selfSaid = talking && /[키기]\s?바\s?야/.test(String(S.echoTxt || '').slice(-120));
  // 12/10: 0.55 넘으면 미리 멈추던 것(mwHold) 삭제. 키바 목소리·주변 말소리가 0.55~0.9를 자주 받아 실제 끊기 0번에 헛멈춤 100번 → 말하다 툭툭 끊김
  // 듣는 중에 다시 "키바야"(연속 호출): 듣기를 처음부터 다시 (받은 조각 버리고 8초 타이머 새로)
  // 질문하는 도중의 말소리도 모델이 0.8~0.98을 줘서 질문이 계속 버려지던 것(12/9 18:28, 2분에 13번): 받은 글자가 하나도 없고 solo 기준 이상일 때만 다시 듣기
  if (S.listening && !talking && c >= thr && (buf.trim() || S.interim || c < (WAKE_THR.solo || 0.9))) { if (c >= 0.85 && Date.now() - mwLog > 1000) { mwLog = Date.now(); diag('ns wake relisten skip c=' + c.toFixed(2)); } return; }
  if (S.listening && !talking && c >= thr && S.contOn && Date.now() - (S.wakeAt || 0) > 1500) { S.wakeAt = Date.now(); buf = ''; S.interim = ''; clearTimeout(bufT); clearTimeout(S.contT); S.contT = setTimeout(() => { if (S.listening && !buf.trim() && !S.interim) { S.listening = false; if (S.talk) S.talk.cap = '필요하면 다시 “키바야”라고 불러 주세요.'; render(); } }, 8000); diag('ns wake relisten c=' + c.toFixed(2)); renderPhone(); return; }
  // 듣는 중(listening·awake)인데 키바가 다시 말하고 있으면(알림·다음 답이 겹침) 그 '키바야'는 끊기로 받음. 12/9 기록: 'skip talk why=listening' c 0.88~0.95가 31번 버려져 여러 번 불러야 끊기던 주범
  const busy = (S.listening || S.awake) && !whTalking();
  if (c < thr || selfSaid || busy || S.screen === 'order' || Date.now() - (S.wakeAt || 0) < 1500 || !voiceOk()) {
    if (c >= 0.7 && Date.now() - mwLog > 1000) { mwLog = Date.now(); const why = c < thr ? 'low' : selfSaid ? 'self' : busy ? (S.listening ? 'listening' : 'awake') : S.screen === 'order' ? 'order' : Date.now() - (S.wakeAt || 0) < 1500 ? 'cool' : 'voiceoff'; diag('ns wake model skip c=' + c.toFixed(2) + (talking ? ' talk' : '') + ' why=' + why); }
    return;
  }
  // 한 창만 튀는 소리(박수·다른 말 조각)로 깨지 않게: 0.7초 안에 기준을 넘는 창이 두 번 나와야 깸 ("키바야"는 0.25초 간격 창 여러 개에 걸쳐 잡힘)
  const now = Date.now();
  // 키바가 말하는 중엔 스피커 소리에 묻혀 점수가 한 창만 넘는 일이 많아 한 번이면 바로 끊음 (말하는 중 기준이 더 높음)
  // 대기 중엔 두 창 모두 기준을 넘고, 그중 하나는 0.86 이상이어야 깸 (실기: 직접 부른 건 두 창 모두 0.85 이상·최대 0.87~0.97, 혼자 켜진 건 최대 0.76~0.84)
  // 대기 중엔 모델 점수만으로 깨지 않음 (12/9 실기: 혼자 켜진 소리도 0.88~0.99로 점수만으론 못 가름). 2초 안에 받아쓰기도 '키바야' 비슷한 글자를 적어야 깸(mwFuse).
  // 받아쓰기에 '키바야'가 그대로 적히면 모델 없이도 깸(contHear·wakeHear)
  // 발표자 목소리로 다시 학습한 모델이면 KibaWake.json에 solo 기준을 두고, 0.7초 안에 두 창이 solo 이상이면 받아쓰기 확인 없이 바로 깸 (12/9 단기 개선)
  // 12/9 20시 시끄러운 곳: 직접 부른 점수가 0.7~0.88이라 solo 0.90에 못 미치고 받아쓰기도 '키바야'를 못 적어 한 번도 못 깸 → 두 창 ≥0.80 + 받아쓰기 글자(말소리)면 깸 (r2 창 하나 ≥0.80: 다른 말 0.52%, 실제 소음 0.25%, 키바 목소리 0)
  // 12/9 20:25 시끄러운 곳 놓침(0.90→0.69, 0.82→0.88, 0.80→0.91): 0.7초 안 두 창 중 큰 쪽 ≥0.88, 작은 쪽 ≥0.65면 글자 없이 깸.
  // r2 고정셋: 키바야 86.3→89.4%, 다른 말 0.26→0.79%, 실제 소음 0→0.25%, 합성 소음 0%, 키바 목소리(대기 중 무관) 1/1293. 받아쓰기 확인 길은 대기 중 글자가 거의 안 와서 사실상 막혀 있었음
  if (!talking) {
    const hi = WAKE_THR.pairHi || 0.88, lo = WAKE_THR.pairLo || 0.65;
    const prev = (S.mwRec || []).filter(r => now - r.t < 700 && now - r.t > 0 && Math.min(r.c, c) >= lo && Math.max(r.c, c) >= hi)[0];
    S.mwRec = (S.mwRec || []).filter(r => now - r.t < 700).concat([{ t: now, c }]).slice(-6);
    if (prev) { S.mwRec = []; S.mwSolo = 0; diag('ns wake pair c=' + prev.c.toFixed(2) + '/' + c.toFixed(2)); mwFire(Math.max(c, prev.c), false); return; }
  }
  const soloT = WAKE_THR.solo ? Math.min(WAKE_THR.solo, WAKE_THR.mid || 0.8) : 0;
  const solo = soloT && c >= soloT && now - (S.mwSolo || 0) < 700;
  const soloMin = solo ? Math.min(c, S.mwSoloC || 0) : 0;  // 두 창 중 낮은 점수
  if (!talking && soloT && c >= soloT && !solo) { S.mwSolo = now; S.mwSoloC = c; }
  // 두 창 모두 solo(0.9) 이상이면 글자 없이 바로 깸: 대기 중엔 받아쓰기 글자가 1.5초 안에 거의 안 와서(오늘 solo wait 35번 중 heard 1번, 20:09:59 0.95·0.98도 놓침) 확실한 호출까지 버려졌음. r2 시험: 두 창 ≥0.9면 실제·합성 소음 0%, 키바 목소리 0, 다른 말 0.26%
  if (!talking && solo && WAKE_THR.solo && soloMin >= WAKE_THR.solo) { S.mwSolo = 0; diag('ns wake solo hi c=' + c.toFixed(2) + '/' + (S.mwSoloC || 0).toFixed(2)); mwFire(c, false); return; }
  // 잡음(박수·문소리·키보드)으로 깨지 않게: 0.8~0.9 두 창이면 앞 1.5초~뒤 3초 안에 아이폰 받아쓰기가 글자를 하나라도 적어야 깸 (말소리라는 증거)
  if (!talking && solo && now - (S.heardAt || 0) > 1500) { S.mwSolo = 0; S.soloPend = { at: now, c }; diag('ns wake solo wait c=' + c.toFixed(2)); return; }
  if (!talking && solo) { S.mwSolo = 0; diag('ns wake solo c=' + c.toFixed(2)); }
  else if (!talking) {
    if (now - (S.txPend || 0) < 2000) { S.txPend = 0; diag('ns wake fuse model c=' + c.toFixed(2)); }
    else { S.mwPend = now; diag('ns wake model pend c=' + c.toFixed(2)); return; }
  }
  // 말하는 중: 한 창만 넘으면 바로 끊지 않고 0.9초 멈춘 뒤(키바 목소리 없이) 1.5초 안에 다시 기준을 넘으면 끊음. 키바 자기 목소리·알림 문장에 속아 혼자 끊기던 것(12/9 18:28:49 c=0.94)
  if (talking && whTalking()) {
    const held = S.mwHeld && now - S.mwHeld < 1500;  // 이미 멈춘 상태(키바 목소리 없음)에서 넘은 점수면 바로 끊음
    if (!held && now - (S.talkPend || 0) > 1500) { S.talkPend = now; S.mwHeldAt = 0; if (c >= 0.85) mwHold(); diag('ns wake talk pend c=' + c.toFixed(2) + (c >= 0.85 ? ' hold' : '')); return; }  // 멈춤은 확실할 때(0.85 이상)만
    S.talkPend = 0;
    // 두 번 넘었어도 받아쓰기에 키바 문장이 아닌 새 글자가 1.8초 안에 있어야 끊음 (헬리콥터·사이렌처럼 계속되는 소음은 멈춘 뒤에도 점수가 높게 나옴, 12/9 실제 소음 26% 오인)
    if (now - (S.newSpeechAt || 0) > 1800) { S.talkWait = { at: now, c }; diag('ns wake talk wait c=' + c.toFixed(2)); return; }
    diag('ns wake talk ok' + (held ? ' held' : '') + ' sp=' + (now - S.newSpeechAt) + 'ms');
  }
  mwFire(c, talking);
}
function mwFire(c, talking) {
  if (!talking && !whTalking() && !S.spkPass) { spkGate(() => mwFire(c, talking), 'model'); return; }  // 대기 중: 등록한 목소리인지 먼저
  diag('ns wake model c=' + c.toFixed(2) + (talking ? ' talk' : ''));
  if (whTalking()) { S.wakeAt = Date.now(); kibaBarge('', false); if (!S.contOn) standbyOn(); else contEnsure(); return; }
  S.mwKeep = true;
  try { if (S.wakeOn) wakeHear('키바야', false); else contHear('키바야', false); } finally { S.mwKeep = false; }
}
// 대기 중: 모델과 받아쓰기가 2초 안에 같이 '키바야'라고 할 때만 깸. 받아쓰기 쪽에서 부름 (비슷한 글자만 적힌 경우)
function mwFuse(t) { const now = Date.now(); if (now - (S.mwPend || 0) < 2000) { S.mwPend = 0; diag('ns wake fuse text'); return true; } S.txPend = now; return false; }
// 키바가 말하는 중 모델 점수가 오르기 시작하면 목소리를 0.9초 멈춰 다음 창을 또렷하게 들음 (아이폰은 소리 크기를 못 줄여 잠깐 멈춤). 깨지 않으면 이어서 재생
function mwHold() {
  // 앱은 키바 목소리를 앱이 직접 틀어서(NTTS) TTSA.au가 비어 있음 → 12/9까지 멈춤이 한 번도 안 됐음. 앱 11판부터 앱에 멈춤·이어 재생을 보냄
  if (NTTS && window.KIBA_APPV >= 11) {
    if (!whTalking() || S.mwHeld || Date.now() - (S.mwHeldAt || 0) < 2500) return;
    S.mwHeld = S.mwHeldAt = Date.now(); try { window.webkit.messageHandlers.tts.postMessage({ cmd: 'pause' }); } catch (e) { return; } diag('ns wake hold native');
    setTimeout(() => { S.mwHeld = 0; if (!S.listening && !S.awake && whTalking()) { try { window.webkit.messageHandlers.tts.postMessage({ cmd: 'resume' }); } catch (e) { } } }, 900);
    return;
  }
  const a = TTSA.au; if (!a || a.paused || S.mwHeld || Date.now() - (S.mwHeldAt || 0) < 4000) return;
  S.mwHeld = S.mwHeldAt = Date.now(); try { a.pause(); } catch (e) { return; } diag('ns wake hold');
  setTimeout(() => { S.mwHeld = 0; if (!S.listening && !S.awake && whTalking() && a.paused && TTSA.au === a) a.play().catch(() => { }); }, 900);
}
// ---------- 설정 › 호출어 녹음: 내 목소리 "키바야"를 맥 서버(data/wake/rec)에 모아 전용 모델 학습에 씀. 이 화면에서만 저장
const WREC_OTHER = ['키보드', '기분이야', '기다려', '키위야', '피바다', '이봐요', '키바가 뭐야', '삼성전자 얼마야', '비바', '기억나', '잘 봐야 해', '가방 어디 있어', '키움증권', '오늘 날씨 어때', '키바예요'];
function wrecStart(label) {
  if (!NSTT || !(window.KIBA_APPV >= 4)) { S.note = '앱을 새로 설치하면 녹음할 수 있어요.'; render(); return; }
  hush(); S.wrec = { label, n: 0, goal: label === 'kibaya' ? 30 : label === 'owner' ? 10 : 15, heard: '', fail: 0 };
  try { NSTT.postMessage({ cmd: 'rec', on: true }); } catch (e) { }
  if (!S.contOn && !S.wakeOn) contStart(); else if (DICT && DICT.kick) DICT.kick();
  render();
}
function wrecStop() { S.wrec = null; try { NSTT && NSTT.postMessage({ cmd: 'rec', on: false }); } catch (e) { } wrecCount(); spkRefresh(); render(); }
function wrecCount() { if (!API.on) return; if (!S.spkSt) spkRefresh(); fetch('/v1/wake/sample', { headers: apiH() }).then(r => r.ok ? r.json() : null).then(j => { if (j) { S.wrecN = j; if (S.ssub === 'wake') render(); } }).catch(() => { }); }
function wrecTake(o) {
  const W = S.wrec; if (!W || !o.wav) return;
  let bin; try { bin = Uint8Array.from(atob(o.wav), c => c.charCodeAt(0)); } catch (e) { return; }
  W.heard = o.text || '';
  fetch('/v1/wake/sample?label=' + W.label, { method: 'POST', headers: Object.assign(apiH(), { 'Content-Type': 'audio/wav' }), body: bin })
    .then(r => r.ok ? r.json() : Promise.reject(r.status)).then(() => {
      if (S.wrec !== W) return; W.n++; try { window.webkit.messageHandlers.haptic.postMessage('light'); } catch (e) { }
      if (W.n >= W.goal) { if (W.label === 'owner') setTimeout(spkRefresh, 4000); S.note = W.label === 'owner' ? '내 목소리를 등록했어요. 이제 대기 중 “키바야”는 이 목소리에만 반응해요.' : W.label === 'kibaya' ? '“키바야” 녹음을 마쳤어요. 이어서 다른 말도 녹음해 주세요.' : '녹음을 마쳤어요. 고마워요!'; wrecStop(); return; }
      renderPhone();
    }).catch(() => { if (S.wrec === W) { W.fail++; renderPhone(); } });
}
// 설정 › 계좌 연결: 가운데를 가린 계좌번호 (서버 /v1/account, 키움 ka00001). 한 번 받아 둠
function acctLine() {
  if (API.acct === undefined && API.on) { API.acct = null; fetch('/v1/account', { headers: apiH() }).then(r => r.ok ? r.json() : null).then(j => { API.acct = j && j.masked ? j.masked : ''; API.acctMock = !!(j && j.mock); if (S.screen === 'setup') render(); }).catch(() => { API.acct = ''; }); }
  return API.acct ? `<small>키움${API.acctMock ? ' 모의투자' : ''} · ${esc(API.acct)}</small>` : '';
}
function spkCard(N) {
  const st = S.spkSt || {}, own = N.owner || st.owner_n || 0, ready = !!(API.spk && API.spk.ready), L = S.spkLast;
  const app13 = NSTT && window.KIBA_APPV >= 13;
  const on = S.set.spkOnly === true, state = !app13 ? '앱을 새로 설치하면 쓸 수 있어요' : !on ? '꺼짐 · 누구 목소리든 깨요' : ready ? '켜짐 · 등록한 목소리에만 깨요' : own >= (st.min_owner || 5) ? '켜짐 · 서버 준비 중 (준비 전엔 누구 목소리든 깨요)' : '켜짐 · 등록 전 (아래 버튼으로 10번 녹음해 주세요)';
  return `<div class="card"><b style="font-size:18px;font-weight:800">내 목소리에만 반응</b><div class="k" style="margin-top:6px">내 목소리로 “키바야”를 10번 녹음하면, 대기 중엔 등록한 목소리로 부를 때만 키바가 깨요. 옆 사람이 “키바야”라고 해도 반응하지 않아요. 녹음은 키바 서버(맥)에만 저장해요.</div>
  <div class="row" style="margin-top:10px"><span>${esc(state)}<br><span class="k">등록 녹음 ${own}번${L ? ' · 마지막 확인 ' + (L.ok ? '통과' : '다른 목소리') + ' ' + Math.round(L.s * 100) + '점 (기준 ' + Math.round((L.thr || 0) * 100) + ')' : ''}${S.spkRej ? ' · 막은 호출 ' + S.spkRej + '번' : ''}</span></span>${app13 ? tg(on, 'opt', 'spkOnly') : ''}</div>
  <button class="kbtn${own ? ' w' : ''}" data-act="wrec" data-lb="owner" style="width:100%;margin-top:10px">${own ? '내 목소리 더 등록하기 (10번)' : '내 목소리 등록하기 (“키바야” 10번)'}</button></div>`;
}
function scrWakeRec() {
  const W = S.wrec, N = S.wrecN || {}, k = N.kibaya || 0, o = N.other || 0;
  const tip = W ? (W.label === 'background' ? 'TV나 옆 사람 대화처럼 평소 주변 소리를 틀어 두세요. 말소리가 잡힐 때마다 저장돼요. “키바야”는 말하지 마세요.' : W.label === 'owner' ? '평소 키바를 부르듯 “키바야”라고 한 번 말하고 1초 쉬어 주세요. 주변에 다른 사람 말소리가 없을 때 해 주세요.' : W.label === 'kibaya' ? '“키바야”라고 한 번 말하고 1초 쉬어 주세요. 거리와 목소리 크기를 조금씩 바꾸면 더 좋아요.' : `아래 말을 한 번 읽고 1초 쉬어 주세요.`) : '';
  const say = W ? (W.label === 'background' ? '주변 소리 듣는 중' : W.label === 'kibaya' || W.label === 'owner' ? '키바야' : WREC_OTHER[W.n % WREC_OTHER.length]) : '';
  return sb() + `<div class="body set kpad">${kbHead('setup', 'air')}
  <div class="ksec">“키바야” 목소리 녹음</div>
  <div class="card"><b style="font-size:18px;font-weight:800">내 목소리로 더 잘 알아듣게</b><div class="k" style="margin-top:6px">“키바야” 30번, 비슷한 다른 말 15번을 녹음하면 키바가 부르는 소리를 더 정확하게 알아들어요. 녹음한 소리는 키바 서버(맥)에만 저장하고, 호출어 학습에만 써요.</div>
  <div class="row" style="margin-top:10px"><span>지금까지<br><span class="k">“키바야” ${k}번 · 다른 말 ${o}번${N.background ? ' · 주변 소리 ' + N.background + '번' : ''}${N.model ? ' · 전용 모델 있음' : ''}</span></span></div></div>
  ${W ? '' : spkCard(N)}
  ${W ? `<div class="card" aria-live="polite" style="text-align:center"><div class="k">${esc(tip)}</div><div style="font-size:34px;font-weight:800;margin:14px 0 6px">${esc(say)}</div><div style="font-size:18px;font-weight:700;font-variant-numeric:tabular-nums">${W.n} / ${W.goal}</div><div class="k" style="margin-top:6px;min-height:20px">${W.heard ? '들은 말: ' + esc(W.heard) : '듣고 있어요…'}${W.fail ? ' · 저장 실패 ' + W.fail + '번' : ''}</div></div>
  <button class="kbtn w" data-act="wrecstop" style="width:100%">녹음 멈추기</button>`
    : `<button class="kbtn" data-act="wrec" data-lb="kibaya" style="width:100%">“키바야” 녹음 시작</button><button class="kbtn w" data-act="wrec" data-lb="other" style="width:100%;margin-top:10px">다른 말 녹음 시작</button><button class="kbtn w" data-act="wrec" data-lb="background" style="width:100%;margin-top:10px">주변 소리 녹음 시작 (TV·옆 사람 말소리)</button>`}
  ${S.note ? `<div class="kinfo" role="status">${ki('info', 15)}${esc(S.note)}</div>` : ''}
  </div>`;
}
// ---------- 키바가 말하는 동안 '키바야' 확인 (맥 Whisper): 아이폰은 키바 목소리가 나오는 동안 받아쓰기가 꺼져서,
// 그동안만 마이크 소리(울림 제거)를 2초씩 잘라 서버 /v1/stt(맥 Whisper)로 보내 '키바야'가 있는지 봄. 소리는 저장하지 않음
const WH = { on: false, starting: false, keep: null, st: null, ctx: null, node: null, src: null, buf: [], n: 0, busy: false, last: 0, denied: false };
const whOk = () => !(DICT && DICT.native) && (!IOS || micOk()) && API.on && API.src && API.src.stt === 'whisper' && S.set.whisper !== false && S.set.voiceBarge && S.sound && !WH.denied && !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
const whTalking = () => !!(S.speaking || (S.talk && S.talk.playing));
function whStart() {
  if (WH.on || WH.starting) return; WH.starting = true;
  // 한 번 받은 마이크는 화면을 떠날 때까지 다시 씀: 매번 새로 열면 아이폰이 그때마다 '마이크 허용'을 다시 물음
  const live = WH.keep && WH.keep.getTracks().some(t => t.readyState === 'live');
  (live ? Promise.resolve(WH.keep) : navigator.mediaDevices.getUserMedia(micAudio())).then(st => {
    WH.starting = false; WH.keep = st; st.getTracks().forEach(t => { t.enabled = true; });
    if (!whTalking()) { st.getTracks().forEach(t => { t.enabled = false; }); return; }
    const ctx = new (window.AudioContext || window.webkitAudioContext)(), src = ctx.createMediaStreamSource(st), node = ctx.createScriptProcessor(4096, 1, 1);
    Object.assign(WH, { st, ctx, src, node, buf: [], n: 0, on: true });
    node.onaudioprocess = e => {
      if (!WH.on) return; const d = new Float32Array(e.inputBuffer.getChannelData(0)), sr = ctx.sampleRate;
      WH.buf.push(d); WH.n += d.length; while (WH.buf.length > 1 && WH.n - WH.buf[0].length > sr * 2.4) WH.n -= WH.buf.shift().length;
      if (!WH.busy && WH.n >= sr * 1.6 && Date.now() - WH.last > 600) whSend(sr);
    };
    src.connect(node); node.connect(ctx.destination);  // 출력에 이어야 돌아감 (내보내는 소리는 0)
  }).catch(e => { WH.starting = false; if (e && /NotAllowed|Security/.test(e.name || '')) WH.denied = true; });
}
function whStop() {
  WH.on = false; WH.buf = []; WH.n = 0;
  try { WH.node && WH.node.disconnect(); WH.src && WH.src.disconnect(); } catch (e) { }
  try { WH.ctx && WH.ctx.close(); } catch (e) { }
  try { WH.st && WH.st.getTracks().forEach(t => { t.enabled = false; }); } catch (e) { }  // 끄지 않고 잠시 멈춤 (다시 허용 묻지 않게)
  WH.node = WH.src = WH.ctx = WH.st = null;
}
function whRelease() { whStop(); try { WH.keep && WH.keep.getTracks().forEach(t => t.stop()); } catch (e) { } WH.keep = null; }
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') whRelease(); });  // 앱을 내리면 마이크를 완전히 놓음
function whWav(chunks, n, sr) {
  const all = new Float32Array(n); let o = 0; for (const c of chunks) { all.set(c, o); o += c.length; }
  const r = sr / 16000, m = Math.floor(n / r), pcm = new Int16Array(m); let e = 0;
  for (let i = 0; i < m; i++) { const a = Math.floor(i * r), b = Math.min(n, Math.floor((i + 1) * r)); let s = 0; for (let j = a; j < b; j++) s += all[j]; const v = s / Math.max(1, b - a); e += v * v; pcm[i] = Math.max(-1, Math.min(1, v)) * 0x7fff; }
  if (Math.sqrt(e / Math.max(1, m)) < 0.0015) return null;  // 거의 조용하면 보내지 않음 (아이폰 일반 녹음은 자동 음량 조절이 없어 소리가 작게 들어옴)
  let pk = 0; for (let i = 0; i < m; i++) pk = Math.max(pk, Math.abs(pcm[i])); const g = Math.min(16, 0x7000 / Math.max(1, pk));
  if (g > 1.2) for (let i = 0; i < m; i++) pcm[i] = Math.round(pcm[i] * g);  // 작게 들어온 소리를 키워서 보냄 (Whisper 인식률)
  const buf = new ArrayBuffer(44 + m * 2), v = new DataView(buf), w = (p, t) => { for (let i = 0; i < t.length; i++) v.setUint8(p + i, t.charCodeAt(i)); };
  w(0, 'RIFF'); v.setUint32(4, 36 + m * 2, true); w(8, 'WAVE'); w(12, 'fmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, 16000, true); v.setUint32(28, 32000, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); w(36, 'data'); v.setUint32(40, m * 2, true);
  new Int16Array(buf, 44).set(pcm); return buf;
}
/* 아이폰 앱(WKWebView)에는 Safari 받아쓰기가 없어서, 마이크 하나 + 맥 Whisper(/v1/stt)로 받아쓰는 DICT를 만들어 씀.
   말소리 구간(VAD)을 잡아 끝나면 보내고, 결과를 onFinal로 넘김 → 기존 '키바야' 대기·듣기·이어 듣기 코드가 그대로 동작 */
// 앱 진단: 서버 로그에 한 줄 남김 (소리·내용은 안 보냄)
// 진단 기록: 기본은 들은 말 내용을 보내지 않음(한글은 '[n자]'로 가림). ?debug=1 또는 localStorage kiba-debug=1일 때만 앞 12자까지
let DIAG_TXT = /[?&]debug=1/.test(location.search) || (() => { try { return localStorage.getItem('kiba-debug') === '1'; } catch (e) { return false; } })();
const DIAG_PFX = /^(ns final |ns order |ns barge |wd text |ns (?!state |err |eleven |mode |log |wake ))/;
const diagMask = m => { m = String(m); if (DIAG_TXT) return m.slice(0, 200); const k = m.match(DIAG_PFX); if (k) { const tl = (m.match(/\s\[(?:srv|dev|후보)[^\]]*\]$/) || [''])[0], body = m.slice(k[1].length, m.length - tl.length); return k[1] + '[' + body.replace(/\s/g, '').length + '자]' + tl; } return m.replace(/[가-힣][가-힣0-9\s,.?!]*/g, x => '[' + x.replace(/\s/g, '').length + '자]'); };
function diag(m) { if (!NATIVE || !API.on) return; m = diagMask(m); if (/^ns \[\d+자\]$/.test(m)) { if (Date.now() - (diag.nsAt || 0) < 3000) return; diag.nsAt = Date.now(); }  /* 받아쓰기 중간 글자 수 기록이 1초에 여러 번 서버로 가서(12/10 로그 1천 건) 3초에 한 번만 */ try { fetch('/v1/diag', { method: 'POST', headers: Object.assign(apiH(), { 'Content-Type': 'application/json' }), body: JSON.stringify({ m: String(m).slice(0, 200), d: diagDev() }) }).catch(() => { }); } catch (e) { } }
// 기기 구분: 앱 판 + 이 기기에 한 번 만든 짧은 id (12/10: 아이폰 두 대 로그가 섞임)
function diagDev() { if (diagDev.v) return diagDev.v; let id = ''; try { id = localStorage.getItem('kiba-dev') || ''; if (!id) { id = Math.random().toString(36).slice(2, 6); localStorage.setItem('kiba-dev', id); } } catch (e) { id = 'x'; } return (diagDev.v = 'a' + (window.KIBA_APPV || 0) + ' ' + id); }
function whisperDict() {
  const cb = { p: [], f: [], s: [] }, X = { on: false, starting: null, ctx: null, node: null, src: null, seg: [], n: 0, pre: [], floor: -60, vo: 0, sil: 0, hot: 0, peak: -90, busy: 0 };
  const emit = (k, v) => cb[k].forEach(f => { try { f(v); } catch (e) { } });
  const stopAudio = () => { try { X.node && X.node.disconnect(); X.src && X.src.disconnect(); } catch (e) { } X.node = X.src = X.ctx = null; };  // 공용 AudioContext는 닫지 않음
  X.pend = [];
  function send(chunks, n, sr, info) {
    const wav = whWav(chunks, n, sr); if (!wav) return Promise.resolve('');
    X.busy++; emit('p', { text: '' }); diag('wd send ' + Math.round(n / sr * 10) / 10 + 's ' + JSON.stringify(info || {}));
    const pr = fetch('/v1/stt', { method: 'POST', headers: Object.assign(apiH(), { 'Content-Type': 'audio/wav' }), body: wav })
      .then(r => r.ok ? r.json() : null).then(j => { const t = (j && j.text || '').trim(); diag('wd text ' + t.slice(0, 30)); if (t && X.on && !X.hold) emit('f', { text: t }); return t; })
      .catch(() => '').finally(() => { X.busy--; X.pend = X.pend.filter(x => x !== pr); });
    X.pend.push(pr); return pr;
  }
  return {
    whisper: true,
    onPartial: f => cb.p.push(f), onFinal: f => cb.f.push(f), onState: f => cb.s.push(f),
    start() {
      if (X.on) return Promise.resolve();
      if (X.starting) return X.starting;  // 대기·이어 듣기가 동시에 켜도 녹음기는 하나만
      const live = WH.keep && WH.keep.getTracks().some(t => t.readyState === 'live');
      return X.starting = (live ? Promise.resolve(WH.keep) : navigator.mediaDevices.getUserMedia(micAudio())).then(st => {
        X.starting = null; if (X.on) return; WH.keep = st; st.getTracks().forEach(t => { t.enabled = true; });
        // 앱(WKWebView)은 화면을 누를 때 만든 오디오만 돌아가므로, 터치로 깨워 둔 공용 AudioContext(ac)를 씀
        const ctx = ac(), src = ctx.createMediaStreamSource(st), node = ctx.createScriptProcessor(2048, 1, 1), sr = ctx.sampleRate;
        Object.assign(X, { on: true, ctx, src, node, seg: [], n: 0, pre: [], ring: [], vo: 0, sil: 0, frames: 0 });
        diag('wd start ctx=' + ctx.state + ' sr=' + sr);
        // 3초마다 실제 소리 크기 기록 (최고·상위 10%·바닥 dB). 오디오가 끊겼으면(interrupted·suspended) 다시 켬
        X.lv = []; clearInterval(X.lvT); X.lvT = setInterval(() => {
          if (!X.on) { clearInterval(X.lvT); return; }
          if (X.ctx && X.ctx.state !== 'running') { try { X.ctx.resume(); } catch (e) { } }
          const a = X.lv.slice().sort((p, q) => q - p); X.lv = [];
          diag('wd lv fr=' + X.frames + ' ctx=' + (X.ctx && X.ctx.state) + ' pk=' + Math.round(a[0] || -99) + ' p90=' + Math.round(a[Math.floor(a.length / 10)] || -99) + ' fl=' + Math.round(X.floor) + ' man=' + !!S.listening + ' seg=' + Math.round(X.n / sr * 10) / 10);
        }, 3000);
        // 말소리 구간: ① '말하기'를 누른 뒤(S.listening)는 누른 순간부터 녹음, 소리가 한 번이라도 바닥+6dB를 넘은 뒤 0.7초 조용하면 보냄(최대 8초)
        // ② '키바야' 대기는 바닥+9dB(최소 -55dB)가 0.1초 이어지면 시작, 끝은 (바닥+6dB, 구간 최고-28dB 중 큰 값) 아래 0.7초, 최대 6초
        // 아이폰 일반 녹음은 자동 음량 조절이 없어 소리가 작게 들어오므로 기준을 바닥 소음에 맞춰 잡고, 보낼 때 소리를 키움(whWav)
        node.onaudioprocess = e => {
          if (!X.on) return; X.frames++;
          const d = new Float32Array(e.inputBuffer.getChannelData(0)); let q = 0; for (let i = 0; i < d.length; i++) q += d[i] * d[i];
          const db = 10 * Math.log10(q / d.length + 1e-12), dur = d.length / sr, man = !!S.listening && !S.wakeOn;
          X.lv.push(db); if (S.micNoInput && db > -85) { S.micNoInput = false; renderPhone(); }
          if (whTalking()) { X.seg = []; X.n = 0; X.vo = 0; X.pre = []; X.ring = []; X.hot = 0; return; }  // 키바가 말하는 동안은 듣지 않음(끼어들기는 whStart)
          X.ring.push(d); while (X.ring.length > Math.ceil(6 / dur)) X.ring.shift();  // '말하기 끝'용: 최근 6초
          if (!X.n) {
            X.pre.push(d); while (X.pre.length > Math.ceil(0.3 / dur)) X.pre.shift();
            if (db > Math.max(-55, X.floor + 9)) { X.hot += dur; } else { X.hot = 0; X.floor = X.floor * 0.97 + db * 0.03; }
            if (man || X.hot >= 0.1) { X.seg = X.pre.slice(); X.n = X.seg.reduce((a, c) => a + c.length, 0); X.vo = man ? 0 : X.hot; X.spoke = !man; X.sil = 0; X.peak = db; X.hot = 0; X.man = man; if (!man) pulse(); }
            return;
          }
          X.seg.push(d); X.n += d.length; X.peak = Math.max(X.peak, db);
          if (db > X.floor + 6) { X.spoke = true; }
          const quiet = db < Math.max(X.floor + 6, X.peak - 28);
          if (quiet) X.sil += dur; else { X.sil = 0; X.vo += dur; pulse(); }
          const len = X.n / sr, why = X.spoke && X.sil >= (S.set.calm ? 1.2 : 0.7) ? 'silence' : len >= (X.man ? 8 : 6) ? 'max' : '';
          if (why) {
            const c = X.seg, n = X.n, vo = X.vo, pk = X.peak; X.seg = []; X.n = 0; X.pre = []; X.ring = []; X.vo = 0; X.sil = 0;
            if (vo >= 0.3 && X.spoke) send(c, n, sr, { vo: Math.round(vo * 1000), pk: Math.round(pk), why, fl: Math.round(X.floor), man: X.man ? 1 : 0 });
          }
        };
        src.connect(node); node.connect(ctx.destination);
        emit('s', { state: 'listening' });
      }).catch(e => { X.starting = null; diag('wd gum fail ' + (e && e.name)); const no = e && /NotAllowed|Security/.test(e.name || ''); throw Object.assign(new Error(no ? 'not_granted' : 'mic'), { code: no ? 'not_granted' : 'mic' }); });
    },
    // '말하기 끝' 누름: 말 끝 판정을 기다리지 않고 지금까지 녹음한 것(+보내는 중인 것)을 받아 글자로 돌려줌
    flush() {
      const sr = X.ctx ? X.ctx.sampleRate : 48000, c = X.n ? X.seg : (X.pend.length ? [] : (X.ring || [])), n = c.reduce((a, b) => a + b.length, 0);  // 말 구간을 못 잡았으면 최근 6초를 통째로
      diag('tap-end buf=' + Math.round(n / sr * 10) / 10 + 's vo=' + Math.round((X.vo || 0) * 1000) + ' pend=' + X.pend.length);
      X.seg = []; X.n = 0; X.pre = []; X.ring = []; X.vo = 0; X.sil = 0; X.hot = 0; X.hold = true;
      const all = X.pend.slice(); if (n / sr >= 0.3) all.push(send(c, n, sr, { why: 'tap' }));
      return Promise.all(all).then(ts => { X.hold = false; return ts.filter(Boolean).join(' ').trim(); });
    },
    stop() { if (!X.on) return Promise.resolve(); X.on = false; stopAudio(); try { WH.keep && WH.keep.getTracks().forEach(t => { t.enabled = false; }); } catch (e) { } emit('s', { state: 'idle', reason: 'viewer_stopped' }); return Promise.resolve(); },
  };
}
/* 아이폰 앱: 아이폰 자체 음성 인식(앱의 NativeSTT, 한국어)을 DICT로 씀. 말하는 동안 자막이 바로 뜨고 말이 멈추면 0.6초 뒤 final.
   키바가 말하는 동안 들린 건 버리고, "키바야"로 시작할 때만 끼어들기. 음성 인식 권한이 거절되면 Whisper DICT로 바꿈 */
/* 서버의 화면이 바뀌면(새 버전) 쉬는 때 새로 불러옴: 앱을 켜 둔 채로 예전 화면을 쓰지 않게. 듣기·말하기·대화·주문 중엔 기다림 */
function uiCheck() {
  if (!API.on || !API.ui) return;
  fetch('/health', { cache: 'no-store' }).then(r => r.ok ? r.json() : null).then(h => {
    if (!h || !h.ui || h.ui === API.ui) return;
    const busy = S.speaking || S.listening || S.awake || (S.talk && (S.talk.playing || S.screen === 'talk')) || S.screen === 'order' || S.ring;
    if (!busy) { diag('ui reload ' + API.ui + '>' + h.ui); location.reload(); }
  }).catch(() => { });
}
setInterval(uiCheck, 60000);
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') setTimeout(uiCheck, 800); });
const NSTT = NATIVE && window.webkit.messageHandlers.stt;
let nsQ = Promise.resolve();
// 질문 소리(WAV, base64) → /v1/stt/ask. 2.5초 안에 못 받으면 포기하고 아이폰 결과를 씀
function elevenAsk(b64, words, apple) {
  let bin; try { bin = Uint8Array.from(atob(b64), c => c.charCodeAt(0)); } catch (e) { return Promise.resolve(null); }
  const ctl = new AbortController(), tm = setTimeout(() => ctl.abort(), S.asr ? 6000 : 2500);
  // 아이폰 인식 후보도 같이 보냄: 서버가 종목 사전으로 일레븐랩스 결과와 비교해 알아듣는 문장을 고름
  const q = (words || []).slice(0, 60).map(w => 'w=' + encodeURIComponent(w)).concat((apple || []).filter(Boolean).slice(0, 4).map(a => 'a=' + encodeURIComponent(a))).join('&');
  return fetch('/v1/stt/ask' + (q ? '?' + q : ''), { method: 'POST', headers: Object.assign(apiH(), { 'Content-Type': 'audio/wav' }), body: bin, signal: ctl.signal })
    .then(r => r.ok ? r.json() : null).catch(() => null).finally(() => clearTimeout(tm));
}
// 앱 9판: 시작할 때 전용 언어 모델을 만들어 둠. 켜기는 관리자 화면에서 (기본 꺼짐, 측정으로 확인한 뒤 켬)
if (NSTT && window.KIBA_APPV >= 9) setTimeout(() => { try { NSTT.postMessage({ cmd: 'lm', on: localStorage.getItem('kiba-lm') === '1' }); NSTT.postMessage({ cmd: 'lmload' }); } catch (e) { } }, 1500);
let nsQuick = false;
function nativeDict() {
  const cb = { p: [], f: [], s: [] }; let on = false, pend = null, lastP = '';
  const emit = (k, v) => cb[k].forEach(f => { try { f(v); } catch (e) { } });
  const words = () => ['키바야', '키바', '삼전', '하닉', '삼성전자', 'SK하이닉스', '엔비디아', '엔비', '테슬라', '테슬', '현차', '엔솔', '삼바', '셀트', 'SK바이오팜', '바팜', 'KT&G', '케이티앤지', '한미사이언스', '한미사', '내 수익률', '미국 증시', '브리핑', '공시', '코스피', '코스닥', '얼마야', '왜 떨어졌어', '왜 올랐어', '얼마예요', '어때', '알려 줘', '그만', '다음', '매수', '매도', '주문', '지정가', '뉴스', '일정', '환율', '나스닥'].concat(...[].concat((typeof A !== 'undefined' && A.HOLD) || [], (typeof A !== 'undefined' && A.WATCH) || [], (typeof A !== 'undefined' && A.US) || []).map(x => [x.name].concat(x.al || []))).filter((w, i, a) => w && a.indexOf(w) === i).slice(0, 100);
  window.kibaStt = o => {
    if (!o) return;
    if (o.type === 'log') {
      diag('ns ' + o.text);
      // 호출어 모델을 못 올림(12/9 18:31 맥 저장 공간이 꽉 찼을 때 등): 30초 뒤 다시 받아 올림, 최대 5번
      if (/^mode /.test(o.text)) S.modeAt = Date.now();  // 오디오 세션 전환: 직후 무음 판정은 틀림
      if (/wake model fail/.test(o.text)) S.mwFail = true;
      if (/wake model ok/.test(o.text)) { S.mwFail = false; S.mwRetry = 0; S.mwOk = true; setTimeout(readyCheck, 300); }
      if (/wake model fail/.test(o.text) && (S.mwRetry || 0) < 5) { S.mwRetry = (S.mwRetry || 0) + 1; setTimeout(() => { try { diag('ns wake model retry ' + S.mwRetry); NSTT.postMessage({ cmd: 'wake' }); } catch (e) { } }, 30000); }
      return;
    }
    if (o.type === 'clip') { spkClip(o); return; }  // 내 목소리에만 반응: 앱이 넘긴 최근 소리 (앱 13판)
    // 말소리 증거: 받아쓰기가 글자를 적은 시각. solo 대기 중이었으면 지금 깸 (잡음만으론 글자가 안 나옴)
    if ((o.type === 'partial' || o.type === 'final') && /[가-힣A-Za-z]/.test(o.text || '')) {
      S.heardAt = Date.now();
      // 키바가 말하는 중: 받아쓰기 끝 글자가 키바가 읽는 문장에 없으면 '사람이 새로 말함'으로 봄. 기다리던 끊기가 있으면 지금 끊음 (소음만으론 새 글자가 안 나옴)
      if (whTalking()) {
        // 키바 문장을 받아쓰기가 조금 다르게 적어도 '새 글자'로 보이던 것(12/9 19:08 c=0.79로 끊김) → 끝부분이 '키바(야)'처럼 들린 경우만
        const hh = hangul(o.text), tail = hh.slice(-2), pool = hangul(String(S.echoTxt || '').slice(-400));
        const kibaLike = /[키기끼퀴][바봐빠]/.test(hh.slice(-5)) || (hh.length >= 3 && jdist(jamo(hh.slice(-3)), WJ3) <= 1.6) || (hh.length >= 2 && jdist(jamo(hh.slice(-2)), WJ2) <= 0.8);
        if (tail.length === 2 && !pool.includes(tail) && kibaLike) {
          S.newSpeechAt = Date.now();
          const tw = S.talkWait; S.talkWait = null;
          if (tw && Date.now() - tw.at < 1800) { diag('ns wake talk heard c=' + tw.c.toFixed(2)); mwFire(tw.c, true); }
        }
      }
      const sp = S.soloPend; S.soloPend = null;
      if (sp && Date.now() - sp.at < 3000 && !S.listening && !S.awake && S.screen !== 'order' && Date.now() - (S.wakeAt || 0) > 1500 && voiceOk()) { diag('ns wake solo heard c=' + sp.c.toFixed(2)); mwFire(sp.c, false); }
    }
    // 키바 전용 언어 모델 (앱 9판): ready면 기기 안 받아쓰기에 종목 이름을 배운 모델이 붙음
    if (o.type === 'lm') { window.KIBA_LM = o.state === 'ready'; S.lm = o; diag('lm ' + o.state + (o.ms ? ' ' + o.ms + 'ms' : '') + (o.error ? ' ' + o.error : '')); if (S.lmAsk) { S.lmAsk = false; kToast(o.state === 'ready' ? '전용 언어 모델을 켰어요' : o.state === 'off' ? '전용 언어 모델을 껐어요' : o.state === 'unsupported' ? 'iOS 17부터 쓸 수 있어요' : '전용 언어 모델을 만들지 못했어요'); } if (document.querySelector('.kadmg')) render(); return; }
    if (o.type === 'error') {
      diag('ns err ' + o.error); on = false; const code = o.error === 'not_granted' ? 'not_granted' : o.error;
      if (pend) { pend.rej(Object.assign(new Error(code), { code })); pend = null; } else emit('s', { state: 'idle', reason: code });
      if (o.error === 'sr_denied') { window.KIBA_SR = 'denied'; window.kibaMic(window.KIBA_MIC); if (/^(air|talk|call|setup)$/.test(S.screen)) { S.micGuide = 'deny'; render(); } }  // 음성 인식 거절: 키바를 못 쓰고 설정으로 안내
      return;
    }
    if (o.type === 'state') { diag('ns state ' + o.state + (o.reason ? ' ' + o.reason : '')); on = o.state === 'listening'; if (on && !S.nsOn) S.nsOnAt = Date.now(); S.nsOn = on; if (on) setTimeout(readyCheck, 300); if (on && S.mwOk === undefined && !S.mwAsk && NSTT) { S.mwAsk = true; setTimeout(() => { if (S.mwOk === undefined) { try { diag('ns wake model ask'); NSTT.postMessage({ cmd: 'wake' }); } catch (e) { } } }, 4000); }  /* 앱이 웹보다 먼저 모델을 올려 'model ok'를 놓쳤으면 한 번 다시 받아서 준비 알림을 띄움 */ if (on && pend) { pend.res(); pend = null; } emit('s', { state: o.state, reason: o.reason }); return; }
    if (!on) return;
    if (S.wrec) { if (o.type === 'final') wrecTake(o); else if (o.type === 'partial') { S.wrec.heard = o.text; renderPhone(); } return; }  // 설정 › 호출어 녹음 중: 명령으로 처리하지 않음
    if (o.type === 'wake') { modelWake(+o.conf || 0); return; }
    if (whTalking()) {  // 키바가 말하는 중: 키바 목소리가 들어오므로 "키바야"일 때만 끼어들기
      // 주문 화면: 안내 중에도 주문 말("5주 더", "한 호가 올려", "주문해 줘", "뒤로")은 바로 받음. 안내 문장을 다시 들은 것은 버림
      if (o.type === 'final' && S.screen === 'order' && S.order && !orderEcho(o.text) && ORDW.test(o.text)) {
        diag('ns order ' + o.text.slice(0, 30)); hush(); S.speaking = false; S.listening = false; buf = ''; clearTimeout(bufT);
        // 주문 말도 조용할 때와 같은 길로: 소리가 있으면 일레븐랩스로 다시 받아 적은 뒤 처리 (2.5초 넘으면 아이폰 결과)
        if (o.wav && API.on && API.src.stt_ask === 'eleven') { const apple = o.text; nsQ = nsQ.then(() => elevenAsk(o.wav, words())).then(r => { const x = r && r.text ? r.text.trim() : ''; diag('ns eleven ' + (x ? (x === apple ? 'same' : 'diff') : 'fail') + ' ' + (r && r.ms || 0) + 'ms order'); if (S.screen === 'order' && S.order) orderVoice(x || apple); }); }
        else orderVoice(o.text);
        return;
      }
      // 말하는 중 부분 결과라도 "키바야"가 또렷하면(정확히 '…야'로 끝남) 문장 끝을 기다리지 않고 바로 멈춤: 0.5~1초 빨라짐. 키바가 지금 "키바야"가 든 문장을 읽는 중이면 제외
      if (o.type === 'partial') {
        if (strongWake(o.text) == null || /[키기]\s?바\s?야/.test(String(S.echoTxt || '').slice(-120)) || Date.now() - (S.wakeAt || 0) < 1500 || !voiceOk()) return;
        diag('ns barge partial ' + o.text.slice(0, 30)); S.wakeAt = Date.now(); S.mwKeep = true; try { kibaBarge('', false); } finally { S.mwKeep = false; }  // 받아쓰기를 새로 시작하지 않음: 이어 말하는 질문이 끊기지 않게 (앞에 섞인 키바 목소리는 '키바야' 앞까지 잘라 냄) if (!S.contOn) standbyOn(); else contEnsure(); return;
      }
      const rest = speechWake(o.text, true);
      if (rest == null || Date.now() - (S.wakeAt || 0) < 1500 || !voiceOk()) return;
      diag('ns barge ' + o.text.slice(0, 30)); S.wakeAt = Date.now(); kibaBarge(rest, !!rest); if (!S.contOn) standbyOn(); else contEnsure(); return;
    }
    if (o.type === 'partial') { lastP = o.text; emit('p', { text: o.text }); }
    else {  // 인식 후보가 여러 개면 키바가 알아듣는 문장(종목·질문이 맞는 것)을 고름
      let t = o.text; try { if (o.alts && o.alts.length > 1) t = bestAlt(o.alts.map(x => ({ transcript: x }))).transcript || t; } catch (e) { }
      // 질문 소리가 같이 오면 맥 서버 → 일레븐랩스로 다시 받아 적어 더 정확한 쪽을 씀 (늦거나 실패하면 아이폰 결과). 순서가 섞이지 않게 줄 세움
      const ask = o.wav && API.on && API.src.stt_ask === 'eleven' && (S.listening || S.awake || speechWake(t) != null);
      if (ask) {
        lastP = ''; emit('p', { text: t }); diag('ns final ' + t.slice(0, 30) + ` [${o.srv ? 'srv' : 'dev'} c=${o.conf != null ? (+o.conf).toFixed(2) : '-'} ${o.ms || 0}ms wav]`);
        const apple = t, words0 = words(), cands = [o.text].concat(o.alts || []).filter((v, i, a) => v && a.indexOf(v) === i);
        nsQ = nsQ.then(() => elevenAsk(o.wav, words0, cands)).then(r => {
          let x = r && r.text ? r.text.trim() : '';
          if (asrTake({ apple: o.text, alts: o.alts || [], eleven: r && r.eleven || '', final: x || apple })) return;  // 인식 측정 중: 질문으로 보내지 않음
          if (x && speechWake(apple) != null && speechWake(x) == null) x = '키바야 ' + x;  // 부른 말은 아이폰이 잡았는데 일레븐랩스가 놓친 경우
          diag('ns eleven ' + (x ? (x === apple ? 'same' : 'diff') : 'fail') + ' ' + (r && r.ms || 0) + 'ms');
          if (!on) return;
          nsQuick = true; try { emit('f', { text: x || apple }); } finally { nsQuick = false; }  // 앱이 이미 말 끝(침묵)을 보고 보냈으므로 바로 질문 처리
        });
        return;
      }
      if (S.asr && S.listening && asrTake({ apple: o.text, alts: o.alts || [], eleven: '', final: t })) { lastP = ''; return; }
      lastP = ''; diag('ns final ' + t.slice(0, 30) + (t !== o.text ? ' (후보: ' + o.text.slice(0, 20) + ')' : '') + (o.srv != null ? ` [${o.srv ? 'srv' : 'dev'} c=${o.conf != null ? (+o.conf).toFixed(2) : '-'} ${o.ms || 0}ms n=${(o.alts || []).length}]` : '')); emit('f', { text: t });
    }
  };
  return {
    native: true,
    onPartial: f => cb.p.push(f), onFinal: f => cb.f.push(f), onState: f => cb.s.push(f),
    start() {
      if (on) return Promise.resolve();
      // 12/10 19:00 '삼전 얼마야' 무반응: 앱이 앞으로 막 돌아온 순간 보낸 start를 앱이 못 받아(상태 답 없음) 10초짜리 대기가 남았고, 그 뒤 듣기도 같은 대기를 기다리기만 함
      // → 기다린 지 1.5초 넘었으면 start를 다시 보내고, 새로 보낸 뒤에도 1.5초 안에 listening이 안 오면 한 번 더
      if (pend) { if (Date.now() - pend.at > 1500) { pend.at = Date.now(); diag('ns start resend'); try { NSTT.postMessage({ cmd: 'start', words: words() }); } catch (e) { } } return pend.p; }
      let res, rej; const p = new Promise((a, b) => { res = a; rej = b; }); pend = { p, res, rej, at: Date.now() };
      NSTT.postMessage({ cmd: 'start', words: words() });
      setTimeout(() => { if (pend && pend.p === p && !on) { pend.at = Date.now(); diag('ns start retry'); try { NSTT.postMessage({ cmd: 'start', words: words() }); } catch (e) { } } }, 1500);
      setTimeout(() => { if (pend && pend.p === p) { pend = null; rej(Object.assign(new Error('mic'), { code: 'mic' })); } }, 10000);  // 처음엔 음성 인식 허용 창이 떠서 넉넉히
      return p;
    },
    kick(keep) { try { NSTT.postMessage({ cmd: 'start', words: words(), keep: !!keep }); } catch (e) { } },  // keep: 조용할 때 부른 경우 이어 말하는 문장을 끊지 않음  // 끼어들기 직후: 새 문장으로 다시 듣기 (엔진이 멈췄으면 앱이 다시 켬)
    stop() { if (!on) return Promise.resolve(); on = false; try { NSTT.postMessage({ cmd: 'stop' }); } catch (e) { } return Promise.resolve(); },
    // '말하기 끝': 지금까지 들린 문장(중간 결과)을 바로 가져가고, 같은 문장이 final로 또 오지 않게 새로 시작
    flush() { const t = lastP; lastP = ''; diag('tap-end ns ' + t.slice(0, 30)); try { NSTT.postMessage({ cmd: 'reset' }); } catch (e) { } return Promise.resolve(t); },
  };
}
// 질문을 듣는 동안은 애플 서버 인식(종목명이 더 정확), '키바야' 대기는 기기 안. 앱 3판부터 (옛 앱은 모르는 명령이면 듣기를 멈춤)
let nsMode = null;
let wakeAsked = false, nsAec = false;
setInterval(() => {
  if (!NSTT || !(window.KIBA_APPV >= 3)) return;
  if (!wakeAsked && window.KIBA_APPV >= 4 && API.on) { wakeAsked = true; try { NSTT.postMessage({ cmd: 'wake' }); } catch (e) { } }
  if (S.wrec && !(S.screen === 'setup' && S.ssub === 'wake')) wrecStop();
  if (window.KIBA_APPV >= 5 && !!S.set.aec !== nsAec) { nsAec = !!S.set.aec; try { NSTT.postMessage({ cmd: 'aec', on: nsAec }); } catch (e) { } }
  const want = !!(S.listening || S.awake || (S.screen === 'order' && S.order));
  if (want === nsMode) return; nsMode = want;
  try { NSTT.postMessage({ cmd: 'mode', srv: want }); } catch (e) { }
}, 200);
function whSend(sr) {
  const wav = whWav(WH.buf, WH.n, sr); WH.last = Date.now();
  const keep = sr * 0.5; while (WH.buf.length > 1 && WH.n - WH.buf[0].length > keep) WH.n -= WH.buf.shift().length;  // 0.5초만 겹치게 남김
  if (!wav) return;
  WH.busy = true;
  fetch('/v1/stt', { method: 'POST', headers: Object.assign(apiH(), { 'Content-Type': 'audio/wav' }), body: wav })
    .then(r => r.ok ? r.json() : null).then(j => {
      const t = j && j.text; if (!t || !whTalking()) return;
      contShow(t); const rest = speechWake(t, true); if (rest == null || Date.now() - (S.wakeAt || 0) < 1500) return;
      if (!voiceOk()) return;
      S.wakeAt = Date.now(); whStop(); kibaBarge(rest, !!rest); if (!S.contOn) standbyOn(); else contEnsure();
    }).catch(() => { }).finally(() => { WH.busy = false; });
}
setInterval(() => { const talk = whTalking(); if (talk && !WH.on && whOk() && (IOS || !S.contLive)) whStart(); else if (!talk && (WH.on || WH.st)) whStop(); else if (WH.keep && !whOk()) whRelease(); }, 250);
// "키바야"(세 글자)로 부른 경우만: 키바가 스스로 말하는 "키바예요·키바의"와 헷갈리지 않게
// 키바가 말하는 동안 "키바야" 찾기: 받아쓰기에 키바 목소리가 섞여 붙어 적혀도(…올랐어요키바야) 찾도록 띄어쓰기 무시하고 세 글자씩 자모로 비교.
// 키바가 지금 읽는 문장에 있는 글자 조각은 제외하고, '키바' 두 글자는 지금 읽는 문장에 '키바'가 없을 때만 받음
// strict: 키바가 말하는 중(브리핑·답변)엔 문장 맨 앞에서 부른 경우만 (말 중간의 비슷한 소리·키바 목소리로 스스로 끊기지 않게)
function speechWake(t, strict) {
  const r = strongWake(t); if (r != null) return r;
  const pool = hangul(String(S.echoTxt || '').slice(-300) + ' ' + (S.talk ? S.talk.cap : '')), idx = [];
  for (let i = 0; i < t.length; i++) if (/[가-힣]/.test(t[i])) idx.push(i);
  for (let k = 0; k + 3 <= idx.length; k++) {
    if (strict && k > 0) break;
    const w = t[idx[k]] + t[idx[k + 1]] + t[idx[k + 2]];
    const ini = c => CHO[Math.floor((c.charCodeAt(0) - 0xac00) / 588)];
    const alone = (idx[k] === 0 || !/[가-힣]/.test(t[idx[k] - 1])) && (idx[k + 2] + 1 >= t.length || !/[가-힣]/.test(t[idx[k + 2] + 1]));
    if (!'ㅋㄱㄲㅊㅌㅎㅍ'.includes(ini(w[0])) && !(alone && ini(w[0]) === 'ㅇ')) continue;  // 첫소리 ㅋ류(소음 속 '피바야', 따로 떨어진 '이바야'도)
    if (!'ㅂㅍㅃ'.includes(ini(w[1])) && !(alone && 'ㄱㅁ'.includes(ini(w[1])))) continue;  // 둘째 ㅂ류(따로 떨어진 '키가야·키마야'도)
    if (!/[야아여]/.test(w[2])) continue;  // '키바예요'(키바 자기소개)와 헷갈리지 않게 예·요는 뺌
    if (idx[k + 2] - idx[k] <= 4 && !pool.includes(w) && jdist(jamo(w), WJ3) <= 1) return t.slice(idx[k + 2] + 1).replace(/^[\s,.!?~]+/, '');
  }
  const m = t.match(/(?:키|기)\s*바(?![예의가는를에이야아여])/);
  if (m && !pool.includes('키바')) return t.slice(m.index + m[0].length).replace(/^[\s,.!?~]+/, '');
  return null;
}
function contShow(t) { S.contHeard = String(t).slice(-36); const e = document.getElementById('contheard'); if (e) e.textContent = '들은 말: “' + S.contHeard + '”'; }
function strongWake(t) { const r = wakeRest(t); if (r == null) return null; const p0 = t.slice(0, t.length - r.length), pre = hangul(p0); return (pre.length >= 3 && /[야아여]$/.test(pre)) || /k\s*e{0,2}\s*[iy]\s*[bv]\s*b?\s*a\s*(?:y\s*a|야|아)[\s,.!?~]*$/i.test(p0) ? r : null; }  // 영어로 적힌 Kiba야·KIBA ya도 부른 걸로
// 질문 맨 앞의 호출어는 빼고 뒤의 말만 씀: "키바야 삼성전자 얼마야" → "삼성전자 얼마야". 받아쓰기가 틀린 기바야·키바아·키 바 야·Kiba야, 두 번 부른 것도 뺌. "키바가 뭐야"처럼 조사가 붙은 말은 그대로 둠
const WAKE0 = /^[\s,.!?~"'“”]*(?:(?:키|기|끼|치|티|퀴)\s*(?:바|파|빠|봐|와)\s*(?:야아|야|아|여|요|예|얌)?|k\s*e{0,2}\s*[iy]\s*[bv]\s*b?\s*a\s*(?:y\s*a|야)?)(?=[\s,.!?~"'“”]|$)/i;
/* 맨 앞 한두 어절이 소리로 '키바야'와 비슷하면 호출어로 보고 뺌 (아이폰이 피바야·키보야·키위야·Kiva야처럼 적는 경우). 뒤에 붙은 '요'·쉼표도 같이 */
function fuzzyLead(s) {
  const lat = s.match(/^k\s*[ie]{1,2}\s*[iy]?\s*[bvw]\s*b?\s*a\s*(?:y\s*a|야|아|요)?(?:요)?(?=[\s,.!?~가-힣]|$)/i);
  if (lat) return s.slice(lat[0].length).replace(/^[\s,.!?~"'“”]+/, '');
  for (const n of [1, 2]) {
    const m = s.match(n === 1 ? /^([가-힣]{2,4})(?=[\s,.!?~]|$)/ : /^([가-힣]{1,2})\s([가-힣]{1,2})(?=[\s,.!?~]|$)/);
    if (!m) continue;
    let w = n === 1 ? m[1] : m[1] + m[2];
    if (w.length > 3 && /요$/.test(w)) w = w.slice(0, -1);  // 키바야요
    const d3 = w.length === 3 ? jdist(jamo(w), WJ3) : 9, d2 = w.length === 2 ? jdist(jamo(w), WJ2) : 9;
    if ((d3 <= 1.2 && /[야아여요]$/.test(w)) || d2 <= 0.8 || /^(?:키위|기위)야$/.test(w)) return s.slice(m[0].length).replace(/^[\s,.!?~"'“”]+/, '');
  }
  return null;
}
function dropWake(t) {
  let s = String(t || '').trim();
  // 키바 목소리나 앞말에 붙어 적힌 "…올랐어요키바야 삼성전자": 붙은 키바야도 마지막 것 뒤만 남김 (일반 문장에 '키바야' 글자가 붙어 나올 일은 거의 없음)
  const glued = [...s.matchAll(/(?:키|기|끼)(?:바|봐|빠)(?:야|여)/g)].pop();
  if (glued) s = s.slice(glued.index + 3).replace(/^[\s,.!?~"'“”]+/, '');
  for (let n = 0; n < 3; n++) {
    const g = s.match(/^(?:키|기)(?:바|봐)야(?=[가-힣]{2})/); if (g) { s = s.slice(3); continue; }  // 붙여 적은 "키바야삼성전자"
    const m = s.match(WAKE0); if (m) { s = s.slice(m[0].length).replace(/^[\s,.!?~"'“”]+/, ''); continue; }
    const fz = fuzzyLead(s); if (fz != null) { s = fz; continue; }
    const lone = s.match(/^(?:야|여|요)(?=[\s,.!?~]|$)/); if (lone) { s = s.slice(lone[0].length).replace(/^[\s,.!?~]+/, ''); continue; }  // "키바 / 야 삼성전자"처럼 호출어 끝 글자만 남은 경우
    const w = s.match(/^([가-힣]{3})(?=[\s,.!?~]|$)/);
    if (w && /[야아여]$/.test(w[1]) && jdist(jamo(w[1]), WJ3) <= 1) { s = s.slice(w[0].length).replace(/^[\s,.!?~]+/, ''); continue; }
    break;
  }
  const r = s.length > 3 ? strongWake(s) : null;  // 키바 목소리가 앞에 섞여 적힌 경우("…올랐어요 키바야 삼성전자는"): 마지막 "키바야" 뒤만
  if (r != null && r !== s) return dropWake(r);  // 문장 가운데서 "키바야"로 다시 부르면 새 질문: 마지막 호출어 뒤만 남김
  // 문장 가운데에 따로 떨어져 적힌 "키바야"도 뺌 ("삼성전자 키바야 얼마야" → "삼성전자 얼마야"). "키바가·키바는"처럼 조사가 붙은 말은 그대로
  return s.replace(WAKEG, ' ').replace(/\s{2,}/g, ' ').trim();
}
// 아이폰 받아쓰기가 앞 질문까지 이어 붙여 돌려준 경우: 호출어 앞부분이 이미 보낸 질문이면 버림
function prevQ(p) { const h = hangul(p).replace(/(?:키|기|끼|퀴)(?:바|봐|빠|버)(?:야|아|여)$/, ''); if (h.length < 2 || !S.talk) return false; const L = S.talk.log.filter(m => m.u).map(m => hangul(m.u)).join('|'); return L.includes(h.slice(-Math.min(h.length, 8))) || L.includes(h.slice(0, Math.min(h.length, 8))); }
const WAKEG = /(^|[\s,.!?~"'“”])(?:키|기|끼|퀴)\s?(?:바|봐|빠)\s?(?:야|아|여)(?![가-힣])|(^|[\s,.!?~])k\s?[iy]\s?bb?a\s?ya(?![a-z가-힣])/gi;
function wakeStrip(t) { const r = wakeRest(t); if (r == null) return t; return hangul(t.slice(0, t.length - r.length)).length <= 4 ? r : t; }

// ---------- 호출어 "키바야"
const WAKE = /(?:^|[^가-힣])(?:키|기|끼|치|티)\s*(?:바|파|빠|봐|와)\s*(?:야|아|여)?(?![가-힣])|k\s*e{0,2}\s*[iy]\s*[bv]\s*b?\s*a\s*(?:y\s*a|야)?(?![a-z가-힣])/i;  // 호출어 "키바야" (받아쓰기가 흔히 틀리는 기바야·키 바 야·키봐야·치바야·Kiba야, 그리고 맨 앞의 "키바"도 받음. "키바가 뭐야"처럼 바로 조사가 붙으면 안 받음)
let wbuf = '', wT = null, awT = null, wrec = null;
// 받아쓰기가 "키바야"를 엉뚱하게 적어도 자모(ㅋㅣㅂㅏㅇㅑ)가 거의 같으면 호출로 봄. 비슷한 소리(ㅋ·ㄱ·ㅊ·ㅌ, ㅂ·ㅍ·ㅁ, ㅏ·ㅑ·ㅘ)는 조금만 틀린 걸로 셈
const CHO = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ', JUNG = 'ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ', JONG = ' ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ';
const jamo = w => { let o = []; for (const ch of w) { const c = ch.charCodeAt(0) - 0xac00; if (c < 0 || c > 11171) continue; o.push(CHO[Math.floor(c / 588)], JUNG[Math.floor(c % 588 / 28)]); if (c % 28) o.push(JONG[c % 28]); } return o; };
const NEAR = ['ㅋㄱㄲㅊㅌㅎ', 'ㅂㅍㅃㅁ', 'ㅏㅑㅘㅓ', 'ㅑㅏㅕㅒ', 'ㅣㅟㅢ'];
const jcost = (a, b) => a === b ? 0 : NEAR.some(g => g.includes(a) && g.includes(b)) ? 0.4 : 1;
const jgap = x => x === 'ㅇ' ? 0.3 : 1;  // 받침이 다음 글자로 넘어가는 경우(킵아야) ㅇ은 싸게
function jdist(a, b) { const d = [[0]]; for (let j = 1; j <= b.length; j++) d[0][j] = d[0][j - 1] + jgap(b[j - 1]); for (let i = 1; i <= a.length; i++) { d[i] = [d[i - 1][0] + jgap(a[i - 1])]; for (let j = 1; j <= b.length; j++) d[i][j] = Math.min(d[i - 1][j] + jgap(a[i - 1]), d[i][j - 1] + jgap(b[j - 1]), d[i - 1][j - 1] + jcost(a[i - 1], b[j - 1])); } return d[a.length][b.length]; }
const WJ3 = jamo('키바야'), WJ2 = jamo('키바');
function wakeFuzzy(t) {
  const sy = []; for (let i = 0; i < t.length; i++) if (/[가-힣]/.test(t[i])) sy.push(i);
  for (let k = 0; k < sy.length; k++) {
    const i = sy[k]; if (i > 0 && /[가-힣]/.test(t[i - 1])) continue;          // 낱말 첫 글자에서만 시작
    for (const n of [3, 2]) {
      if (k + n > sy.length) continue;
      const end = sy[k + n - 1]; if (end - i > n + 1) continue;                  // 띄어 적은 "키 바 야"까지만
      if (end + 1 < t.length && /[가-힣]/.test(t[end + 1])) continue;          // 뒤에 조사가 바로 붙으면 아님 ("키바가")
      const w = sy.slice(k, k + n).map(x => t[x]).join(''), dd = jdist(jamo(w), n === 3 ? WJ3 : WJ2);
      if (n === 3 ? dd <= 1 : (dd <= 0.4 && k === 0)) return end + 1;          // "키바" 두 글자는 말 맨 앞에서만
    }
  }
  return -1;
}
const wakeRest = t => { const m = t.match(WAKE); if (m) return t.slice(m.index + m[0].length).replace(/^[\s,.!?~]+/, ''); const e = wakeFuzzy(t); return e >= 0 ? t.slice(e).replace(/^[\s,.!?~]+/, '') : null; };
function chime() { if (silentNow()) { tick(); return; } if (!S.sound) return; try { ac(); const t = AC.currentTime; tone(988, t, .12, .08); tone(1319, t + .11, .16, .08); } catch (e) { } }
function sleepWake(quiet) { clearTimeout(awT); clearTimeout(wT); S.awake = false; wbuf = ''; S.interim = ''; if (!quiet && S.talk && !S.speaking) { S.talk.cap = '필요하면 언제든 “키바야”라고 불러 주세요.'; } render(); }
function wakeHit(rest) {
  if (!S.wakeManual && wakeBlocked('hit', true)) return;
  bargeIn(); chime(); diag('listen wake'); S.follow = false; S.awake = true; wbuf = dropWake(rest || ''); S.noti = null; utterStart();
  if (S.ring) { const k = S.ring; stopRing(); S.ring = null; logHist(k, '놓침'); }
  if (!S.talk) openTalk(null);
  S.screen = 'talk'; S.talk.cap = '네, ' + A.ME + ' 님. 말씀하세요.'; S.interim = wbuf; render();
  clearTimeout(awT); awT = setTimeout(() => { if (S.awake && !wbuf.trim()) sleepWake(); }, 7000);
}
function wakeHear(text, fin) {
  S.heard = String(text).slice(-40); renderEng(); const hv = document.getElementById('wkheard'); if (hv) hv.textContent = '들은 말: “' + S.heard + '”';
  if (NO_BARGE && (S.speaking || (S.talk && S.talk.playing))) { if (fin && speechWake(text, true) != null) wakeBlocked('text', true); return; }
  if (S.speaking || (S.talk && S.talk.playing)) { const r = speechWake(text, true); if (r != null && (S.mwKeep || !mwActive() || strongWake(text) != null) && Date.now() - (S.wakeAt || 0) > 1500) { if (!voiceOk()) { if (fin) vpReject(); return; } S.wakeAt = Date.now(); bargeIn(); wakeHit(fin ? r : ''); } else if (fin) wbuf = S.awake ? wbuf : ''; return; }
  // '키바야'로 끊은 직후(awake)엔 시간으로 버리지 않음: 바로 이어 말한 질문도 받음 (키바 문장과 일곱 글자 넘게 겹칠 때만 울림으로 봄)
  if ((S.awake ? hangul(text).length >= 7 && selfHeard(text) : (Date.now() - (S.spokeAt || 0) < 1200 || selfHeard(text))) && strongWake(text) == null) { if (fin) wbuf = S.awake ? wbuf : ''; return; }
  const cur = ((S.awake ? wbuf : wbuf) + ' ' + text).trim();
  if (!S.awake) {
    const r = wakeRest(cur);
    if (r == null) { if (fin) wbuf = cur.slice(-40); return; }
    if (!S.mwKeep && mwActive() && strongWake(cur) == null && !mwFuse(cur)) { if (fin) wbuf = cur.slice(-40); return; }  // 호출어 모델이 돌면 받아쓰기는 '키바야'가 그대로 적힌 경우만
    if (noisy() && !fin) return;
    if (!voiceOk()) { if (fin) { wbuf = ''; vpReject(); } return; }
    if (!S.spkPass && spkOn()) { const rr = fin ? r : '', cl = cur.length; spkGate(() => { if (S.awake || S.listening) return; wakeHit(rr); if (!fin) S.wakePartialSkip = cl; }, 'text'); if (fin) wbuf = ''; return; }
    wakeHit(fin ? r : ''); if (!fin) S.wakePartialSkip = cur.length; return;
  }
  if (S.follow && wakeRest(cur) != null) S.follow = false;  // 이어 묻기 중에 '키바야'로 부르면 거르지 않음
  const cmd = dropWake(wakeRest(cur) != null ? wakeRest(cur) : cur);
  if (fin) wbuf = cmd;
  S.interim = cmd; renderPhone(); renderWatch();
  if (fin && cmd) {
    clearTimeout(wT); clearTimeout(awT);
    wT = setTimeout(() => { const c = wbuf.trim(), fol = S.follow; S.follow = false; S.awake = false; wbuf = ''; S.interim = ''; if (c && !heardVoice()) { noiseOnly(); return; } if (c && fol) { const why = followDrop(c); if (why) { diag('follow drop len=' + c.length + ' reason=' + why); sleepWake(); return; } } if (c) submit(c); }, 700);
  }
}
let lastRearm = 0;
function rearmWake(reason) {
  if (reason === 'viewer_stopped' || reason === 'not_granted') { wakeOff('호출어 대기가 멈췄어요. 다시 켜 주세요.'); return; }
  // 아이폰은 키바 목소리 재생·끼어들기 때 받아쓰기가 자주 끊김: 끄지 말고 점점 길게 쉬었다가 다시 켬 (연속 6번 실패할 때만 끔)
  const quick = Date.now() - lastRearm < 2500; lastRearm = Date.now();
  S.rearmN = quick ? (S.rearmN || 0) + 1 : 0;
  if (S.rearmN > 6) { S.rearmN = 0; wakeOff('호출어 대기가 멈췄어요' + (reason === 'hidden' ? '(화면이 가려졌어요)' : '') + '. 다시 켜 주세요.'); return; }
  setTimeout(() => {
    if (!S.wakeOn) return;
    let p; try { p = DICT.start(); } catch (e) { p = Promise.reject(e); }
    Promise.resolve(p).catch(() => rearmWake('retry'));
  }, quick ? Math.min(3000, 300 * S.rearmN) : 0);
}
function wakeOn() {
  S.autoMiss = 0; contStop(); if (S.set.voiceOnly && VP.tpl) micStart(false);
  if (DICT) {
    let p; try { p = DICT.start(); } catch (e) { p = Promise.reject(e); }
    S.wakeOn = true; S.note = '“키바야”라고 부르면 바로 들어요. 키바가 말하는 동안에는 듣지 않아요.'; render();
    Promise.resolve(p).catch(e => { S.wakeOn = false; S.note = /not_granted/.test(String(e && (e.code || e.message || e))) ? '마이크 사용이 거절돼서 호출어를 켤 수 없어요.' : '호출어 대기를 시작하지 못했어요. 다시 눌러 주세요.'; render(); });
    return;
  }
  if (SR) {
    try {
      wrec = new SR(); wrec.lang = 'ko-KR'; wrec.continuous = true; wrec.interimResults = true;
      wrec.onresult = e => { if (S.micNoInput) { S.micNoInput = false; renderPhone(); } pulse(); for (let i = e.resultIndex; i < e.results.length; i++) wakeHear(e.results[i][0].transcript, e.results[i].isFinal); };
      wrec.onerror = e => { micErr(e); if (/not-allowed|service-not-allowed/.test(e.error)) wakeOff('이 화면에서는 마이크를 쓸 수 없어서 호출어를 켤 수 없어요.'); };
      wrec.onend = () => { if (S.wakeOn) { try { wrec.start(); } catch (x) { } } };
      wrec.start(); S.wakeOn = true; S.note = '“키바야”라고 부르면 바로 들어요.';
    } catch (e) { S.note = '호출어 대기를 시작하지 못했어요.'; }
    render(); return;
  }
  S.note = '이 브라우저에서는 호출어를 쓸 수 없어요. 크롬이나 엣지에서 열어 주세요.'; render();
}
function wakeOff(note) {
  S.wakeOn = false; sleepWake(true);
  try { if (DICT) { S.wakeStopping = true; DICT.stop().catch(() => { }); } } catch (e) { }
  try { if (wrec) { const r = wrec; wrec = null; r.onend = null; r.stop(); } } catch (e) { }
  S.note = note || ''; render();
}
function bargeIn() { S.follow = false; S.qid = (S.qid || 0) + 1; const T = S.talk;  /* 끊으면 이미 보낸 질문의 답(늦게 도착)은 버림: 12/9 18:27 끊은 뒤 2초 만에 옛 답이 재생됨 */ diag('barge playing=' + !!(T && T.playing) + ' speaking=' + !!S.speaking + (T && T.playing ? ' resumeAt=' + T.i : '')); if (T && T.playing) { T.playing = false; T.resumeAt = T.i; } hush(); }
const FOLLOW_MS = 8000;  // 답 뒤 이어 묻기 시간
function maybeAuto() {
  if (S.readHold) return;
  if (Date.now() - (S.textOnlyAt || 0) < 3000) { diag('auto skip text only'); render(); return; }  // 목소리를 못 내고 글자로만 답했으면(서버 재시작 중 등) 이어 듣기 마이크를 켜지 않음 — 혼자 켜진 것처럼 보임 (12/9 20:13)
  // 한 번 부르면 질문 하나: 답을 마치면 다시 듣지 않고 '키바야' 대기로. 키바가 되물은 경우(…까요? 등)만 이어서 들음
  const T0 = S.talk, asked0 = T0 && (T0.pendingResume || /(\?|다시 말씀해 주세요\.|말씀하세요\.|말씀해 주세요\.)\s*$/.test(T0.lastSay || T0.cap || ''));  // 되묻거나 '다시 말씀해 주세요'면 이어서 들음
  // 12/9 오너 결정: '키바야' 한 번에 일 하나 + 답이 끝나고 8초 동안은 "키바야" 없이 이어 물을 수 있음 ("그럼 하이닉스는?"). 말이 없으면 대기로
  if (!asked0 && S.screen !== 'order') {
    if (S.talk && !(S.typedQuiet && S.set.quietType !== false) && (S.nuCnt || 0) < 2 && S.sound) {
      if (S.wakeOn) { diag('listen follow'); S.follow = true; S.awake = true; wbuf = ''; clearTimeout(awT); awT = setTimeout(() => { S.follow = false; if (S.awake && !wbuf.trim()) sleepWake(); }, FOLLOW_MS); render(); return; }
      if (S.contOn) { setTimeout(() => { const T = S.talk; if (!T || S.listening || S.speaking || T.playing || S.readHold) return; contListen(); diag('listen follow'); S.follow = true; clearTimeout(S.contT); S.contT = setTimeout(() => { S.follow = false; if (S.listening && !buf.trim() && !S.interim && S.talk) { S.listening = false; render(); } }, FOLLOW_MS); render(); }, 400); return; }
    }
    S.listening = false; S.awake = false; contEnsure(); render(); return;
  }
  if ((S.nuCnt || 0) >= 2) { if (S.talk) { S.talk.cap = (S.talk.cap || '') + ' 필요하면 “키바야”라고 불러 주세요.'; render(); } return; }  // 답을 읽는 중(전체 문장 보기·스크롤·화면 터치)엔 마이크를 다시 켜지 않음. '말하기'나 다음 질문에서 풀림
  if (S.typedQuiet && S.set.quietType !== false) return;  // 글자로 묻는 중엔 마이크를 다시 켜지 않음
  if (S.wakeOn) { if (S.talk) { S.awake = true; wbuf = ''; clearTimeout(awT); awT = setTimeout(() => { if (S.awake && !wbuf.trim()) sleepWake(); }, FOLLOW_MS); render(); } return; }
  if (!S.set.handsfree || !S.talk || S.listening || S.autoMiss >= 3 || !(DICT || SR) || !S.sound) return;
  setTimeout(() => { if (S.talk && !S.listening && !S.speaking && !(S.talk.playing)) { S.auto = true; listen(); } }, IOS ? 600 : 350);  // 아이폰은 소리가 끝나고 마이크로 넘어가는 데 시간이 조금 더 걸림
}
// 앱(Whisper) '말하기 끝': 누르자마자 진동·'생각하는 중' 표시, 녹음분을 바로 보내 답을 받음. 소리가 거의 없으면 '잘 못 들었어요'
function whEnd() {
  if (S.ending) return; S.ending = true; const T = S.talk;
  diag('tap-end listening=' + S.listening + ' wake=' + !!S.wakeOn + ' cont=' + S.contOn);
  try { NATIVE && window.webkit.messageHandlers.haptic && window.webkit.messageHandlers.haptic.postMessage('light'); } catch (e) { }
  clearTimeout(bufT); clearTimeout(S.contT); if (T) T.cap = '생각하는 중…'; S.interim = ''; render();
  DICT.flush().then(t => {
    S.ending = false; if (t && !(S.contOn && selfHeard(t))) buf += ' ' + (S.contOn ? wakeStrip(t) : t);
    if (!buf.trim()) { buf = ''; S.listening = false; if (!S.contOn) { try { DICT.stop().catch(() => { }); } catch (e) { } } if (T) T.cap = '잘 못 들었어요. 다시 말씀해 주세요.'; render(); return; }
    flushDict();
  });
}
function listen() {
  S.readHold = false;
  S.typedQuiet = false;
  const auto = S.auto; S.auto = false;
  if (!window.claude && !micOk()) { S.micGuide = (NATIVE ? micDen() : MICPERM === 'denied') ? 'deny' : 'ask'; render(); return; }
  if (S.listening) { if (S.contOn === 'sr') contFlush(); else if (DICT && DICT.flush) whEnd(); else if (DICT) flushDict(); else { try { rec && rec.stop(); } catch (e) { } } return; }
  if (S.wakeOn && !(S.screen === 'order' && S.order)) { if (!auto) { S.wakeManual = true; try { wakeHit(''); } finally { S.wakeManual = false; } } return; }  // 말하기 버튼: 막지 않음
  const ov = S.screen === 'order' && S.order;  // 주문 화면에서 말로 수량·가격 조절: 화면을 그대로 두고 들음
  if (S.set.voiceBarge && !ov) { contStart(); if (S.contOn) { micStart(false); utterStart(); if (!S.talk) openTalk(null); if (S.screen !== 'talk') S.screen = 'talk'; contListen(); return; } }
  bargeIn(); micStart(false); utterStart();
  if (!ov) { if (!S.talk) openTalk(null); if (S.screen !== 'talk') S.screen = 'talk'; }
  if (DICT) {
    buf = ''; let p;
    try { p = DICT.start(); } catch (e) { p = Promise.reject(e); }
    S.listening = true; S.note = ''; render();
    Promise.resolve(p).catch(e => { S.listening = false; if (auto) { S.autoMiss = 2; render(); return; } const no = /not_granted/.test(String(e && (e.code || e.message || e))); if (no) DICT = null; S.note = no ? '마이크 사용이 거절됐어요. 아래 입력창에 글자로 말해 주세요.' : '음성 인식을 시작하지 못했어요. 다시 누르거나 글자로 입력해 주세요.'; render(); });
    return;
  }
  if (SR) {
    try {
      rec = new SR(); rec.lang = 'ko-KR'; rec.interimResults = true; rec.maxAlternatives = 5;
      rec.onresult = e => { if (S.micNoInput) { S.micNoInput = false; renderPhone(); } pulse(); const r = e.results[e.results.length - 1]; if (selfHeard(r[0].transcript)) return; S.interim = dropWake(r[0].transcript); if (r.isFinal) { S.interim = ''; S.listening = false; S.autoMiss = 0; if (!heardVoice()) { noiseOnly(); return; } const b = bestAlt(r); submit(b.transcript, b.confidence || null); } else renderPhone(); };
      rec.onerror = e => { micErr(e); S.listening = false; if (auto || e.error === 'no-speech') { if (auto) S.autoMiss++; render(); return; } S.note = /not-allowed|service-not-allowed/.test(e.error) ? '이 화면에서는 마이크를 쓸 수 없어요. 아래 입력창에 글자로 말해 주세요.' : e.error === 'no-speech' ? '말소리가 들리지 않았어요. 다시 눌러 말해 주세요.' : '음성 인식 오류예요. 글자로도 말할 수 있어요.'; render(); };
      rec.onend = () => { S.listening = false; S.interim = ''; render(); };
      rec.start(); S.listening = true; S.note = '';
    } catch (e) { S.note = '음성 인식을 시작하지 못했어요. 글자로 입력해 주세요.'; }
    render(); return;
  }
  S.note = '이 환경에서는 음성 인식을 쓸 수 없어요. 아래 입력창에 글자로 말해 주세요.'; render(); $('txt').focus();
}

// ---------- 대화·브리핑
function openTalk(slot) { S.talk = { t0: Date.now(), slot: slot, title: slot ? SL[slot].label : '키바와 대화', segs: [], i: 0, log: [], cap: '무엇이든 물어보세요.', playing: false, resumeAt: null, pendingResume: false, last: null, lastSay: '', before: null }; S.screen = 'talk'; }
function startBrief(slot) {
  hush(); stopRing(); S.typedQuiet = false; (S.bHeard = S.bHeard || {})[slot] = true;
  const API_TITLE = { morning: '아침 브리핑', lunch: '점심 브리핑', close: '장마감 브리핑', night: '저녁 브리핑', weekend: '주말 브리핑' };
  if (S.set.voiceBarge && S.sound) { contStart(); if (!IOS) micStart(false); }  // 말로 끼어들기: 브리핑 동안 계속 받아쓰며 사용자 말이 섞이면 멈춤
  openTalk(slot);
  if (API.on) {
    const T = S.talk; T.title = API_TITLE[API_SLOT[slot]] || '키바 브리핑'; T.cap = '브리핑을 준비하고 있어요…'; T.prep = true; render();
    apiBrief(slot).catch(() => new Promise(r => setTimeout(r, 1500)).then(() => { diag('brief retry'); return apiBrief(slot); })).then(segs => { if (S.talk !== T) return; if (!segs.length) segs = [{ k: '안내', t: '지금은 전해 드릴 새 소식이 없어요.' }]; T.segs = segs; if (!T.prep) { T.i = 0; T.resumeAt = 0; render(); return; } T.playing = true; playFrom(); })  // 준비 중에 말을 걸었으면 끊지 않고 '이어서'를 기다림
      .catch(() => { if (S.talk !== T || !T.prep) return; T.segs = [{ k: '오류', t: '서버에서 브리핑을 받지 못했어요. 잠시 뒤 다시 시도해 주세요.' }]; T.playing = true; playFrom(); });
    return;
  }
  const T = S.talk, b = A.briefing(slot, opts(), S.delivered);
  T.before = JSON.parse(JSON.stringify(S.delivered)); T.segs = b.segs; S.rows = b.rows;
  A.markDelivered(b, SL[slot].snap, S.delivered);
  T.playing = true; playFrom();
}
function showSeg(i) { const T = S.talk; if (!T || !T.segs[i]) return; T.i = i; const g = T.segs[i]; T.cap = g.t; T.lastSay = g.t; T.log.push({ a: g.t }); render(); }
function finishBrief(T) { T.i = T.segs.length; T.playing = false; S.speaking = false; logHist(T.slot, '들음'); render(); maybeAuto(); }
function playFrom() {
  const T = S.talk; if (!T || !T.playing) return;
  if (!useC() || REC.ids || API.on) return playSeg();
  if (T.i >= T.segs.length) return finishBrief(T);
  hush(); const my = tok, start = T.i; S.speaking = true; S.saidAt = Date.now(); speakPulse(true); showSeg(start);
  const lines = T.segs.slice(start).map((g, j) => ({ text: clean(g.t), id: String(start + j) }));
  S.echoTxt = lines.map(l => l.text).join(' ').slice(0, 1200);
  TTSC.speak(lines, copt()).then(() => { if (my !== tok || S.talk !== T || !T.playing) return; finishBrief(T); })
    .catch(e => cfail(e, my, null, () => { if (S.talk === T && T.playing) { T.i++; playSeg(); } }));
}
function playSeg() {
  const T = S.talk; if (!T || !T.playing) return;
  if (T.i >= T.segs.length) { T.playing = false; logHist(T.slot, '들음'); render(); maybeAuto(); return; }
  const g = T.segs[T.i]; T.cap = g.t; T.lastSay = g.t; T.log.push({ a: g.t }); render();
  say(g.t, () => { if (S.talk !== T || !T.playing) return; T.i++; playSeg(); });
}
function resume() { const T = S.talk; diag('resume i=' + T.resumeAt); T.pendingResume = false; T.i = T.resumeAt; T.resumeAt = null; T.playing = true; playFrom(); }
function oneLine(slot) {
  const sn = SL[slot].snap, P = A.portfolio(sn), top = A.HOLD.map(x => ({ s: x, c: A.chgAt(x, sn) })).sort((a, b) => Math.abs(b.c) - Math.abs(a.c))[0];
  return (sn === 'week' ? '이번 주 ' : '오늘 ') + sign(Math.round(P.d), A.kmoney) + ' · ' + top.s.name + ' ' + sign(top.c, v => v.toFixed(1) + '%');
}
function logHist(slot, st) { if (!slot) return; S.history = S.history.filter(h => h.slot !== slot); S.history.unshift({ slot, st, t: S.clock.time, sum: oneLine(slot) }); }
function endTalk() { hush(); S.typedQuiet = false; S.asr = null; if (S.contOn === 'sr' || S.contOn === 'dict') { S.listening = false; buf = ''; S.interim = ''; clearTimeout(bufT); clearTimeout(S.contT); } else contStop(); const T = S.talk; pastSave(T); if (S.thread === 'cur') S.thread = T ? T.t0 : null; if (T && T.slot && T.segs.length) logHist(T.slot, T.i >= T.segs.length ? '들음' : '중간 종료'); S.talk = null; S.listening = false; S.screen = 'air'; render(); setTimeout(standbyOn, 300); }
function answer(t, after) {
  const T = S.talk; let full = t;
  S.nuCnt = /(못 알아들었|잘 못 들었|다시 한번 말씀)/.test(t || '') ? (S.nuCnt || 0) + 1 : 0;  // 못 알아들은 답이 이어지면(주변 대화 등) 자동 다시 듣기를 멈춤
  contEnsure();
  if (!after && T.resumeAt != null && T.resumeAt < T.segs.length) { full += ' 브리핑 이어서 들을까요?'; T.pendingResume = true; }
  const v = T.nextView || null; T.nextView = null; T.view = v;
  T.cap = full; T.lastSay = t; T.at = new Date().toTimeString().slice(0, 5); T.log.push(v ? { a: full, at: T.at, v } : { a: full, at: T.at }); render();
  say(full, () => { render(); if (after) after(); else maybeAuto(); });
}
// 답을 찾는 데 시간이 걸리면 먼저 "잠시만요"라고 말해 두고, 답이 오면 그 말이 끝난 뒤 이어서 말함
const HOLD_LINES = ['잠시만요, 확인해 볼게요.', '네, 찾아볼게요.', '잠깐만요, 살펴볼게요.'];
// 대화 화면에서 일정 시간(15초: 답을 다 듣고 다음 말을 꺼내는 데 보통 5~10초, 화면 글을 읽는 동안은 터치·스크롤로 연장) 아무 일도 없으면 대화를 닫고 '키바야' 대기 화면으로. 듣는 중·말하는 중·답 기다리는 중·화면을 만지는 중엔 세지 않음
const IDLE_MS = 15000;
S.actAt = Date.now();
['pointerdown', 'keydown', 'scroll'].forEach(ev => document.addEventListener(ev, () => { S.actAt = Date.now(); }, { capture: true, passive: true }));
setInterval(() => {
  const T = S.talk;
  if (S.screen !== 'talk' || !T || S.listening || S.speaking || T.playing || S.interim || S.pendQ || S.wrec || S.readHold) { S.actAt = Math.max(S.actAt || 0, Date.now()); return; }
  if (Date.now() - (S.actAt || 0) < IDLE_MS) return;
  diag('idle -> standby'); S.actAt = Date.now(); endTalk(); S.ktab = 'home'; render();
}, 2000);
const END_HARD = /^(이제\s?)?(그만|종료\s?해\s?줘|종료\s?해\s?주세|끝내\s?줘|꺼라|꺼|꺼\s?줘|꺼\s?주세|꺼\s?줄래|끄자|끄기|끌게|ㄲ|대화\s?종료|대화\s?끝|그만해|그만할게|종료|종료해|끝|끝내|끝내자|끝낼게|끝이야|됐어|됐어요|됐습니다|수고했어|수고하셨어요|고마워|고마워요|감사합니다|바이바이|다음에|다음에\s?할게|나중에)(요)?$/;
const END_SOFT = /^(아니|아니요|아뇨|아니오|노|없어|없어요|없음|없습니다|없네|괜찮아|괜찮아요|괜찮습니다|됐어|아니\s?없어(요)?|아니요\s?없어요|딱히|딱히\s?없어(요)?|없어\s?고마워(요)?|아니\s?괜찮아(요)?)$/;
function endWords(t, asked) { const c = String(t || '').trim().replace(/[\s,.!?~]+$/g, '').replace(/^[\s,.!?~]+/, '').replace(/\s+/g, ' ').replace(/^(헤이\s?)?(키바|기바)(야)?[\s,.!?~]*/, '').replace(/\s?(키바|기바)$/, ''); return END_HARD.test(c) || (asked && END_SOFT.test(c)); }
function holdOn(T) {
  const h = { said: false, done: true, cb: null };
  h.t = setTimeout(() => {
    if (S.talk !== T || S.listening) return;
    h.said = true; h.done = false; const line = HOLD_LINES[(S.holdN = ((S.holdN || 0) + 1)) % HOLD_LINES.length];
    T.cap = line; render();
    say(line, () => { h.done = true; if (h.cb) { const c = h.cb; h.cb = null; c(); } });
  }, 1300);
  // 5초가 넘어가면 한 번 더 짧게 (12/9: 시세+계좌 질문이 7~8초, '잠시만요' 한마디 뒤 침묵이 길게 느껴짐)
  h.t2 = setTimeout(() => {
    if (S.talk !== T || S.listening || !h.said || !h.done || S.speaking) return;
    h.done = false; T.cap = '거의 다 됐어요.'; render();
    say('거의 다 됐어요.', () => { h.done = true; if (h.cb) { const c = h.cb; h.cb = null; c(); } });
  }, 5000);
  // 답이 오면 '잠시만요'를 끝까지 기다리지 않고 바로 끊고 답함 (응답이 빨라 보이게)
  h.after = fn => { clearTimeout(h.t); clearTimeout(h.t2); h.cb = null; if (!h.done) { h.done = true; hush(); } fn(); };
  return h;
}
// 인식 후보 여러 개 중 키바가 알아듣는 문장을 고름 (첫 후보가 엉뚱해도 두 번째가 맞는 경우가 많음)
function bestAlt(r) {
  const alts = []; for (let i = 0; i < r.length; i++) alts.push(r[i]);
  const st = { snap: snap(), mode: S.mode, slot: S.slot, last: S.talk && S.talk.last };
  for (const a of alts) { const x = A.converse(a.transcript, st); if (x.intent !== 'unknown' && x.intent !== 'nostock') return a; }
  return alts[0];
}
async function submit(text, conf) {
  S.readHold = false;
  if (S.asr && asrTake({ apple: '', alts: [], eleven: '', final: String(text || '') })) return;
  const raw = String(text || '').trim(); text = dropWake(raw);
  if (raw) { S.rawLog = [raw].concat(S.rawLog || []).slice(0, 5); try { localStorage.setItem('kiba-raw', JSON.stringify(S.rawLog)); } catch (x) { } }  // 진단용: 받아쓰기 원문 5개, 이 기기에만
  if (!text) { if (raw) answer('네, ' + A.ME + ' 님. 말씀하세요.'); return; }  // "키바야"만 들렸으면 질문으로 보내지 않고 다시 듣기
  if (S.screen === 'order' && S.order && !/(왜|뉴스|공시|수익률|브리핑)/.test(text)) { orderVoice(text); return; }
  if (/(차트|그래프)/.test(text)) { const h = A.findStock(text); if (h && !h.us && h.s && !(S.chart && S.chart.code === h.s.code)) chartLoad(h.s.code, /주봉|주간/.test(text) ? 'w' : /월봉|월간/.test(text) ? 'm' : 'd'); }  // "삼성전자 차트 보여줘" → 답 카드에 차트를 바로 펼침
  const pq = S.pendQ; S.pendQ = null;
  if (pq && S.talk === pq.T && Date.now() - pq.at < 2500 && pq.T.cap === '생각하는 중…') {  // 앞 질문 답을 기다리는 중에 이어 말한 부분: 앞 질문과 합쳐서 다시 물음 (앞 답은 버림)
    const L = pq.T.log; if (L.length && L[L.length - 1].u === pq.text) L.pop(); text = pq.text + ' ' + text; diag('q merge');
  }
  if (S.ring) accept();
  if (!S.talk) openTalk(null);
  S.screen = 'talk'; S.noti = null;
  bargeIn();  // bargeIn이 S.qid를 올리므로(늦게 온 옛 답 버리기) 이번 질문 번호는 그 뒤에 잡음 — 12/9 18:29~20:00 앞에 잡아서 자기 답을 버리던 버그
  const qid = S.qid = (S.qid || 0) + 1;
  const T = S.talk, asked = T.askedMore || /(궁금한|질문|더 물어|다른 거|도와드릴).{0,12}\?\s*$/.test(T.lastSay || T.cap || '');
  T.me = text; T.log.push({ u: text }); S.interim = ''; T.askedMore = false; S.autoMiss = 0;
  // 대화를 끝내는 말: "종료·그만·끝·됐어…"는 언제나, "없어·아니·괜찮아" 같은 짧은 거절은 "더 궁금한 거 있으세요?" 뒤일 때만
  if (endWords(text, asked) && !T.playing) { T.resumeAt = null; answer('네, 대화를 마칠게요. 언제든 다시 불러 주세요.', () => setTimeout(() => { endTalk(); S.ktab = 'home'; render(); }, 300)); return; }
  // 화면 전환 말: "글씨 크게 해 줘 / 간편모드" ↔ "글씨 작게 / 일반 화면"
  // 12/10: '큰 화면으로 해 줘·바꿔 줘'가 안 먹던 것('으로'·'바꿔'를 못 받음). 반대로 '작은·원래·기본 화면으로'·'큰 화면 꺼 줘'
  const ct = text.replace(/[\s.!?~,]+$/, '');
  // 12/10: '큰 모드로 바꿔 줘'·'큰모드로'·'시니어 모드'도 (띄어쓰기 없어도). 끄기: '작은·원래·기본·일반 모드/화면', '원래대로', '큰 화면 꺼 줘'
  const BIG = '(편하게\\s*듣기|큰\\s*(화면|모드|글씨|글자)|간편\\s*(화면|모드)|시니어\\s*(화면|모드)?|어르신\\s*(화면|모드)|크게\\s*보여|글씨\\s*크게|크게\\s*(해|바꿔))';
  const calmCmd = new RegExp('(작은|원래|기본|보통|일반)\\s*(화면|모드|글씨|글자)|^원래대로|' + BIG + '\\s*(모드\\s*)?(꺼|끄|그만|해제|취소)').test(ct) ? false : new RegExp(BIG + '\\s*(모드)?\\s*(으로|로)?\\s*(켜|해|바꿔|변경|전환|보여)?\\s*(줘|주세요|줄래|봐)?(요)?$').test(ct) ? true : null;
  if (calmCmd != null && text.length <= 20) { calmSet(calmCmd); answer(calmCmd ? '네, 크고 간편한 화면으로 바꿀게요. 말도 조금 천천히 할게요.' : '네, 원래 화면으로 돌아갈게요.'); return; }
  const ezCmd = /(글씨|글자).{0,6}(크게|키워|커)|간편\s*(모드|화면)|큰\s*글(씨|자)/.test(text) ? true : /(글씨|글자).{0,6}(작게|줄여)|일반\s*(모드|화면)/.test(text) ? false : null;
  if (ezCmd != null && text.length <= 20) { if (ezCmd !== ywEasy()) easySwitch(ezCmd); answer(ezCmd ? '네, 영웅문 홈을 간편 모드로 바꿨어요. 원래대로 하려면 일반 모드라고 말해 주세요.' : '네, 영웅문 홈을 일반 모드로 바꿨어요.'); return; }
  if (conf != null && conf > 0 && conf < (noisy() ? 0.3 : 0.45) && A.converse(text, { snap: snap(), mode: S.mode, slot: S.slot }).intent === 'unknown') { answer('잘 못 알아들었어요. 한 번만 다시 말씀해 주세요.'); return; }
  const cv = () => A.converse(text, { snap: snap(), mode: S.mode, slot: S.slot, last: T.last, lastSay: T.lastSay, pendingResume: T.pendingResume, hasRest: T.resumeAt != null && T.resumeAt < T.segs.length });
  let r = cv();
  if (r.intent === 'order' && !r.act && API.on && /정보만 알려드리고/.test(r.say)) {  // 보유·관심에 없는 종목: 서버에서 종목을 찾아 주문 화면을 열 수 있게 붙임
    T.cap = '종목을 찾는 중…'; render();
    try { const ab = new AbortController(), to = setTimeout(() => ab.abort(), 4000); const q = await apiFetch('/v1/stocks/resolve?q=' + encodeURIComponent(text.slice(0, 60)), { signal: ab.signal }); clearTimeout(to); const j = q.ok ? await q.json() : null; if (S.talk !== T || S.qid !== qid) return; if (!j || !j.code) r = { say: '말씀하신 종목을 찾지 못했어요. 종목 이름을 한 번 더 말씀해 주세요.', intent: 'order', q: text }; else if (A.addStock(j)) { r = cv(); if (!r.act) { const t2 = j.name + ' ' + text, r2 = A.converse(t2, { snap: snap(), mode: S.mode, slot: S.slot, last: T.last, lastSay: T.lastSay }); if (r2.act) r = r2; } } } catch (e) { }  /* 받아쓰기가 이름을 다르게 적은 경우(컨텐트리 중앙 → 콘텐트리중앙): 찾은 이름을 앞에 붙여 다시 */
  }
  T.pendingResume = false;
  favLearn(r.fixed || text, r.intent);
  if (r.act === 'brief') { startBrief(API.on ? realSlot() : S.slot); return; }  // "오늘 브리핑 해줘" → 항목별로 끊어 읽는 브리핑으로
  if (r.q && r.ref && r.intent !== 'mode' && r.intent !== 'order') T.last = { q: r.q, ref: r.ref };  // 서버가 답해도 '방금 말한 종목'은 기억 ('삼성전자 얼마니?' 뒤 '두 주 사 줘', 12/10)
  if (API.on && !/^(resume|skip|pause|rate|mode|noresume|repeat|order|cheer)$/.test(r.intent)) {
    T.cap = '생각하는 중…'; render();
    const h = holdOn(T); S.pendQ = { text, at: Date.now(), T };
    apiChat.mode = S.modeOnce || null; S.modeOnce = null;
    let j; try { j = await apiChat(text); } catch (e) { if (S.qid !== qid) { clearTimeout(h.t); clearTimeout(h.t2); return; } S.pendQ = null; if (!e.status && r.say && r.intent !== 'unknown') { h.after(() => { if (S.talk === T) answer('연결이 잠깐 끊겨서 마지막으로 받은 정보로 답할게요. ' + r.say); }); return; }  /* 시연 중 터널이 끊겨도 멈추지 않게: 휴대폰에 남은 잔고·시세로 답함 */ h.after(() => { if (S.talk === T) answer(e.status === 429 ? '질문이 너무 많이 몰렸어요. 잠깐 쉬었다가 다시 물어봐 주세요.' : e.status === 401 ? '접속 코드가 맞지 않아서 서버가 받아 주지 않았어요. 키바 링크를 다시 열어 주세요.' : e.status ? '서버에서 답을 만들지 못했어요. 잠시 뒤 다시 말씀해 주세요.' : '서버에 연결하지 못했어요. 인터넷 연결을 확인하고 다시 말씀해 주세요.'); }); return; }
    if (S.talk !== T || S.qid !== qid) { clearTimeout(h.t); clearTimeout(h.t2); return; }  // 그 사이 새 질문이 들어왔으면 이 답은 버림
    S.pendQ = null;
    await new Promise(r => h.after(r)); if (S.talk !== T || S.qid !== qid) return;
    if (j.heard) { T.log[T.log.length - 1].fx = j.heard; T.me = text + ' → ' + j.heard; }
    T.miss = 0;
    if (j.end_conversation) { T.resumeAt = null; answer(j.reply, () => setTimeout(endTalk, 300)); return; }
    if (j.view && j.view.kind === 'order' && j.view.code && A.addStock(j.view)) {  // 앱이 주문 말을 놓쳤을 때 서버가 알아들은 경우: 주문 화면만 엶
      const r2 = A.converse(j.view.name + ' ' + (j.view.q || text), { snap: snap(), mode: S.mode, slot: S.slot, last: T.last, lastSay: T.lastSay });
      if (r2.act === 'order') { orderGo(T, r2); return; }
    }
    T.nextView = j.view && j.view.kind !== 'order' ? j.view : null; answer(j.reply); return;
  }
  if (r.fixed) { T.log[T.log.length - 1].fx = r.fixed; T.me = text + ' → ' + r.fixed; }
  if (r.act === 'resume') { resume(); return; }
  if (r.act === 'skip') { T.resumeAt = Math.min(T.segs.length, T.resumeAt + 1); if (T.resumeAt >= T.segs.length) { T.resumeAt = null; answer('마지막 항목이라 브리핑을 마칠게요.'); } else resume(); return; }
  if (r.act === 'pause') { T.miss = 0; T.cap = r.say; T.log.push({ a: r.say }); render(); say(r.say, render); return; }
  if (r.act === 'rate') { S.set.rate = Math.max(0.8, Math.min(1.5, +(S.set.rate + r.delta).toFixed(2))); if (T.resumeAt != null && T.resumeAt < T.segs.length) { T.cap = r.say; T.log.push({ a: r.say }); render(); say(r.say, () => resume()); } else answer(r.say); return; }
  if (r.act === 'drop') T.resumeAt = null;
  if (r.act === 'mode') {  // "쉽게 말해줘": 말투 설정은 그대로 두고 방금 질문만 한 번 더 쉽게 (12/10 톤 하나로 통일)
    const pq = T.log.slice(0, -1).reverse().find(m => m.u && !/(쉽게|쉬운|어려워|자세히)/.test(m.u));
    if (API.on && pq) { S.modeOnce = r.mode; T.log.pop(); submit(pq.u); return; }
    if (!pq) { S.modeOnce = r.mode; answer(r.mode === 'easy' ? '네, 다음 질문은 쉬운 말로 답해 드릴게요.' : '네, 다음 질문은 자세히 답해 드릴게요.'); return; }
  }
  if (r.q && r.intent !== 'mode') T.last = { q: r.q, ref: r.ref };
  if (r.act === 'end') { T.resumeAt = null; answer(r.say, () => setTimeout(endTalk, 300)); return; }
  if (r.act === 'order') { orderGo(T, r); return; }
  if (r.intent === 'unknown') {
    T.cap = '생각하는 중…'; render();
    const h = holdOn(T);
    const ai = await askAI(text);
    if (S.talk !== T || S.qid !== qid) { clearTimeout(h.t); clearTimeout(h.t2); return; }
    await new Promise(r => h.after(r)); if (S.talk !== T || S.qid !== qid) return;
    if (ai) { T.miss = 0; answer(ai); return; }
    T.miss = (T.miss || 0) + 1;
    if (noisy()) { answer('주변이 좀 시끄러워서 잘 못 들었어요. 휴대폰을 입 가까이 대고 한 번만 다시 말씀해 주세요.'); return; }
    answer(T.miss >= 2 ? '계속 잘 못 알아듣고 있네요, 죄송해요. 화면 아래 추천 질문을 누르시거나 글자로 입력해 주세요.' : '음, 잘 못 알아들었어요. "하이닉스 왜 올랐어?"나 "오늘 수익률 어때?"처럼 물어봐 주세요.');
    return;
  }
  T.miss = 0; answer(r.say);
}
function setMode(m, quiet) {
  S.mode = m; const T = S.talk; if (API.on) { apiMode(m); render(); return; }
  if (T && T.slot && T.segs.length && (T.playing || T.resumeAt != null)) {
    const b = A.briefing(T.slot, opts(), T.before); T.segs = b.segs; S.rows = b.rows;
    if (T.playing && !quiet) { T.i = Math.min(T.i, T.segs.length - 1); hush(); playFrom(); return; }
    if (T.resumeAt != null) T.resumeAt = Math.min(T.resumeAt, T.segs.length);
  } else if (!T) S.rows = null;
  render();
}
async function askAI(q) {
  if (!SAMPLE) return null;
  const sn = snap(), P = A.portfolio(sn);
  const data = {
    시점: SL[S.slot].label + ' ' + S.clock.day + ' ' + S.clock.time, 설명모드: ML[S.mode],
    보유: A.HOLD.map(s => ({ 종목: s.name, 수량: s.qty, 평균매입가: s.avg, 현재가: A.priceAt(s, sn), 등락률: +A.chgAt(s, sn).toFixed(2) })),
    관심: A.WATCH.map(s => ({ 종목: s.name, 현재가: A.priceAt(s, sn), 등락률: +A.chgAt(s, sn).toFixed(2) })),
    자산: { 평가금액: Math.round(P.val), 평가손익: Math.round(P.pl), 수익률: +P.ret.toFixed(2) },
    뉴스: A.NEWS.map(n => ({ 종목: A.find(n.code).name, 구분: n.kind, 제목: n.title })), 미국: A.IDX, 일정: A.SCHED
  };
  const prompt = '너는 증권 앱 안의 음성 투자 정보 비서 "키바"의 기획 프로토타입이다. 사용자 이름은 건 님. 아래 가상 데이터만 근거로, 소리 내어 읽기 좋은 한국어 구어체 2~3문장(150자 이내)으로 답하라. 설명 모드가 쉬움이면 쉬운 말과 용어 풀이, 일반이면 핵심 수치, 투자자면 정확한 수치 위주. 매수·매도 권유, 목표가, 주문 대행은 하지 말고 정보만 준다. 데이터에 없는 시세나 뉴스는 지어내지 말고 지금 가진 정보로는 알 수 없다고 말한다. 투자와 무관한 질문이면 키바는 투자 정보만 안내한다고 짧게 말하고 물어볼 수 있는 예를 하나 든다. 마크다운, 목록, 이모지 금지.\n\n가상 데이터: ' + JSON.stringify(data) + '\n\n질문: ' + q;
  try { const r = await SAMPLE(prompt, { modelTier: 'quick', cache: false }); return String(r && r.text || '').replace(/[*#`]/g, '').trim().slice(0, 400) || null; }
  catch (e) { if (e && e.code === 'not_granted') { SAMPLE = null; renderEng(); } return null; }
}

// ---------- 시나리오
const inWork = t => t >= S.set.workFrom && t < S.set.workTo;
function trigger(k) {
  hush(); stopRing(); if (S.listening) { S.listening = false; try { DICT && DICT.stop().catch(() => { }); rec && rec.stop(); } catch (e) { } }
  S.talk = null; S.noti = null; S.ring = null; S.rows = null; S.note = ''; S.slot = k;
  const sl = SL[k], al = S.set.alarms[k];
  S.clock = { day: sl.day, time: al ? al.t : sl.time };
  if (sl.type === 'call') {
    const dayOk = al.days ? al.days.length > 0 : (sl.day !== '평일' || S.set.days.indexOf('월') >= 0);  // 알람마다 고른 요일이 있으면 그걸로
    if (!al.on || !dayOk) { S.screen = 'air'; S.note = sl.label + ' 알람이 꺼져 있어서 울리지 않았어요. 키바 설정에서 켤 수 있어요.'; render(); return; }
    S.ring = k; S.screen = 'call'; startRing();
  } else if (sl.type === 'alert') {
    if (!S.set.alertOn) { S.screen = 'home'; S.note = '중요 변화 알림이 꺼져 있어서 아무 알림도 오지 않았어요.'; render(); return; }
    if (workNow()) { S.screen = 'home'; S.noti = k; buzz(true); }
    else { S.ring = k; S.screen = 'call'; startRing(); }
  } else {
    openTalk(null); S.talk.title = '출근길 대화';
    answer('출근길이시네요, 건 님. 키바예요. 궁금한 걸 바로 물어보세요. 예를 들면 "하이닉스 얼마야?"처럼요.');
    return;
  }
  render();
}
function accept() { const k = S.ring; stopRing(); S.ring = null; startBrief(k); }
function decline() { const k = S.ring; stopRing(); S.ring = null; logHist(k, '놓침'); S.screen = 'air'; S.note = '놓친 브리핑은 키바 화면에서 다시 들을 수 있어요.'; render(); }
const BRIEF_WHAT = { morning: '해외 증시·보유 종목·오늘 일정', lunch: '오전 시장·내 자산 변화', evening: '장 마감·오늘 결과', night: '미국 증시·관심 종목', sat: '이번 주 자산 변화', sun: '다음 주 일정' };
function nextBrief() {
  const live = API.on, d = new Date(), wk = live ? d.getDay() % 6 !== 0 : S.clock.day === '평일', now = live ? nowHM() : S.clock.time, keys = (wk ? ['morning', 'lunch', 'evening', 'night'] : ['sat', 'sun']).filter(k => S.set.alarms[k].on).sort((a, b) => S.set.alarms[a].t < S.set.alarms[b].t ? -1 : 1);
  const n = keys.find(k => S.set.alarms[k].t > now);
  nextBrief.key = n || ['morning', 'lunch', 'evening', 'night'].filter(k => S.set.alarms[k].on)[0] || null;
  if (n) return S.set.alarms[n].t + ' ' + SL[n].label;
  const tm = nextBrief.key;
  return tm ? '내일 ' + S.set.alarms[tm].t + ' ' + SL[tm].label : '예약 없음';
}

// ---------- 화면
function sb() { return `<div class="sb"><span>${esc(S.clock.time)}</span><span class="isl"></span><span>${S.wakeOn ? '<span class="wk"><i></i>' + (S.awake ? '듣는 중' : '키바야') + '</span>' : (S.clock.day === '평일' ? '월' : esc(S.clock.day)) + ' · 5G'}</span></div>`; }
function stockRows(list, sn) {
  return list.map(s => { const c = A.chgAt(s, sn); return `<div class="row"><span><b>${esc(s.name)}</b>${s.qty ? `<br><span class="k">${s.qty}주 · 평균 ${A.won(s.avg)}</span>` : ''}</span><span class="r"><span class="px${s.rt && s.rt.prev != null && S.flash[s.code] ? (s.rt.cur > s.rt.prev ? ' fu' : s.rt.cur < s.rt.prev ? ' fd' : '') : ''}">${A.won(A.priceAt(s, sn))}</span><br><span class="${cls(c)}" style="font-size:13px">${sign(c, v => v.toFixed(2) + '%')}</span></span></div>`; }).join('');
}
const IC = {
  bell: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z"/><path d="M10 20.5a2 2 0 0 0 4 0"/></svg>',
  gear: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="3.2"/><path d="M12 2.8l1.6 2.3 2.7-.6.9 2.6 2.6.9-.6 2.7 2.3 1.6-2.3 1.6.6 2.7-2.6.9-.9 2.6-2.7-.6L12 21.2l-1.6-2.3-2.7.6-.9-2.6-2.6-.9.6-2.7L2.8 12l2.3-1.6-.6-2.7 2.6-.9.9-2.6 2.7.6z"/></svg>',
  x: '<svg width="22" height="22" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M5 5l14 14M19 5L5 19"/></svg>',
  search: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/></svg>'
};
// 피그마 '키움AIR 밝은 화면' 아이콘 (Lucide 선 아이콘)
const KI = {
  vib: '<rect x="8" y="4" width="8" height="16" rx="2"/><path d="M4 9v6M20 9v6M1.5 10.5v3M22.5 10.5v3"/>', mute: '<path d="M11 5 6 9H3v6h3l5 4z"/><path d="m22 9-6 6M16 9l6 6"/>',
  cl: '<path d="m15 18-6-6 6-6"/>', cd: '<path d="m6 9 6 6 6-6"/>', cu: '<path d="m18 15-6-6-6 6"/>', more: '<circle cx="12" cy="5" r="1.6" fill="currentColor"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><circle cx="12" cy="19" r="1.6" fill="currentColor"/>', eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>', eyeoff: '<path d="M3 3l18 18M10.6 5.1A10 10 0 0 1 12 5c6.5 0 10 7 10 7a17 17 0 0 1-3.2 4.1M6.6 6.6C3.8 8.4 2 12 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6M9.9 9.9a3 3 0 0 0 4.2 4.2"/>', cr: '<path d="m9 18 6-6-6-6"/>', x: '<path d="M18 6 6 18M6 6l12 12"/>',
  user: '<circle cx="12" cy="8" r="5"/><path d="M20 21a8 8 0 0 0-16 0"/>', menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M19 10v1a7 7 0 0 1-14 0v-1M12 18v4"/>',
  watch: '<circle cx="12" cy="12" r="6"/><path d="M12 10v2l1 1M16.13 7.66l-.81-4.05a2 2 0 0 0-2-1.61h-2.68a2 2 0 0 0-2 1.61l-.78 4.05M7.88 16.36l.8 4a2 2 0 0 0 2 1.61h2.72a2 2 0 0 0 2-1.61l.81-4.05"/>',
  phone: '<rect x="5" y="2" width="14" height="20" rx="2"/><path d="M12 18h.01"/>',
  ear: '<path d="M3 14h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-7a9 9 0 0 1 18 0v7a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3"/>',
  link: '<path d="M9 17H7A5 5 0 0 1 7 7h2M15 7h2a5 5 0 1 1 0 10h-2M8 12h8"/>',
  cal: '<path d="M16 2v4M8 2v4M3 10h5M21 7.5V6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h3.5"/><circle cx="16" cy="16" r="6"/><path d="M16 14v2.2l1.6 1"/>',
  info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/>', audio: '<path d="M2 10v3M6 6v11M10 3v18M14 8v7M18 5v13M22 10v3"/>',
  ar: '<path d="M5 12h14M12 5l7 7-7 7"/>', skip: '<path d="M6 4l10 8-10 8z"/><path d="M19 5v14"/>',
  alarm: '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2 2M5 3 2 6M22 6l-3-3M6.38 18.7 4 21M17.64 18.67 20 21"/>',
  callin: '<path d="M16 2v6h6M22 2l-6 6"/><path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.8 19.8 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.12 4.18 2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.13.96.36 1.9.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.91.34 1.85.57 2.81.7A2 2 0 0 1 22 16.92z"/>',
  trend: '<path d="m22 17-8.5-8.5-5 5L2 7"/><path d="M16 17h6v-6"/>', trendup: '<path d="m22 7-8.5 8.5-5-5L2 17"/><path d="M16 7h6v6"/>', news: '<path d="M15 18h-5M18 14h-8M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-4 0v-9a2 2 0 0 1 2-2h2"/><rect x="10" y="6" width="8" height="4" rx="1"/>', bolt: '<path d="M13 2 3 14h9l-1 8 10-12h-9z"/>', type: '<path d="M4 7V4h16v3M9 20h6M12 4v16"/>',
  trash: '<path d="M3 6h18M8 6V4h8v2M6 6l1 14a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-14M10 11v6M14 11v6"/>',
  ref: '<path d="M21 12a9 9 0 1 1-2.64-6.36L21 8"/><path d="M21 3v5h-5"/>',
  plus: '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>', play: '<path d="M7 4.5v15l12-7.5z" fill="currentColor"/>', up: '<path d="M12 19V5M5 12l7-7 7 7"/>',
  msg: '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22z"/>', doc: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7z"/><path d="M14 2v5h5M8 13h8M8 17h8M8 9h2"/>',
  globe: '<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15 15 0 0 1 0 20 15 15 0 0 1 0-20"/>',
  dots: '<circle cx="6" cy="12" r="1.6" fill="currentColor"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><circle cx="18" cy="12" r="1.6" fill="currentColor"/>',
  pie: '<path d="M21 12A9 9 0 1 1 12 3v9z"/><path d="M15 3.5A9 9 0 0 1 20.5 9H15z"/>', grid: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  home: '<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>', star: '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3 6.4 20.2l1.1-6.2L3 9.6l6.2-.9z"/>', chart: '<path d="M3 3v18h18"/><path d="m7 15 4-4 3 3 5-6"/>',
  bell: '<path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z"/><path d="M10 20.5a2 2 0 0 0 4 0"/>', spk: '<path d="M11 5 6 9H2v6h4l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14"/>', pause: '<path d="M8 5v14M16 5v14"/>', stop: '<rect x="6.5" y="6.5" width="11" height="11" rx="2"/>', ok: '<circle cx="12" cy="12" r="9"/><path d="m8.5 12 2.5 2.5 4.5-5"/>', kb: '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>', call: '<path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.4 1.8.7 2.7a2 2 0 0 1-.5 2.1L8 9.8a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.7.7a2 2 0 0 1 1.7 2z"/>', search: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>'
};
const ki = (n, z) => `<svg class="kic" width="${z || 19}" height="${z || 19}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${KI[n]}</svg>`;
// 금액 카드 머리: 제목 · 출처와 기준 시각 · ↻ 새로고침 (홈·키바 화면 공용)
const pfHead = t => `<div class="klbl kpfh"><span>${t}${API.on && A.HOLD.some(x => x.live) && S.snapAt ? ` <small class="ksrc">${API.pfErr ? '갱신 실패 · ' : ''}키움 계좌 · ${esc(S.snapAt.slice(0, 5))} 기준</small>` : !API.on ? ' <small class="ksrc">가상 데이터</small>' : ''}</span>${API.on && API.src.kiwoom === 'real' ? `<button class="kref${API.pfBusy ? ' spin' : ''}" data-act="pfref" aria-label="자산 새로고침">${ki('ref', 18)}</button>` : ''}</div>`;
const pfWait = () => location.protocol.indexOf('http') === 0 && !API.pf && !API.noServer;
const eok = v => v >= 1e8 ? (v / 1e8).toFixed(2) + '억 원' : Math.round(v / 1e4).toLocaleString('ko-KR') + '만 원';
// 키바 화면 공통 머리: 뒤로 · KIBA · 음성 · 내 정보 · 메뉴, 그 아래 탭 (홈·대화·브리핑·알림·설정)
/* 키바 상단 마이크 상태: 초록 = 듣는 중, 회색 = 대기 꺼짐(누르면 켬), 빨강 = 권한 없음·소리 안 들어옴(누르면 해결 방법) */
// 마이크 장치에서 소리를 못 받으면(다른 앱이 쓰는 중 등) 상단 표시를 빨강으로
function micErr(e) { if (e && e.error === 'audio-capture') { S.micNoInput = true; S.note = '마이크 소리가 안 들어와요. 다른 앱이 마이크를 쓰고 있지 않은지 확인해 주세요.'; renderPhone(); setTimeout(() => { S.note = ''; renderPhone(); }, 4000); } }
// 무음 모드 표시: 오른쪽(듣기 표시 옆)에 두면 가운데 'KIBA' 제목과 겹쳐서 뒤로 버튼 옆(왼쪽 빈 자리)에 둠. 누르면 뜻을 알려 주고 다시 확인 (12/10)
// 12/10 사용자 결정: 상단 '무음' 표시는 빼고 무음일 때 글자로 답하는 동작만 둠
const silChip = () => false && silentNow() ? `<button type="button" class="ksil" data-act="silinfo" aria-label="아이폰 무음 모드라 글자로만 답해요. 누르면 설명">${ki('mute', 14)}무음</button>` : '';
function micBadge() {
  const bad = !micOk() || S.micNoInput, on = !bad && (S.wakeOn || S.listening || S.contOn);
  // 상태 파동: 회색 = '키바야' 기다림, 파랑 = 듣는 중, 보라 = 생각하는 중, 초록 = 답하는 중 (글자 대신 색과 움직임, 이름은 화면 읽기용)
  if (!bad && on) { const T = S.talk, st = S.listening || S.awake ? 'hear' : T && (/^생각하는 중|^준비하는 중/.test(T.cap || '') || T.prep) && !S.speaking ? 'think' : whTalking() ? 'talk' : 'idle', lab = { idle: '“키바야”라고 부르면 들어요', hear: '듣는 중', think: '생각하는 중', talk: '답하는 중' }[st];
    return `<button type="button" data-act="listentog" class="kvo s-${st}" aria-pressed="true" aria-label="${lab} · 누르면 키바야 듣기를 꺼요" title="${lab} · 누르면 꺼요"><i></i><i></i><i></i><i></i><i></i></button>`; }
  // 키바야 듣기를 끈 상태: 마이크에 빗금. 누르면 다시 켬 (꺼져 있는 동안은 말하기 버튼으로만 들음)
  if (!bad && !S.set.voiceBarge) return `<button type="button" data-act="listentog" class="kvo koff" aria-pressed="false" aria-label="키바야 듣기 꺼짐 · 누르면 켜요" title="키바야 듣기 꺼짐 · 누르면 켜요">${ki('mute', 15)}<b>꺼짐</b></button>`;
  if (!bad) return '';  // 피그마 상단바: 뒤로·KIBA·알림 종만. 마이크는 확인이 필요할 때만 보여 줌
  const st = bad ? 'no' : on ? 'on' : 'off', lab = bad ? '마이크 확인 필요' : on ? '마이크 듣는 중' : '마이크 대기 꺼짐';
  return `<button class="kib kmicb ${st}" data-act="micbadge" aria-label="${lab}" title="${lab}">${ki('mic', 19)}<i></i></button>`;
}
function kbHead(tab, back, extra) {
  const EZ = isEasy(), t = [['home', '홈', 'data-go="air" data-ktab="home"'], ['talk', '대화', 'data-go="air" data-ktab="talk"'], ['brief', '브리핑', 'data-go="air" data-ktab="brief"'], ['alert', '알림', 'data-go="air" data-ktab="alert"'], ['setup', '설정', 'data-go="setup"']];
  // 일반모드(피그마 최신): 뒤로 · KIBA · 일반/간편 토글 · 알림 종, 탭은 홈·브리핑·설정 (대화 목록은 홈 '지난 대화'로 합침)
  const bk = tab === 'alert' ? 'data-act="alertclose"' : tab === 'brief' && S.ktab === 'alarm' && S.alEdit ? 'data-act="alecancel"' : tab === 'brief' && S.ktab === 'alarm' ? 'data-go="air" data-ktab="brief"' : tab === 'brief' ? 'data-go="air" data-ktab="home"' : tab === 'setup' && S.ssub ? 'data-act="ssubx"' : tab === 'talk' && !EZ ? 'data-go="air" data-ktab="home"' : `data-go="${back || 'home'}"`;
  return `<div class="kstick"><div class="khd">${tab === 'alert' ? `<button class="kib" ${bk} aria-label="알림 닫기">${ki('x', 20)}</button>` : `<button class="kib" ${bk} aria-label="뒤로">${ki('cl')}</button>`}${EZ ? '' : silChip()}<b class="ttl">KIBA</b>${EZ ? `<span class="kbadge">음성</span><button class="kib kezbell${tab === 'alert' ? ' on' : ''}" data-go="air" data-ktab="alert" aria-label="알림">${ki('bell')}</button><span class="sp"></span>` : `<span class="sp"></span>${micBadge()}<button class="kib kezbell${tab === 'alert' ? ' on' : ''}${(S.liveLog || []).length && tab !== 'alert' ? ' dot' : ''}" data-go="air" data-ktab="alert" aria-label="알림">${ki('bell')}</button>`}</div>
  <nav class="ktabs${EZ ? '' : ' k3'}">${t.filter(x => x[0] !== 'alert' && (EZ || x[0] !== 'talk')).map(([k, n, a]) => `<button ${a} class="${tab === k ? 'on' : ''}"${tab === k ? ' aria-current="page"' : ''}>${n}</button>`).join('')}</nav>${extra || ''}</div>`;
}
const kfab = t => isEasy() ? `<div class="ezdock"><button class="ezbar" data-act="talknow">${ki('mic', 24)} ${t || '말하기'}</button></div>` : `<button class="kfab" data-act="talknow"><span>말로 물어보세요</span><img src="kiba-say.png" alt="" width="54" height="49"></button>`;
/* 간편모드: 글자·버튼을 크게, 상단을 단순하게, 말하기 버튼은 모든 화면 같은 자리에 하나 (시니어용). 이 기기에만 저장 */
// 키바 화면의 간편모드는 뺐음(항상 일반). S.set.easy는 이제 영웅문 홈의 일반/간편만 뜻함
function isEasy() { return false; }
const ywEasy = () => !!S.set.easy;
try { S.set.whisper = localStorage.getItem('kiba-wh') !== '0'; } catch (e) { }
try { S.set.easy = /[?&]easy=1/.test(location.search) || localStorage.getItem('kiba-easy') === '1'; } catch (e) { }
function setEasy(on) { S.set.easy = !!on; try { localStorage.setItem('kiba-easy', on ? '1' : '0'); } catch (e) { } uiSave(); }
/* 크고 간편한 화면(12/10, 예전 편하게 듣기): 조금 느린 목소리 + 큰 글씨 + 영웅문 간편 홈 + 말 끝을 더 기다림. 말투는 안 바꿈 */
try { S.set.calm = /[?&]calm=1/.test(location.search) || localStorage.getItem('kiba-calm') === '1'; } catch (e) { }
function calmApply() {
  document.documentElement.classList.toggle('calm', !!S.set.calm);
  try { if (typeof NSTT !== 'undefined' && NSTT) NSTT.postMessage({ cmd: 'pace', slow: !!S.set.calm }); } catch (e) { }
}
function calmSet(on) {
  S.set.calm = !!on; try { localStorage.setItem('kiba-calm', on ? '1' : '0'); } catch (e) { }
  // 켤 때 이전 설명 방식·속도·간편 홈을 기억했다가 끌 때 그대로 되돌림
  let prev = null; try { prev = JSON.parse(localStorage.getItem('kiba-calm-prev') || 'null'); } catch (e) { }
  // 말투는 바꾸지 않음 (12/10 톤 하나로 통일): 화면 크기·간편 홈·말 속도·기다리는 시간만
  if (on) { if (!prev) try { localStorage.setItem('kiba-calm-prev', JSON.stringify({ rate: S.set.rate, easy: !!S.set.easy })); } catch (e) { } S.set.rate = 0.9; setEasy(true); }
  else { S.set.rate = prev ? prev.rate : 1.0; setEasy(prev ? prev.easy : false); try { localStorage.removeItem('kiba-calm-prev'); } catch (e) { } }
  calmApply();
}
/* 일반↔간편 전환: 새로 불러오지 않고 그 자리에서. 되는 브라우저(사파리 18+, 크롬)는 View Transition으로 부드럽게, '동작 줄이기'면 바로 */
function easySwitch(on) {
  const go = () => { setEasy(on); render(); };
  const calm = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
  // 영웅문 홈에서 바꿀 때는 실제 앱처럼 모드 전환 화면(∞ 고리)을 잠깐 보여 주고 그 뒤에서 바꿈
  const ph = document.getElementById('phone');
  if (S.screen === 'home' && ph && !calm && !document.querySelector('.kmode')) {
    const el = document.createElement('div'); el.className = 'kmode ' + (on ? 'to-ez' : 'to-nm'); el.setAttribute('role', 'status'); el.setAttribute('aria-label', (on ? '간편' : '일반') + ' 모드로 바꾸는 중');
    el.innerHTML = `<div class="kmh"><small>말로 듣는 투자 비서 키바와 함께</small><b>AI 경험도 키움!</b></div>
    <svg class="kmi" viewBox="0 0 300 140" aria-hidden="true"><defs><linearGradient id="kmg" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="300" y2="0"><stop offset="0" stop-color="#5ef2e6"/><stop offset="1" stop-color="#4f8bff"/></linearGradient></defs>
    <path class="kmp0" d="M150 70C120 30 85 15 60 15 30 15 8 40 8 70s22 55 52 55c25 0 60-15 90-55s65-55 90-55c30 0 52 25 52 55s-22 55-52 55c-25 0-60-15-90-55z"/>
    <path class="kmp" pathLength="100" d="M150 70C120 30 85 15 60 15 30 15 8 40 8 70s22 55 52 55c25 0 60-15 90-55s65-55 90-55c30 0 52 25 52 55s-22 55-52 55c-25 0-60-15-90-55z"/></svg>
    <div class="kml"><span class="${on ? 'on' : ''}">간편</span><span class="${on ? '' : 'on'}">일반</span></div>
    <p class="kmt">취향따라, 모드 ON</p><p class="kmf">키움증권 <em>×</em> 키바</p>`;
    ph.appendChild(el);
    setTimeout(go, 750);
    setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 350); }, 1500);
    return;
  }
  if (document.startViewTransition && !calm) { try { document.startViewTransition(go); return; } catch (e) { } }
  go();
}
function easyToast(t) {
  let el = document.getElementById('kezt'); if (!el) { el = document.createElement('div'); el.id = 'kezt'; el.setAttribute('role', 'status'); document.body.appendChild(el); }
  el.innerHTML = esc(t) + ' <button type="button" data-act="easy">되돌리기</button>'; el.className = 'show'; clearTimeout(easyToast.t); easyToast.t = setTimeout(() => { el.className = ''; }, 3000);
}
/* 알림에 '내 돈'으로 얼마인지: 보유 수량 × 현재가 × 등락률 */
function myWon(code, rate) {
  const h = A.HOLD.find(x => x.code === code); if (!h || !h.qty || !isFinite(rate) || !rate) return '';
  const px = A.priceAt(h, snap()), w = Math.abs(h.qty * (px - px / (1 + rate / 100)));
  if (!isFinite(w) || w < 1) return '';
  return ' · 내 돈 ' + (w < 1e4 ? Math.round(w).toLocaleString('ko-KR') + '원' : eok(w)) + (rate > 0 ? ' 늘었어요' : ' 줄었어요');
}
/* 영웅문 상단: 이름 · 일반/간편 · 알림 · 설정 (메뉴 화면에선 닫기) */
function ywTop(menu) {
  return `<div class="ywtop"><b class="ywname">${esc(A.ME)}님 <span style="color:#777">›</span></b><span class="ywseg"><i class="on">일반</i><i>간편</i></span><button class="ywic" aria-label="알림">${IC.bell}</button><button class="ywic" aria-label="설정" data-go="setup">${IC.gear}</button>${menu ? `<button class="ywic" aria-label="메뉴 닫기" data-go="home">${IC.x}</button>` : ''}</div>`;
}
/* 영웅문 전체 메뉴: AIR를 '인증/서비스' 옆 알림서비스 바로 아래와 바로가기 줄에 둔다 (기획: 메뉴 깊이 2단계 안에서 찾을 수 있게) */
function scrMenu() {
  const qs = [['HOME', '#8b6cff', 'home', 'home'], ['키바', '', 'air'], ['이벤트', '#ffb23f', '', 'bell'], ['계좌개설', '#4f7bff', '', 'user'], ['커뮤니티', '#ff5ea8', '', 'msg'], ['인증/보안', '#19b787', '', 'link']];
  const left = ['포인트', '쇼핑혜택', '리포툰', '쿠폰', '주주혜택', '고객정보', '인증/서비스', '고객센터'];
  return sb() + `<div class="body ywmenu">${ywTop(true)}
  <button class="ywsearch" data-go="air"><span>키바에게 음성으로 물어보기</span>${IC.search}</button>
  <div class="ywqs">${qs.map(q => `<button ${q[2] ? `data-go="${q[2]}"` : ''}>${q[1] ? `<i style="background:${q[1]}">${q[3] ? ki(q[3], 20) : ''}</i>` : '<img src="kiba-face.png" alt="" width="38" height="38" class="av">'}<span>${q[0]}</span></button>`).join('')}</div>
  <div class="ywtabs"><span>한눈에</span><span>주식/파생</span><span>상품</span><span>연금</span><span>뱅킹/환전</span><span class="on">혜택/지원</span></div>
  <div class="ywcols"><div class="ywl">${left.map(x => `<span class="${x === '인증/서비스' ? 'on' : ''}">${x}</span>`).join('')}</div>
  <div class="ywr"><h4>인증/서비스</h4><span>인증/보안</span><span>알림서비스</span><button data-go="air" class="ywair">키바 · 음성 투자 비서 <em>NEW</em><small>브리핑 · 음성 대화 · 이상 변동 알림</small></button><span>아카데미</span><span>1:1원격신청</span><span>이용가이드</span><h4>고객센터</h4><span>고객센터</span><span>공지/게시판</span></div></div>
  </div>`;
}
function scrHome() {
  if (ywEasy()) {
    // 간편 영웅문 '탐색' 홈 (실제 앱 간편모드 구성). 순위 데이터는 없으므로 내 종목을 기준으로 보여 줌
    const sn = snap(), wt = pfWait(), rk = S.ezRank || 'chg', P = A.portfolio(sn);
    const list = A.HOLD.slice().sort((x, y) => rk === 'val' ? y.qty * A.priceAt(y, sn) - x.qty * A.priceAt(x, sn) : Math.abs(A.chgAt(y, sn)) - Math.abs(A.chgAt(x, sn))).slice(0, 5);
    const idx = API.idx || [], av = s => esc(String(s.name || '').replace(/[^가-힣A-Za-z]/g, '').slice(0, 2));
    return sb() + `<div class="body ezx">
  <div class="ezxt"><span class="ezxk" aria-hidden="true">K</span><h1>탐색</h1><span class="sp" style="flex:1"></span><button class="ywseg" data-act="easy" aria-label="일반 화면으로 바꾸기"><i>일반</i><i class="on">간편</i></button><button class="ywic" aria-label="알림" data-go="air" data-ktab="alert">${ki('bell', 24)}</button></div>
  <div class="ezxc" aria-hidden="true"><span class="on">국내</span><span>미국</span><span>ETF</span></div>
  ${idx.length ? `<div class="ezxi">${idx.map(x => `<div><small>${esc(x.name)}</small><b>${x.value.toLocaleString('ko-KR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</b><em class="${cls(x.change_rate)}">${sign(x.change_rate, v => v.toFixed(2) + '%')}</em></div>`).join('')}</div>` : ''}
  <button class="ezxkb" data-go="air" data-ktab="home"><img src="kiba-hello.png" alt="" width="76" height="75"><span><b>키바에게 말로 물어보세요</b><small>“내 종목 어때?” 한마디면 돼요</small></span><span class="ezxmic">${ki('mic', 26)}</span></button>
  <div class="ezxr">
    <div class="ezxrh"><b>내 종목 TOP5</b><small>${wt ? '' : '평가금액 ' + (S.hideAmt ? '••••' : A.won(P.val))}</small></div>
    <div class="ezxtab" role="tablist"><button role="tab" data-act="ezrank" data-v="chg" aria-selected="${rk === 'chg'}" class="${rk === 'chg' ? 'on' : ''}">많이 움직인</button><button role="tab" data-act="ezrank" data-v="val" aria-selected="${rk === 'val'}" class="${rk === 'val' ? 'on' : ''}">많이 가진</button></div>
    ${wt ? '<p class="ezp0">불러오는 중…</p>' : list.length ? list.map((s, i) => { const c = A.chgAt(s, sn); return `<button class="ezxrow" data-say="${esc(s.name)} 어때?"><span class="n">${i + 1}</span><span class="av">${av(s)}</span><b>${esc(s.name)}</b><span class="r"><strong class="${cls(c)}">${A.won(A.priceAt(s, sn))}</strong><em class="${cls(c)}">${sign(c, v => v.toFixed(2) + '%')}</em></span><span class="ezxsp" aria-label="키바에게 묻기">${ki('spk', 20)}</span></button>`; }).join('') : '<p class="ezp0">보유 종목이 없어요.</p>'}
  </div>
  </div><nav class="nav ezxn"><button class="on">${ki('globe', 24)}탐색</button><button>${ki('star', 24)}관심</button><button class="ezxkiba" data-go="air"><img src="kiba-face.png" alt="" width="30" height="30">키바</button><button>${ki('pie', 24)}자산</button><button data-go="menu">${ki('grid', 24)}메뉴</button></nav>`;
  }
  const sn = snap(), P = A.portfolio(sn), wt = pfWait(), hide = !!S.hideAmt;
  const amt = v => hide ? '••••••원' : A.won(v);
  // '지금 이 순간': 실시간 순위 데이터는 없으므로 내 보유·관심 종목을 등락이 큰 순서로 보여 줌
  const mv = A.HOLD.concat(API.on ? [] : (A.WATCH || [])).filter(s => isFinite(A.chgAt(s, sn))).sort((x, y) => Math.abs(A.chgAt(y, sn)) - Math.abs(A.chgAt(x, sn))).slice(0, 3);
  const ix = (API.idx || []).find(x => x.name === '코스닥') || (API.idx || [])[0];
  const av = s => esc(String(s.name || '').replace(/[^가-힣A-Za-z]/g, '').slice(0, 2));
  return sb() + `<div class="body kyw kyw2">
  <div class="ywtop"><button class="ywic" aria-label="뒤로">${ki('cl', 24)}</button><span class="sp" style="flex:1"></span><button class="ywseg" data-act="easy" aria-label="간편 화면으로 바꾸기"><i class="on">일반</i><i>간편</i></button><button class="ywic" aria-label="알림" data-go="air" data-ktab="alert">${ki('bell', 22)}</button><button class="ywic" aria-label="전체 메뉴" data-go="menu">${ki('more', 22)}</button></div>
  <div class="kytabs"><span class="on">주식</span><span>커뮤니티</span><span>상품</span><span>혜택</span></div>
  <div class="kysch" aria-hidden="true"><span class="ph">종목명·초성 검색</span>${ki('search', 22)}</div>
  <div class="kymk" aria-hidden="true"><span class="kykr"><b>KR</b><i>US</i></span><span class="kydot"></span><span>애프터마켓</span><span class="sp" style="flex:1"></span></div>
  <button class="kyban" data-go="air"><img src="kiba-hello.png" alt="" width="64" height="63"><span style="flex:1;min-width:0"><b><em>NEW</em>KIBA 음성 비서</b><small>키바가 내 투자를 말로 알려드려요</small></span></button>
  <div class="card kyacct">
    <div class="kyah"><span class="kychip">내계좌</span><b>••••-•••• [위탁종합]</b><span class="sp" style="flex:1"></span>${API.on && API.src.kiwoom === 'real' ? `<button class="kref${API.pfBusy ? ' spin' : ''}" data-act="pfref" aria-label="자산 새로고침">${ki('ref', 18)}</button>` : ''}<button class="ywic" data-act="hideamt" aria-label="${hide ? '금액 보기' : '금액 가리기'}">${ki(hide ? 'eyeoff' : 'eye', 20)}</button></div>
    <div class="kyar"><span>총 평가금액</span><b>${wt ? '<span class="kwait">불러오는 중…</span>' : amt(P.val)}</b></div>
    <div class="kyar"><span>총 평가손익</span><b class="${wt || hide ? '' : cls(P.pl)}">${wt ? '—' : hide ? '••••••원' : sign(Math.round(P.pl), A.won)}${wt || hide || !isFinite(P.ret) ? '' : ` <small>(${sign(P.ret, v => v.toFixed(2) + '%')})</small>`}</b></div>
    ${S.acctOpen && !wt ? `<div class="kyhold">${stockRows(A.HOLD, sn)}</div>${S.snapAt && API.on ? `<div class="ksrc">키움 계좌 · ${esc(S.snapAt.slice(0, 5))} 기준</div>` : !API.on ? '<div class="ksrc">가상 데이터</div>' : ''}` : ''}
    <button class="kyexp" data-act="acct" aria-expanded="${!!S.acctOpen}">${S.acctOpen ? '접기' : '펼치기'} ${ki(S.acctOpen ? 'cu' : 'cd', 14)}</button>
  </div>
  <div class="card kynow">
    <div class="kynh"><b>지금 이 순간</b></div>
    <div class="kynchips" role="tablist">${[['hold', '내 종목'], ['watch', '관심 종목']].map(([k, n]) => `<button role="tab" data-act="nowtab" data-k="${k}" aria-selected="${(S.nowTab || 'hold') === k}" class="${(S.nowTab || 'hold') === k ? 'on' : ''}">${n}</button>`).join('')}</div>
    ${S.nowTab === 'watch' ? (() => { const L = (API.on ? (API.watch || []) : (A.WATCH || []).map(s => ({ code: s.code, name: s.name, price: A.priceAt(s, sn), change_rate: A.chgAt(s, sn) }))).filter(q => isFinite(q.change_rate)).sort((x, y) => Math.abs(y.change_rate) - Math.abs(x.change_rate)).slice(0, 5);
      return L.length ? L.map((q, i) => { const tap = /^\d[0-9A-Z]{5}$/.test(q.code || ''); return `<${tap ? `button data-order="${esc(q.code)}" aria-label="${esc(q.name)} 주문 화면 열기"` : 'div'} class="kynr"><span class="n">${i + 1}</span><span class="av">${av(q)}</span><b>${esc(q.name)}</b><span class="r"><em class="${cls(q.change_rate)}">${sign(q.change_rate, v => v.toFixed(2) + '%')}</em><small>${A.won(q.price)}</small></span></${tap ? 'button' : 'div'}>`; }).join('') : `<p class="kwait" style="padding:12px 0">${API.on && !API.watch ? '불러오는 중…' : '키바 설정에서 관심 종목을 넣어 주세요.'}</p>`; })() : wt ? '<p class="kwait" style="padding:12px 0">불러오는 중…</p>' : mv.length ? mv.map((s, i) => { const c = A.chgAt(s, sn); return `<div class="kynr"><span class="n">${i + 1}</span><span class="av">${av(s)}</span><b>${esc(s.name)}</b><span class="r"><em class="${cls(c)}">${sign(c, v => v.toFixed(2) + '%')}</em><small>${A.won(A.priceAt(s, sn))}</small></span></div>`; }).join('') : '<p class="kempty">보유 종목이 없어요.</p>'}
  </div>
  </div>
  ${ix ? `<div class="kyidx"><span class="kychip">지수</span><b>${esc(ix.name)}</b><span class="sp" style="flex:1"></span><span class="${cls(ix.change_rate)}">${ix.value.toLocaleString('ko-KR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span><span class="${cls(ix.change_rate)}">${sign(ix.change_rate, v => v.toFixed(2) + '%')}</span></div>` : ''}
  <nav class="nav kynav"><button class="kymenu" data-go="menu">${ki('menu', 22)}메뉴</button><div class="kynavs"><button class="kykiba" data-go="air"><img src="kiba-face.png" alt="" width="26" height="26">키바</button><button>관심종목</button><button>현재가</button><button>주문</button><button>차트</button><button>계좌</button><button>주식</button></div></nav>`;
}
// 설명 수준 바: 눌러도 되고, 손잡이를 끌어서 골라도 됨
function seg(cur, attr) { const ks = Object.keys(ML), i = Math.max(0, ks.indexOf(cur)); return `<div class="seg drag" data-seg="${attr}" role="slider" tabindex="0" aria-label="설명 수준" aria-valuemin="0" aria-valuemax="${ks.length - 1}" aria-valuenow="${i}" aria-valuetext="${ML[ks[i]]}"><span class="thumb" style="--i:${i};--n:${ks.length}"></span>${ks.map(m => `<button data-${attr}="${m}" class="${cur === m ? 'on' : ''}" tabindex="-1">${ML[m]}</button>`).join('')}</div>`; }
let SEGD = null;
// 추천 질문 줄: 손가락은 그대로 밀고, 마우스·펜은 끌어서 옆으로 넘김. 끈 뒤엔 누른 걸로 치지 않음
let QKD = null;
function qkEdge(el) { const m = el.scrollWidth - el.clientWidth; el.classList.toggle('fl', el.scrollLeft > 4); el.classList.toggle('fr', el.scrollLeft < m - 4); }
document.addEventListener('pointerdown', e => {
  const el = e.target.closest && e.target.closest('.qk'); if (!el || e.pointerType === 'touch') return;
  QKD = { el, x0: e.clientX, s0: el.scrollLeft, moved: false, id: e.pointerId, vx: 0, lx: e.clientX, lt: performance.now() };
});
document.addEventListener('pointermove', e => {
  if (!QKD || e.pointerId !== QKD.id) return;
  const dx = e.clientX - QKD.x0;
  if (!QKD.moved && Math.abs(dx) < 6) return;
  if (!QKD.moved) { QKD.moved = true; QKD.el.classList.add('dragging'); try { QKD.el.setPointerCapture(e.pointerId); } catch (x) { } }
  const t = performance.now(); QKD.vx = (e.clientX - QKD.lx) / Math.max(1, t - QKD.lt); QKD.lx = e.clientX; QKD.lt = t;
  QKD.el.scrollLeft = QKD.s0 - dx; qkEdge(QKD.el); e.preventDefault();
}, { passive: false });
function qkEnd(e) {
  if (!QKD || e.pointerId !== QKD.id) return;
  const g = QKD; QKD = null; g.el.classList.remove('dragging');
  if (!g.moved) return;
  qkEnd.skipClick = Date.now();
  let v = g.vx * 16; const el = g.el; (function glide() { if (Math.abs(v) < 0.5 || !el.isConnected) { if (g.pending) render(); return; } el.scrollLeft -= v; v *= 0.92; qkEdge(el); requestAnimationFrame(glide); })();
}
document.addEventListener('pointerup', qkEnd); document.addEventListener('pointercancel', qkEnd);
/* 당겨서 새로고침: 홈·키바 화면 맨 위에서 아래로 당기면 잔고·브리핑·알림을 다시 받음 (↻ 버튼과 같은 동작, 10초 안 연속 호출은 livePoll이 막음) */
let PTR = null;
document.addEventListener('touchstart', e => {
  const bd = e.target.closest && e.target.closest('.body.kpad');
  if (!bd || bd.scrollTop > 0 || S.screen === 'talk' || S.screen === 'order') return;
  PTR = { bd, y0: e.touches[0].clientY, dy: 0, ind: null };
}, { passive: true });
document.addEventListener('touchmove', e => {
  if (!PTR) return;
  const dy = e.touches[0].clientY - PTR.y0;
  if (dy <= 0 || PTR.bd.scrollTop > 0) { if (PTR.dy) ptrReset(); PTR = null; return; }
  PTR.dy = Math.min(90, dy * 0.45);
  if (!PTR.ind && PTR.dy > 8) { const i = document.createElement('div'); i.className = 'kptr'; PTR.bd.parentElement.appendChild(i); PTR.ind = i; }
  PTR.bd.style.transform = `translateY(${PTR.dy}px)`; PTR.bd.style.transition = 'none';
  if (PTR.ind) { PTR.ind.textContent = PTR.dy >= 56 ? '놓으면 새로고침' : '당겨서 새로고침'; PTR.ind.style.opacity = Math.min(1, PTR.dy / 56); }
}, { passive: true });
document.addEventListener('touchend', () => {
  if (!PTR) return;
  const go = PTR.dy >= 56, P0 = PTR; PTR = null;
  if (go && P0.ind) P0.ind.textContent = '새로 받는 중…';
  ptrReset(P0);
  if (go) { if (API.on) { Object.keys(PV).forEach(k => { if (/^brief/.test(k)) delete PV[k]; }); delete PV.alert; livePoll(true); } renderPhone(); }
});
function ptrReset(P0) {
  const p = P0 || PTR; if (!p) return;
  p.bd.style.transition = 'transform .25s ease'; p.bd.style.transform = '';
  const i = p.ind; if (i) setTimeout(() => i.remove(), 600);
}
/* 아이폰 키보드가 올라오면 아래 입력창(.kcomp·글자 입력)을 키보드 바로 위로 올림. 홈 화면 앱(PWA)에서는 화면 높이가 줄지 않아 입력창이 키보드에 가려지기 때문 */
if (window.visualViewport) {
  const vv = window.visualViewport, kbFit = () => {
    const kb = Math.max(0, Math.round(window.innerHeight - vv.height - vv.offsetTop));
    document.documentElement.style.setProperty('--kb', kb + 'px');
    document.documentElement.classList.toggle('kbup', kb > 80);
  };
  vv.addEventListener('resize', kbFit); vv.addEventListener('scroll', kbFit);
}
document.addEventListener('scroll', e => { if (e.target.classList && e.target.classList.contains('qk')) qkEdge(e.target); if (e.target.classList && e.target.classList.contains('kpad')) { const k = e.target.querySelector('.kstick'); if (k) k.classList.toggle('sh', e.target.scrollTop > 6); const f = document.querySelector('#scr .kfab'); if (f) f.classList.toggle('mini', e.target.scrollTop > 24); } }, true);
document.addEventListener('scroll', e => { const t = e.target; if (S.newMsg && t.classList && t.classList.contains('kthread') && t.scrollHeight - t.scrollTop - t.clientHeight < 60) { S.newMsg = false; renderPhone(); } }, true);
function segPick(el, x) { const r = el.getBoundingClientRect(), n = Object.keys(ML).length, w = (r.width - 6) / n; return { r, n, w, f: Math.max(0, Math.min(n - 1, (x - r.left - 3 - w / 2) / w)) }; }
document.addEventListener('pointerdown', e => {
  const el = e.target.closest && e.target.closest('.seg.drag'); if (!el) return;
  SEGD = { el, x0: e.clientX, moved: false, id: e.pointerId };
});
document.addEventListener('pointermove', e => {
  if (!SEGD || e.pointerId !== SEGD.id) return;
  if (!SEGD.moved && Math.abs(e.clientX - SEGD.x0) < 6) return;
  if (!SEGD.moved) { try { SEGD.el.setPointerCapture(e.pointerId); } catch (x) { } }
  SEGD.moved = true; SEGD.el.classList.add('dragging');
  const p = segPick(SEGD.el, e.clientX), k = Object.keys(ML)[Math.round(p.f)];
  SEGD.el.querySelector('.thumb').style.setProperty('--i', p.f.toFixed(3));
  SEGD.el.querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset[SEGD.el.dataset.seg] === k));
  e.preventDefault();
}, { passive: false });
function segEnd(e) {
  if (!SEGD || e.pointerId !== SEGD.id) return;
  const g = SEGD; SEGD = null; g.el.classList.remove('dragging');
  if (!g.moved) { if (g.pending) render(); return; }
  segEnd.skipClick = Date.now();
  const k = Object.keys(ML)[Math.round(segPick(g.el, e.clientX).f)];
  g.el.querySelector('.thumb').style.setProperty('--i', Object.keys(ML).indexOf(k));
  if (k !== S.mode) setMode(k); else if (g.pending) render();
}
document.addEventListener('pointerup', segEnd); document.addEventListener('pointercancel', segEnd);
document.addEventListener('keydown', e => {
  const el = e.target.closest && e.target.closest('.seg.drag'); if (!el || !/^Arrow(Left|Right)$/.test(e.key)) return;
  const ks = Object.keys(ML), i = ks.indexOf(S.mode) + (e.key === 'ArrowRight' ? 1 : -1); if (i < 0 || i >= ks.length) return;
  e.preventDefault(); setMode(ks[i]); setTimeout(() => { const n = document.querySelector('.seg.drag'); if (n) n.focus(); }, 0);
});
// ---------- 키바 탭 화면 (피그마 Section 3: 홈 · 대화 · 브리핑 · 알림 · 설정)
// 지난 대화: 이 기기(localStorage)에만 저장
// 지난 대화는 최근 50개, 30일까지만 보관 (오래된 건 자동 삭제)
const PAST_DAYS = 30;
function pastLoad() { try { const L = JSON.parse(localStorage.getItem('kiba-past') || '[]'), lim = Date.now() - PAST_DAYS * 864e5, K = L.filter(p => p.t0 > lim); if (K.length !== L.length) localStorage.setItem('kiba-past', JSON.stringify(K)); return K; } catch (e) { return []; } }
function pastDel(t0) { try { const L = t0 === 'all' ? [] : pastLoad().filter(p => p.t0 !== t0); localStorage.setItem('kiba-past', JSON.stringify(L)); } catch (e) { } }
// 지난 대화에는 의미 있는 질문만: '그만' 같은 끝내는 말과 실패한 답(몰림·연결 실패·늦어짐)은 그 질문과 함께 뺌
const PAST_END = /^(그만|그만해|끝|끝내|종료|됐어|고마워|수고)/, PAST_FAIL = /(너무 많이 몰렸|서버에 연결하지 못|늦어지고 있어요|잘 못 들었|못 알아들었)/;
function pastClean(log) {
  const out = [];
  for (let i = 0; i < log.length; i++) {
    const m = log[i], nx = log[i + 1];
    if (m.u != null && (PAST_END.test(String(m.u).trim()) || (nx && nx.a != null && PAST_FAIL.test(nx.a)))) { if (nx && nx.a != null) i++; continue; }
    if (m.a != null && PAST_FAIL.test(m.a)) continue;
    out.push(m);
  }
  return out;
}
function pastSave(T) {
  if (!T || !T.log) return;
  const log = pastClean(T.log), L = pastLoad().filter(p => p.t0 !== T.t0);
  if (!log.some(m => m.u)) { try { localStorage.setItem('kiba-past', JSON.stringify(L)); } catch (e) { } return; }
  L.unshift({ t0: T.t0, title: (log.find(m => m.u) || {}).u, n: log.length, log: log.slice(-40) });
  try { localStorage.setItem('kiba-past', JSON.stringify(L.slice(0, 50))); } catch (e) { }
}
function when(t0) {
  const d = new Date(t0), n = new Date(), hm = d.toTimeString().slice(0, 5), y = new Date(n); y.setDate(n.getDate() - 1);
  return d.toDateString() === n.toDateString() ? '오늘 ' + hm : d.toDateString() === y.toDateString() ? '어제 ' + hm : (d.getMonth() + 1) + '/' + d.getDate() + ' ' + hm;
}
const pastIcon = t => /공시|보고서/.test(t) ? 'doc' : /미국|나스닥|해외|S&P|다우|엔비디아|테슬라|애플/.test(t) ? 'globe' : 'msg';
// 브리핑 미리보기·알림 목록: 서버면 mark=false로 읽기만 하고(전달 완료로 치지 않음) 5분 동안 재사용
const KTAG = { market: '시장', summary: '자산', impact: '자산 영향', anomaly: '이상 변동', disclosure: '공시', news: '뉴스', overseas: '해외', macro: '지표', schedule: '일정', weekly: '이번 주', watch: '관심' };
const PV = {};
// 서버 연결(실제 시세)일 때는 실제 시각 기준 브리핑. 가상 시연(하루 고르기)일 때만 고른 시간대
function nowHM() { const d = new Date(); return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); }
function realSlot() {
  const d = new Date(), wd = d.getDay(), h = d.getHours() + d.getMinutes() / 60;
  if (wd === 6) return 'sat'; if (wd === 0) return 'sun';
  return h < 11.5 ? 'morning' : h < 15.5 ? 'lunch' : h < 20 ? 'evening' : 'night';
}
function pvSlot() { if (S.bslot) return S.bslot; if (API.on) return realSlot(); return ['morning', 'lunch', 'evening', 'night', 'sat', 'sun'].includes(S.slot) ? S.slot : S.slot === 'work' ? 'lunch' : 'morning'; }
const pvKey = kind => kind === 'brief' ? 'brief:' + pvSlot() : kind;  // 브리핑은 시간대마다 따로 담아 둠
// 시간대별 브리핑 기록: 그 시간대에 받은 내용과 그때 계좌 값을 하루 동안 이 기기에 남김
const bSnapK = k => 'kiba-bsnap:' + new Date().toDateString() + ':' + k;
function bSnap(k) { try { return JSON.parse(localStorage.getItem(bSnapK(k)) || 'null'); } catch (e) { return null; } }
function bSnapSave(k, items) {
  try {
    const sn = snap(), P = A.portfolio(sn), hs = A.HOLD.filter(h => h.qty), d = new Date();
    const mv = hs.map(s => ({ n: s.name, c: A.chgAt(s, sn) })).filter(x => isFinite(x.c)).sort((a, b) => b.c - a.c);
    localStorage.setItem(bSnapK(k), JSON.stringify({ items, at: String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'), dp: P.dp, d: P.d, up: mv[0] || null, dn: mv[mv.length - 1] || null }));
    for (let i = 0; i < localStorage.length; i++) { const kk = localStorage.key(i); if (kk && kk.startsWith('kiba-bsnap:') && !kk.startsWith('kiba-bsnap:' + d.toDateString())) localStorage.removeItem(kk); }
  } catch (e) { }
}
function pvLoad(kind) {
  if (!API.on) return;
  const K = pvKey(kind), c = PV[K]; if (c && (c.busy || Date.now() - c.at < 300000)) return;
  // 지난 시간대는 그 시간에 받아 둔 브리핑을 그대로 보여 줌 (지금 시세로 다시 만들면 아침·점심·퇴근길이 다 같은 화면이 됨, 12/9)
  if (kind === 'brief' && pvSlot() !== realSlot()) { const sv = bSnap(pvSlot()); if (sv) { PV[K] = { at: Date.now(), items: sv.items, snap: sv }; return; } }
  PV[K] = { busy: true, at: Date.now(), items: c ? c.items : null };
  const url = kind === 'brief' ? '/v1/briefing?user_id=' + API.user + '&slot=' + API_SLOT[pvSlot()] + '&mark=false' : '/v1/alerts?user_id=' + API.user + '&mark=false';
  apiFetch(url, {}).then(r => r.ok ? r.json() : null)
    .then(j => { PV[K] = { at: Date.now(), items: j ? ((kind === 'brief' ? j.items : j.alerts) || []) : (c && c.items) || [], err: !j }; if (j && kind === 'brief' && K === 'brief:' + realSlot()) bSnapSave(realSlot(), PV[K].items); })
    .catch(() => { PV[K] = { at: Date.now(), items: (c && c.items) || [], err: true }; })
    .finally(() => { if (S.screen === 'air') renderPhone(); });
}
function pvItems(kind) {
  if (API.on) { pvLoad(kind); const c = PV[pvKey(kind)]; return c && c.items ? c.items.filter(x => (x.kind !== 'summary' || kind === 'alert') && (kind !== 'brief' || infoOk(x))) : null; }
  if (kind === 'brief') return A.briefing(pvSlot(), opts(), {}).segs.filter(g => g.k !== '인사').slice(0, 4).map(g => ({ kind: '', tag: g.k, title: String(g.t).split(/(?<=[.?!요])\s/)[0], speech: g.t }));
  const ch = A.sinceChanges(snap(), {}).filter(x => Math.abs(x.d) >= 2).slice(0, 3);
  return ch.map(x => ({ kind: 'anomaly', title: iga(x.s.name) + (x.d > 0 ? ' 크게 올랐어요' : ' 크게 떨어졌어요'), up: x.d > 0, sub: '오늘 ' + sign(x.d, v => v.toFixed(2) + '%') + myWon(x.s.code, x.d), speech: x.s.name + ' 오늘 ' + (x.d > 0 ? '올랐어요' : '떨어졌어요') + ', ' + Math.abs(x.d).toFixed(1) + '퍼센트예요.' }));
}
// 한 줄만 바로 듣기: 대화 화면으로 가서 그 문장만 읽어 줌
function playOne(t) { if (!t) return; if (!S.talk) openTalk(null); S.screen = 'talk'; S.noti = null; bargeIn(); answer(t); }
// 브리핑 탭 항목: 꼬리표는 앞 줄과 다를 때만, 숫자는 오름 빨강·내림 파랑, 줄 전체를 누르면 그 항목만 듣기
/* 브리핑 탭 머리 카드: 오늘 계좌 등락(크게) + 가장 좋은·약한 종목 + 듣기. 홈 계좌 카드와 같은 값, 지금 시각 기준 */
function briefHero(slot, n) {
  // 시간대마다 머리 카드를 다르게 (12/9: 아침·점심·퇴근길이 같은 '오늘 내 계좌' 화면). 지난 시간대는 그때 기록한 값
  const hh = new Date(), tm = String(hh.getHours()).padStart(2, '0') + ':' + String(hh.getMinutes()).padStart(2, '0');
  const c = PV['brief:' + slot], sv = c && c.snap, its = (c && c.items) || [];
  const sn = snap(), P = A.portfolio(sn), hs = A.HOLD.filter(h => h.qty), hide = pfWait() || !hs.length;
  const mv0 = hs.map(s => ({ n: s.name, c: A.chgAt(s, sn) })).filter(x => isFinite(x.c)).sort((a, b) => b.c - a.c);
  const V = sv ? { dp: sv.dp, d: sv.d, up: sv.up, dn: sv.dn, at: sv.at } : { dp: P.dp, d: P.d, up: mv0[0], dn: mv0[mv0.length - 1], at: tm };
  const sg = v => (v >= 0 ? '+' : '−'), ud = v => (v >= 0 ? 'up' : 'dn');
  const best = (lb, x) => x ? `<div class="kbhm"><span>${lb}</span><b>${esc(x.n)}</b><em class="${ud(x.c)}">${sg(x.c)}${Math.abs(x.c).toFixed(2)}%</em></div>` : '';
  const first = k => its.find(x => x.kind === k);
  // 값 자리엔 제목('미국 증시'·'관심 종목'처럼 라벨과 같은 말) 대신 소식 첫 문장 (일정은 제목이 곧 내용)
  const gist = it => { const ti = String(it.title || '').replace(/^\s*\[[^\]]{1,8}\]\s*/, ''); if (it.kind === 'schedule') return ti; const qs = it.kind === 'watch' && it.data && it.data.quotes; if (qs && qs.length) return qs.slice().sort((a, b) => Math.abs(b.change_rate) - Math.abs(a.change_rate)).slice(0, 3).map(q => q.name + ' ' + (q.change_rate >= 0 ? '+' : '−') + Math.abs(q.change_rate).toFixed(1) + '%').join(' · '); const f = String(it.speech || '').replace(/^(요즘|지금|오늘)?\s*[^.]{0,14}(이에요|예요|입니다)\.\s*/, '').split(/(?<=[.?!])\s/)[0] || ti; return f.length > 70 ? f.slice(0, 68) + '…' : f; };
  const line = (lb, it) => it ? `<div class="kbh2"><span class="l">${lb}</span><div class="kbhl">${esc(gist(it))}</div></div>` : '';
  const acct = lb => hide ? '' : `<div class="kbh2"><span class="l">${lb}</span><div class="v"><b class="${ud(V.dp)}">${sg(V.dp)}${Math.abs(V.dp).toFixed(2)}%</b><span class="${ud(V.d)}">${sg(V.d)}${esc(A.won(Math.abs(Math.round(V.d))))}</span></div></div>`;
  const pair = (a, b) => V.up && V.dn && V.up.n !== V.dn.n ? `<div class="kbh3">${best(a, V.up)}${best(b, V.dn)}</div>` : '';
  let body;
  if (slot === 'morning') body = (line('밤사이 해외', first('overseas')) || acct('지난 거래일 내 계좌')) + line('오늘 챙길 일정', first('schedule'));
  else if (slot === 'lunch') body = acct('오전 장 내 계좌') + pair('오전 가장 좋음', '오전 가장 약함');
  else if (slot === 'evening') body = acct('오늘 마감 내 계좌') + (line('오늘 시장', first('market')) || line('공시', first('disclosure')) || line('뉴스', first('news'))) + line('다가올 일정', first('schedule'));  // 점심 카드(가장 좋음·약함)와 겹치지 않게
  else if (slot === 'night') body = (line('미국 장', first('overseas')) || acct('오늘 내 계좌')) + line('관심 종목', first('watch'));
  else body = acct('이번 주 내 계좌');
  if (API.on && !its.length && (!c || c.busy)) body += '<div class="kbh2"><span class="l">소식을 불러오는 중이에요…</span></div>';  // LTE에서 몇 초 동안 계좌 한 줄만 보이던 것
  const when = sv ? `${esc(V.at)}에 받은 내용` : slot === realSlot() ? `${tm} 기준` : '지금 시세로 다시 만든 내용';
  return `<div class="card kbhero">
  <div class="kbh1"><b>${esc(SL[slot].label)}</b><span>${when}</span></div>
  ${body}
  <div class="kbh4">${bplayBtn(slot, 'kbplay', 18)}${n ? `<span>소식 ${n}개 · 약 ${Math.max(1, Math.round(n * 12 / 60))}분</span>` : ''}</div></div>`;
}
const KICON = { overseas: 'globe', market: 'chart', impact: 'pie', summary: 'pie', anomaly: 'chart', disclosure: 'grid', news: 'dots', macro: 'chart', schedule: 'bell', weekly: 'bell', watch: 'star' };
/* 브리핑 탭 소식: 같은 꼬리표끼리 카드 하나로 묶고, 카드 머리에 아이콘·꼬리표, 줄을 누르면 그 줄만 듣기 */
// 뉴스·공시 원문 보기 (12/10): 서버 브리핑 항목의 data.url. 아이폰 앱에선 링크를 누르면 Safari로 열림(앱 왼쪽 위 '◀ KIBA'로 돌아옴)
const srcLink = it => { const u = it && it.data && it.data.url; if (!u || !/^https?:\/\//.test(u) || !/^(news|disclosure)$/.test(it.kind)) return ''; return `<a class="ksrcl" href="${esc(u)}"${NATIVE ? '' : ' target="_blank"'} rel="noopener noreferrer">${it.kind === 'disclosure' ? '공시 원문 보기' : '뉴스 원문 보기'} ${ki('cr', 13)}</a>`; };
// 브리핑 탭의 '넣을 내용' 칩: 설정 › 브리핑에 넣을 내용과 같은 스위치 (어느 쪽에서 바꿔도 같이 바뀜, 12/10)
const infoChips = () => `<div class="kbinfo" role="group" aria-label="브리핑에 넣을 내용"><span>넣을 내용</span>${INFO.map(([k, n]) => `<button data-info="${k}" class="${S.set.info[k] !== false ? 'on' : ''}" aria-pressed="${S.set.info[k] !== false}" aria-label="${n}">${INFO_SHORT[k] || n}</button>`).join('')}</div>`;
const INFO_SHORT = { overseas: '해외', hold: '보유', watch: '관심', news: '뉴스·공시', sched: '일정' };
// 홈 '라이브 대화' 카드: 실제로 주고받은 말이 있을 때만 '대화 중'. '키바야'로 깨기만 하고 말이 없었으면 말하기·입력 버튼을 그대로 (12/10 버튼이 사라짐)
const liveTalk = () => !!(S.talk && (S.talk.log.some(m => m.u) || S.listening || S.speaking));
function briefGroups(items) {
  const gs = []; items.forEach((it, i) => { const tg = it.tag || KTAG[it.kind] || '소식', g = gs[gs.length - 1]; if (g && g.tg === tg) g.rows.push([it, i]); else gs.push({ tg, kind: it.kind, rows: [[it, i]] }); });
  return gs.map(g => { const rows = g.rows.map(([it, i]) => { const ti = String(it.title || '').replace(/^\s*\[[^\]]{1,8}\]\s*/, '').replace(/눈여겨볼 종목부터 말씀드릴게요\.?\s*/, '').replace(/^(이어서|마지막으로|그리고|다음으로),?\s*/, ''); const sp = String(it.speech || ''), more = sp.startsWith(String(it.title || '')) ? sp.slice(String(it.title || '').length).trim() : (sp && !sp.includes(ti) ? sp : ''); return ti.trim() ? `<button class="kbr" data-pv="brief:${i}" aria-label="${esc(ti)} 듣기"><span class="t">${emNum(ti)}${more ? `<small>${esc(more)}</small>` : ''}</span><span class="pl">${ki('play', 14)}</span></button>${srcLink(it)}` : ''; }).join('');
    return rows ? `<section class="card kbg"><div class="kbgh"><span class="ic">${ki(KICON[g.kind] || 'dots', 15)}</span><b>${esc(g.tg)}</b></div>${rows}</section>` : ''; }).join('');
}
/* 브리핑 탭 맨 위 요약 두세 문장: 홈 계좌 카드와 같은 값 */
const kpv = (it, i, kind) => `<div class="kpvr"><span class="ktag">${esc(it.tag || KTAG[it.kind] || '소식')}</span><span class="t">${esc(it.title)}</span><button class="kplay" data-pv="${kind}:${i}" aria-label="${esc(it.title)} 듣기">${ki('play', 20)}</button></div>`;
const tsayBtn = i => S.tsay === i && S.speaking ? `<button class="kbtn w ksayit kfill" data-tsay="${i}"${fillAttr()}>${ki('pause', 16)} 멈추기</button>` : `<button class="kbtn w ksayit" data-tsay="${i}">${ki('play', 16)} 소리로 듣기</button>`;
function kseg(cur, list, attr) { return `<div class="kseg2" role="tablist">${list.map(([k, n]) => `<button role="tab" data-${attr}="${k}" class="${cur === k ? 'on' : ''}" aria-selected="${cur === k}">${n}</button>`).join('')}</div>`; }

function scrAir() {
  if (isEasy() && S.ktab !== 'alarm') return scrAirEz();
  const tab = S.ktab || 'home', sn = snap(), P = A.portfolio(sn), al = S.set.alarms;
  let main, fab = true;
  if (tab === 'talk') {
    const past = pastLoad(), cur = S.talk && S.talk.log.some(m => m.u) ? [{ t0: S.talk.t0, title: S.talk.log.find(m => m.u).u, n: S.talk.log.length, cur: true }] : [];
    const list = cur.concat(past.filter(p => !cur.length || p.t0 !== cur[0].t0));
    if (!list.length) fab = false;  // 빈 목록엔 가운데 '말하기'가 있음
    if (S.thread != null) {
      fab = false;
      const th = S.thread === 'cur' && S.talk ? { log: S.talk.log } : past.find(p => p.t0 === S.thread) || { log: [] };
      const thd = `<div class="kthd"><button class="kib" data-act="talknew" aria-label="새 대화">${ki('plus')}</button>${S.thread !== 'cur' ? `<button class="kib" data-act="threaddel" aria-label="이 대화 삭제">${ki('trash')}</button>` : ''}<button class="kib" data-act="threadx" aria-label="대화 목록으로">${ki('x')}</button></div>`;
      main = `${S.delAsk === S.thread ? `<div class="card kdelc"><b>이 대화를 삭제할까요?</b><span>이 기기에서 지워지고 되돌릴 수 없어요.</span><div class="kbtns2"><button class="kbtn w" data-act="delno">취소</button><button class="kbtn" data-act="delyes">삭제</button></div></div>` : ''}
      <div class="kmsgs">${th.log.map((m, i) => m.u ? `<div class="kmu"><small>내 질문</small>${esc(m.u)}</div>` : `<div class="kma"><img src="kiba-talk.png" alt="" width="42" height="42"><div><small>키바${m.at ? ' · ' + esc(m.at) : ''}</small>${ansBlock(m.a, m.v, null) || `<p class="kmat">${emNum(m.a)}</p>`}<div class="ksayrow">${tsayBtn(i)}</div><em>키움 데이터</em></div></div>`).join('') || '<p class="kempty">아직 나눈 말이 없어요.</p>'}</div>`;
      return sb() + `<div class="body kpad kthread">${kbHead('talk', 'home', thd)}${main}</div>${S.newMsg ? `<button class="knew" data-act="tonew">${ki('ar', 16)} 새 메시지</button>` : ''}
      ${`<form class="kcomp" id="kcomp"><button type="button" class="kmic" data-act="talknow" aria-label="말로 묻기">${ki('mic', 22)}</button><input id="kctxt" placeholder="메시지…" autocomplete="off" enterkeyhint="send" aria-label="메시지"><button class="ksend" aria-label="보내기">${ki('up', 22)}</button></form>`}`;
    }
    main = `<div class="kwel"><h1>지난 대화</h1><p>대화는 이 기기에만 저장되고, ${PAST_DAYS}일이 지나면 자동으로 지워져요.</p></div>
    ${list.length ? `<div class="card klist">${list.map(p => `<button class="kli" data-thread="${p.cur ? 'cur' : p.t0}"><span class="kchip s">${ki(p.cur ? 'mic' : pastIcon(p.title))}</span><span class="tx"><b>${esc(p.title)}</b><small>${p.cur ? '지금 대화 중' : esc(when(p.t0))} · ${p.n}개 메시지</small></span>${ki('cr')}</button>`).join('')}</div>`
      + (past.length ? (S.delAsk === 'all' ? `<div class="card kdelc"><b>지난 대화를 모두 삭제할까요?</b><span>이 기기에서 지워지고 되돌릴 수 없어요.</span><div class="kbtns2"><button class="kbtn w" data-act="delno">취소</button><button class="kbtn" data-act="delyes">모두 삭제</button></div></div>` : `<button class="kdelall" data-act="delall">지난 대화 모두 삭제</button>`) : '')
      : `<div class="card kemptyc"><img src="kiba-talk.png" alt="" width="72" height="72"><b>아직 대화가 없어요</b><p>“삼성전자 왜 떨어졌어?”처럼 말로 물어보세요.</p><button class="kbtn" data-act="talknow">${ki('mic')} 말하기</button></div>`}`;
  } else if (tab === 'brief') {
    // 아직 오지 않은 시간대(아침에 점심·퇴근길·취침 전)는 미리 보여 주지 않음: 그 시간까지의 소식을 모아 만드는 브리핑이라서
    const ORDS = ['morning', 'lunch', 'evening', 'night'], curS = (() => { const b = S.bslot; S.bslot = null; const c = pvSlot(); S.bslot = b; return c; })();
    const later = k => ORDS.includes(k) && ORDS.includes(curS) && ORDS.indexOf(k) > ORDS.indexOf(curS);
    if (later(pvSlot())) {
      const k = pvSlot(), wk2 = [0, 6].includes(new Date().getDay()) && API.on, BS2 = wk2 ? [['sat', '토요일'], ['sun', '일요일']] : [['morning', '아침'], ['lunch', '점심'], ['evening', '퇴근길'], ['night', '취침 전']];
      main = `<div class="kbslot kbseg" role="tablist" aria-label="시간대별 브리핑">${BS2.map(([kk, n]) => `<button role="tab" data-bslot="${kk}" class="${k === kk ? 'on' : ''}${later(kk) ? ' soon' : ''}" aria-selected="${k === kk}">${n}${kk === curS ? '<i>지금</i>' : ''}</button>`).join('')}</div>
      <div class="card kbsoon"><img src="kiba-face.png" alt="" width="56" height="56"><b>${esc(SL[k].label)}은 ${esc(S.set.alarms[k] ? S.set.alarms[k].t : '')}에 준비돼요</b><p>그 시간까지의 시장과 내 종목 소식을 모아서 정리해 드려요. 지금은 ${esc(SL[curS].label)}을 들을 수 있어요.</p>
      <div class="kbtns2"><button class="kbtn" data-bslot="${curS}">${esc(SL[curS].label)} 보기</button><button class="kbtn w" data-go="air" data-ktab="alarm">알림 시간 바꾸기</button></div></div>`;
    } else {
    // 시간대마다 앞에 오는 소식을 다르게: 아침=밤사이 해외·일정, 점심=오전 장 움직임, 퇴근길=마감 시장·공시·다가올 일정, 취침 전=미국 장·관심 종목
    const BORD = { morning: ['overseas', 'macro', 'schedule', 'anomaly', 'disclosure', 'news'], lunch: ['anomaly', 'impact', 'market', 'news', 'watch'],
      evening: ['market', 'impact', 'anomaly', 'disclosure', 'schedule', 'news'], night: ['overseas', 'watch', 'schedule', 'disclosure', 'news'] };
    const raw = pvItems('brief'), ORD = BORD[pvSlot()] || ['impact', 'market', 'summary', 'anomaly', 'disclosure', 'overseas'];
    const it = PV._brief = raw == null ? null : raw.slice().sort((a, b) => (ORD.indexOf(a.kind) + 1 || 9) - (ORD.indexOf(b.kind) + 1 || 9));
    const wk = [0, 6].includes(new Date().getDay()) && API.on, BS = wk ? [['sat', '토요일'], ['sun', '일요일']] : [['morning', '아침'], ['lunch', '점심'], ['evening', '퇴근길'], ['night', '취침 전']];
    main = `<div class="kbslot kbseg" role="tablist" aria-label="시간대별 브리핑">${BS.map(([k, n]) => `<button role="tab" data-bslot="${k}" class="${pvSlot() === k ? 'on' : ''}${later(k) ? ' soon' : ''}" aria-selected="${pvSlot() === k}">${n}${k === curS ? '<i>지금</i>' : ''}</button>`).join('')}</div>
    ${briefHero(pvSlot(), it ? Math.min(it.length, 6) : 0)}
    ${API.on ? infoChips() : ''}
    ${it == null ? '<div class="card kbg"><p class="kempty">브리핑 내용을 불러오는 중이에요…</p></div>' : it.length ? briefGroups(it.slice(0, 6)) : '<div class="card kbg"><p class="kempty">지금은 전해 드릴 새 소식이 없어요.</p></div>'}
    <button class="knext2" data-go="air" data-ktab="alarm">${ki('cal', 16)} 다음 브리핑 ${esc(nextBrief())}<span>시간 바꾸기 ${ki('cr', 14)}</span></button>`;
    }
  } else if (tab === 'alarm' && S.alEdit) {
    // 피그마 5-2 브리핑 시간 설정: 오전/오후·시·분, 반복 요일, 전화처럼 알려주기, 10분 뒤 다시 알림, 저장
    const k = S.alEdit.k, dr = S.alEdit, h24 = +dr.t.slice(0, 2), mm = +dr.t.slice(3, 5), pm = h24 >= 12, h12 = h24 % 12 || 12;
    const opt = (arr, cur) => arr.map(([v, n]) => `<option value="${v}"${v === cur ? ' selected' : ''}>${n}</option>`).join('');
    main = `<div class="ksec">${esc(SL[k].label)}</div>
    <div class="card kwheel"><span class="kwband"></span>
      <select data-ale="ap" aria-label="오전 오후">${opt([['am', '오전'], ['pm', '오후']], pm ? 'pm' : 'am')}</select>
      <select data-ale="h" aria-label="시">${opt(Array.from({ length: 12 }, (_, i) => [String(i + 1), String(i + 1).padStart(2, '0')]), String(h12))}</select><b>:</b>
      <select data-ale="m" aria-label="분">${opt(Array.from({ length: 60 }, (_, i) => [String(i), String(i).padStart(2, '0')]), String(mm))}</select></div>
    <div class="klbl" style="margin:16px 4px 8px">반복</div>
    <div class="kdays k7">${DAYS.map(d => `<button data-aled="${d}" class="${dr.days.includes(d) ? 'on' : ''}" aria-pressed="${dr.days.includes(d)}">${d}</button>`).join('')}</div>
    <div class="card" style="margin-top:16px"><div class="row"><span>전화처럼 알려주기</span>${tg(dr.call, 'aleo', 'call')}</div><div class="row"><span>10분 뒤 다시 알림</span>${tg(dr.snooze, 'aleo', 'snooze')}</div></div>
    <button class="kbtn kfull" data-act="alesave" style="margin-top:auto">저장</button>`;
  } else if (tab === 'alarm') {
    const wk = (S.bday || (S.clock.day === '평일' ? 'wk' : 'we')) === 'wk', keys = wk ? ['morning', 'lunch', 'evening', 'night'] : ['sat', 'sun'];
    main = `<div class="ksec">브리핑 알람</div>
    ${kseg(wk ? 'wk' : 'we', [['wk', '평일'], ['we', '주말']], 'bday')}
    <div class="card kal">${keys.map(k => `<div class="kalr${al[k].on ? '' : ' off'}"><label class="ktm">${esc(al[k].t)}<input type="time" value="${al[k].t}" data-al="${k}" aria-label="${esc(SL[k].label)} 시간 바꾸기"></label><button class="tx kaledit" data-aledit="${k}" aria-label="${esc(SL[k].label)} 시간·요일 바꾸기"><b>${esc(SL[k].label)}</b><small>${esc(SL[k].ctx)}${al[k].days ? ' · ' + esc(al[k].days.join('')) : ''}</small></button>${tg(al[k].on, 'alon', k)}</div>`).join('')}</div>
    ${wk ? `<div class="kdays" aria-label="평일 요일">${DAYS.slice(0, 5).map(d => `<button data-dayc="${d}" class="${S.set.days.includes(d) ? 'on' : ''}" aria-pressed="${S.set.days.includes(d)}">${d}</button>`).join('')}</div>` : ''}
    <button class="kbtn w kfull" data-slot="${wk ? 'morning' : 'sat'}">${ki('alarm', 20)} 알람 미리보기</button>`;
  } else if (tab === 'alert') {
    const live = (S.liveLog || []).map(a => ({ kind: 'anomaly', title: a.demo ? '[예시] ' + a.name + ' 알림' : iga(a.name) + (a.change_rate > 0 ? ' 크게 올랐어요' : ' 크게 떨어졌어요'), name: a.name, up: a.change_rate > 0, sub: (a.z ? '평소 하루 변동의 ' + Math.abs(a.z).toFixed(1) + '배 · ' : '') + sign(a.change_rate, v => v.toFixed(2) + '%') + myWon(a.code, a.change_rate), speech: a.speech }));
    // 같은 종목의 이상 변동이 실시간 알림과 서버 목록에 둘 다 있으면 하나만 (실시간 쪽을 남김)
    const srv = (pvItems('alert') || []).filter(x => !(x.kind === 'anomaly' && live.some(l => l.name && String(x.title || '').startsWith(l.name + ' '))))
      .map(x => x.kind === 'anomaly' && x.up == null ? Object.assign({}, x, { up: /\s\+\d/.test(x.title || '') }) : x);
    const it = S.set.alertOn ? live.concat(srv) : [];
    const AIC = { anomaly: 'trend', disclosure: 'doc', news: 'news' };
    main = `<div class="card knext kalt"><span class="kchip">${ki('bell', 21)}</span><span style="flex:1"><b>중요 변화 알림</b><span>이상 변동·주요 공시 시 알려드려요</span></span>${tg(S.set.alertOn, 'opt', 'alertOn')}</div>
    <div class="card knext kalt kwq2"><span class="kchip">${ki('vib', 21)}</span><span style="flex:1"><b>근무 중엔 진동만</b><span>${esc(S.set.workFrom)} ~ ${esc(S.set.workTo)}${workNow() ? ' · 지금 근무 시간' : ''}</span></span>${tg(S.set.workQuiet, 'opt', 'workQuiet')}</div>
    <div class="ksec kdemo">지금 확인된 변화<button data-act="demoalert">알림 예시 보기</button></div>
    ${!S.set.alertOn ? `<div class="card kemptyc"><b>중요 변화 알림이 꺼져 있어요</b><p>위 스위치를 켜면 큰 변화를 알려 드려요.</p></div>` : API.on && !PV.alert && !live.length ? '<p class="kempty">확인하는 중이에요…</p>' : it.length ? it.slice(0, 6).map((x, i) => `<div class="card kalc"><span class="kchip${x.kind === 'anomaly' ? (x.up ? ' up' : ' dn') : ''}">${ki(x.kind === 'anomaly' && x.up ? 'trendup' : AIC[x.kind] || 'bell', 21)}</span><div class="tx"><b>${x.code && S.set.watchList.map(wlSrv).includes(x.code) && !A.HOLD.some(h => h.code === x.code) ? '<em class="kwtag">관심</em>' : ''}${esc(x.title)}</b>${x.sub ? `<small>${esc(x.sub)}</small>` : ''}</div><button class="kplay3" data-pv="alert:${i}" aria-label="${esc(x.title)} 음성으로 듣기">${ki('play', 18)}</button></div>`).join('') : '<p class="kempty">지금은 큰 변화가 없어요.</p>'}`;
    PV._alert = it;
  } else {
    const past = pastLoad(), cur = S.talk && S.talk.log.some(m => m.u) ? [{ t0: S.talk.t0, title: S.talk.log.find(m => m.u).u, n: S.talk.log.length, cur: true }] : [];
    const list = cur.concat(past.filter(p => !cur.length || p.t0 !== cur[0].t0));
    const liveCard = `<div class="klive"><b>라이브 대화</b><p>${liveTalk() ? '키바와 대화 중이에요' : '키바에게 말로 물어보세요'}</p>${liveTalk() ? `<button class="kbtn" data-go="talk">${ki('audio')} 대화로 돌아가기</button>` : `<span class="kbtns2"><button class="kbtn" data-act="talknow">${ki('mic')} 말하기</button><button class="kbtn w" data-act="talktype">${ki('kb')} 입력</button></span>`}<img src="kiba-wave.png" alt="키바" width="108" height="108" class="${S.speaking ? 'bob' : ''}"></div>`;
    // 크고 간편한 화면: 서비스의 중심인 '라이브 대화'를 맨 위에 (화면을 키워도 첫 화면에 보이게, 12/10)
    main = `${S.set.calm ? liveCard + homeAcct() : homeAcct() + liveCard}
  ${homeToday()}
  <div class="ksec kpast">지난 대화${list.length > 4 ? '<button data-go="air" data-ktab="talk">모두 보기</button>' : ''}</div>
  ${list.length ? `<div class="card klist">${list.slice(0, 4).map(p => `<button class="kli" data-thread="${p.cur ? 'cur' : p.t0}"><span class="kchip s">${ki(p.cur ? 'mic' : pastIcon(p.title))}</span><span class="tx"><b>${esc(p.title)}</b><small>${p.cur ? '지금 대화 중' : esc(when(p.t0))} · ${p.n}개 메시지</small></span>${ki('cr')}</button>`).join('')}</div>` : `<p class="kempty">아직 대화가 없어요. “삼성전자 왜 떨어졌어?”처럼 말로 물어보세요.</p>`}`;
  }
  return sb() + `<div class="body kpad">${kbHead(tab === 'alarm' ? 'brief' : tab, tab === 'alarm' ? 'air' : 'home')}${main}</div>${fab && !['alarm', 'home', 'brief'].includes(tab) ? kfab() : ''}`;
}
// ---------- 간편모드 화면 (피그마 '간편모드' 페이지 · KIBA 간편 화면 v2 개선안 기준)
const ezHm = t => { if (!t) return ''; const [h, m] = t.split(':').map(Number); return (h < 12 ? '오전 ' : '오후 ') + ((h % 12) || 12) + '시' + (m ? ' ' + m + '분' : ''); };
function ezWhen(t0) { const d = new Date(t0), n = new Date(), y = new Date(n); y.setDate(n.getDate() - 1); const hm = ezHm(d.toTimeString().slice(0, 5)); return d.toDateString() === n.toDateString() ? '오늘 ' + hm : d.toDateString() === y.toDateString() ? '어제 ' + hm : (d.getMonth() + 1) + '월 ' + d.getDate() + '일 ' + hm; }
function ezName(t) { const n = A.HOLD.concat(A.WATCH || []).map(x => x.name).filter(Boolean).sort((a, b) => b.length - a.length); return n.find(w => String(t || '').includes(w)) || ''; }
const ezPrice = a => { const m = String(a || '').match(/\d[\d,]{2,}원/); return m ? m[0] : ''; };
function ezMoney(code, rate) { const h = A.HOLD.find(x => x.code === code); if (!h || !h.qty || !rate) return ''; const px = A.priceAt(h, snap()), w = h.qty * (px - px / (1 + rate / 100)); if (!isFinite(w) || Math.abs(w) < 1) return ''; const v = Math.abs(w); return '내 돈 ' + (w < 0 ? '−' : '+') + (v < 1e4 ? Math.round(v).toLocaleString('ko-KR') + '원' : eok(v)); }
function ezAlerts() {
  const live = (S.liveLog || []).map(a => ({ kind: 'anomaly', code: a.code, rate: a.change_rate, title: (a.demo ? '[예시] ' : '') + a.name + ' ' + Math.abs(a.change_rate).toFixed(1) + '% ' + (a.change_rate > 0 ? '오름' : '내림'), speech: a.speech }));
  return S.set.alertOn ? live.concat((pvItems('alert') || []).map(x => Object.assign({}, x, { rate: x.rate }))) : [];
}
function scrAirEz() {
  const tab = S.ktab || 'home';
  let main = '', bar = '말하기', act = 'talknow';
  if (tab === 'talk' && S.thread != null) {
    const past = pastLoad(), th = S.thread === 'cur' && S.talk ? { log: S.talk.log } : past.find(p => p.t0 === S.thread) || { log: [] };
    const rows = []; th.log.forEach((m, i) => { if (m.u) rows.push(`<div class="ezq">${ki('msg', 20)}<b>${esc(m.u)}</b></div>`); else { const pr = ezPrice(m.a); rows.push(`<div class="card eza">${pr ? `<div class="ezah"><b class="ezp">${esc(pr)}</b>${m.at ? `<small>${esc(ezHm(m.at))} 기준</small>` : ''}</div>` : m.at ? `<div class="ezah"><small>${esc(ezHm(m.at))} 기준</small></div>` : ''}<p>${esc(m.a)}</p><button class="ezchip" data-ezsay="${i}">${ki('spk', 18)} 듣기</button></div>`); } });
    main = `<div class="ezlog">${rows.join('') || '<p class="kempty">아직 나눈 말이 없어요.</p>'}</div>`;
    return sb() + `<div class="body kpad kthread ezb">${kbHead('talk', 'home')}${main}</div>
    <div class="ezdock"><form class="ezin" id="kcomp">${ki('kb', 20)}<input id="kctxt" placeholder="질문을 입력하세요" autocomplete="off" enterkeyhint="send" aria-label="질문 입력"><button class="ksend" aria-label="보내기">${ki('up', 22)}</button></form><button class="ezbar" data-act="talknow">${ki('mic', 24)} 이어서 말하기</button></div>`;
  }
  if (tab === 'talk') {
    const past = pastLoad(), cur = S.talk && S.talk.log.some(m => m.u) ? [{ t0: S.talk.t0, title: S.talk.log.find(m => m.u).u, cur: true }] : [];
    const list = cur.concat(past.filter(p => !cur.length || p.t0 !== cur[0].t0)).slice(0, 8);
    main = `<h1 class="ezh">지난 대화</h1>${list.length ? list.map(p => `<button class="card ezli" data-thread="${p.cur ? 'cur' : p.t0}"><span class="ezic">${ki(p.cur ? 'mic' : pastIcon(p.title), 20)}</span><span class="tx"><b>${esc(p.title)}</b><small>${p.cur ? '지금 대화 중' : esc(ezWhen(p.t0))}</small></span>${ki('cr')}</button>`).join('') : '<p class="ezp0">아직 대화가 없어요.<br>아래 버튼을 누르고 말해 보세요.</p>'}`;
    bar = '새로 말하기'; act = 'talknew';
  } else if (tab === 'brief') {
    PV._brief = pvItems('brief');
    main = `<h1 class="ezh">브리핑</h1>
    <div class="ezbc"><div class="ezbt"><span class="ezic w">${ki('doc', 20)}</span><b>${esc(SL[pvSlot()].label)}</b></div><p>지금 들을 수 있어요.</p><button class="ezbar in" data-replay="${pvSlot()}">${ki('play', 22)} 지금 듣기</button></div>
    <button class="card ezli" data-go="air" data-ktab="alarm"><span class="ezic">${ki('alarm', 20)}</span><span class="tx"><b>예약 시간 설정</b><small>다음 브리핑 · ${esc(nextBrief())}</small></span>${ki('cr')}</button>`;
  } else if (tab === 'alert') {
    const it = PV._alert = ezAlerts(), TAG = { anomaly: '가격 변화', disclosure: '공시', news: '뉴스', impact: '가격 변화' };
    main = `<h1 class="ezh">알림</h1>${!S.set.alertOn ? '<p class="ezp0">알림이 꺼져 있어요.<br>설정 › 알림 설정에서 켤 수 있어요.</p>' : API.on && !PV.alert && !(S.liveLog || []).length ? '<p class="ezp0">확인하는 중이에요…</p>' : it.length ? it.slice(0, 6).map((x, i) => { const mw = x.code ? ezMoney(x.code, x.rate) : ''; return `<div class="card ezal"><div class="tx"><small>${esc(TAG[x.kind] || x.tag || '소식')}${mw ? ' · ' + esc(mw) : x.sub ? ' · ' + esc(x.sub) : ''}</small><b>${esc(x.title)}</b></div><button class="ezchip" data-pv="alert:${i}">${ki('spk', 18)} 듣기</button></div>`; }).join('') : '<p class="ezp0">지금은 큰 변화가 없어요.</p>'}`;
  } else {
    main = `<div class="ezhome"><span class="ezmic">${ki('mic', 40)}</span><h1>무엇이 궁금하세요?</h1>${S.talk ? `<button class="ezout" data-go="talk">${ki('audio', 20)} 대화로 돌아가기</button>` : ''}<button class="ezout" data-replay="${pvSlot()}">${ki('play', 20)} ${esc(SL[pvSlot()].label)} 듣기</button></div>`;
  }
  return sb() + `<div class="body kpad ezb">${kbHead(tab, 'home')}${main}${S.note ? `<div class="kinfo" role="status">${ki('info', 15)}${esc(S.note)}</div>` : ''}</div><div class="ezdock"><button class="ezbar" data-act="${act}">${ki('mic', 24)} ${bar}</button></div>`;
}
function scrSetupEz() {
  const RT = [[0.85, '천천히'], [1.0, '보통'], [1.15, '빠르게']], rn = (RT.find(r => Math.abs(r[0] - S.set.rate) < 0.08) || [0, S.set.rate.toFixed(2) + '배'])[1];
  const row = (ic, t, d, at) => `<button class="card ezli" ${at}><span class="ezic">${ki(ic, 20)}</span><span class="tx"><b>${t}</b><small>${d}</small></span>${ki('cr')}</button>`;
  return sb() + `<div class="body kpad ezb">${kbHead('setup', 'air')}<h1 class="ezh">설정</h1>
  ${row('type', '휴대폰 글자 크기', '아주 크게 · 누르면 보통 크기로', 'data-act="easy"')}
  ${row('type', '워치 글자 크기', '크게', 'data-act="watchset"')}
  ${row('msg', '크고 간편한 화면', S.set.calm ? '켜짐 · 누르면 끄기' : '꺼짐 · 누르면 켜기', 'data-act="calm"')}
  ${row('spk', '읽어 주는 속도', rn, 'data-act="ezrate"')}
  ${row('bell', '알림 설정', S.set.alertOn ? '중요한 변화만 알림' : '꺼짐', 'data-opt="alertOn"')}
  ${row('watch', '워치 사용 안내', 'Apple Watch에서 말하기', 'data-act="ssub" data-sub="device"')}
  ${adminCard()}
  ${S.note ? `<div class="kinfo" role="status">${ki('info', 15)}${esc(S.note)}</div>` : ''}
  </div><div class="ezdock"><button class="ezbar" data-act="talknow">${ki('mic', 24)} 말하기</button></div>`;
}
function scrCallEz() {
  const sl = SL[S.ring];
  return sb() + `<div class="body ezcall"><span class="ezbrand">KIBA</span><span class="ezmic big">${ki('bell', 48)}</span><h1>${esc(sl.label)}</h1>
  <div class="ezcb"><button class="ezout" data-act="snooze">${ki('alarm', 20)} 10분 뒤</button><button class="ezbar" data-act="accept">${ki('call', 20)} 받기</button></div>
  <button class="ezout" data-act="decline">${ki('x', 20)} 오늘은 안 받기</button></div>`;
}
function scrTalkEz() {
  const T = S.talk, hear = S.listening || S.awake, brief = T.playing && T.segs.length;
  const think = (/^생각하는 중/.test(T.cap || '') || HOLD_LINES.includes(T.cap)) && !S.speaking;
  const la = [...T.log].reverse().find(m => m.a), li = T.log.lastIndexOf(la);
  let ic, h, card, b1, b2, ttl = T.slot ? SL[T.slot].label : '음성 대화';
  if (hear) { ic = 'audio'; h = '듣고 있어요'; card = `<small>이렇게 들었어요</small><b>${S.interim ? esc(S.interim) : '<span class="ph">말씀하세요</span>'}</b>`; b1 = `<button class="ezbar" data-act="mic">${ki('ok', 22)} 말하기 끝</button>`; b2 = `<button class="ezout" data-act="reheard">${ki('mic', 20)} 다시 말하기</button>`; }
  else if (think) { ic = 'dots'; h = '생각하고 있어요'; card = `<small>이렇게 들었어요</small><b>${esc(T.me || '')}</b>`; b1 = `<button class="ezbar" data-act="kstop">${ki('x', 22)} 그만하기</button>`; b2 = ''; }
  else if (brief) { ic = 'doc'; h = `소식 ${T.i + 1} / ${T.segs.length}`; card = `<b>${esc(T.segs[T.i] ? T.segs[T.i].k : '')}</b><p>${esc(T.cap)}</p>`; b1 = `<button class="ezbar" data-say="건너뛰기">${ki('skip', 22)} ${T.i + 1 < T.segs.length ? '다음 소식' : '브리핑 마치기'}</button>`; b2 = `<button class="ezout" data-act="kstop">${ki('pause', 20)} 잠깐 멈추기</button>`; }
  else { const nm = ezName(T.me), pr = ezPrice(T.cap); ic = 'spk'; h = S.speaking ? '답변을 읽고 있어요' : T.me ? '답변이에요' : '무엇이 궁금하세요?'; card = `${nm || T.at ? `<small>${esc([nm, T.at ? ezHm(T.at) + ' 기준' : ''].filter(Boolean).join(' · '))}</small>` : ''}${pr ? `<b class="ezp">${esc(pr)}</b>` : ''}<p>${esc(T.cap)}</p>`; b1 = `<button class="ezbar" ${li >= 0 ? `data-relog="${li}"` : 'data-act="mic"'}>${ki('spk', 22)} 다시 듣기</button>`; b2 = `<button class="ezout" data-act="mic">${ki('mic', 20)} ${T.me ? '다시 묻기' : '말하기'}</button>`; }
  return sb() + `<div class="body ktalk eztalk${hear ? ' hearing' : ''}">
  <div class="eztop"><button class="ezback" data-act="kfold">${ki('cl', 18)} 뒤로</button><b>${esc(ttl)}</b>${hear ? `<button class="ezback" data-act="kbd">${ki('kb', 18)} 글로 쓰기</button>` : '<span style="width:84px"></span>'}</div>
  <span class="ezmic big">${ki(ic, 44)}</span><h1 class="ezst" aria-live="polite">${h}</h1>
  <div class="card ezcard" aria-live="polite">${card}</div>
  <div class="ezfoot">${b1}${b2}</div></div>`;
}
// 설정 맨 아래 '관리자 (시연용)': 시연 중 막히는 상황을 바로 푸는 버튼들. 접혀 있고, 서버 쪽은 접속 코드(API_TOKEN)가 있어야 동작
// ---------- 음성 인식 측정 (관리자): 정해진 문장을 읽으면 받아쓴 결과를 서버에 남기고 다음 문장으로. 소리는 보내지 않음
async function asrStart() {
  try { const r = await apiFetch('/v1/admin/asr/sentences'); const j = await r.json(); S.asr = { i: 0, list: j.sentences || [], run: new Date().toISOString().slice(5, 16).replace('T', ' ') + (window.KIBA_LM ? ' lm' : ''), done: 0 }; }
  catch (e) { kToast('서버에 연결하지 못했어요'); return; }
  openTalk(null); asrShow(); render();
}
function asrShow() { const A_ = S.asr; if (!A_ || !S.talk) return; S.talk.cap = `인식 측정 ${A_.i + 1}/${A_.list.length} · 말하기를 누르고 읽어 주세요: “${A_.list[A_.i]}”`; S.talk.title = '음성 인식 측정'; }
function asrTake(rec) {
  const A_ = S.asr; if (!A_) return false;
  S.listening = false; S.interim = '';
  const row = Object.assign({ ref: A_.list[A_.i], run: A_.run, lm: !!window.KIBA_LM, device: NATIVE ? 'app' : 'web' }, rec);
  apiFetch('/v1/admin/asr', { method: 'POST', headers: apiH(), body: JSON.stringify(row) }).catch(() => { });
  diag('asr ' + (A_.i + 1));
  A_.i++; A_.done++;
  if (A_.i >= A_.list.length) {
    S.asr = null; const run = A_.run;
    apiFetch('/v1/admin/asr/summary?run=' + encodeURIComponent(run)).then(r => r.json()).then(j => {
      const f = j.final || {}, e = j.eleven || {}, a = j.apple || {};
      if (S.talk) S.talk.cap = `측정 끝 (${j.rows}문장) · 최종 종목 ${f['stock_%'] ?? '-'}% · 글자 오류 ${f['cer_%'] ?? '-'}% · 일레븐 ${e['stock_%'] ?? '-'}% · 아이폰 ${a['stock_%'] ?? '-'}%`;
      render();
    }).catch(() => { });
  } else asrShow();
  render(); return true;
}
function adminCard() {
  const b = (act, t, d, extra) => `<button class="kadm${act === 'admunlock' && oLockLeft() ? ' on' : ''}" data-act="${act}"${extra || ''}><b>${t}</b><small>${d}</small></button>`;
  const lk = oLockLeft();
  return `<details class="kmore kadmin"${S.admOpen ? ' open' : ''}><summary data-act="admtoggle"><span class="kmorep">관리자 ${ki('cd', 16)}</span><span class="kmorec">관리자 접기 ${ki('cd', 16)}</span></summary>
  <div class="ksec">주문</div><div class="kadmg">
    ${b('admunlock', '주문 잠금 풀기', lk ? `지금 잠김 · ${Math.ceil(lk / 60000)}분 남음` : '비밀번호 5번 틀린 10분 잠금 해제')}
    ${b('admpin', '주문 비밀번호 0000으로', '바꾼 번호를 기본값으로 되돌려요')}
    ${b('admtok', '주문 인증 다시 묻기', '5분 유지 중인 인증을 지금 끝내요')}
    <button class="kadm" data-opt="pinFixed" aria-pressed="${!S.set.pinFixed}"><b>키패드 숫자 섞기 ${S.set.pinFixed ? '꺼짐' : '켜짐'}</b><small>${S.set.pinFixed ? '1~9, 0 순서로 고정돼 있어요' : '누를 때마다 숫자 위치가 바뀌어요'}</small></button>
  </div>
  <div class="ksec">브리핑·알림</div><div class="kadmg">
    ${[['morning', '아침'], ['lunch', '점심'], ['evening', '퇴근길'], ['night', '취침 전']].filter(([k]) => SL[k]).map(([k, n]) => b('admbrief', n + ' 브리핑 듣기', '시간과 상관없이 바로', ` data-k="${k}"`)).join('')}
    ${b('admredeliver', '브리핑 처음부터 다시', '오늘 이미 들은 소식도 다시 넣어요')}
    ${b('demoalert', '알림 예시 보내기', '큰 움직임 알림을 바로 띄워요')}
  </div>
  <div class="ksec">음성·화면</div><div class="kadmg">
    ${NATIVE && window.KIBA_APPV >= 4 ? b('admwake', '“키바야” 모델 다시 받기', '서버의 최신 호출어 모델로') : ''}
    ${b('admsilent', S.silent ? '무음 모드 해제(시연)' : '무음 모드 흉내', '무음 스위치 없이 동작 확인')}
    ${b('admasr', '음성 인식 측정', '정해진 24문장을 읽어 인식률을 재요')}
    ${NATIVE && window.KIBA_APPV >= 9 ? b('admlm', '종목 전용 언어 모델 ' + (localStorage.getItem('kiba-lm') === '1' ? '끄기' : '켜기'), S.lm ? ({ ready: '켜짐', off: '꺼짐', none: '만드는 중', error: '만들기 실패', unsupported: 'iOS 17 이상 필요' }[S.lm.state] || S.lm.state) + (S.lm.n ? ' · 문장 ' + S.lm.n + '개' : '') : '확인 중') : ''}
    ${b('admhealth', '서버 상태 보기', API.on ? '연결됨 · ' + admSrc(API.src) : '서버 연결 안 됨')}
    ${API.on && API.bud && API.bud.tts_limit ? b('admhealth', '오늘 남은 음성 글자', API.bud.tts_left.toLocaleString('ko-KR') + ' / ' + API.bud.tts_limit.toLocaleString('ko-KR') + '자' + (API.bud.tts_left < API.bud.tts_limit * 0.2 ? ' · 곧 기기 목소리로 바뀌어요' : '') + ' · 누르면 새로 확인') : ''}
    ${b('admreload', '화면 새로 고침', '최신 화면을 다시 불러와요')}
  </div>
  </details>`;
}
const admSrc = sr => [sr.kiwoom === 'real' ? '키움 실시세' : '시세 없음', sr.order === 'mock' ? '모의투자' : sr.order === 'real' ? '실전(주문 막힘)' : '주문 꺼짐', sr.tts && sr.tts !== 'none' ? '서버 목소리' : '기기 목소리'].join(' · ');
async function admPost(url, ok) {
  try { const r = await apiFetch(url, { method: 'POST' }); kToast(r.ok ? ok : '서버가 거절했어요 (' + r.status + ')'); return r.ok; } catch (e) { kToast('서버에 연결하지 못했어요'); return false; }
}
function tg(on, attr, val) { return `<button class="tg ${on ? 'on' : ''}" data-${attr}="${val}" role="switch" aria-checked="${on}"></button>`; }
function scrSetup() {
  if (isEasy() && !S.ssub) return scrSetupEz();
  const vs = kvoices(), real = API.on && API.src.kiwoom === 'real';
  if (S.ssub === 'wake') return scrWakeRec();
  if (S.ssub === 'device') return sb() + `<div class="body set kpad">${kbHead('setup', 'air')}
  <div class="ksec">워치·기기 설정</div>
  <div class="card"><b style="font-size:18px;font-weight:800">KIBA는 이런 기기에서 들을 수 있어요</b><div class="kdev" style="grid-template-columns:repeat(3,1fr);min-height:0;padding:12px 0 0!important;font-size:15px">${[['phone', 'iPhone'], ['watch', '워치'], ['ear', '이어폰']].map(([i, n]) => `<span><span class="kchip s">${ki(i)}</span>${n}</span>`).join('')}</div></div>
  <div class="ksec">빠른 접근</div>
  <div class="card klist">${[['watch', '시계 페이스에 추가', '시계 화면에서 바로 대화'], ['bolt', 'Ultra 동작 버튼', '한 번 눌러 키바 부르기'], ['type', '워치 글자 크기', '특대 · 크게 · 중간 · 작게'], ['msg', '워치 대화 시작 방식', '새로 · 이어서 · 바로 질문']].map(([i, t, d]) => `<button class="kli" data-act="watchset"><span class="kchip s">${ki(i)}</span><span class="tx"><b>${t}</b><small>${d}</small></span>${ki('cr')}</button>`).join('')}</div>
  ${S.note ? `<div class="kinfo" role="status">${ki('info', 15)}${esc(S.note)}</div>` : ''}
  </div>`;
  // 설정은 쓰는 순서대로: 부르기 → 답 듣기 → 브리핑·알림 → 기기 → 기록. 같은 기능이 두 곳에 있지 않게 (12/9 오너 요청)
  const row = (t, d, ctl) => `<div class="row"><span>${t}${d ? `<br><span class="k">${d}</span>` : ''}</span>${ctl}</div>`;
  const link = (ic, t, d, at) => `<button class="kli" ${at}><span class="kchip s">${ki(ic)}</span><span class="tx"><b>${t}</b>${d ? `<small>${d}</small>` : ''}</span>${ki('cr')}</button>`;
  const mic = IOS || NATIVE || /[?&]micguide=1/.test(location.search) ? (() => { const ok = micOk(), den = NATIVE ? micDen() : MICPERM === 'denied';
    return row(`${nsrNeed() ? '마이크·음성 인식' : '마이크'} <b class="${ok ? 'kmok' : 'kmno'}">${ok ? '● 허용됨' : den ? '● 꺼짐' : '● 확인 필요'}</b>`, ok ? '' : den ? '키바를 쓰려면 마이크를 켜 주세요' : '한 번 허용하면 “키바야”를 바로 들어요', ok ? (NATIVE ? '' : '<button class="btn g" data-act="micguide" style="height:44px;font-size:14px">방법 보기</button>') : `<button class="btn g" data-act="${NATIVE && den ? 'micset' : 'micok'}" style="height:44px;font-size:14px">${NATIVE && den ? '설정 열기' : '허용하기'}</button>`); })() : '';
  const voiceSel = `<select id="voice" aria-label="목소리">${API.evs && API.evs.length ? `<option value="b:" ${/^(b:|e:)$/.test(S.set.voice) || S.set.voice === 'e:' + API.evDef ? 'selected' : ''}>기본 · ${esc((API.evs.find(v => v.id === API.evDef) || {}).name || 'AI 목소리')}</option>${API.evs.filter(v => v.id !== API.evDef).map(v => `<option value="e:${esc(v.id)}" ${S.set.voice === 'e:' + v.id ? 'selected' : ''}>${esc(v.name)}${v.desc ? ' · ' + esc(v.desc) : ''}</option>`).join('')}<option value="device" ${S.set.voice === 'device' ? 'selected' : ''}>휴대폰 기본 음성</option>` : `<option value="b:" ${S.set.voice === 'b:' ? 'selected' : ''}>기본</option>`}${API.evs && API.evs.length ? '' : vs.map(v => `<option value="b:${esc(v.name)}" ${S.set.voice === 'b:' + v.name ? 'selected' : ''}>기기 · ${esc(v.name)}</option>`).join('')}${TTSC ? CV.map(([v, n]) => `<option value="c:${v}" ${S.set.voice === 'c:' + v ? 'selected' : ''}>Claude · ${n} (외국인 억양)</option>`).join('') : ''}</select>`;
  const micBad = mic && !micOk();
  // 아이폰 앱은 이 설정과 상관없이 백그라운드에서 소리는 계속, 마이크만 끔(kibaBg) → 앱에선 스위치를 숨김 (눌러도 바뀌는 게 없어서)
  const hearOn = NATIVE ? S.set.voiceBarge : !!S.wakeOn;
  return sb() + `<div class="body set kpad">
  ${kbHead('setup', 'air')}
  <div class="card kstatus"><span class="kchip s">${ki('link')}</span><span style="flex:1"><b>${real ? '계좌 연결됨' : '계좌 미연결 · 가상 데이터'}</b>${real ? acctLine() : ''}${micBad ? '' : `<small>${mic ? '마이크 허용됨' : ''}</small>`}</span></div>
  ${micBad ? `<div class="card">${mic}</div>` : ''}
  <div class="ksec">“키바야” 부르기</div>
  <div class="card">
    ${row('“키바야”로 부르기', '언제든, 키바가 말하는 중에도 불러서 질문해요', NATIVE ? tg(S.set.voiceBarge, 'opt', 'voiceBarge') : tg(!!S.wakeOn, 'act', 'wake'))}
    ${hearOn && !NATIVE ? row('백그라운드 재생', '끄면 다른 앱으로 가거나 화면을 끌 때 키바 소리와 듣기를 멈춰요', tg(!!S.set.bgListen, 'opt', 'bgListen')) : ''}
  </div>
  ${NATIVE ? `<div class="card klist">${link('mic', '“키바야” 목소리 녹음', '내 목소리로 녹음하면 더 잘 알아들어요', 'data-act="ssub" data-sub="wake"')}</div>` : ''}
  <div class="ksec">화면</div>
  <button class="card ksenior${S.set.calm ? ' on' : ''}" data-act="calm" aria-pressed="${!!S.set.calm}"><span class="kstx"><b>크고 간편한 화면</b><small>글씨와 버튼을 크게, 핵심 숫자만 보여 드려요.</small></span><span class="kssw">${S.set.calm ? '켜짐' : '꺼짐'}</span></button>
  <div class="ksec">답 듣기</div>
  <div class="card">${row('목소리', '', voiceSel)}<div class="row"><span>속도 <b id="ratev">${S.set.rate.toFixed(2)}배</b></span><input type="range" id="rate" min="0.8" max="1.5" step="0.05" value="${S.set.rate}" aria-label="말하기 속도"></div><button class="btn g" style="width:100%;margin-top:6px" data-act="preview">미리 듣기</button></div>
  <div class="card">${row('글자로 물으면 소리 없이 답하기', '화면으로만 답하고, ‘소리로 듣기’를 누르면 읽어 줘요', tg(S.set.quietType !== false, 'opt', 'quietType'))}${NATIVE ? row('아이폰 무음 모드 따르기', (S.silent ? '지금 무음 모드예요 · ' : '') + '무음 모드면 키바도 소리 없이 글자로만 보여 줘요', tg(S.set.followSilent !== false, 'opt', 'followSilent')) : ''}</div>
  <div class="ksec">브리핑·알림</div>
  <div class="card klist">${link('alarm', '브리핑 시간', '다음 브리핑 · ' + esc(nextBrief()), 'data-go="air" data-ktab="alarm"')}</div>
  <div class="card"><div class="klbl" style="margin-bottom:4px">브리핑에 넣을 내용 <small style="font-weight:400;color:var(--k-mut)">· 브리핑 탭에서도 바꿀 수 있어요</small></div>${INFO.map(([k, n]) => row(n, '', tg(S.set.info[k], 'info', k))).join('')}</div>
  <div class="card kwlc"><div class="kwlh"><b>관심 종목</b><button class="kwladd${S.wlEdit ? ' on' : ''}" data-act="wledit" aria-label="${S.wlEdit ? '관심 종목 추가 끝내기' : '관심 종목 추가'}" aria-pressed="${!!S.wlEdit}">${ki('plus', 24)}</button></div>
    <div class="chips">${S.set.watchList.map(c => `<button data-wl="${esc(c)}" class="on" aria-label="${esc(wlName(c))} 관심 종목에서 빼기">${esc(wlName(c))} <i aria-hidden="true">×</i></button>`).join('') || '<span class="k">＋를 눌러 관심 종목을 추가해 주세요</span>'}</div>
    ${S.wlEdit ? `<div class="kwls"><input id="wlq" placeholder="종목 이름 검색 (예: 카카오뱅크)" autocomplete="off" enterkeyhint="search" aria-label="관심 종목 검색" value="${esc(S.wlQ || '')}">
      <div class="chips">${(S.wlRes && S.wlQ ? S.wlRes : WL.map(([code, name]) => ({ code, name }))).filter(x => !S.set.watchList.includes(x.code)).slice(0, 8).map(x => `<button data-wladd="${esc(x.code)}" data-wlname="${esc(x.name)}">＋ ${esc(x.name)}</button>`).join('') || `<span class="k">${S.wlQ ? (S.wlBusy ? '찾는 중이에요…' : '맞는 종목이 없어요') : ''}</span>`}</div>
      <div class="k" style="margin-top:6px">${S.set.watchList.length >= 10 ? '관심 종목은 10개까지 넣을 수 있어요.' : '누르면 추가돼요. 칩의 ×를 누르면 빠져요.'}</div></div>` : ''}</div>
  <div class="card klist">${link('bell', '중요 변화 알림', (S.set.alertOn ? '켜짐' : '꺼짐') + (S.set.workQuiet ? ' · 근무 중엔 진동만' : ''), 'data-go="air" data-ktab="alert"')}<div class="row kwork"><span class="k">근무 시간</span><span class="kwt"><input type="time" id="wf" value="${S.set.workFrom}" aria-label="근무 시작"> ~ <input type="time" id="wt" value="${S.set.workTo}" aria-label="근무 끝"></span></div></div>
  <div class="ksec">기기·기록</div>
  <div class="card klist">${link('watch', '워치·이어폰', 'Apple Watch에서 말하기, 이어폰으로 듣기', 'data-act="ssub" data-sub="device"')}</div>
  <details class="kmore"><summary><span class="kmorep">고급 ${ki('cd', 16)}</span><span class="kmorec">접기 ${ki('cd', 16)}</span></summary>
  ${API.on && API.src.order === 'mock' ? `<div class="card">${row('주문 비밀번호', S.pinDefault !== false ? '기본 비밀번호(0000) 사용 중' : '직접 정한 번호 사용 중', '<button class="btn g" data-act="pinchg" style="height:44px;font-size:14px">바꾸기</button>')}</div>` : ''}
  <div class="card">${row('키바가 되물으면 이어서 듣기', '끄면 질문 하나에 답하고 다시 “키바야”를 기다려요', tg(S.set.handsfree, 'opt', 'handsfree'))}
    ${hearOn && NATIVE && window.KIBA_APPV >= 5 ? row('말하는 중에도 잘 듣기', '키바 목소리를 마이크에서 빼요 · 소리가 조금 작아질 수 있어요', tg(!!S.set.aec, 'opt', 'aec')) : hearOn && API.src && API.src.stt === 'whisper' ? row('말하는 중에도 잘 듣기', '키바가 말하는 동안에도 “키바야”를 한 번 더 확인해요', tg(S.set.whisper !== false, 'act', 'whisper')) : ''}</div>
  ${vpCard()}
  <div class="card">${row('대화 기록', '이 기기에만 저장 · 최근 50개 · ' + PAST_DAYS + '일 뒤 자동 삭제', `<button class="btn g" data-act="${S.delAsk === 'all' ? 'delyes' : 'delall'}" style="height:44px;font-size:14px">${S.delAsk === 'all' ? '정말 삭제' : '전체 삭제'}</button>`)}</div>
  ${DIAG_TXT ? `<div class="card"><div class="k" style="margin-bottom:6px">최근 받아쓰기 원문 (호출어 빼기 전 · 이 기기에만)</div>${(S.rawLog || []).length ? S.rawLog.map(r => `<div style="font-size:14px;padding:3px 0">“${esc(r)}”</div>`).join('') : '<div class="k">아직 없어요</div>'}</div>` : ''}
  </details>
  ${adminCard()}
  ${S.note ? `<div class="kinfo" role="status">${ki('info', 15)}${esc(S.note)}</div>` : ''}
  </div>${S.pinS ? `<div class="kpinwrap">${pinSheet()}</div>` : ''}`;
}
function scrCall() {
  if (isEasy()) return scrCallEz();
  const k = S.ring, sl = SL[k];
  return sb() + `<div class="kcall"><span class="kbad">${ki('audio', 17)}KIBA 브리핑</span><h1>${esc(sl.label)}</h1><div class="sub">키바가 전화했어요</div>
  <img class="mas" src="kiba-bell.png" alt="키바" width="196" height="196">
  <div class="card note"><span class="klbl">오늘의 브리핑 · ${esc(sl.ctx)}</span><b>${API.on ? '밤사이 해외 증시와 보유 종목 변동을 알려드려요' : esc(oneLine(k) || '밤사이 해외 증시와 보유 종목 변동을 알려드려요')}</b></div>
  <div class="btns"><button class="cbk" data-act="decline"><span>${ki('alarm', 32)}</span><b>나중에</b><small>브리핑 탭에서 다시 듣기</small></button><button class="cbk go" data-act="accept"><span>${ki('callin', 32)}</span><b>받기</b><small>지금 브리핑 듣기</small></button></div></div>`;
}
function topPick() { const r = (S.rows || A.rank(snap(), opts(), S.delivered)).filter(x => x.held)[0]; return r ? r.s : null; }
// ---------- 자주 묻는 질문 학습: 물어본 질문을 이 기기에 세어 두고(2주마다 절반씩 잊음), 두 번 이상 물은 것을 추천 줄 맨 앞에 넣음
const FAV_SKIP = /^(resume|skip|pause|rate|mode|noresume|repeat|end|unknown|order|nostock|greet|help|name|cheer|none)$/;
let FAV = {}; try { FAV = JSON.parse(localStorage.getItem('kiba-fav') || '{}') || {}; } catch (e) { FAV = {}; }
const favKey = t => String(t).replace(/[\s?!.,~]+/g, '').toLowerCase();
function favLearn(text, intent) {
  if (!text || FAV_SKIP.test(intent || '') || text.length > 30) return;
  const k = favKey(text), now = Date.now(), f = FAV[k] || { t: text.trim().replace(/[.]+$/, ''), n: 0, at: now };
  const age = (now - f.at) / 864e5; f.n = f.n * Math.pow(0.5, age / 14) + 1; f.at = now; f.t = text.trim().replace(/[.]+$/, ''); if (!/[?？]$/.test(f.t)) f.t += '?';
  FAV[k] = f; const ks = Object.keys(FAV); if (ks.length > 40) { ks.sort((a, b) => FAV[a].n - FAV[b].n); delete FAV[ks[0]]; }
  try { localStorage.setItem('kiba-fav', JSON.stringify(FAV)); } catch (e) { } uiSave();
}
function quick() {
  const base = quickBase(), T = S.talk; if (T.pendingResume || T.playing) return base;
  const fav = favTop(3), seen = new Set(fav.map(favKey));
  S.favSet = new Set(fav); return fav.concat(base.filter(q => !seen.has(favKey(q))));
}
function favTop(n) { const now = Date.now(); return Object.values(FAV).map(f => ({ t: f.t, sc: f.n * Math.pow(0.5, (now - f.at) / 864e5 / 14) })).filter(x => x.sc >= 1.8).sort((a, b) => b.sc - a.sc).slice(0, n).map(x => x.t); }
function quickBase() {
  const T = S.talk;
  if (T.pendingResume) return ['응, 이어서', '건너뛰기', '아니, 됐어'];
  if (T.playing) return ['잠깐', '건너뛰기', '천천히 말해줘', '쉽게 말해줘'];
  if (T.slot === 'work') return ['하이닉스 왜 올랐어?', 'HBM이 뭐야?', '내 수익률은?', '쉽게 말해줘', '그만'];
  if (T.slot === 'night') return ['엔비디아 얼마야?', '카카오는 왜 떨어졌어?', '내일 일정은?', '그만'];
  if (T.slot === 'sat' || T.slot === 'sun') return ['다음 주 일정은?', 'FOMC가 뭐야?', '이번 주 수익률은?', '그만'];
  const tp = topPick(), tn = tp ? tp.name.replace('SK', '').replace('NAVER', '네이버') : '하이닉스', tc = tp ? A.chgAt(tp, snap()) : 1;
  // 추천 질문은 대명사('그건') 없이 종목 이름을 넣어서, 눌렀을 때 무엇을 묻는지 바로 보이게
  const ctx = T.last && T.last.ref ? A.findStock(T.last.ref) : null, cs = ctx && !ctx.us && ctx.s.qty ? ctx.s : tp, cn = cs ? cs.name.replace('SK', '').replace('NAVER', '네이버') : tn;
  return [tn + (tc >= 0 ? ' 왜 올랐어?' : ' 왜 떨어졌어?'), cn + ' 내 수익률은?', cn + ' 몇 주 갖고 있어?', '오늘 내 수익률 어때?', '제일 많이 오른 종목은?', '손해 보는 종목 있어?', '중요한 일정 뭐야?', cn + ' 주문 화면 열어줘', '그만'];
}
function stockCard() {
  const dup = S.talk && !S.talk.playing && !S.speaking && S.talk.me && S.talk.cap === S.talk.lastSay && !!((S.talk.view && S.talk.view.kind !== 'quote') || (!S.talk.view && sentList(S.talk.cap)));  // 답변 카드에 같은 값이 있으면 종목 줄은 빼고 버튼만
  if (S.talk && S.talk.view && S.talk.view.kind === 'pf' && dup) return '';
  // 서버가 답한 종목(view)이 있으면 그 종목으로: 화면이 따로 찾으면 '삼성SDS'를 '삼성전자'로 잘못 잡을 수 있음
  const sv = S.talk && !S.talk.playing && S.talk.view && S.talk.view.kind === 'quote' && S.talk.view.code ? S.talk.view : null;
  if (sv && sv.cur !== 'USD') {
    const ls = A.find(sv.code) || (/^\d[0-9A-Z]{5}$/.test(sv.code) && +sv.price > 0 ? A.addStock({ code: sv.code, name: sv.name, price: +sv.price, change_rate: +sv.chg || 0 }) : null);  // 보유·관심에 없는 국내 종목(키움증권 등)도 주문 버튼 (12/10)
    return `<div>${`<div class="kstock"><span class="lg">${esc(sv.name.replace(/^(SK|LG)/, '').slice(0, 2))}</span><span class="nm"><b>${esc(sv.name)}</b><span>${esc(sv.code)}${ls && ls.qty ? `<span class="nw">보유 ${ls.qty}주</span>` : ''}</span></span>${spark(sv.code, +sv.price)}<span class="px"><b>${owon(+sv.price)}</b><span class="${cls(+sv.chg)}">${sign(+sv.chg, v => v.toFixed(1) + '%')}</span></span></div>`}<div class="kbtns"><button class="kbtn w" data-act="chart" data-code="${esc(sv.code)}" aria-expanded="${S.chart && S.chart.code === sv.code ? 'true' : 'false'}">${ki('chart', 18)} ${S.chart && S.chart.code === sv.code ? '차트 닫기' : '차트 보기'}</button>${ls ? `<button class="kbtn" data-order="${esc(sv.code)}">주문하기 ${ki('ar', 18)}</button>` : ''}</div>${S.chart && S.chart.code === sv.code ? kchart(S.chart, +sv.price) : ''}</div>`;
  }
  let apiH = API.on && S.talk && !S.talk.playing && S.talk.me ? A.findStock(S.talk.me) : null;
  // 서버 연결 중엔 질문에 종목 이름(또는 별칭)이 그대로 들어 있을 때만 종목 줄을 보여 줌 ('삼성SDS' → '삼성전자' 같은 어림짐작 방지)
  if (apiH && !apiH.us) { const q = S.talk.me.replace(/\s/g, '').toLowerCase(), ns = [apiH.s.name].concat(apiH.s.al || []).map(x => String(x).replace(/\s/g, '').toLowerCase()); const raw = S.talk.me.toLowerCase(), SUF = /^\s*([a-z&]|전기|물산|생명|화재|중공업|바이오|에스|카드|증권|엔지니어링|씨앤티|웰스토리|메디슨|이앤에이|중|건설|화학|전자우|우)/;
    const hit = n => { if (n.length < 2 || !q.includes(n)) return false; if (n.length > 2) return true; const i = raw.indexOf(n); return i >= 0 && !SUF.test(raw.slice(i + n.length)); };  // '삼성'처럼 짧은 별칭은 뒤에 삼성SDS·삼성물산 같은 이름이 이어지면 아님
    if (!ns.some(hit)) apiH = null; }
  if (API.on && (!apiH || apiH.us)) return '';
  const T = S.talk, g = T.playing ? T.segs[T.i] : null;
  let st = g && g.ref ? A.find(g.ref) : null;
  if (!st && !T.playing && T.last && T.last.ref) { const h = A.findStock(T.last.ref); st = h && !h.us ? h.s : null; }
  if (!st && apiH) st = apiH.s;
  if (!st) return '';
  const sn = snap(), qv = T.view && T.view.kind === 'quote' && !T.playing && T.view.name === st.name && T.view.price > 0 ? T.view : null, px = qv ? +qv.price : A.priceAt(st, sn), c = qv ? +qv.chg : A.chgAt(st, sn),  /* 답 문장과 같은 시세를 쓴다 */ n = API.on ? null : A.newsFor(st.code, sn).sort((a, b) => b.imp - a.imp)[0];  // 서버 연결 시 가상 뉴스·수급 문구는 숨김
  return `<div>${dup ? '' : `<div class="kstock"><span class="lg">${esc(st.name.replace(/^(SK|LG)/, '').slice(0, 2))}</span><span class="nm"><b>${esc(st.name)}</b><span>${st.code}${st.qty ? `<span class="nw">보유 ${st.qty}주</span>` : ' · 관심 종목'}</span></span>${spark(st.code, px)}<span class="px"><b>${owon(px)}</b><span class="${cls(c)}">${sign(c, v => v.toFixed(1) + '%')}</span></span></div>${n ? `<div class="k" style="font-size:13px;margin:8px 4px 0">${esc(n.kind)} · ${esc(n.title)}</div>` : ''}`}<div class="kbtns"><button class="kbtn w" data-act="chart" data-code="${st.code}" aria-expanded="${S.chart && S.chart.code === st.code ? 'true' : 'false'}">${ki('chart', 18)} ${S.chart && S.chart.code === st.code ? '차트 닫기' : '차트 보기'}</button><button class="kbtn" data-order="${st.code}">주문하기 ${ki('ar', 18)}</button></div>${S.chart && S.chart.code === st.code ? kchart(S.chart, px) : ''}</div>`;
}
/* [차트 보기]: 최근 20거래일 종가 선 그래프. 누를 때만 받아 오고 서버가 10분 캐시 (실시간 갱신 없음) */
/* 종목 줄의 작은 선 (시안 9): 서버 차트(10분 캐시)를 한 번만 받아 그린다. 자료가 없으면 그리지 않는다 */
const SPK = {};
function spark(code, now) {
  const c = SPK[code];
  if (!c && API.on) {
    SPK[code] = { busy: true };
    apiFetch('/v1/chart/' + code, {}).then(r => r.ok ? r.json() : null).then(d => { SPK[code] = { closes: d && d.closes || [] }; renderPhone(); }).catch(() => { SPK[code] = { closes: [] }; });
    return '';
  }
  const v = (c && c.closes || []).filter(x => x > 0).slice(-20);
  if (now > 0 && v.length) v.push(now);
  if (v.length < 3) return '';
  const W = 44, H = 22, lo = Math.min(...v), hi = Math.max(...v), r = hi - lo || 1, up = v[v.length - 1] >= v[0];
  const pts = v.map((x, i) => `${(i * W / (v.length - 1)).toFixed(1)},${(H - 3 - (x - lo) / r * (H - 6)).toFixed(1)}`).join(' ');
  return `<svg class="kspk" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="${up ? '#e5342d' : '#2f6fe4'}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"/></svg>`;
}
function kchart(C, now) {
  if (C.busy) return '<div class="kchart kwait">차트 불러오는 중…</div>';
  if (!S.set.easy && S.mode !== 'easy' && (C.ohlc || []).length >= 10) return kcandle(C, now);
  const v = (C.closes || []).filter(x => x > 0);
  if (now > 0 && v.length) v.push(now);
  if (v.length < 2) return `<div class="kchart kwait">${esc(C.err || '차트 자료가 없어요')}</div>`;
  // 영웅문 미니 차트처럼: 선 + 옅은 면, 시작 가격 점선, 최고·최저 표시, 지금 가격 점. 글자는 SVG 밖(HTML)에 둬서 늘어나지 않게
  const W = 300, H = 96, P = 8, lo = Math.min(...v), hi = Math.max(...v), r = hi - lo || 1, n = v.length;
  const X = i => i * W / (n - 1), Y = x => H - P - (x - lo) / r * (H - 2 * P);
  const pts = v.map((x, i) => `${X(i).toFixed(1)},${Y(x).toFixed(1)}`).join(' ');
  const up = v[n - 1] >= v[0], ch = (v[n - 1] / v[0] - 1) * 100, col = up ? '#e5342d' : '#2f6fe4', gid = 'kg' + (up ? 'u' : 'd');
  const ih = v.indexOf(hi), il = v.indexOf(lo), pct = (i, x) => `left:${(X(i) / W * 100).toFixed(1)}%;top:${(Y(x) / H * 100).toFixed(1)}%`;
  const tag = (i, x, t, cls) => `<span class="kcm ${cls}${i > n * 0.7 ? ' r' : i < n * 0.3 ? ' l' : ''}" style="${pct(i, x)}">${t} ${owon(x)}</span>`;
  return `<div class="kchart">
  <div class="kchh"><span>최근 ${n - 1}거래일</span><b class="${up ? 'up' : 'dn'}">${ch >= 0 ? '+' : '−'}${Math.abs(ch).toFixed(2)}%</b></div>
  <div class="kchw"><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="최근 ${n}거래일 종가 그래프, 기간 등락 ${ch.toFixed(1)}%, 최고 ${owon(hi)}원, 최저 ${owon(lo)}원">
    <defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${col}" stop-opacity=".16"/><stop offset="1" stop-color="${col}" stop-opacity="0"/></linearGradient></defs>
    <line x1="0" x2="${W}" y1="${Y(v[0]).toFixed(1)}" y2="${Y(v[0]).toFixed(1)}" stroke="#b9bec7" stroke-width="1" stroke-dasharray="3 3" vector-effect="non-scaling-stroke"/>
    <polygon points="0,${H} ${pts} ${W},${H}" fill="url(#${gid})"/>
    <polyline points="${pts}" fill="none" stroke="${col}" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round" stroke-linecap="round"/>
  </svg>${ih < n - 2 ? tag(ih, hi, '최고', 'hi') : ''}${il < n - 2 ? tag(il, lo, '최저', 'lo') : ''}<i class="kcdot" style="${pct(n - 1, v[n - 1])};background:${col}"></i></div>
  <div class="kchl"><span>${n - 1}거래일 전</span><span>지금 <b>${owon(v[n - 1])}</b></span></div></div>`;
}
// 영웅문 일봉 차트처럼(과하지 않게): 캔들(오름 빨강·내림 파랑), 5·20일 이동평균, 오른쪽 가격 눈금, 현재가 박스, 최고·최저, 평단 점선, 아래 거래량
function kcandle(C, now) {
  const R = C.ohlc.map(r => r.slice()), n = R.length, last = R[n - 1], p = C.p || 'd', U = { d: '일', w: '주', m: '개월' }[p] || '일';
  C._R = R;
  if (now > 0 && p === 'd') { last[4] = now; last[2] = Math.max(last[2], now); last[3] = Math.min(last[3], now); }
  const W = 300, H = 150, VH = 32, P = 10, hi = Math.max(...R.map(r => r[2])), lo = Math.min(...R.map(r => r[3]));
  const avg = C.avg > 0 && C.avg > lo - (hi - lo) * 0.3 && C.avg < hi + (hi - lo) * 0.3 ? C.avg : 0;
  const top = Math.max(hi, avg || hi), bot = Math.min(lo, avg || lo), rg = top - bot || 1;
  const Y = p => P + (top - p) / rg * (H - 2 * P), bw = W / n, X = i => i * bw + bw / 2, vmax = Math.max(1, ...R.map(r => r[5]));
  const ma = k => R.map((r, i) => i + 1 >= k ? R.slice(i + 1 - k, i + 1).reduce((a, x) => a + x[4], 0) / k : null);
  const line = (arr, col) => { const pts = arr.map((v, i) => v == null ? null : `${X(i).toFixed(1)},${Y(v).toFixed(1)}`).filter(Boolean).join(' '); return pts ? `<polyline points="${pts}" fill="none" stroke="${col}" stroke-width="1" vector-effect="non-scaling-stroke"/>` : ''; };
  const UP = '#e5342d', DN = '#2f6fe4';
  const candles = R.map((r, i) => { const [, o, h, l, c] = r, up = c >= o, col = up ? UP : DN, y1 = Y(Math.max(o, c)), y2 = Y(Math.min(o, c));
    return `<line x1="${X(i).toFixed(1)}" x2="${X(i).toFixed(1)}" y1="${Y(h).toFixed(1)}" y2="${Y(l).toFixed(1)}" stroke="${col}" stroke-width="1" vector-effect="non-scaling-stroke"/><rect x="${(X(i) - bw * 0.32).toFixed(1)}" y="${y1.toFixed(1)}" width="${(bw * 0.64).toFixed(2)}" height="${Math.max(0.8, y2 - y1).toFixed(1)}" fill="${col}"/>`; }).join('');
  const vols = R.map((r, i) => { const hgt = r[5] / vmax * (VH - 4); return `<rect x="${(X(i) - bw * 0.32).toFixed(1)}" y="${(VH - hgt).toFixed(1)}" width="${(bw * 0.64).toFixed(2)}" height="${hgt.toFixed(1)}" fill="${r[4] >= r[1] ? UP : DN}" opacity=".45"/>`; }).join('');
  const ih = R.findIndex(r => r[2] === hi), il = R.findIndex(r => r[3] === lo), pc = (x, y) => `left:${(x / W * 100).toFixed(1)}%;top:${(y / H * 100).toFixed(1)}%`;
  const mark = (i, p, t, cls) => `<span class="kcm ${cls}${i > n * 0.7 ? ' r' : i < n * 0.25 ? ' l' : ''}" style="${pc(X(i), Y(p))}">${t} ${owon(p)}</span>`;
  const ticks = [top, (top + bot) / 2, bot].map(p => `<span class="kcy" style="top:${(Y(p) / H * 100).toFixed(1)}%">${owon(Math.round(p))}</span>`).join('');
  const first = R[0][4], ch = (last[4] / first - 1) * 100, upAll = last[4] >= (R[n - 2] ? R[n - 2][4] : first);
  const d0 = String(R[0][0] || ''), d1 = String(last[0] || ''), md = d => d.length === 8 ? `${+d.slice(4, 6)}.${+d.slice(6)}` : '';
  // 한 줄 해설: 숫자로 확인되는 사실만 (20${U} 평균선 위/아래, 최근 5${U} 거래량 배율). 사라·팔라는 말 없음
  const m20 = ma(20)[n - 1], v5 = R.slice(-5).reduce((a, r) => a + r[5], 0) / Math.min(5, n), v20 = R.slice(-20).reduce((a, r) => a + r[5], 0) / Math.min(20, n);
  const note = [m20 ? `${U === '개월' ? '20개월' : '20' + U} 평균선보다 ${Math.abs((last[4] / m20 - 1) * 100).toFixed(1)}% ${last[4] >= m20 ? '위' : '아래'}에 있어요` : '', v20 > 0 ? `최근 5${U === '개월' ? '개월' : U} 거래량은 20${U === '개월' ? '개월' : U} 평균의 ${(v5 / v20).toFixed(1)}배예요` : ''].filter(Boolean).join('. ');
  return `<div class="kchart kcnd${C.loading ? ' busy' : ''}">
  <div class="kcpr" role="group" aria-label="차트 기간">${[['d', '일'], ['w', '주'], ['m', '월']].map(([k, t]) => `<button data-act="chartp" data-k="${k}" aria-pressed="${p === k}" class="${p === k ? 'on' : ''}">${t}</button>`).join('')}</div>
  <div class="kchh"><span><i style="background:#f08a24"></i>${p === 'd' ? 'MA5' : '5' + (p === 'w' ? '주' : '월')} <i style="background:#22a05a"></i>${p === 'd' ? 'MA20' : '20' + (p === 'w' ? '주' : '월')}${avg ? ' <i class="dash"></i>평단' : ''}</span><b class="${ch >= 0 ? 'up' : 'dn'}">${n}${U} ${ch >= 0 ? '+' : '−'}${Math.abs(ch).toFixed(2)}%</b></div>
  <div class="kcbox"><div class="kchw" tabindex="0" aria-label="차트를 누르고 끌거나 좌우 화살표로 봉마다 시가·고가·저가·종가·거래량 보기"><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="최근 ${n}거래일 일봉, 기간 등락 ${ch.toFixed(1)}%, 최고 ${owon(hi)}원, 최저 ${owon(lo)}원${avg ? ', 평균 단가 ' + owon(avg) + '원' : ''}">
    ${[0.25, 0.5, 0.75].map(f => `<line x1="0" x2="${W}" y1="${(H * f).toFixed(1)}" y2="${(H * f).toFixed(1)}" stroke="#eceef2" stroke-width="1" vector-effect="non-scaling-stroke"/>`).join('')}
    ${avg ? `<line x1="0" x2="${W}" y1="${Y(avg).toFixed(1)}" y2="${Y(avg).toFixed(1)}" stroke="#8b8f98" stroke-width="1" stroke-dasharray="4 3" vector-effect="non-scaling-stroke"/>` : ''}
    ${candles}${line(ma(5), '#f08a24')}${line(ma(20), '#22a05a')}
  </svg>${mark(ih, hi, '최고', 'hi')}${mark(il, lo, '최저', 'lo')}${avg ? `<span class="kcavg" style="top:${(Y(avg) / H * 100).toFixed(1)}%">평단 ${owon(Math.round(avg))}</span>` : ''}</div>
  <div class="kcax">${ticks}<span class="kcnow ${upAll ? 'up' : 'dn'}" style="top:${(Y(last[4]) / H * 100).toFixed(1)}%">${owon(last[4])}</span></div>
  <svg class="kcvol" viewBox="0 0 ${W} ${VH}" preserveAspectRatio="none" aria-hidden="true">${vols}</svg><span class="kcvl">거래량</span></div>
  <div class="kchl" style="margin-right:56px"><span>${md(d0)}</span><span>${md(d1)}</span></div>
  ${note ? `<p class="kcnote">${ki('info', 14)}${esc(note)}.</p>` : ''}</div>`;
}
function chartToggle(code) {
  if (S.chart && S.chart.code === code) { S.chart = null; renderPhone(); return; }
  chartLoad(code, 'd');
}
function chartLoad(code, p) {
  if (!API.on) { S.chart = { code, p, closes: [], err: '서버에 연결하면 차트를 보여드려요' }; renderPhone(); return; }
  const old = S.chart && S.chart.code === code ? S.chart : null;
  const C = S.chart = { code, p, busy: !old, closes: old ? old.closes : [], ohlc: old ? old.ohlc : null, avg: old ? old.avg : null, loading: !!old };
  renderPhone();
  apiFetch('/v1/chart/' + code + '?p=' + p, {}).then(r => r.ok ? r.json() : null).then(d => {
    if (S.chart !== C) return;
    C.busy = C.loading = false; C.closes = d ? d.closes : []; C.ohlc = d && d.ohlc || []; C.avg = d && d.avg; if (!d) C.err = '차트를 가져오지 못했어요';
    renderPhone();
    if (!old) setTimeout(() => { const el = document.querySelector('#scr .kchart'); if (el) el.scrollIntoView({ block: 'center', behavior: 'smooth' }); }, 60);  // 아래 고정줄에 가리지 않게
  }).catch(() => { if (S.chart === C) { C.busy = C.loading = false; C.err = '차트를 가져오지 못했어요'; renderPhone(); } });
}
// 차트를 누르고 끌면 그 봉의 시가·고가·저가·종가·거래량 (키보드: 차트에 초점을 두고 ←→)
function kcHover(i) {
  const C = S.chart, R = C && C._R, box = document.querySelector('#scr .kcnd .kchw'); if (!R || !box) return;
  i = Math.max(0, Math.min(R.length - 1, i)); C.hv = i;
  const r = R[i], d = String(r[0] || ''), x = (i + 0.5) / R.length * 100, prev = i > 0 ? R[i - 1][4] : r[1], ch = (r[4] / prev - 1) * 100;
  let ln = box.querySelector('.kcx'), tip = box.querySelector('.kctip');
  if (!ln) { ln = document.createElement('i'); ln.className = 'kcx'; box.appendChild(ln); tip = document.createElement('div'); tip.className = 'kctip'; tip.setAttribute('role', 'status'); box.appendChild(tip); }
  ln.style.left = x + '%'; tip.className = 'kctip' + (x > 55 ? ' l' : '');
  tip.style.left = x + '%';
  tip.innerHTML = `<b>${d.length === 8 ? `${d.slice(0, 4)}.${d.slice(4, 6)}.${d.slice(6)}` : ''}</b><span>시가 ${owon(r[1])}</span><span>고가 ${owon(r[2])}</span><span>저가 ${owon(r[3])}</span><span>종가 <em class="${ch >= 0 ? 'up' : 'dn'}">${owon(r[4])} (${ch >= 0 ? '+' : '−'}${Math.abs(ch).toFixed(2)}%)</em></span><span>거래량 ${Math.round(r[5]).toLocaleString('ko-KR')}</span>`;
  clearTimeout(kcHover.t); kcHover.t = setTimeout(kcLeave, 4000);
}
function kcLeave() { const b = document.querySelector('#scr .kcnd .kchw'); if (b) b.querySelectorAll('.kcx,.kctip').forEach(e => e.remove()); if (S.chart) S.chart.hv = null; }
function kcAt(e) { const box = e.target.closest && e.target.closest('.kcnd .kchw'); if (!box || !S.chart || !S.chart._R) return; const rc = box.getBoundingClientRect(); kcHover(Math.floor((e.clientX - rc.left) / rc.width * S.chart._R.length)); }
document.addEventListener('pointerdown', e => { if (e.target.closest && e.target.closest('.kcnd .kchw')) { S.kcDrag = true; kcAt(e); } }, true);
document.addEventListener('pointermove', e => { if (S.kcDrag) { kcAt(e); e.preventDefault(); } }, { passive: false });
document.addEventListener('pointerup', () => { S.kcDrag = false; });
document.addEventListener('keydown', e => { if (!(e.target.closest && e.target.closest('.kcnd .kchw')) || !S.chart || !S.chart._R) return; if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); kcHover((S.chart.hv == null ? S.chart._R.length : S.chart.hv) + (e.key === 'ArrowLeft' ? -1 : 1)); } else if (e.key === 'Escape') kcLeave(); });
/* 키바가 말하는 동안 '키바야'를 듣고 있는지: 초록 점 = 듣는 중, 회색 = 마이크가 잠깐 꺼짐 (화면을 누르면 끊을 수 있음) */
// ---------- 화면용 답변 카드: 말로 들은 문장은 그대로 두고, 다시 볼 때 숫자를 한눈에 (서버 /v1/chat의 view, 없으면 문장을 항목으로 나눔)
const wonN = n => Math.round(n).toLocaleString('ko-KR').replace('-', '−');  // 빼기 기호는 홈과 같은 '−'
const sgn = n => n > 0 ? 'up' : n < 0 ? 'dn' : '';
const pctS = n => (n > 0 ? '+' : n < 0 ? '−' : '') + Math.abs(Math.round(n * 100) / 100).toFixed(2) + '%';
function viewCard(v, at) {
  if (!v) return '';
  const when = at ? `<span class="kvat">${esc(at)} 기준</span>` : '';
  if (v.kind === 'quote') {
    const usd = v.cur === 'USD', pr = usd ? '$' + (+v.price).toFixed(2) : wonN(v.price) + '원';
    return `<div class="kv"><div class="kvh"><b>${esc(v.name)}</b>${when}</div>
    <div class="kvp"><span>${pr}</span><em class="kvc ${sgn(v.chg)}">${v.chg > 0 ? '▲' : v.chg < 0 ? '▼' : ''} ${pctS(v.chg)}</em></div>
    ${v.qty ? `<div class="kvg"><span><small>보유</small>${wonN(v.qty)}주</span><span><small>평균 단가</small>${wonN(v.avg)}원</span><span><small>내 손익</small><b class="${sgn(v.pnl)}">${v.pnl > 0 ? '+' : ''}${wonN(v.pnl)}원</b></span></div>` : ''}</div>`;
  }
  if (v.kind === 'pf') {  // 영웅문 잔고처럼: 총 평가금액 → 오늘·총 손익 두 칸 → 종목별 수익률과 손익 금액
    const wS = n => (n > 0 ? '+' : n < 0 ? '−' : '') + wonN(Math.abs(n)) + '원';
    const tile = (lab, won, pc) => `<div class="kvt2"><small>${lab}</small><b class="${sgn(won)}">${wS(won)}</b><em class="${sgn(pc)}">${pctS(pc)}</em></div>`;
    return `<div class="kv kvpf"><div class="kvh"><b>내 계좌</b>${when}</div>
    <div class="kvtot"><small>총 평가금액</small><span>${wonN(v.total)}<small>원</small></span></div>
    <div class="kvtiles">${v.day != null ? tile(dayW() + ' 변동', v.day, v.dp) : ''}${tile('총 손익', v.pnl, v.pr)}</div>
    <div class="kvlh"><span>종목</span><span>손익 · 수익률</span></div>
    <div class="kvl2">${v.rows.map(r => (r.pnl == null && r.value && isFinite(r.pr) ? Object.assign(r, { pnl: Math.round(r.value - r.value / (1 + r.pr / 100)) }) : r)).map(r => `<div class="kvr"><span class="n"><b>${esc(r.name)}</b>${r.value ? `<small>${wonN(r.value)}원${r.chg != null ? ` · ${dayW()} <i class="${sgn(r.chg)}">${pctS(r.chg)}</i>` : ''}</small>` : ''}</span><span class="p">${r.pnl != null ? `<b class="${sgn(r.pnl)}">${wS(r.pnl)}</b><small class="${sgn(r.pr)}">${pctS(r.pr)}</small>` : `<b class="${sgn(r.pr)}">${pctS(r.pr)}</b>`}</span></div>`).join('')}</div></div>`;
  }
  return '';
}
// view가 없는 긴 답(왜 움직였나·소식 등): 첫 문장은 제목처럼, 나머지는 항목으로
function sentList(t) {
  const xs = String(t || '').split(/(?<=[.?!])\s+/).map(x => x.trim()).filter(Boolean);
  if (xs.length < 3) return '';
  return `<div class="kv"><div class="kvt">${emNum(xs[0])}</div><ul class="kvb">${xs.slice(1).map(x => `<li>${emNum(x)}</li>`).join('')}</ul></div>`;
}
const kvgQ = v => v && v.qty ? `<div class="kvg"><span><small>보유</small>${wonN(v.qty)}주</span><span><small>평균 단가</small>${wonN(v.avg)}원</span><span><small>내 손익</small><b class="${sgn(v.pnl)}">${v.pnl > 0 ? '+' : ''}${wonN(v.pnl)}원</b></span></div>` : '';
function ansBlock(text, v, at) {
  // 시안 9: 시세 답은 들은 문장을 먼저 크게, 숫자 줄은 아래 종목 줄(stockCard)이 맡는다
  if (v && v.kind === 'quote') return `<div class="cap" aria-live="polite">${emNum(text)}</div>${kvgQ(v)}`;
  const card = viewCard(v, at) || sentList(text);
  return card ? card + `<details class="kfull"><summary>전체 문장 보기</summary><div>${emNum(text)}</div></details>` : '';
}
function scrTalk() {
  if (isEasy()) return scrTalkEz();
  const T = S.talk, hear = S.listening || S.awake, brief = T.playing && T.segs.length;
  const think = (/^생각하는 중/.test(T.cap || '') || HOLD_LINES.includes(T.cap)) && !S.speaking;
  if (T.prep && T.cap !== '브리핑을 준비하고 있어요…') T.prep = false;
  // 상태는 색 파동 하나로: 회색 대기 · 파랑 듣는 중 · 보라 생각하는 중 · 초록 답하는 중 (상단 표시와 같은 모양)
  const vst = hear ? 'hear' : think || T.prep ? 'think' : S.speaking ? 'talk' : 'idle', vo = `<span class="kvo s-${vst}" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>`;
  const stat = vo + (think || T.prep ? (T.prep ? '준비하는 중' : '생각하는 중') : hear ? '듣는 중' : brief ? `${esc(T.title)} <em>${T.i + 1}/${T.segs.length}</em>` : S.speaking ? '답하는 중' : S.wakeOn || S.contOn ? '“키바야” 기다리는 중' : '기다리는 중');
  const st = S.awake ? '말씀하세요' : S.wakeOn && !S.speaking ? '“키바야”라고 부르면 들어요' : S.listening ? '듣고 있어요' : S.speaking ? '키바가 말하는 중 · 멈추려면 정지' : T.pendingResume ? '대답을 기다려요' : S.contOn ? '“키바야”라고 부르면 바로 들어요' : '아래 버튼을 눌러 말하세요';
  const fol = hear && S.follow && !S.interim;  // 답 뒤 이어 묻기 대기 중: 방금 답 카드를 그대로 보여 줌
  const asked = T.me && (!hear || fol) && !brief;
  const act = hear ? `<button class="kact on" data-act="mic"><span class="kchip s">${ki('mic', 20)}</span><span class="txt"><b>말하기 끝</b><small>탭하면 바로 답해요</small></span>${ki('cr')}</button>`
    : brief ? `<button class="kact${S.speaking ? ' kfill' : ''}" data-say="건너뛰기"${fillAttr()}><span class="kchip s">${ki('skip', 20)}</span><span class="txt"><b>다음 소식</b><small>${T.i + 2 <= T.segs.length ? (T.i + 2) + '번째 소식 듣기' : '브리핑 마치기'}</small></span>${ki('cr')}</button>`
    : S.speaking ? `<button class="kact kfill" data-act="mic"${fillAttr()}><span class="kchip s">${ki('skip', 20)}</span><span class="txt"><b>답변 건너뛰기</b><small>다음 질문으로</small></span>${ki('cr')}</button>`
    : `<button class="kact" data-act="mic"><span class="kchip s">${ki('mic', 20)}</span><span class="txt"><b>말하기</b><small>탭하고 물어보세요</small></span>${ki('cr')}</button>`;
  return sb() + `<div class="body ktalk${hear && !think ? ' hearing' : ''}">
  <div class="ktop"><button class="kib k42" data-act="kfold" aria-label="접기">${ki('cd', 22)}</button><span class="kstat" aria-live="polite">${stat}</span><button class="kib k42" data-act="kend" aria-label="대화 끝내기">${ki('x', 20)}</button></div>
  ${T.segs.length ? `<div class="kprog" aria-label="브리핑 ${T.segs.length}개 중 ${Math.min(T.i + 1, T.segs.length)}번째">${T.segs.map((g, i) => `<i class="${i === T.i && T.playing ? 'on' : i < T.i || (T.resumeAt != null && i < T.resumeAt) ? 'done' : ''}" title="${esc(g.k)}"></i>`).join('')}</div>` : ''}
  ${asked ? `<div class="kq"><img src="kiba-say.png" alt="키바" width="98" height="89" class="${S.speaking ? 'bob' : ''}"><div><small>내 질문</small>${esc(T.me)}</div></div>` : `<div class="kmas${T.segs.length ? ' s' : ''}"><img src="${brief || S.speaking ? 'kiba-say.png' : 'kiba-wave2.png'}" alt="키바" width="176" height="176" class="${S.speaking ? 'bob' : ''}"></div>`}
  <div class="card kcap">
    <div class="klbl khrow"><span>키바${brief && T.segs[T.i] ? ' · ' + esc(T.segs[T.i].k) : T.at && !hear ? ' · ' + esc(T.at) + ' 기준' : ''}</span><span class="khbtns"><button class="kkbd2" data-act="kbd" aria-label="글로 쓰기" aria-pressed="${document.documentElement.classList.contains('kbd')}">${ki('kb', 16)}<span class="t"> 글로 쓰기</span></button></span></div>
    ${brief && T.segs[T.i] ? briefChips(T.segs[T.i].t) : ''}
    ${(() => { const blk = (!hear || fol) && !think && !brief && T.me && T.cap === T.lastSay ? ansBlock(T.cap, T.view, null) : ''; return blk || `<div class="cap" aria-live="polite">${emNum(T.cap)}</div>`; })()}
    ${(() => { const x = S.speaking && !brief && T.lastSay && T.cap === T.lastSay ? `<button class="kkbd2 ksayit kfill on" data-act="ansstop"${fillAttr()}>${ki('pause', 16)} 정지</button>` : T.lastSay && !hear && !brief && !think && !S.speaking ? `<button class="kkbd2 ksayit" data-act="sayit">${ki('play', 16)} ${S.typedQuiet && S.set.quietType !== false ? '소리로 듣기' : '다시 듣기'}</button>` : ''; return x ? `<div class="ksayrow">${x}</div>` : ''; })()}
    ${asked ? stockCard() : ''}
    ${hear && !think && !fol ? `<hr><div class="klbl r">나 · 실시간 자막</div><div class="hear" aria-live="polite"><div class="me live">${S.interim ? liveCap(S.interim) : '<span class="ph">말씀하세요</span>'}<i class="caret"></i></div></div>` : ''}
    ${noisy() && (S.listening || S.awake || S.wakeOn) ? '<div class="k" style="color:#c27a00;font-size:13px">주변이 시끄러워요 · 휴대폰을 입 가까이 대고 말해 주세요</div>' : ''}
  </div>
  ${asked ? '' : stockCard()}
  ${true ? '' : `<div class="qk">${quick().slice(0, 3).map(q => `<button data-say="${esc(q)}"${S.favSet && S.favSet.has(q) ? ' class="fav" title="자주 묻는 질문"' : ''}>${S.favSet && S.favSet.has(q) ? '<i aria-hidden="true">★</i> ' : ''}${esc(q)}</button>`).join('')}</div>`}
  <details hidden><summary class="k" style="cursor:pointer">대화 기록 ${T.log.length}개</summary><div class="log" style="margin-top:8px">${T.log.map((m, i) => m.u != null ? `<div class="u">${esc(m.u)}${m.fx ? `<span style="display:block;font-size:12px;opacity:.75">알아들은 말: ${esc(m.fx)}</span>` : ''}</div>` : `<button class="a" data-relog="${i}" style="border:0;text-align:left;font:inherit" title="다시 듣기">${esc(m.a)} <span style="font-size:12px">▶ 다시 듣기</span></button>`).join('')}</div></details>
  <div class="kfsp" aria-hidden="true"></div><div class="kfoot">
  ${hear && S.contOn === 'sr' && !S.contLive && (S.contFails || 0) >= 2 ? `<button class="kbtn" style="width:100%;height:56px;font-size:18px">${ki('mic', 20)} 탭해서 계속 말하기</button>` : ''}
  ${S.note ? `<div class="kinfo" role="status" style="color:var(--k-hi)">${ki('info', 15)}${esc(S.note)}</div>` : ''}
  ${S.speaking || hear ? '' : `<div class="ktime">${st}</div>`}
  <div class="kbar">${act}<button class="kstop" data-act="kstop"><i></i>정지</button></div>
  </div>
  </div>`;
}
// 답변의 숫자·등락은 분홍으로 강조, 실시간 자막의 종목 이름은 분홍 칩으로 (피그마 8·9)
const EMN = /([+\-−]?\d[\d,.]*(?:\s?[만억](?:\s?\d[\d,]*\s?[천만])?(?=\s?원))?\s?(?:원|%|퍼센트|달러|주|배|만 원|억 원)?(?:\s?(?:올랐어요|내렸어요|떨어졌어요|상승했어요|하락했어요))?)/;
// 수익·오름은 빨강, 손실·내림은 파랑 (앱 다른 화면과 같은 규칙). 방향을 알 수 없는 숫자(가격 등)는 분홍 강조
const UPW = /^(\s?(올랐|오른|오르|늘었|늘어|이익|수익|상승|플러스))/, DNW = /^(\s?(내렸|내린|내려|줄었|줄어|손실|하락|떨어|마이너스))/;
function numDir(p, before, after) {
  if (/^\+/.test(p) || /(올랐|상승)/.test(p)) return ' up';
  if (/^[-−]/.test(p) || /(내렸|떨어졌|하락)/.test(p)) return ' dn';
  if (UPW.test(after)) return ' up';
  if (DNW.test(after)) return ' dn';
  const b = before.slice(-10);
  if (/손실|손해|하락|마이너스/.test(b)) return ' dn';
  if (/수익은|이익은|수익률은|상승|플러스|수익이/.test(b)) return ' up';
  return '';
}
// 브리핑 듣는 화면 숫자 칸 (피그마 10): 지금 소식 문장에서 이름·등락률(또는 만 원 변화)을 최대 3개 뽑는다
function briefChips(t) {
  const out = [], seen = new Set();
  const GEN = /^(지수|증시|업종|선물|지수는)$/;
  for (const sen of String(t || '').split(/(?<=[^\d])[.!?]\s*|,\s*(?=그리고|또)/)) {
    const re = /([+\-−]?\d+(?:\.\d+)?)\s?(%|퍼센트)\s?(?:정도\s?)?(상승|하락|올랐|올라|오른|떨어|내렸|내린)/g;
    let m, from = 0;
    while ((m = re.exec(sen)) && out.length < 3) {
      const head = sen.slice(from, m.index); from = re.lastIndex;
      const subs = [...head.matchAll(/(?:^|\s)([가-힣A-Za-z&][가-힣A-Za-z0-9&]*(?:\s\d+)?)(?:은|는|이|가)(?=\s|,)/g)];
      if (!subs.length) continue;
      const last = subs[subs.length - 1];
      let name = last[1];
      if (GEN.test(name)) { const pre = head.slice(0, last.index).trim().split(/\s+/).pop(); if (pre && /^[가-힣A-Za-z&]+$/.test(pre)) name = pre + ' ' + name; }
      if (/^(오늘|어제|지금|간밤|밤사이|이번|과거)/.test(name) || seen.has(name)) continue;
      const dn = /^[-−]/.test(m[1]) || /하락|떨어|내렸|내린/.test(m[3]);
      seen.add(name);
      out.push(`<span class="kbc${dn ? ' dn' : ' up'}"><small>${esc(name)}</small><b>${dn ? '−' : '+'}${esc(m[1].replace(/^[+\-−]/, ''))}%</b></span>`);
    }
  }
  return out.length ? `<div class="kbcs">${out.join('')}</div>` : '';
}
const IDXN = /(S&P|코스피|코스닥|KOSPI|KOSDAQ|니케이|항셍)\s?$/;
const emNum = t => { const a = String(t || '').split(EMN); return a.map((p, i) => i % 2 && !(IDXN.test(a[i - 1] || '') && /^\d+$/.test(p)) && !(/^\d+$/.test(p) && /^\s?(거래일|일|번|개월|년|월|시|분|명|건|위|등|차)/.test(a[i + 1] || '')) ? '<em class="kn' + numDir(p, a[i - 1] || '', a[i + 1] || '') + '">' + esc(p) + '</em>' : esc(p)).join(''); };
/* 실시간 자막: 마지막 단어 강조 + 종목명 표시. HTML을 만든 뒤 정규식을 다시 걸면 태그 속성이 깨져 보여서, 글자 단계에서 나눈다 */
function liveCap(t) {
  const m = String(t).match(/^([\s\S]*?)(\S+)\s*$/);
  if (!m) return emStock(esc(t));
  const plain = esc(m[1] + m[2]), h = emStock(plain);
  return h !== plain ? h : esc(m[1]) + '<span class="nw">' + esc(m[2]) + '</span>';
}
function emStock(h) { const n = (A.HOLD.concat(A.WATCH || [])).map(x => x.name).filter(Boolean).sort((a, b) => b.length - a.length); for (const w of n) { const e = esc(w); if (h.includes(e)) return h.replace(e, '<mark class="ks">' + e + '</mark>'); } return h; }
function ktime() { const T = S.talk, s = T && T.t0 ? Math.floor((Date.now() - T.t0) / 1000) : 0; return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0'); }
setInterval(() => { const e = document.getElementById('ktime'); if (e) e.textContent = ktime(); }, 1000);
// ---------- 영웅문 주식주문 예시 화면
// 키바에서 종목을 넘겨받아 '메뉴 → 주식 → 주문 → 종목 검색 → 선택' 단계를 건너뜀. 수량·가격·최종 확인은 사용자가 직접. 시연 화면이라 실제 주문은 나가지 않음.
const OCASH = 3000000; // 가상 주문가능 현금
const otick = p => p < 2000 ? 1 : p < 5000 ? 5 : p < 20000 ? 10 : p < 50000 ? 50 : p < 200000 ? 100 : p < 500000 ? 500 : 1000;
const ojosa = w => { const c = w.charCodeAt(w.length - 1); return c >= 0xac00 && c <= 0xd7a3 ? ((c - 0xac00) % 28 ? '을' : '를') : /([aeiouy]|er)$/i.test(w) ? '를' : '을'; };
const owon = n => Math.round(n).toLocaleString('ko-KR');
function openOrder(code, side, fill, confirm) {
  if (OMOCK() && oLockLeft()) { S.note = oLockMsg(); renderPhone(); if (S.talk && S.screen === 'talk') { try { answer(oLockMsg() + '.'); } catch (e) { } } setTimeout(() => { S.note = ''; renderPhone(); }, 5000); return; }
  const s = A.find(code); if (!s) return;
  hush(); if (S.listening) { S.listening = false; try { DICT && DICT.stop().catch(() => { }); rec && rec.stop(); } catch (x) { } }
  const px = A.priceAt(s, snap());
  S.order = { code, side: side || 'buy', type: 'limit', price: px, qty: 0, sheet: null, taps: 1, typed: false, back: S.screen === 'order' ? (S.order && S.order.back) : S.screen };
  if (fill) oFill(S.order, fill, s);
  if (confirm && S.order.qty > 0) S.order.sheet = 'confirm';  // 확인 창까지만. 보내기는 사람이 확인 버튼을 눌러야 함
  const fromKiba = S.screen !== 'order'; S.screen = 'order'; render();
  if (fromKiba) { const sc = $('scr'); if (sc) { sc.classList.remove('oin'); void sc.offsetWidth; sc.classList.add('oin'); setTimeout(() => sc.classList.remove('oin'), 300); } }
  if (API.on) {  // 서버 연결 시 호가: 말로 가격을 안 했으면 매수는 매도 1호가, 매도는 매수 1호가  // 서버 연결 시 실제 10단 호가
    const o = S.order;
    const pull = () => { if (S.order !== o || S.screen !== 'order') return; apiFetch('/v1/orderbook/' + code, {}).then(r => r.ok ? r.json() : null).then(b => { if (b && S.order === o && (b.ask.length || b.bid.length)) { o.book = b; if (!o.typed && !o.sheet && b.ask.length && b.bid.length) o.price = o.side === 'buy' ? b.ask[0][0] : b.bid[0][0]; if (!o.sheet) renderPhone();  /* 확인 창이 뜬 뒤엔 가격을 바꾸지 않음: 본 가격 그대로 보냄 (12/10) */ } }).catch(() => { }).finally(() => setTimeout(pull, 5000)); };  // 5초마다 새 호가, 가격을 말·손으로 안 바꿨으면 매수=매도 1호가, 매도=매수 1호가
    pull();
  }
}
function oFill(o, patch, s) {
  if (patch.side) o.side = patch.side;
  if (patch.type) o.type = patch.type;
  if (patch.price != null) { const t = otick(patch.price); o.price = Math.max(t, Math.round(patch.price / t) * t); o.typed = true; }
  if (patch.qty != null) o.qty = Math.max(0, Math.min(patch.qty, oMax(o, s)));
}
// 주문 화면 음성 명령: "10주", "5주 더", "18만 5천 원", "한 호가 올려", "시장가로", "매도로", "주문 넣어"(확인 창만 열기)
function orderVoice(text, hop) {
  const o = S.order, s = A.find(o.code); if (!s) return;
  text = String(text).replace(/제주/g, '세 주');  // 받아쓰기가 '세 주'를 '제주'로 적는 경우 (주문 화면에서만)
  // 주문 화면에서 다른 종목 이름을 말하면 그 종목 주문 화면으로 바꾼 뒤 같은 말을 적용 ("콘텐트리중앙 세 주 사 줘")
  if (!hop) {
    const tn = A.ordNorm(text), side = /(매도|팔)/.test(tn) ? 'sell' : /(매수|사\s?줘|살래|사자|살게)/.test(tn) ? 'buy' : o.side;
    const h = A.findStock(text);
    if (h && !h.us && h.s && h.s.code !== o.code) { openOrder(h.s.code, side); if (S.order && S.order.code === h.s.code) orderVoice(text, 1); return; }
    const rest = text.replace(/키바야?|[0-9]+|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|주|개|원|만|천|사\s?줘|살래|팔아\s?줘|팔래|매수|매도|지정가|시장가|현재가|호가|올려|내려|더|빼|줘|로|으로|해|주문|넣어|확인|취소|뒤로|\s/g, '');
    if (!h && API.on && /[가-힣A-Za-z]{3,}/.test(rest) && /(사|팔|매수|매도|주문)/.test(text)) {
      o.say = '종목을 찾는 중…'; renderPhone();
      apiFetch('/v1/stocks/resolve?q=' + encodeURIComponent(text.slice(0, 60))).then(r => r.ok ? r.json() : null).then(j => {
        if (S.order !== o) return;
        if (j && j.code && j.code !== o.code && A.addStock(j)) { openOrder(j.code, side); if (S.order && S.order.code === j.code) orderVoice(text, 1); return; }
        o.say = ''; orderVoice(text, 1);
      }).catch(() => { if (S.order === o) { o.say = ''; orderVoice(text, 1); } });
      return;
    }
  }
  S.interim = ''; o.heard = text;
  const r = A.orderCmd(text, { easy: isEasy(), side: o.side, type: o.type, qty: o.qty, price: o.price, hold: s.qty || 0, buyMax: API.on ? null : oMax(Object.assign({}, o, { side: 'buy' }), s), tick: otick(o.price || A.priceAt(s, snap())), px: A.priceAt(s, snap()), prev: (() => { const p = A.priceAt(s, snap()), c = A.chgAt(s, snap()); return p > 0 && isFinite(c) ? p / (1 + c / 100) : 0; })(), sheet: o.sheet });
  if (r.act === 'back') { o.say = ''; document.querySelector('[data-act=oback]') && document.querySelector('[data-act=oback]').click(); return; }
  if (r.act === 'close') { o.sheet = null; o.say = '확인 창을 닫았어요.'; renderPhone(); say(o.say); return; }
  if (o.sheet === 'confirm' && r.act === 'confirm' && !Object.keys(r.patch).length) { o.say = '마지막 확인은 화면의 확인 버튼을 직접 눌러 주세요.'; renderPhone(); say(o.say); return; }
  oFill(o, r.patch, s); o.taps++;
  if (r.act === 'confirm' && o.qty > 0) o.sheet = 'confirm'; else if (Object.keys(r.patch).length) o.sheet = null;
  o.say = r.say; renderPhone(); if (r.say) { say(r.say, orderListen); orderEar(); } else orderListen();
}
// 주문 화면에서는 말한 뒤 바로 다시 들음: 수량·가격을 이어서 말로 고칠 수 있게 (확인 버튼은 사람이 직접)
// 주문 화면: 키바가 안내하는 동안에도 들음(앱 받아쓰기만). 안내 문장을 그대로 다시 들은 말은 버리고, 다른 말이 들리면 안내를 끊고 바로 반영
const ORDW = /(\d|하나|둘|셋|넷|다섯|열|한|두|세|주|개|호가|올려|내려|칸|틱|원|시장가|지정가|현재가|매수|매도|사|팔|주문|넣어|뒤로|취소|닫아|그만|종료|끝|꺼|됐어|홈|처음|나가|아니|안\s?해|안\s?할|다른|얼마|더|줄여|빼|최대|절반|반)/;
const onorm = t => String(t || '').replace(/[^가-힣0-9]/g, '');
function orderEcho(t) { const o = S.order; if (S.screen !== 'order' || !o || !(S.speaking || Date.now() - (S.spokeAt || 0) < 1200)) return false; const h = onorm(t); return !h || onorm(o.say).includes(h); }
function orderEar() {
  if (!(DICT && DICT.native) || S.listening || S.screen !== 'order' || !S.order || !micOk() || !S.sound) return;
  buf = ''; S.listening = true; let p; try { p = DICT.start(); } catch (e) { p = Promise.reject(e); }
  Promise.resolve(p).catch(() => { S.listening = false; });
}
function orderListen() {
  setTimeout(() => { if (S.screen === 'order' && S.order && S.order.sheet !== 'sending' && S.order.sheet !== 'done' && !S.listening && !S.speaking && micOk() && S.sound) { S.auto = true; listen(); } }, IOS || NATIVE ? 300 : 150);
}
const OMOCK = () => API.on && API.src.order === 'mock';  // 모의계좌 주문이 켜져 있으면 확인 창에서 실제로 모의 주문을 넣음
// 영웅문처럼 주문 전에 본인 확인: 앱 7판은 Face ID(안 되면 기기 암호) → 키체인에 둔 키바 주문 비밀번호로 서버 토큰, 그 밖엔 숫자판.
// 키바 주문 비밀번호는 숫자 4자리(시연 기본 0000, 설정 › 고급에서 바꿈). 서버엔 해시만, 실제 계좌 비밀번호는 받지 않음. 숫자 자리는 매번 섞음, 손으로만.
// 맞으면 서버가 5분짜리 주문 토큰을 줌('5분 동안 다시 묻지 않기'를 끄면 한 번 쓰고 버림). 5번 틀리면 서버가 10분 잠금
const OTOK = { t: '', exp: 0, keep: true };
const oTokOk = () => OTOK.t && Date.now() < OTOK.exp;
const oHdr = () => ({ 'X-Order-Token': OTOK.t });
const shuffle10 = () => { if (S.set.pinFixed) return [...'1234567890']; const a = [...'0123456789']; for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };
const AUTHB = () => NATIVE && window.KIBA_APPV >= 7 && window.webkit && webkit.messageHandlers && webkit.messageHandlers.auth;
// 앱이 Face ID 결과를 돌려줌: ok면 키체인의 번호로 서버 확인, 실패·취소면 숫자판
window.kibaAuth = (st, v) => {
  const P = S.pinS; if (st === 'has') { S.faceHas = !!v; return; }
  if (!P || !P.face) return; P.face = false;
  if (st === 'ok' && /^\d{4}$/.test(v || '')) pinSubmit(v, true); else { P.msg = ''; renderPhone(); }
};
// mode: auth(주문 전 확인) · old/new1/new2(설정에서 바꾸기)
function pinOpen(mode, next) {
  S.pinS = { mode, pin: '', msg: '', keys: shuffle10(), next, face: false };
  if (mode === 'auth' && AUTHB()) { S.pinS.face = true; try { AUTHB().postMessage({ cmd: 'check' }); } catch (e) { S.pinS.face = false; } }
  renderPhone();
  if (mode === 'auth') apiFetch('/v1/order/pin', {}).then(r => r.ok ? r.json() : null).then(j => { if (j && j.locked_s && S.pinS) { pinLock(`비밀번호를 여러 번 틀려서 ${Math.ceil(j.locked_s / 60)}분 동안 주문할 수 없어요`, j.locked_s); return; } if (j) S.pinDefault = !!j.default; }).catch(() => { });
}
function pinClose() { S.pinS = null; renderPhone(); }
// 5번 틀려 잠기면: 주문 화면을 닫고 10분 동안 어떤 종목도 주문 화면·확인 창을 열지 않음 (서버도 같은 10분 동안 모든 주문을 거절)
function pinLock(msg, sec) {
  S.orderLock = Date.now() + (sec || 600) * 1000; OTOK.t = ''; S.pinS = null;
  try { localStorage.setItem('kiba-olock', String(S.orderLock)); } catch (e) { }
  if (S.screen === 'order') { S.order = null; S.screen = S.talk ? 'talk' : 'air'; }
  S.note = msg; renderPhone(); setTimeout(() => { if (S.note === msg) { S.note = ''; renderPhone(); } }, 6000);
}
const oLockLeft = () => { if (!S.orderLock) try { S.orderLock = +localStorage.getItem('kiba-olock') || 0; } catch (e) { } return Math.max(0, (S.orderLock || 0) - Date.now()); };
const oLockMsg = () => `비밀번호를 여러 번 틀려서 ${Math.ceil(oLockLeft() / 60000)}분 동안 주문할 수 없어요`;
async function oAuth(next) { if (!S.order) return; if (oLockLeft()) { pinLock(oLockMsg(), oLockLeft() / 1000); return; } if (oTokOk()) { next(); return; } pinOpen('auth', next); }
async function pinSubmit(pin, fromFace) {
  const P = S.pinS; if (!P) return;
  if (P.mode === 'old') { P.old = pin; P.pin = ''; P.mode = 'new1'; P.keys = shuffle10(); renderPhone(); return; }
  if (P.mode === 'new1') { P.first = pin; P.pin = ''; P.mode = 'new2'; P.keys = shuffle10(); renderPhone(); return; }
  if (P.mode === 'new2' && pin !== P.first) { P.pin = ''; P.mode = 'new1'; P.msg = '두 번 누른 번호가 달라요. 새 번호를 다시 눌러 주세요.'; P.keys = shuffle10(); renderPhone(); return; }
  P.busy = true; renderPhone();
  const body = P.mode === 'new2' ? { pin: P.old, new_pin: pin } : { pin };
  try {
    const r = await apiFetch('/v1/order/pin', { method: 'POST', body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (S.pinS !== P) return;
    if (r.ok && j.token) {
      OTOK.t = j.token; OTOK.exp = Date.now() + (j.ttl || 300) * 1000 - 5000;
      const saved = P.mode === 'new2' ? pin : pin;  // 앱 7판: 맞힌 번호를 키체인에 두고 다음부터 Face ID로
      if (AUTHB() && !fromFace) try { AUTHB().postMessage({ cmd: 'save', pin: saved }); } catch (e) { }
      if (P.mode === 'new2') { S.pinDefault = pin === '0000'; S.pinS = null; S.note = '주문 비밀번호를 바꿨어요.'; renderPhone(); setTimeout(() => { S.note = ''; renderPhone(); }, 2500); return; }
      const nx = P.next; S.pinS = null; nx && nx(); return;
    }
    if (fromFace && AUTHB()) try { AUTHB().postMessage({ cmd: 'clear' }); } catch (e) { }  // 키체인 번호가 옛 번호면 지우고 숫자판으로
    if (r.status === 423) { pinLock((j && j.detail) || '비밀번호를 여러 번 틀려서 10분 동안 주문할 수 없어요', 600); return; }
    P.pin = ''; P.keys = shuffle10(); P.msg = (j && j.detail) || '비밀번호를 확인하지 못했어요';
    if (P.mode === 'new2') { P.mode = 'old'; P.msg = '지금 비밀번호가 맞지 않아요. 처음부터 다시 해 주세요.'; }
  } catch (e) { if (S.pinS === P) { P.pin = ''; P.msg = '서버에 연결하지 못했어요'; } }
  P.busy = false; renderPhone();
}
function pinKey(k) {
  const P = S.pinS; if (!P || P.busy || P.face) return;
  if (k === 'del' || k === 'clr') { P.pin = k === 'clr' ? '' : P.pin.slice(0, -1); renderPhone(); return; }
  if (P.pin.length >= 4) return;
  P.pin += k; if (!/분 동안/.test(P.msg)) P.msg = ''; renderPhone();
  if (P.pin.length === 4) pinSubmit(P.pin);
}
// 아래에서 올라오는 창 공통: 위쪽 손잡이 막대 + 오른쪽 위 닫기(✕). 바깥 어두운 곳 누르기·아래로 끌기·Esc로도 닫힘 (sheetClose)
const oX = act => `<i class="ograb" aria-hidden="true"></i><button class="osx" data-act="${act}" aria-label="닫기">${ki('x', 20)}</button>`;
// 주문이 끝나면(접수·확인 완료) 이전 화면이 아니라 키바 홈으로. 계좌 카드를 바로 새로 받아 반영이 보이게
function oHome() {
  const o = S.order, s = o && A.find(o.code), msg = o && !o.cancelled && o.qty ? `${s ? s.name : o.code} ${o.qty}주 ${o.side === 'sell' ? '매도' : '매수'} 주문을 넣었어요` : '';
  S.order = null; if (S.talk) endTalk(); else { hush(); S.listening = false; }
  S.screen = 'air'; S.ktab = 'home'; render(); if (msg) kToast(msg);
  if (API.on) { API.pfAt = 0; livePoll(true); }
  setTimeout(standbyOn, 300);
}
function sheetClose() {
  if (S.order && S.order.sheet === 'done') { oHome(); return true; }
  if (S.pinS) { if (!S.pinS.busy) pinClose(); return true; }
  if (S.order && S.order.sheet && S.order.sheet !== 'sending') { S.order.sheet = null; renderPhone(); return true; }
  return false;
}
document.addEventListener('keydown', e => { if (e.key === 'Escape' && sheetClose()) e.preventDefault(); });
{ // 아래로 끌어내려 닫기: 손잡이·제목 쪽에서 시작해 90px 넘게 내리면 닫힘
  let y0 = null, card = null;
  document.addEventListener('pointerdown', e => { const c = e.target.closest('.osheet .ocard'); if (!c || e.target.closest('button,input,label') || (c.scrollTop || 0) > 0) return; card = c; y0 = e.clientY; }, { passive: true });
  document.addEventListener('pointermove', e => { if (y0 == null) return; const dy = Math.max(0, e.clientY - y0); card.style.transform = `translateY(${dy}px)`; card.style.transition = 'none'; }, { passive: true });
  const end = e => { if (y0 == null) return; const dy = e.clientY - y0, c = card; y0 = null; card = null; c.style.transition = 'transform .18s ease-out'; if (dy > 90 && sheetClose()) return; c.style.transform = ''; };
  document.addEventListener('pointerup', end); document.addEventListener('pointercancel', end);
}
function pinSheet() {
  const P = S.pinS; if (!P) return '';
  const t = { auth: '주문 비밀번호', old: '지금 비밀번호', new1: '새 비밀번호', new2: '새 비밀번호 한 번 더' }[P.mode];
  const sub = P.face ? 'Face ID로 확인하는 중이에요' : { auth: '키바 주문 비밀번호 숫자 4자리를 눌러 주세요', old: '지금 쓰는 주문 비밀번호를 눌러 주세요', new1: '새로 쓸 숫자 4자리를 눌러 주세요. 실제 계좌 비밀번호는 쓰지 마세요', new2: '방금 누른 4자리를 다시 눌러 주세요' }[P.mode];
  return `<div class="osheet"><div class="ocard opin" role="dialog" aria-modal="true" aria-label="${t}">${oX('pinx')}<h3>${t}</h3><p class="k">${sub}</p>
    <div class="opdots" aria-label="${P.pin.length}자리 입력됨">${[0, 1, 2, 3].map(i => `<i class="${i < P.pin.length ? 'on' : ''}"></i>`).join('')}</div>
    <p class="opmsg" role="alert">${esc(P.msg || '')}</p>
    <div class="opkeys${P.face ? ' dim' : ''}">${P.keys.slice(0, 9).map(k => `<button data-opin="${k}">${k}</button>`).join('')}<button data-opin="clr" class="opx">전체 삭제</button><button data-opin="${P.keys[9]}">${P.keys[9]}</button><button data-opin="del" class="opx" aria-label="지우기">${ki('cl', 20)}</button></div>
    ${P.mode === 'auth' ? `<label class="opkeep"><input type="checkbox" data-act="okeep" ${OTOK.keep ? 'checked' : ''}> 5분 동안 다시 묻지 않기</label>` : ''}
  </div></div>`;
}
async function oSend() {
  const o = S.order; o.sheet = 'sending'; renderPhone();
  try {
    const r = await apiFetch('/v1/order', { method: 'POST', headers: oHdr(), body: JSON.stringify({ code: o.code, side: o.side, qty: o.qty, price: o.type === 'market' ? null : o.price }) });
    if (!OTOK.keep) OTOK.t = '';
    if (r.status === 403 && /비밀번호/.test(await r.clone().text())) { OTOK.t = ''; if (S.order === o) oAuth(oSend); return; }
    const j = await r.json().catch(() => ({}));
    if (S.order !== o) return;
    if (r.ok) { o.ordNo = j.ord_no; o.msg = j.msg || '주문이 접수됐어요'; o.sheet = 'done'; o.sent = { qty: o.qty, side: o.side, price: o.type === 'market' ? 0 : o.price, q0: oHeld(o.code) }; o.fill = 'wait'; const st = A.find(o.code); const line = `${st ? st.name : ''} ${o.qty}주 ${o.side === 'sell' ? '매도' : '매수'} 주문이 접수됐어요. 체결되면 알려 드릴게요.`; o.say = line; if (S.sound) say(line); oFillCheck(o, 0); }
    else { o.msg = (j && j.detail) || ('주문 실패 ' + r.status); if (/장\s?종료|장마감|장 마감/.test(o.msg)) o.msg = '지금은 장이 끝나 주문을 받지 않아요. 평일 9시부터 오후 3시 30분까지 주문할 수 있어요. (' + o.msg + ')'; o.sheet = 'fail'; }
  } catch (e) { if (S.order === o) { o.msg = '서버에 연결하지 못했어요'; o.sheet = 'fail'; } }
  renderPhone();
}
// 주문 결과 확인 (12/10): 접수 뒤 잔고를 다시 받아 보유 수량이 바뀌었는지로 체결을 확인 (키움 잔고 kt00018, 새 조회 없이). 3초 간격 최대 5번, 버튼으로 다시 확인
function oHeld(code) { const h = A.find(code); return h && h.qty ? +h.qty : 0; }
function oFillCheck(o, n) {
  if (!o.sent || o.cancelled) return;
  o.fillBusy = true; renderPhone();
  setTimeout(() => {
    if (S.order !== o) return;
    API.pfAt = 0; livePoll();
    setTimeout(() => {
      if (S.order !== o || o.cancelled) return;
      const now = oHeld(o.code), d = o.sent.side === 'sell' ? o.sent.q0 - now : now - o.sent.q0, was = o.fill;
      o.fillNow = now; o.fillBusy = false;
      o.fill = d >= o.sent.qty ? 'all' : d > 0 ? 'part' : 'wait'; o.fillQty = Math.max(0, Math.min(d, o.sent.qty));
      if (o.fill !== was && o.fill !== 'wait') {
        const st = A.find(o.code), nm = st ? st.name : '';
        const line = o.fill === 'all' ? `${nm} ${o.sent.qty}주 ${o.sent.side === 'sell' ? '매도' : '매수'}가 체결됐어요. 지금 ${now}주 갖고 계세요.` : `${nm} ${o.sent.qty}주 중 ${o.fillQty}주가 체결됐어요.`;
        o.say = line; if (S.sound && S.screen === 'order') say(line);
      }
      renderPhone();
      if (o.fill !== 'all' && n < 4) oFillCheck(o, n + 1);
    }, 2500);
  }, n ? 3000 : 1500);
}
function oFillLine(o) {
  if (!o.sent) return '';
  const st = A.find(o.code), nm = st ? st.name : '', sd = o.sent.side === 'sell' ? '매도' : '매수';
  const head = `${esc(nm)} · ${sd} · ${o.sent.qty}주 · ${o.sent.price ? owon(o.sent.price) + '원' : '시장가'}`;
  const st2 = o.fillBusy && o.fill === 'wait' ? '체결 확인 중…' : o.fill === 'all' ? `체결됐어요 · 보유 ${o.sent.q0}주 → ${o.fillNow}주` : o.fill === 'part' ? `${o.fillQty}주 체결 · 나머지는 아직 미체결` : '아직 체결 전이에요 (미체결)';
  const col = o.fill === 'all' ? '#22c55e' : o.fill === 'part' ? '#f59e0b' : 'inherit';
  return `<div class="ofill" style="margin:10px 0 0;padding:10px 12px;border-radius:12px;background:rgba(127,127,127,.14);text-align:left;font-size:14px;line-height:1.5"><div style="opacity:.8">${head}</div><div style="font-weight:800;color:${col}" role="status">${st2}</div>${o.fill !== 'all' && !o.fillBusy ? '<button data-act="ofill" style="margin-top:6px;min-height:36px;padding:0 12px;border-radius:10px;border:1px solid rgba(127,127,127,.4);background:transparent;color:inherit;font-weight:700">체결 다시 확인</button>' : ''}</div>`;
}
async function oCancel() {
  const o = S.order; if (!o || !o.ordNo) return; o.sheet = 'sending'; renderPhone();
  try {
    const r = await apiFetch('/v1/order/cancel', { method: 'POST', headers: oHdr(), body: JSON.stringify({ code: o.code, ord_no: o.ordNo }) });
    if (r.status === 403 && /비밀번호/.test(await r.clone().text())) { OTOK.t = ''; if (S.order === o) oAuth(oCancel); return; }
    const j = await r.json().catch(() => ({}));
    if (S.order !== o) return;
    o.msg = r.ok ? '미체결 수량을 취소했어요' + (j.ord_no ? ' (취소 주문번호 ' + j.ord_no + ')' : '') : ((j && j.detail) || '취소 실패 ' + r.status);
    o.cancelled = r.ok; o.sheet = r.ok ? 'done' : 'fail';
  } catch (e) { if (S.order === o) { o.msg = '서버에 연결하지 못했어요'; o.sheet = 'fail'; } }
  renderPhone();
}
function oMax(o, s) { if (o.side === 'sell') return s.qty || 0; if (API.on) return 9999;  // 서버 연결 시 주문가능 수량은 키움이 판단 (가상 현금으로 막지 않음)
  const p = o.type === 'market' ? A.priceAt(s, snap()) : o.price; return p > 0 ? Math.floor(OCASH / p) : 0; }
function oBook(s) {
  const bk = S.order && S.order.book;
  if (bk && bk.ask.length && bk.bid.length) {  // 키움 실제 호가 (위 5단·아래 5단)
    const ask = bk.ask.slice(0, 5).reverse().map(([p, v]) => ({ p, v })), bid = bk.bid.slice(0, 5).map(([p, v]) => ({ p, v }));
    return { px: A.priceAt(s, snap()), ask, bid, max: Math.max(1, ...ask.concat(bid).map(x => x.v)) };
  }
  const px = A.priceAt(s, snap()), t = otick(px), v = k => 300 + ((parseInt(s.code, 10) * 7 + k * 131) % 97) * 41;
  const ask = [4, 3, 2, 1, 0].map(k => ({ p: px + t * k, v: v(k + 1) })), bid = [1, 2, 3, 4, 5].map(k => ({ p: px - t * k, v: v(k + 9) }));
  return { px, ask, bid, max: Math.max.apply(null, ask.concat(bid).map(x => x.v)) };
}
function scrOrder() {
  S.ordSeen = Date.now();
  const o = S.order, s = A.find(o.code), sn = snap(), px = A.priceAt(s, sn), c = A.chgAt(s, sn), B = oBook(s), buy = o.side === 'buy';
  const mx = oMax(o, s), p = o.type === 'market' ? px : o.price, amt = p * o.qty;
  // 지금 가격보다 싸게 팔거나 비싸게 사는 지정가는 걸어 두는 게 아니라 바로 체결됨 → 알려 줌 (가격 추천은 하지 않음)
  const hot = o.type === 'limit' && o.typed && o.price > 0 && px > 0 && (buy ? o.price > px : o.price < px), hotTxt = hot ? `<div class="ohot">지금 ${owon(px)}원이라 바로 체결될 수 있어요</div>` : '';
  const row = (x, kind) => `<button class="obk ${kind}${o.type === 'limit' && x.p === o.price ? ' sel' : ''}${x.p === px ? ' cur' : ''}" data-oprice="${x.p}"><i style="width:${Math.round(x.v / B.max * 100)}%"></i><span class="${cls(x.p - (px / (1 + c / 100)))}">${owon(x.p)}</span><em>${owon(x.v)}</em></button>`;
  return sb() + `<div class="body od" style="gap:10px">
  <div class="hd"><button class="ywic" data-act="oback" aria-label="뒤로">‹</button><h2 style="font-size:17px;flex:1">주식주문</h2><button class="omic ${S.listening ? 'on' : ''}" data-act="mic" aria-label="${S.listening ? '말하기 끝' : '말로 수량·가격 정하기'}">${MICSVG}<span>${S.listening ? '듣는 중' : '말로 입력'}</span></button></div>
  ${S.listening || o.heard || o.say ? `<div class="ovoice">${S.listening ? `<span class="k">듣는 중…</span> ${esc(S.interim || '')}` : o.heard ? `<span class="k">들은 말</span> ${esc(o.heard)}` : ''}${o.say ? `${S.listening || o.heard ? '<br>' : ''}<span class="k">키바</span> <b>${esc(o.say)}</b>` : ''}</div>` : `<div class="ovoice k">${S.set.easy ? '“3주”, “18만 원에”, “팔게요로”처럼 말해도 돼요. 마지막 확인은 직접 눌러 주세요.' : '“10주”, “5주 더”, “18만 5천 원”, “한 호가 올려”, “시장가로”, “매도로”처럼 말해도 돼요. 주문은 확인 버튼을 직접 눌러야 나가요.'}</div>`}
  <div class="ofrom"><img src="kiba-face.png" alt="" width="22" height="22"><span>키바에서 <b>${esc(s.name)}</b>${ojosa(s.name)} 불러왔어요 · 종목 검색 없이 바로 주문</span></div>
  ${S.set.easy ? `<div class="ezo">
  <div class="ezoh"><b>${esc(s.name)}</b><span class="${cls(c)}">${owon(px)}원 (${sign(c, v => v.toFixed(2) + '%')})</span></div>
  <div class="ezot">${[['buy', '매수'], ['sell', '매도']].map(([k, n]) => `<button data-oside="${k}" class="${o.side === k ? 'on ' + k : ''}">${n}</button>`).join('')}<button class="off" disabled>미체결</button><button class="off" disabled>예약</button></div>
  <div class="ezoc"><div class="ezor"><button class="ezosel" data-otype="${o.type === 'market' ? 'limit' : 'market'}" aria-label="주문 방식 바꾸기">${o.type === 'market' ? '바로 사고팔기(시장가)' : '지정 가격으로'} ▾</button>${o.type === 'market' ? `<b>${owon(px)}원</b>` : `<span class="ezoin"><button data-op="-1" aria-label="가격 내리기">−</button><input id="oprice" inputmode="numeric" value="${owon(o.price)}" aria-label="주문 가격"><button data-op="1" aria-label="가격 올리기">+</button></span>`}</div></div>
  <div class="ezoc"><div class="ezor"><b class="ezol">수량</b><span class="ezoin"><button data-oq="-1" aria-label="수량 빼기">−</button><input id="oqty" inputmode="numeric" value="${o.qty || ''}" placeholder="수량 입력" aria-label="주문 수량"><button data-oq="1" aria-label="수량 더하기">+</button></span></div>
    ${API.on && buy ? '' : `<div class="ezok"><span>${buy ? '최대주수' : '보유'}</span><span>${owon(mx)}주</span></div>`}<div class="ezok"><span>총 주문금액</span><b id="oamt">${owon(amt)}원</b></div></div>
  ${API.on && !o.book ? '' : `<div class="obook ezbk" aria-label="호가, 누르면 그 가격이 들어가요">${B.ask.slice(-3).map(x => row(x, 'ask')).join('') + B.bid.slice(0, 3).map(x => row(x, 'bid')).join('')}</div>`}
  ${hotTxt}<div class="k" style="text-align:center">${OMOCK() ? '마지막 확인은 직접 눌러야 주문이 들어가요' : '실제 주문은 나가지 않아요'}</div>
  <button class="ezob ${o.side}" data-act="oconfirm" ${o.qty > 0 ? '' : 'disabled'}>${buy ? '살게요' : '팔게요'}</button></div>` : `
  <div class="ohead"><b>${esc(s.name)}</b><span class="k">${s.code} · 코스피</span><span style="margin-left:auto;text-align:right"><b class="${cls(c)}">${owon(px)}</b> <span class="${cls(c)}" style="font-size:12px">${sign(c, v => v.toFixed(2) + '%')}</span></span></div>
  <div class="otabs">${(S.mode === 'easy' ? [['buy', '사기'], ['sell', '팔기']] : [['buy', '매수'], ['sell', '매도']]).map(([k, n]) => `<button data-oside="${k}" class="${o.side === k ? 'on ' + k : ''}">${n}</button>`).join('')}<button class="off" disabled>정정·취소</button><button class="off" disabled>잔고</button></div>
  <div class="ogrid">
    <div class="obook" aria-label="호가">${API.on && !o.book ? `<div class="k" style="padding:24px 6px;text-align:center;line-height:1.5">호가 없음<br>장이 열려 있을 때<br>키움 실시세로 보여요</div>` : B.ask.map(x => row(x, 'ask')).join('') + B.bid.map(x => row(x, 'bid')).join('')}</div>
    <div class="oform">
      <div class="seg osm">${[['limit', '지정가'], ['market', '시장가']].map(([k, n]) => `<button data-otype="${k}" class="${o.type === k ? 'on' : ''}">${n}</button>`).join('')}</div>
      <label class="k">수량 ${API.on && buy ? '' : `<span style="float:right">${buy ? '가능' : '보유'} <b style="color:var(--p-ink)">${owon(mx)}</b>주</span>`}</label>
      <div class="ostep"><button data-oq="-1" aria-label="수량 빼기">−</button><input id="oqty" inputmode="numeric" value="${o.qty || ''}" placeholder="0" aria-label="주문 수량"><button data-oq="1" aria-label="수량 더하기">+</button></div>
      <div class="opct" ${API.on && buy ? 'style="display:none"' : ''}>${[10, 25, 50, 100].map(v => `<button data-opct="${v}">${v === 100 ? '최대' : v + '%'}</button>`).join('')}</div>
      <label class="k">가격</label>
      ${o.type === 'market' ? `<div class="ostep"><input value="시장가" disabled aria-label="주문 가격"></div>` : `<div class="ostep"><button data-op="-1" aria-label="가격 내리기">−</button><input id="oprice" inputmode="numeric" value="${owon(o.price)}" aria-label="주문 가격"><button data-op="1" aria-label="가격 올리기">+</button></div>`}
      ${hotTxt}<div class="oamt"><span class="k">주문금액</span><b id="oamt">${owon(amt)}원</b></div>
      <button class="obtn ${o.side}" data-act="oconfirm" ${o.qty > 0 ? '' : 'disabled'}>${S.mode === 'easy' ? (buy ? '살게요' : '팔게요') : (buy ? '현금매수' : '현금매도')}</button>
    </div>
  </div>
  `}
  ${o.sheet === 'confirm' ? `<div class="osheet"><div class="ocard" role="dialog" aria-modal="true">${oX('osheetx')}<h3>${buy ? '매수(사기)' : '매도(팔기)'} 주문 확인</h3>
    <dl><dt>종목</dt><dd>${esc(s.name)}</dd><dt>주문</dt><dd>현금${buy ? '매수(사기)' : '매도(팔기)'} · ${o.type === 'market' ? '시장가' : '지정가'}</dd><dt>수량</dt><dd>${owon(o.qty)}주</dd><dt>가격</dt><dd>${o.type === 'market' ? '시장가' : owon(o.price) + '원'}</dd><dt>금액</dt><dd><b>${owon(amt)}원</b></dd></dl>${hotTxt}
    <div class="obtns"><button data-act="osheetx">취소</button><button class="obtn ${o.side}" data-act="osend">확인</button></div></div></div>` : ''}
  ${S.pinS ? pinSheet() : ''}
  ${o.sheet === 'sending' ? `<div class="osheet"><div class="ocard" style="text-align:center"><h3>주문을 보내는 중…</h3></div></div>` : ''}
  ${o.sheet === 'fail' ? `<div class="osheet"><div class="ocard" role="dialog" aria-modal="true" style="text-align:center">${oX('osheetx')}<h3>주문하지 못했어요</h3><p class="k" style="margin:6px 0 14px;line-height:1.5">${esc(o.msg || '')}</p><div class="obtns"><button data-act="osheetx">주문 화면</button></div></div></div>` : ''}
  ${o.sheet === 'done' && o.ordNo ? `<div class="osheet"><div class="ocard" role="dialog" aria-modal="true" style="text-align:center">${oX('ohome')}<h3>${o.cancelled ? '주문을 취소했어요' : '주문이 접수됐어요'}</h3><p class="k" style="margin:6px 0 14px;line-height:1.5">주문번호 <b style="color:var(--p-ink)">${esc(o.ordNo)}</b> · ${esc(o.msg || '')}<br>접수는 체결과 달라요. 체결되면 보유 종목에 반영돼요.</p>${o.cancelled ? '' : oFillLine(o)}<div style="height:12px"></div>
    <div class="obtns">${o.cancelled || o.type === 'market' || o.fill === 'all' ? '<button data-act="osheetx">주문 화면</button>' : '<button data-act="ocancel">미체결 취소</button>'}<button class="obtn" style="background:var(--p-acc)" data-act="ohome">키바 홈으로</button></div></div></div>` : ''}
  ${o.sheet === 'done' && !o.ordNo ? `<div class="osheet"><div class="ocard" role="dialog" aria-modal="true" style="text-align:center">${oX('ohome')}<h3>주문 확인까지 끝났어요</h3><p class="k" style="margin:6px 0 14px;line-height:1.5">실제 주문은 나가지 않았어요.</p>
    <div class="obtns"><button data-act="osheetx">주문 화면</button><button class="obtn" style="background:var(--p-acc)" data-act="ohome">키바 홈으로</button></div></div></div>` : ''}
  </div>`;
}
function oSet(patch) { Object.assign(S.order, patch); const s = A.find(S.order.code), mx = oMax(S.order, s); if (S.order.qty > mx) S.order.qty = mx; if (S.order.qty < 0) S.order.qty = 0; renderPhone(); }
function notiHTML() {
  const r = A.rank('am', opts(), {}).filter(x => x.s.code === '000660')[0];
  return `<div class="noti" role="alert"><img src="kiba-face.png" alt="키바" class="av " width="36" height="36"><div style="flex:1"><div class="k">키바 · 중요 변화 · 진동으로 알림</div><b>SK하이닉스 ${sign(r.c, v => v.toFixed(1) + '%')}, 평소의 ${r.anom.toFixed(1)}배</b><div style="font-size:13px;color:#55515b">HBM 장기 공급 계약 공시가 나왔어요. 내 자산 영향 ${sign(Math.round(r.dw), A.kmoney)}</div><div style="display:flex;gap:6px;margin-top:8px"><button class="btn" style="height:36px;font-size:13px;flex:1" data-act="notilisten">이어폰으로 듣기</button><button class="btn g" style="height:36px;font-size:13px" data-act="notilater">나중에</button></div></div></div>`;
}
// ---------- 아이폰 첫 실행 마이크 안내: 버튼으로 한 번 허용받고(그 마이크를 계속 다시 씀), 막혔으면 설정에서 '허용'으로 바꾸는 길을 보여 줌
// 키바는 마이크 허용이 있어야 쓸 수 있음: 키바 화면에 들어오면 허용 전까지 안내 창으로 막음 (시스템 허용 창은 버튼을 누를 때만 뜸)
function micGuideCheck() {
  if (window.claude) return;
  const kiba = /^(air|talk|call|setup)$/.test(S.screen);
  if (kiba && !micOk()) { const want = (NATIVE ? micDen() : MICPERM === 'denied') ? 'deny' : 'ask'; if (!S.micGuide || (S.micGuide !== want && S.micGuide !== 'tip')) S.micGuide = want; }  // 상태가 바뀌면 시트도 다시 맞춤
  else if (!kiba || micOk()) { if (S.micGuide === 'ask' || (!kiba && S.micGuide)) S.micGuide = null; }
}
function micGuideHTML() {
  const st = S.micGuide, ez = isEasy();
  // Safari는 '묻기'로 두면 주소를 열 때마다 허용 창을 다시 띄움 → 이 주소만 '허용'으로 한 번 바꾸면 다시 안 뜸
  const steps = NATIVE && window.KIBA_MIC ? ['아래 <b>설정 열기</b>를 눌러요', nsrNeed() ? '<b>마이크</b>와 <b>음성 인식</b>을 둘 다 켜요' : '<b>마이크</b>를 켜요', '키바로 돌아오면 바로 쓸 수 있어요'] : STANDALONE ? ['아이폰 <b>설정</b> 앱을 열어요', '<b>앱</b> › <b>Safari</b> › <b>마이크</b>로 들어가요', '<b>허용</b>으로 바꿔요', st === 'tip' ? '발표가 끝나면 “묻기”로 되돌려도 돼요' : '키바로 돌아와 <b>다시 시도</b>를 눌러요']
    : ['주소창 왼쪽 <b>가가</b>(aA) 버튼을 눌러요', '<b>웹사이트 설정</b>을 눌러요', '<b>마이크</b>를 <b>허용</b>으로 바꿔요', st === 'tip' ? '이제 이 주소에선 다시 묻지 않아요' : '<b>다시 시도</b>를 눌러요'];
  return `<div class="kmg${ez ? ' ez' : ''}" role="dialog" aria-modal="true" aria-labelledby="kmgt"><div class="kmgc">
  <img src="kiba-say.png" alt="키바" width="${ez ? 96 : 80}" height="${ez ? 87 : 73}" style="border-radius:0">
  ${st === 'ask' ? `<h2 id="kmgt">키바는 마이크${nsrNeed() ? '와 음성 인식이' : '가'} 있어야 쓸 수 있어요</h2>
  <p>“키바야”라고 부르면 바로 들으려고 마이크를 써요. 소리는 저장하지 않아요.</p>
  <p class="k">다음 창${nsrNeed() ? ' 두 개' : ''}에서 <b>허용</b>을 눌러 주세요.${NATIVE ? '' : ` 창이 자꾸 뜨면 ${STANDALONE ? '설정 › 앱 › Safari › 마이크' : '주소창 가가 › 웹사이트 설정 › 마이크'}를 <b>허용</b>으로 한 번만 바꿔 주세요.`}</p>
  <button class="kbtn kmgb" data-act="micok">${ki('mic')} ${nsrNeed() ? '마이크·음성 인식 허용하기' : '마이크 허용하기'}</button>
  <button class="kmgl" data-act="micback">영웅문으로 돌아가기</button>`
  : `<h2 id="kmgt">${st === 'tip' ? '허용 창이 다시 안 뜨게 하기' : nsrNeed() ? (window.KIBA_MIC !== 'denied' ? '음성 인식이 꺼져 있어요' : '마이크가 꺼져 있어요') : '마이크가 꺼져 있어요'}</h2>
  <p>${st === 'tip' ? 'Safari는 마이크를 “묻기”로 두면 열 때마다 물어봐요. 이 주소만 허용으로 한 번 바꾸면 끝이에요.' : (nsrNeed() ? '키바를 쓰려면 마이크와 음성 인식을 둘 다 허용해 주세요. 한 번만 바꾸면 돼요.' : '키바를 쓰려면 마이크를 허용해 주세요. 한 번만 바꾸면 돼요.')}</p>
  ${st !== 'tip' && NATIVE && nsrNeed() ? `<p class="kmgs">${[['마이크', window.KIBA_MIC], ['음성 인식', window.KIBA_SR]].map(([n, v]) => `<b class="${v === 'granted' ? 'kmok' : 'kmno'}">● ${n} ${v === 'granted' ? '켜짐' : '꺼짐'}</b>`).join(' &nbsp; ')}</p>` : ''}
  <ol>${steps.map(x => `<li>${x}</li>`).join('')}</ol>
  ${st === 'tip' ? '<button class="kbtn kmgb" data-act="micx">확인</button>' : `<button class="kbtn kmgb" data-act="${NATIVE && window.KIBA_MIC ? 'micset' : 'micok'}">${NATIVE && window.KIBA_MIC ? '설정 열기' : '다시 시도'}</button>
  <button class="kmgl" data-act="micback">영웅문으로 돌아가기</button>`}`}
  </div></div>`;
}
/* 아이폰 Safari는 화면을 누르지 않은 상태에서 받아쓰기를 다시 켜면 권한이 있어도 not-allowed를 줌.
   그래서 받아쓰기 오류만으로 '마이크가 꺼져 있어요'를 띄우지 않고, 브라우저 권한이 정말 '거부'일 때만 띄움 */
function micDeniedCheck() {
  const deny = () => { try { localStorage.removeItem('kiba-micok'); } catch (x) { } S.micGuide = 'deny'; renderPhone(); };
  try {
    if (navigator.permissions && navigator.permissions.query) { navigator.permissions.query({ name: 'microphone' }).then(p => { if (p.state === 'denied') deny(); }).catch(() => { }); }
  } catch (x) { }
}
// 실제 마이크 승인 상태를 확인 (저장된 기록만 믿지 않음): 열 때·앱으로 돌아올 때·권한이 바뀔 때
//  granted → 통과 / denied → '마이크가 꺼져 있어요' / prompt(묻기) → 키바에 들어갈 때 허용 안내
var MICPERM = '';
function micPermSync() {
  if (NATIVE || window.claude) return;
  try {
    navigator.permissions.query({ name: 'microphone' }).then(p => {
      const apply = () => {
        MICPERM = p.state;
        if (p.state === 'granted') { try { localStorage.setItem('kiba-micok', '1'); } catch (e) { } if (S.micGuide === 'ask' || S.micGuide === 'deny') { S.micGuide = null; setTimeout(standbyOn, 50); } }
        else { try { localStorage.removeItem('kiba-micok'); } catch (e) { } if (p.state === 'denied' && S.micGuide === 'ask') S.micGuide = 'deny'; }
        micGuideCheck(); renderPhone();
      };
      apply(); p.onchange = apply;
    }).catch(() => { });
  } catch (e) { }
}
micPermSync();
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') micPermSync(); });
function micAsk() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { S.micGuide = 'deny'; render(); return; }
  navigator.mediaDevices.getUserMedia(micAudio()).then(st => {
    // 권한만 확인하고 바로 닫음: 아이폰은 이 마이크를 잡아 둔 채면 Safari 받아쓰기('키바야' 대기)가 막혀 not-allowed가 남
    st.getTracks().forEach(t => t.stop()); WH.denied = false;
    try { localStorage.setItem('kiba-micok', '1'); } catch (e) { }
    S.micGuide = null; S.note = '마이크가 켜졌어요. “키바야”라고 불러 보세요.'; render(); setTimeout(standbyOn, 50); setTimeout(() => { S.note = ''; render(); }, 3000);
  }).catch(err => {
    // 진짜로 거절된 경우만 '꺼져 있어요'. 받아쓰기가 마이크를 쓰는 중이라 잠깐 못 연 경우(NotReadableError 등)는 넘어감
    if (err && err.name === 'NotAllowedError') { S.micGuide = 'deny'; render(); return; }
    try { localStorage.setItem('kiba-micok', '1'); } catch (e) { } S.micGuide = null; render(); setTimeout(standbyOn, 50);
  });
}
function liveHTML() {
  const a = S.live;
  return `<div class="noti lv" role="alert"><img src="kiba-face.png" alt="키바" class="av " width="36" height="36"><div style="flex:1"><div class="k">키바 · ${a.demo ? '알림 예시 (실제 이상 변동 아님)' : '장중 이상 변동 · 실시간'}</div><b>${esc(a.name)} ${sign(a.change_rate, v => v.toFixed(1) + '%')}${a.z ? ', 평소의 ' + Math.abs(a.z).toFixed(1) + '배' : ''}</b><div style="font-size:13px;color:#55515b">${esc(a.speech)}</div><div style="display:flex;gap:6px;margin-top:8px"><button class="btn" style="height:36px;font-size:13px;flex:1" data-act="livelisten">듣고 이유 묻기</button><button class="btn" style="height:36px;font-size:13px;flex:1;background:#eee;color:#17151a" data-act="liveclose">닫기</button></div></div></div>`;
}
// 새 HTML(to)을 지금 화면(from)에 맞춰 넣기: 같은 자리 같은 태그면 속성·글자만 바꾸고 아니면 그 칸만 교체
function morph(from, to) {
  const b = Array.from(to.childNodes);
  for (let i = 0; i < b.length; i++) {
    const n = b[i], o = from.childNodes[i];
    if (!o) { from.appendChild(n); continue; }
    if (o.nodeType !== n.nodeType || o.nodeName !== n.nodeName || (o.nodeType === 1 && o.id !== n.id)) { from.replaceChild(n, o); continue; }
    if (o.nodeType !== 1) { if (o.nodeValue !== n.nodeValue) o.nodeValue = n.nodeValue; continue; }
    for (const at of Array.from(o.attributes)) if (!n.hasAttribute(at.name) && !(at.name === 'open' && o.nodeName === 'DETAILS')) o.removeAttribute(at.name);  // 펼친 '더 보기'는 그대로
    for (const at of Array.from(n.attributes)) if (o.getAttribute(at.name) !== at.value) o.setAttribute(at.name, at.value);
    morph(o, n);
    if (/^(INPUT|SELECT|TEXTAREA)$/.test(o.nodeName) && o !== document.activeElement) { if (o.value !== n.value) o.value = n.value; if (o.type === 'checkbox' || o.type === 'radio') o.checked = n.checked; }
  }
  while (from.childNodes.length > b.length) from.removeChild(from.lastChild);
}
function renderPhone() {
  if (SEGD && SEGD.moved) { SEGD.pending = true; return; }
  const scr = $('scr'), dark = S.screen === 'call' || S.screen === 'talk', yw = S.screen === 'menu' || (S.screen === 'order' && S.order);
  scr.className = 'scr ' + (yw ? 'yw' : 'kb') + (S.screen === 'home' || yw ? '' : ' kair');  // 키바 화면·영웅문 메인은 피그마 밝은 테마(kb), 영웅문 메뉴·주문은 어두운 영웅문 테마(yw)
  $('phone').classList.toggle('shake', S.screen === 'call');
  if (QKD && QKD.moved) { QKD.pending = true; return; }
  if (S.screen === 'order' && document.activeElement && document.activeElement.closest && document.activeElement.closest('#scr .ostep')) return;
  const oq = scr.querySelector('.qk'), qx = oq ? oq.scrollLeft : 0, qsig = oq ? oq.textContent : '';
  micGuideCheck();
  const html = (S.screen === 'call' && S.ring ? scrCall() : S.screen === 'talk' && S.talk ? scrTalk() : S.screen === 'setup' ? scrSetup() : S.screen === 'air' ? scrAir() : S.screen === 'order' && S.order ? scrOrder() : S.screen === 'menu' ? scrMenu() : scrHome()) + (S.noti && !dark ? notiHTML() : '') + (S.live && !S.noti && !dark && !(S.screen === 'air' && S.ktab === 'alert') ? liveHTML() : '') + (S.micGuide && !dark ? micGuideHTML() : '');
  // 같은 화면 안에서는 바뀐 글자·속성만 고쳐서(깜빡임·그림 다시 불러오기·스크롤 튐 없음) 자연스럽게 바꾸고, 다른 화면·탭으로 갈 때만 새로 그리면서 살짝 페이드
  const key = S.screen + '|' + (S.screen === 'air' ? (S.ktab || 'home') + '|' + (S.thread != null) : S.screen === 'setup' ? S.ssub || '' : '');
  if (key === renderPhone.key && scr.firstChild) {
    const ob = scr.querySelector('.kthread'), atEnd = ob && ob.scrollHeight - ob.scrollTop - ob.clientHeight < 120, oh = ob ? ob.scrollHeight : 0;
    const t = document.createElement('div'); t.innerHTML = html; morph(scr, t);
    if (atEnd) ob.scrollTop = ob.scrollHeight;  // 대화를 맨 아래에서 보고 있을 때만 새 말풍선 쪽으로 따라 내려감
    else if (ob && ob.scrollHeight > oh + 4 && !S.newMsg) { S.newMsg = true; setTimeout(renderPhone, 0); }  // 위쪽 대화를 보는 중에 새 말이 오면 '↓ 새 메시지' 버튼
  }
  else {
    scr.innerHTML = html; const bd = scr.querySelector('.body');
    if (renderPhone.key && renderPhone.key.split('|')[0] !== S.screen && bd && bd.animate && !matchMedia('(prefers-reduced-motion: reduce)').matches) bd.animate([{ opacity: 0, transform: 'translateY(6px)' }, { opacity: 1, transform: 'none' }], { duration: 180, easing: 'ease-out' });
  }
  renderPhone.key = key;
  const nq = scr.querySelector('.qk'); if (nq) { if (oq && nq.textContent === qsig) nq.scrollLeft = qx; qkEdge(nq); }
  const lg = scr.querySelector('details[open] .log'); if (lg) lg.scrollTop = lg.scrollHeight;
  const pv = pickV(), robo = 'speechSynthesis' in window && !useC() && !(pv && vscore(pv) >= 30) && !REC.ids;
  $('vnote').textContent = S.note || (robo && S.screen === 'talk' ? '지금 목소리는 이 브라우저의 기본 음성이라 딱딱하게 들려요. 마이크로소프트 엣지에서 열면 사람 목소리에 가까운 SunHi 자연 음성으로 자동으로 바뀌어요.' : '') || (DICT ? '마이크 버튼을 누르면 Claude 받아쓰기로 들어요. 글자로 입력해도 같은 엔진이 답해요.' : SR ? '마이크 버튼을 누르면 브라우저 음성 인식으로 들어요. 막혀 있으면 글자로 입력해 주세요.' : '이 브라우저는 음성 인식을 지원하지 않아요. 글자로 입력하면 같은 엔진이 답하고, 답은 소리로 읽어 줘요.');
}
function renderWatch() {
  const w = $('wscr'); let h; w.parentNode.classList.toggle('buzz', !!(S.ring || S.noti));
  if (S.ring) h = `<div class="t"><span>키바 · 전화</span><span>${esc(S.clock.time)}</span></div><div style="display:flex;gap:8px;align-items:center"><img src="kiba-face.png" alt="" class="av" width="34" height="34"><b>${esc(SL[S.ring].label)}</b></div><div class="s">손목 진동 중</div><div class="wb"><button style="background:#e5333c;color:#fff" data-act="decline">나중에</button><button style="background:#2fbf5b;color:#fff" data-act="accept">받기</button></div>`;
  else if (S.noti) h = `<div class="t"><span>키바 · 알림</span><span>${esc(S.clock.time)}</span></div><b>SK하이닉스 +5.2%</b><div class="s">평소의 2.2배 · 공시 발생<br>톡 진동 두 번</div><div class="wb"><button style="background:#d4006e;color:#fff" data-act="notilisten">듣기</button></div>`;
  else if (S.talk) { const T = S.talk, done = T.slot && T.segs.length && T.i >= T.segs.length && !S.speaking && !S.listening, one = done ? oneLine(T.slot) : (S.interim || T.cap || '').split(/(?<=[.?!])\s/)[0], g = T.segs[T.i], pr = T.segs.length ? Math.min(1, (T.i + (T.playing ? .5 : 0)) / T.segs.length) : 0; h = `<div class="t"><span>키바 ${S.listening ? '· 듣는 중' : S.speaking ? '· 말하는 중' : ''}</span><span>${esc(S.clock.time)}</span></div>${T.segs.length && T.playing && g ? `<div class="s" style="color:#ff8cc6">${esc(g.k)} · ${T.i + 1}/${T.segs.length}</div><div style="height:3px;border-radius:2px;background:#2c2b30"><div style="height:100%;width:${Math.round(pr * 100)}%;background:#d4006e;border-radius:2px"></div></div>` : ''}<b style="font-size:15px">${esc(one.length > 44 ? one.slice(0, 43) + '…' : one)}</b><div class="wb"><button style="background:#2c2b30;color:#fff" data-act="end">끝</button><button style="background:#d4006e;color:#fff" data-act="mic">${S.listening ? '보내기' : T.playing ? '끼어들기' : '말하기'}</button></div>`; }
  else { const sn = snap(), P = A.portfolio(sn), top = A.HOLD.map(s => ({ s, c: A.chgAt(s, sn) })).sort((a, b) => Math.abs(b.c) - Math.abs(a.c))[0], ring = Math.min(1, Math.abs(P.dp) / 3); h = `<div class="t"><span>${S.wakeOn ? '키바야 대기' : '키바'}</span><span>${esc(S.clock.time)}</span></div><div style="display:flex;gap:10px;align-items:center"><svg width="46" height="46" viewBox="0 0 46 46" aria-hidden="true"><circle cx="23" cy="23" r="19" fill="none" stroke="#2c2b30" stroke-width="5"/><circle cx="23" cy="23" r="19" fill="none" stroke="${P.d >= 0 ? '#ff5a63' : '#5b8cff'}" stroke-width="5" stroke-linecap="round" stroke-dasharray="${(ring * 119.4).toFixed(1)} 119.4" transform="rotate(-90 23 23)"/></svg><div><div class="s">오늘</div><b style="font-size:15px;color:${P.d >= 0 ? '#ff6970' : '#6ea0ff'}">${sign(P.dp, v => v.toFixed(2) + '%')}</b></div></div><div class="s">${esc(top.s.name)} ${sign(top.c, v => v.toFixed(1) + '%')}<br>다음 · ${esc(nextBrief())}</div><div class="wb"><button style="background:#d4006e;color:#fff" data-act="talknow">물어보기</button></div>`; }
  w.innerHTML = h;
}
function renderDay() {
  $('day').innerHTML = ORDER.map(k => { const sl = SL[k], al = S.set.alarms[k], off = al && (!al.on || (sl.day === '평일' && !S.set.days.includes('월'))); return `<button data-slot="${k}" class="${S.slot === k ? 'on' : ''} ${off ? 'off' : ''}"><em>${sl.day === '평일' ? '월요일' : sl.day + '요일'}</em><b>${esc(al ? al.t : sl.time)}</b><span>${esc(sl.label)}</span><em>${esc(sl.ctx)}</em></button>`; }).join('');
}
function renderRank() {
  const rows = S.rows || A.rank(snap(), opts(), S.delivered);
  $('ranksub').textContent = (API.on ? '서버 연결 중이라 실제 선별은 서버(영향도·이상 변동 2.5배·공시 중요도)가 해요. 아래는 선별 방식 설명용 가상 예시예요. ' : '') + `${SL[S.slot].label} 시점 · ${S.rows ? '방금 브리핑에 쓴 결과' : '지금 브리핑하면 이렇게 골라요'}`;
  $('rank').innerHTML = `<thead><tr><th>종목</th><th>변동</th><th>자산 영향</th><th>평소 대비</th><th>뉴스·공시</th><th>종합</th><th>결과</th></tr></thead><tbody>` + rows.map(r => `<tr><td><b>${esc(r.s.name)}</b>${r.held ? '' : ' <span style="color:var(--mut)">관심</span>'}</td><td class="${cls(r.c)}">${sign(r.c, v => v.toFixed(1) + '%')}</td><td>${r.held ? r.impact.toFixed(2) + '%p' : '–'}</td><td>${r.anom.toFixed(1)}배</td><td>${r.nimp ? r.nimp.toFixed(2) : '–'}</td><td><span class="meter"><i style="width:${Math.round(r.score * 100)}%"></i></span>${r.score.toFixed(2)}</td><td class="w ${r.inc ? 'inc' : ''}" style="color:${r.inc ? '' : 'var(--mut)'}">${r.inc ? '포함 · ' : '제외 · '}${esc(r.why)}</td></tr>`).join('') + '</tbody>';
}
function renderEng() {
  const vs = kvoices().length;
  $('eng').innerHTML = `${API.on ? `<span>데이터 <b style="color:var(--acc)">키바 서버</b> · 키움 ${esc(API.src.kiwoom || '-')} · 공시 ${esc(API.src.dart || '-')} · 뉴스 ${esc(API.src.naver_news || '-')} · 대화 ${esc(API.src.llm || '-')} · 목소리 ${esc(API.src.tts || '-')}</span>` : '<span>데이터 <b>가상 데이터(이 화면 안 엔진)</b></span>'}<span>음성 인식 <b>${DICT ? 'Claude 받아쓰기' : SR ? '브라우저 Web Speech' : '글자 입력으로 대체'}</b></span><span>호출어 <button class="pill" style="border:0" data-act="wake">${S.wakeOn ? '“키바야” 대기 중 · 끄기' : '“키바야” 켜기'}</button></span>${S.wakeOn ? `<span>최근 들은 말 <b>${S.heard ? '“' + esc(S.heard) + '”' : '아직 없음'}</b></span>` : ''}${REC.ids ? `<span>키바 목소리 <b style="color:var(--acc)">클로바 녹음 ${REC.ids.size}문장${REC.speaker ? ' · ' + esc(REC.speaker) : ''}</b> (목록 밖 문장은 아래 음성으로 읽어요)</span>` : ''}<span>음성 합성 <b>${useC() ? 'Claude 음성 · ' + (CV.find(c => 'c:' + c[0] === S.set.voice) || ['', ''])[1] : 'speechSynthesis' in window ? (pickV() ? esc(pickV().name) : '기기 기본 음성') : '자막만'}</b></span>${!REC.ids && !useC() && !(pickV() && vscore(pickV()) >= 30) ? '<span style="color:var(--mut)">더 사람 같은 목소리: 마이크로소프트 엣지로 열면 SunHi 자연 음성, 맥은 시스템 설정 › 손쉬운 사용 › 음성 콘텐츠에서 유나(프리미엄)를 내려받으면 자동으로 골라요.</span>' : ''}<span>답변 <b>${SAMPLE ? '규칙 엔진 + Claude(정해진 질문 밖)' : '규칙 엔진'}</b></span><span>주변 소음 <span id="noise">${noiseHtml()}</span> <button class="pill" style="border:0" data-act="noise">${MIC.on ? '다시 재기' : '소음 재기'}</button></span><span>인식 보정 <b>켜짐</b> <span style="color:var(--mut)">종목 줄임말·비슷한 발음(삼천→삼전, 하이닉쓰→하이닉스)을 맞춰 읽고, 인식 후보 여러 개 중 알아듣는 문장을 골라요.</span></span><span>소리 <button class="pill" style="border:0" data-act="sound">${S.sound ? '켜짐' : '꺼짐'}</button></span>`;
}
function snapStatus() {
  const n = A.HOLD.concat(A.WATCH).filter(x => x.live).length;
  $('snaps').innerHTML = n ? `<span>상태 <b style="color:var(--acc)">키움 실시세 적용 · ${esc(S.snapAt || '')} 기준 · ${n}종목</b></span><span>보유 수량·평균 매입가·뉴스·미국 증시는 계속 가상 데이터예요.</span>` : '<span>상태 <b>가상 시세</b></span>';
}
function useSnap(raw, save) {
  let o; try { o = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch (e) { $('snaps').innerHTML = '<span style="color:var(--up)">JSON 형식이 아니에요. 파일 내용을 그대로 붙여 넣어 주세요.</span>'; return; }
  A.resetSnapshot(); const n = A.applySnapshot(o);
  if (!n) { $('snaps').innerHTML = '<span style="color:var(--up)">알아볼 수 있는 종목 시세가 없어요. 05_air_snapshot.py가 만든 파일인지 확인해 주세요.</span>'; return; }
  S.snapAt = String(o.at || '').slice(0, 20); S.rows = null;
  if (save) { try { localStorage.setItem('kiba-snap', JSON.stringify(o)); } catch (e) { } }
  render();
}
function render() { const t0 = performance.now(); render0(); const ms = performance.now() - t0; if (ms > 120) diag('slow render ' + Math.round(ms) + 'ms ' + S.screen + '/' + (S.ktab || '')); }
function render0() { document.documentElement.classList.toggle('easy', isEasy()); document.documentElement.classList.toggle('scr-order', S.screen === 'order'); document.documentElement.classList.toggle('scr-talk', S.screen === 'talk'); renderPhone(); renderWatch(); renderDay(); renderRank(); renderEng(); snapStatus(); }

// ---------- 이벤트
// 대화 화면에서 글을 읽는 동작이 있으면 자동 다시 듣기를 멈춤
document.addEventListener('toggle', e => { if (e.target.closest && e.target.closest('#scr .ktalk')) S.readHold = true; }, true);
document.addEventListener('click', e => {
  if (S.screen === 'talk' && e.target.closest('#scr .ktalk') && !e.target.closest('[data-act="mic"],[data-act="talknow"],[data-say],.kbar')) S.readHold = true;
  if (e.target.classList && e.target.classList.contains('osheet') && sheetClose()) return;
  const b = e.target.closest('button,[data-act]');
  // 키바가 말하는 중에 대화 화면 빈 곳을 톡 누르면 바로 멈추고 듣기 (아이폰은 재생 중 '키바야'를 못 들을 때가 있어 확실한 대체 수단)
  // (없앰) 말하는 중 화면 아무 데나 누르면 끼어들기: 전체 문장 보기·글 읽기 중 실수로 마이크가 켜져서. 멈춤은 '정지', 듣기는 '말하기'·“키바야”로
  if (!b) return;
  const d = b.dataset;
  // 시연 화면의 영웅문 버튼 중 아직 연결 안 된 것(관심종목·차트·계좌 등): 아무 반응 없지 않게 짧게 안내
  if (b.tagName === 'BUTTON' && !Object.keys(d).length && !b.id && !b.disabled && !b.closest('form,details,.osheet') && b.closest('#scr') && !b.onclick) { kToast('이 메뉴는 준비 중이에요. 키바 기능을 써 보세요'); return; }
  // 마이크가 허용되지 않았으면 키바 기능(말하기·질문·브리핑 듣기)은 어디서 눌러도 시작하지 않고 마이크 안내로 보냄
  if (!window.claude && !micOk() && !b.closest('.kmg') && (d.say || d.replay || d.slot || /^(talknow|talknew|mic|listen|wake|kbd|accept|notilisten|livelisten)$/.test(d.act || ''))) {
    if (S.screen === 'order') { S.note = '마이크를 허용해야 말로 주문 화면을 채울 수 있어요. 손으로 입력은 그대로 돼요.'; render(); setTimeout(() => { S.note = ''; render(); }, 3500); return; }
    S.noti = null; S.live = null; if (S.ring) { stopRing(); S.ring = null; }
    if (!/^(air|talk|call|setup)$/.test(S.screen) || S.screen === 'call') { S.screen = 'air'; S.ktab = 'home'; }
    S.micGuide = (NATIVE ? micDen() : MICPERM === 'denied') ? 'deny' : 'ask'; render(); return;
  }
  if (d.say && qkEnd.skipClick && Date.now() - qkEnd.skipClick < 400) return;
  if (d.mode && segEnd.skipClick && Date.now() - segEnd.skipClick < 400) return;
  if (d.go === 'air' && d.ktab === 'alert' && S.screen === 'air' && S.ktab === 'alert' && e.target.closest('.kezbell')) { const f = S.alertFrom || { screen: 'air', ktab: 'home' }; S.alertFrom = null; S.screen = f.screen === 'air' || f.screen === 'setup' || f.screen === 'home' ? f.screen : 'air'; S.ktab = f.ktab && f.ktab !== 'alert' ? f.ktab : 'home'; if (f.ssub !== undefined) S.ssub = f.ssub; render(); return; }
  else if (d.go) { if (d.go === 'talk' && !S.talk) return; if (d.ktab === 'alert' && !(S.screen === 'air' && S.ktab === 'alert')) S.alertFrom = { screen: S.screen, ktab: S.ktab, ssub: S.ssub }; if (d.ktab) { S.ktab = d.ktab; S.thread = null; S.alEdit = null; } if (d.go === 'setup') S.ssub = null; else if (d.go === 'air' && S.screen !== 'air' && !d.ktab) S.ktab = 'home'; /* 다른 화면에서 키바로 올 때만 홈으로. 종·탭처럼 갈 탭이 정해져 있으면 그 탭으로 */ S.screen = d.go; S.note = ''; render(); const b = $('scr').querySelector('.body'); if (b && d.ktab) b.scrollTop = 0; return; }
  if (d.slot) { try { ac(); } catch (x) { } trigger(d.slot); return; }
  if (d.mode) { setMode(d.mode); return; }
  if (d.hsay) { const id = d.hsay; S.hsTxt = null;
    if (S.hsay === id && S.speaking) { hush(); S.hsay = null; render(); return; }
    const text = id === 'acct' ? (pfWait() ? '' : acctBrief().text) : (API.glance || {}).speech || '';
    if (!text) return;
    hush(); S.hsay = id; const q = S.typedQuiet; S.typedQuiet = false;
    say(text, () => { if (S.hsay === id) { S.hsay = null; (S.hsHeard = S.hsHeard || {})[id] = 1; } render(); });
    S.typedQuiet = q; render(); return; }
  if (d.act === 'acctsay') { if (pfWait()) return; const r = acctBrief(); if (S.ring) accept(); if (!S.talk) openTalk(null); S.screen = 'talk'; S.noti = null; bargeIn(); const T = S.talk; S.typedQuiet = false; T.me = '오늘 내 계좌 어때?'; T.log.push({ u: T.me }); T.nextView = r.view; answer(r.text); return; }
  if (d.say) { submit(d.say); return; }
  if (d.tsay != null) { const i = +d.tsay, L = S.thread === 'cur' && S.talk ? S.talk.log : (pastLoad().find(p => p.t0 === S.thread) || { log: [] }).log, m = L[i];
    if (S.tsay === i && S.speaking) { hush(); S.speaking = false; S.tsay = null; render(); return; }
    if (m && m.a) { hush(); S.tsay = i; const q = S.typedQuiet; S.typedQuiet = false; say(m.a, () => { if (S.tsay === i) S.tsay = null; render(); }); S.typedQuiet = q; render(); } return; }
  if (d.bslot) { S.bslot = d.bslot === (API.on ? realSlot() : '') ? null : d.bslot; render(); return; }
  if (d.replay) { startBrief(d.replay); return; }
  if (d.thread) { S.newMsg = false; S.ktab = 'talk'; S.thread = d.thread === 'cur' ? 'cur' : +d.thread; render(); const bd = $('scr').querySelector('.body'); if (bd) bd.scrollTop = bd.scrollHeight; return; }
  if (d.pv) { const [k, i] = d.pv.split(':'), x = (k === 'brief' ? PV._brief : PV._alert || [])[+i]; if (x) playOne(x.speech); return; }
  if (d.bday) { S.bday = d.bday; render(); return; }
  if (d.ezsay != null) { const L = S.thread === 'cur' && S.talk ? S.talk.log : (pastLoad().find(p => p.t0 === S.thread) || { log: [] }).log, m = L[+d.ezsay]; if (m && m.a) playOne(m.a); return; }
  if (d.relog != null && S.talk) { bargeIn(); const m = S.talk.log[+d.relog]; if (m && m.a) { S.talk.cap = m.a; render(); say(m.a, render); } return; }
  if (d.act === 'alertclose') { const f = S.alertFrom || { screen: 'air', ktab: 'home' }; S.alertFrom = null; S.screen = f.screen === 'air' || f.screen === 'setup' || f.screen === 'home' ? f.screen : 'air'; S.ktab = f.ktab && f.ktab !== 'alert' ? f.ktab : 'home'; if (f.ssub !== undefined) S.ssub = f.ssub; render(); return; }
  if (d.act === 'alecancel') { S.alEdit = null; render(); return; }
  if (d.aledit) { const al = S.set.alarms[d.aledit], wkd = SL[d.aledit].day === '평일'; S.alEdit = { k: d.aledit, t: al.t, days: (al.days || (wkd ? S.set.days : ['토', '일'].filter(x => d.aledit === 'sat' ? x === '토' : x === '일'))).slice(), call: al.call !== false, snooze: !!al.snooze }; render(); const b = $('scr').querySelector('.body'); if (b) b.scrollTop = 0; return; }
  if (d.aled && S.alEdit) { const L = S.alEdit.days, i = L.indexOf(d.aled); i >= 0 ? L.splice(i, 1) : L.push(d.aled); L.sort((x, y) => DAYS.indexOf(x) - DAYS.indexOf(y)); render(); return; }
  if (d.aleo && S.alEdit) { S.alEdit[d.aleo] = !S.alEdit[d.aleo]; render(); return; }
  if (d.act === 'alesave' && S.alEdit) { const e = S.alEdit, al = S.set.alarms[e.k]; al.t = e.t; al.days = e.days.slice(); al.call = e.call; al.snooze = e.snooze; al.on = true; S.alEdit = null; S.note = SL[e.k].label + ' 알람을 ' + e.t + '로 저장했어요.'; render(); setTimeout(() => { S.note = ''; render(); }, 2500); return; }
  if (d.alon) { S.set.alarms[d.alon].on = !S.set.alarms[d.alon].on; render(); return; }
  if (d.info) { S.set.info[d.info] = !S.set.info[d.info]; S.rows = null; try { localStorage.setItem('kiba-info', JSON.stringify(S.set.info)); } catch (x) { } uiSave(); render(); return; }
  if (d.opt) { S.set[d.opt] = !S.set[d.opt]; if (d.opt === 'aec') { try { localStorage.setItem('kiba-aec', S.set.aec ? '1' : '0'); } catch (x) { } } if (d.opt === 'spkOnly') { try { localStorage.setItem('kiba-spk2', S.set.spkOnly ? '1' : '0'); } catch (x) { } } if (d.opt === 'bgListen') { try { localStorage.setItem('kiba-bg', S.set.bgListen ? '1' : '0'); } catch (x) { } uiSave(); } if (d.opt === 'voiceBarge' && !S.set.voiceBarge) contStop(); if (d.opt === 'voiceOnly') { try { const v = JSON.parse(localStorage.getItem('kiba-voice') || 'null'); if (v) { v.on = !!S.set.voiceOnly; localStorage.setItem('kiba-voice', JSON.stringify(v)); } } catch (x) { } } render(); return; }
  if (d.act === 'wledit') { S.wlEdit = !S.wlEdit; render(); return; }
  if (d.hx) { S.hx = S.hx === d.hx ? null : d.hx; render(); return; }
  if (d.pvs) { playOne(d.pvs); return; }
  if (d.wl) { const L = S.set.watchList, i = L.indexOf(d.wl); i >= 0 ? L.splice(i, 1) : L.push(d.wl); S.rows = null; wlSave(); render(); return; }
  if (d.wladd) { const L = S.set.watchList; if (L.length < 10 && !L.includes(d.wladd)) { L.push(d.wladd); S.set.wlNames = Object.assign({}, S.set.wlNames, { [d.wladd]: d.wlname || d.wladd }); S.rows = null; wlSave(); } render(); return; }
  if (d.dayc) { const L = S.set.days, i = L.indexOf(d.dayc); i >= 0 ? L.splice(i, 1) : L.push(d.dayc); render(); return; }
  if (d.act === 'nowtab') { S.nowTab = d.k; renderPhone(); return; }
  if (d.opin) { pinKey(d.opin); return; }
  if (d.act === 'pinx') { pinClose(); return; }
  if (d.act === 'pinchg') { pinOpen('old'); return; }
  if (d.order) { openOrder(d.order); return; }
  if (S.order && S.screen === 'order') {
    const o = S.order, s = A.find(o.code);
    if (/^(oside|otype|oprice|oq|op|opct)$/.test(Object.keys(d)[0] || '') || /^(oconfirm|osend)$/.test(d.act || '')) o.taps++;
    if (d.oside) { oSet({ side: d.oside, qty: 0, sheet: null }); return; }
    if (d.otype) { oSet({ type: d.otype }); return; }
    if (d.oprice) { oSet({ type: 'limit', price: +d.oprice }); return; }
    if (d.oq) { oSet({ qty: (o.qty || 0) + (+d.oq) }); return; }
    if (d.op) { const t = otick(o.price); oSet({ price: Math.max(t, o.price + t * (+d.op)) }); return; }
    if (d.opct) { oSet({ qty: Math.floor(oMax(o, s) * (+d.opct) / 100) }); return; }
  }
  const a = d.act;
  if (a === 'mic') { S.autoMiss = 0; listen(); }
  else if (a === 'easy') { easySwitch(!ywEasy()); }
  else if (a === 'micok') { if (!(NATIVE && window.KIBA_MIC && nativeMsg('mic', 'ask'))) micAsk(); }  // 앱이 옛 버전이면(KIBA_MIC 없음) 웹 방식으로
  else if (a === 'micset') nativeMsg('mic', 'settings');
  else if (a === 'micback') { S.micGuide = null; S.screen = 'home'; render(); }
  else if (a === 'micx') { S.micGuide = null; render(); }
  else if (a === 'micguide') { S.micGuide = 'tip'; render(); }
  else if (a === 'whisper') { S.set.whisper = S.set.whisper === false; try { localStorage.setItem('kiba-wh', S.set.whisper ? '1' : '0'); } catch (x) { } uiSave(); if (!S.set.whisper) whStop(); render(); }
  else if (a === 'reheard') { S.interim = ''; render(); }
  else if (a === 'ezmode') { const ks = Object.keys(ML); setMode(ks[(ks.indexOf(S.mode) + 1) % ks.length]); }
  else if (a === 'ezrate') { const R = [0.85, 1.0, 1.15], i = R.findIndex(r => Math.abs(r - S.set.rate) < 0.08); S.set.rate = R[(i + 1) % R.length]; render(); }
  else if (a === 'snooze') { const k = S.ring; stopRing(); S.ring = null; S.screen = 'air'; S.note = '10분 뒤에 다시 알려 드릴게요.'; render(); setTimeout(() => { if (!S.talk && !S.ring) { S.ring = k; S.screen = 'call'; startRing(); render(); } }, 600000); }
  else if (a === 'demoalert') { demoAlert(); }
  else if (a === 'admtoggle') { S.admOpen = !S.admOpen; }
  else if (a === 'admunlock') { S.orderLock = 0; try { localStorage.removeItem('kiba-olock'); } catch (e) { } (API.on ? admPost('/v1/admin/order-unlock', '주문 잠금을 풀었어요') : Promise.resolve(kToast('주문 잠금을 풀었어요'))).then(() => render()); }
  else if (a === 'admpin') { OTOK.t = ''; admPost('/v1/admin/order-pin-reset', '주문 비밀번호를 0000으로 되돌렸어요').then(ok => { if (ok) { S.pinDefault = true; S.orderLock = 0; try { localStorage.removeItem('kiba-olock'); } catch (e) { } } render(); }); }
  else if (a === 'admtok') { OTOK.t = ''; OTOK.exp = 0; kToast('다음 주문부터 다시 인증해요'); }
  else if (a === 'admbrief') { startBrief(b.dataset.k); }
  else if (a === 'admredeliver') { admPost('/v1/users/' + API.user + '/reset-delivered', '오늘 브리핑을 처음부터 다시 만들어요').then(() => { S.rows = null; S.bHeard = {}; render(); }); }
  else if (a === 'admwake') { try { NSTT.postMessage({ cmd: 'wake' }); kToast('호출어 모델을 다시 받는 중이에요'); } catch (e) { } }
  else if (a === 'silinfo') { S.silentHits = 0; silentCheckNow(); kToast('아이폰이 무음 모드라 키바도 글자로만 답해요. 옆면 스위치를 끄면 다시 소리로 읽어요'); }  // 무음 표시를 누르면 뜻을 알려 주고 바로 다시 확인 (스위치를 껐는데 남아 있던 표시가 곧 사라지게)
  else if (a === 'admsilent') { window.kibaSilent(!S.silent); kToast(S.silent ? '무음 모드로 흉내 내요' : '무음 모드를 풀었어요'); render(); }
  else if (a === 'admhealth') { fetch('/health').then(r => r.json()).then(h => { const sr = h.sources || {}; API.bud = h.budget || API.bud; if (S.screen === 'setup') render(); kToast(admSrc(sr) + (h.wake_thr ? ' · 호출어 기준 ' + JSON.stringify(h.wake_thr).replace(/[{}"]/g, '') : '')); }).catch(() => kToast('서버에 연결하지 못했어요')); }
  else if (a === 'admreload') { location.reload(); }
  else if (a === 'talknow') { S.noti = null; if (!S.talk) { openTalk(null); S.talk.cap = '듣고 있어요. 말씀하세요.'; } listen(); }
  else if (a === 'calm') { calmSet(!S.set.calm); kToast(S.set.calm ? '크고 간편한 화면을 켰어요' : '크고 간편한 화면을 껐어요'); render(); }
  else if (a === 'admasr') { asrStart(); }
  else if (a === 'admlm') { const on = localStorage.getItem('kiba-lm') !== '1'; try { localStorage.setItem('kiba-lm', on ? '1' : '0'); } catch (x) { } S.lmAsk = true; try { NSTT.postMessage({ cmd: 'lm', on }); if (on && (!S.lm || S.lm.state === 'error')) NSTT.postMessage({ cmd: 'lmload' }); } catch (e) { } render(); }
  else if (a === 'listentog') { listenSet(!S.set.voiceBarge, true); }
  else if (a === 'micbadge') { if (micOk() && S.micNoInput) { S.micNoInput = false; S.note = '마이크를 다시 켜 볼게요. 다른 앱이 마이크를 쓰고 있으면 닫아 주세요.'; render(); setTimeout(() => { S.note = ''; render(); }, 3000); if (S.wakeOn) wakeOff(''); setTimeout(wakeOn, 300); } else if (!micOk()) { S.micGuide = NATIVE ? (micDen() ? 'deny' : 'ask') : (MICPERM === 'denied' ? 'deny' : 'ask'); render(); } else if (!S.wakeOn) wakeOn(); else { S.note = '마이크가 켜져 있어요. “키바야”라고 불러 보세요.'; render(); setTimeout(() => { S.note = ''; render(); }, 2500); } }
  else if (a === 'wake') { S.wakeOn ? wakeOff('호출어 대기를 껐어요.') : wakeOn(); }
  else if (a === 'accept') accept();
  else if (a === 'decline') decline();
  else if (a === 'end') { quitHear(); endTalk(); }
  else if (a === 'livelisten') { const L = S.live; S.live = null; if (!S.talk) openTalk(null); submit(L.name + ' 왜 ' + (L.change_rate > 0 ? '올랐어' : '떨어졌어')); }
  else if (a === 'ohome') { oHome(); }
  else if (a === 'oback') { hush(); const b = S.order && S.order.back; S.order = null; if (S.listening) { S.listening = false; try { DICT && DICT.stop().catch(() => { }); } catch (x) { } } S.screen = b === 'talk' && S.talk ? 'talk' : b && b !== 'order' ? b : 'air'; render(); setTimeout(standbyOn, 300); }  // 키바로 돌아오면 다시 "키바야" 대기
  else if (a === 'oconfirm') { if (S.order.qty > 0) { S.order.sheet = 'confirm'; renderPhone(); } }
  else if (a === 'osheetx') { S.order.sheet = null; renderPhone(); }
  else if (a === 'osend') { if (OMOCK()) oAuth(oSend); else { S.order.sheet = 'done'; renderPhone(); } }
  else if (a === 'okeep') { OTOK.keep = !!b.checked; if (!OTOK.keep) OTOK.t = ''; }
  else if (a === 'ocancel') oCancel();
  else if (a === 'vpenroll') { if (!VP.enroll) vpEnroll(); }
  else if (a === 'vptest') { if (!(VP.test && VP.test.rec)) vpTest(); }
  else if (a === 'vpdel') vpDel();
  else if (a === 'kstop') { if (S.speaking || (S.talk && S.talk.playing)) { bargeIn(); if (S.talk) S.talk.cap = S.talk.cap; render(); } else { quitHear(); endTalk(); } }
  else if (a === 'ezrank') { S.ezRank = d.v; render(); }
  else if (a === 'acct') { S.acctOpen = !S.acctOpen; render(); }
  else if (a === 'hideamt') { S.hideAmt = !S.hideAmt; render(); }
  else if (a === 'ansstop') { const T = S.talk; hush(); S.speaking = false; S.readHold = true; if (T) { T.sayit = false; if (T.sayQ != null) S.typedQuiet = T.sayQ; } render(); }
  else if (a === 'bstop') { const T = S.talk; if (T) { T.playing = false; T.resumeAt = null; } hush(); S.speaking = false; render(); }
  else if (a === 'kend') { quitHear(); endTalk(); }
  else if (a === 'kbd') { const on = document.documentElement.classList.toggle('kbd'); if (on) { if (S.listening) { if (S.talk && /^듣고 있어요/.test(S.talk.cap || '')) S.talk.cap = '글로 물어보세요.'; quitHear(); } hush(); $('txt').focus(); } render(); }
  else if (a === 'talktype') { S.noti = null; if (!S.talk) { openTalk(null); S.talk.cap = '궁금한 걸 글자로 써 주세요.'; } S.screen = 'talk'; document.documentElement.classList.add('kbd'); render(); setTimeout(() => $('txt').focus(), 50); }
  else if (a === 'remode') { const T = S.talk, q = T && [...T.log].reverse().find(m => m.u); if (q) { S.modeOnce = S.mode === 'easy' ? 'normal' : 'easy'; submit(q.u); } }
  else if (a === 'sayit') { if (S.talk && S.talk.sayit && S.speaking) { hush(); S.speaking = false; S.talk.sayit = false; if (S.talk.sayQ != null) S.typedQuiet = S.talk.sayQ; render(); } else if (S.talk) { const T = S.talk, q = S.typedQuiet; T.sayQ = q; S.typedQuiet = false; T.sayit = true; say(T.lastSay || T.cap, () => { T.sayit = false; S.typedQuiet = q; render(); }); render(); } }
  else if (a === 'pfref') livePoll(true);
  else if (a === 'chart') chartToggle(b.dataset.code);
  else if (a === 'chartp') { if (S.chart && S.chart.p !== b.dataset.k) chartLoad(S.chart.code, b.dataset.k); }
  else if (a === 'tonew') { S.newMsg = false; const ob = $('scr').querySelector('.kthread'); if (ob) ob.scrollTo({ top: ob.scrollHeight, behavior: 'smooth' }); renderPhone(); }
  else if (a === 'talknew') { if (S.talk) endTalk(); S.thread = null; openTalk(null); S.talk.cap = '듣고 있어요. 말씀하세요.'; listen(); }
  else if (a === 'wrec') { S.note = ''; wrecStart(b.dataset.lb); }
  else if (a === 'wrecstop') wrecStop();
  else if (a === 'acctsort') { S.acctSort = b.dataset.k; render(); }
  else if (a === 'acctall') { S.acctAll = !S.acctAll; render(); }
  else if (a === 'accto') { S.acctOpen = !S.acctOpen; if (!S.acctOpen && S.hsay === 'acct' && S.speaking) hush(); render(); }
  else if (a === 'ofill') { const o = S.order; if (o && o.sent) oFillCheck(o, 4); }
  else if (a === 'ssub') { S.ssub = b.dataset.sub; S.note = ''; if (S.ssub === 'wake') wrecCount(); render(); const bd = $('scr').querySelector('.body'); if (bd) bd.scrollTop = 0; }
  else if (a === 'ssubx') { S.ssub = null; S.note = ''; render(); }
  else if (a === 'watchset') { S.note = '워치 설정은 애플워치의 KIBA 앱에서 바꿀 수 있어요.'; render(); }
  else if (a === 'threadx') { S.thread = null; S.delAsk = null; render(); }
  else if (a === 'threaddel') { S.delAsk = S.thread; render(); }
  else if (a === 'delall') { S.delAsk = 'all'; render(); }
  else if (a === 'delno') { S.delAsk = null; render(); }
  else if (a === 'delyes') { pastDel(S.delAsk); if (S.delAsk !== 'all') S.thread = null; S.delAsk = null; render(); }
  else if (a === 'kfold') { S.screen = 'air'; S.ktab = 'home'; render(); }
  else if (a === 'tapstop') { if (S.speaking || (S.talk && S.talk.playing)) { S.autoMiss = 0; listen(); } }
  else if (a === 'liveclose') { S.live = null; render(); }
  else if (a === 'notilisten') { S.noti = null; startBrief('work'); }
  else if (a === 'notilater') { S.noti = null; logHist('work', '놓침'); render(); }
  else if (a === 'preview') say('안녕하세요, 저는 키바예요. 이 목소리와 속도로 브리핑해 드릴게요.', render);
  else if (a === 'noise') { micStart(true); }
  else if (a === 'sound') { S.sound = !S.sound; if (!S.sound) { hush(); stopRing(); } render(); }
});
document.addEventListener('input', e => {
  const t = e.target; if (!S.order || (t.id !== 'oqty' && t.id !== 'oprice')) return;
  const n = parseInt(String(t.value).replace(/[^0-9]/g, ''), 10) || 0, o = S.order, s = A.find(o.code);
  if (!o.typed) { o.typed = true; o.taps++; }
  if (t.id === 'oqty') o.qty = Math.min(n, oMax(o, s)); else { o.price = n; o.typed = true; }
  const p = o.type === 'market' ? A.priceAt(s, snap()) : o.price, el = document.getElementById('oamt'); if (el) el.textContent = owon(p * o.qty) + '원';
  const b = document.querySelector('#scr [data-act=oconfirm]'); if (b) b.disabled = !(o.qty > 0);
});
document.addEventListener('change', e => {
  const t = e.target;
  if (t.dataset.ale && S.alEdit) { const e = S.alEdit, sel = n => (document.querySelector('[data-ale="' + n + '"]') || {}).value; let h = +sel('h') % 12; if (sel('ap') === 'pm') h += 12; e.t = String(h).padStart(2, '0') + ':' + String(+sel('m')).padStart(2, '0'); render(); return; }
  if (t.dataset.al) { S.set.alarms[t.dataset.al].t = t.value || S.set.alarms[t.dataset.al].t; render(); }
  else if (t.id === 'oqty' || t.id === 'oprice') { const o = S.order; if (t.id === 'oprice') { const tk = otick(o.price || 1); o.price = Math.max(tk, Math.round(o.price / tk) * tk); t.value = owon(o.price); } else t.value = o.qty || ''; const el = document.getElementById('oamt'); if (el) el.textContent = owon((o.type === 'market' ? A.priceAt(A.find(o.code), snap()) : o.price) * o.qty) + '원'; }
  else if (t.id === 'voice') { S.set.voice = t.value; if (API.evs && API.evs.length) { try { localStorage.setItem('kiba-ev', t.value); } catch (x) { } bargeIn && bargeIn(); say('안녕하세요, 저는 키바예요. 이 목소리로 브리핑해 드릴게요.', render); } }
  else if (t.id === 'wf') S.set.workFrom = t.value;
  else if (t.id === 'wt') S.set.workTo = t.value;
});
document.addEventListener('input', e => {
  if (e.target.id === 'wlq') { S.wlQ = e.target.value.trim(); clearTimeout(S.wlT); if (!S.wlQ) { S.wlRes = null; render(); return; }
    S.wlT = setTimeout(() => { const q = S.wlQ; if (API.on) { S.wlBusy = true; fetch('/v1/stocks/search?q=' + encodeURIComponent(q), { headers: apiH() }).then(r => r.ok ? r.json() : null).then(j => { if (q === S.wlQ) { S.wlRes = j ? j.items : []; S.wlBusy = false; render(); keepWlq(); } }).catch(() => { S.wlBusy = false; }); }
      else { S.wlRes = WL.filter(([c, n]) => n.includes(q)).map(([code, name]) => ({ code, name })); render(); keepWlq(); } }, 250); return; }
  if (e.target.id === 'rate') { S.set.rate = +e.target.value; $('ratev').textContent = S.set.rate.toFixed(2) + '배'; } });
$('snapf').addEventListener('change', e => { const f = e.target.files && e.target.files[0]; if (!f) return; f.text().then(t => useSnap(t, true)); e.target.value = ''; });
$('snapp').addEventListener('click', () => useSnap($('snapt').value, true));
$('snapr').addEventListener('click', () => { A.resetSnapshot(); S.snapAt = ''; S.rows = null; try { localStorage.removeItem('kiba-snap'); } catch (e) { } render(); });
try { const sv = localStorage.getItem('kiba-snap'); if (sv) useSnap(sv, false); } catch (e) { }
document.addEventListener('submit', e => { if (e.target.id !== 'kcomp') return; e.preventDefault(); const t = $('kctxt'), v = (t.value || '').trim(); if (!v) return; t.blur(); if (S.thread !== 'cur' && S.talk) endTalk(); S.thread = null; S.typedQuiet = true; submit(v); });
$('form').addEventListener('submit', e => { e.preventDefault(); const t = $('txt'); const v = t.value; t.value = ''; if (String(v).trim()) S.typedQuiet = true; submit(v); });
try { speechSynthesis.onvoiceschanged = () => { renderEng(); if (S.screen === 'setup') renderPhone(); }; } catch (e) { }
// ---------- 시작 화면: 영웅문S#을 켜는 것부터 (앱을 새로 열 때 한 번, 누르면 바로 넘어감)
(function launch() {
  if (window.claude || /[?&]nosplash=1/.test(location.search)) return;
  try { if (sessionStorage.getItem('kiba-launched')) return; sessionStorage.setItem('kiba-launched', '1'); } catch (e) { }
  S.screen = 'home';
  const el = document.createElement('div'); el.className = 'ksplash'; el.setAttribute('aria-label', '영웅문S# 시작 화면');
  el.innerHTML = `<div class="ksp-top"><p>바쁜 출근길, 화면 대신 <b>귀로!</b></p><h1>투자 비서 <em>키바</em></h1></div>
  <div class="ksp-art"><span class="ksp-say"><span class="ksp-wv" aria-hidden="true"><i></i><i></i><i></i></span>오늘 내 종목, 들려드릴게요</span><img src="kiba-hello.png" alt="" width="230" height="227"></div>
  <div class="ksp-bot"><b>키움증권</b></div>`;
  $('phone').appendChild(el);
  const go = () => { if (el.dataset.out) return; el.dataset.out = '1'; el.classList.add('out'); setTimeout(() => el.remove(), 260); };
  el.addEventListener('pointerdown', go); setTimeout(go, 1800);
})();
if (/[?&]calm=1/.test(location.search)) calmSet(true); else calmApply();
render();
if (window.claude && window.claude.use) {
  window.claude.use('dictation').then(x => { if (x) { DICT = x; wireDict(); render(); } }).catch(() => { });
  window.claude.use('tts').then(x => { if (x) { TTSC = x; try { x.onLine(({ id }) => { const T = S.talk; if (T && T.playing && id != null && +id !== T.i) showSeg(+id); }); x.onState(({ state }) => { const sp = state !== 'idle'; if (sp !== S.speaking) { S.speaking = sp; renderPhone(); renderWatch(); } }); } catch (e) { } render(); } }).catch(() => { });
  window.claude.use('sample').then(x => { if (x) { SAMPLE = x; renderEng(); } }).catch(() => { });
}
/* 휴대폰 시연 앱: 글자 입력 토글, 화면 꺼짐 방지, 오프라인 캐시(서버나 HTTPS로 열었을 때만) */
if (document.documentElement.classList.contains('app')) {
  const kb = document.createElement('button');
  kb.className = 'kbdbtn'; kb.type = 'button'; kb.setAttribute('aria-label', '글자로 말하기 열기'); kb.textContent = 'Aa';
  kb.addEventListener('click', () => { const on = document.documentElement.classList.toggle('kbd'); kb.setAttribute('aria-label', on ? '글자 입력 닫기' : '글자로 말하기 열기'); if (on) $('txt').focus(); });
  document.body.appendChild(kb);
  $('form').addEventListener('submit', () => document.documentElement.classList.remove('kbd'));
  let lock = null;
  const keepAwake = () => { try { if (navigator.wakeLock && document.visibilityState === 'visible') navigator.wakeLock.request('screen').then(l => { lock = l; }).catch(() => { }); } catch (e) { } };
  keepAwake(); document.addEventListener('visibilitychange', keepAwake);
}
if ('serviceWorker' in navigator && !window.claude && (location.protocol === 'https:' || location.hostname === 'localhost')) {
  navigator.serviceWorker.register('sw.js').catch(() => { });
}
}
