// KIWOOM AIR 앱 프로토타입. 같은 서버의 /v1 API를 그대로 호출한다.
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const USER = 'demo';

// ---------- 아이콘 (선 아이콘, currentColor) ----------
const P = {
  home: '<path d="M3 11.5 12 4l9 7.5"/><path d="M5.5 10v9.5h13V10"/><path d="M10 19.5v-5h4v5"/>',
  chat: '<path d="M4 5h11a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H9l-4 3v-3H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z"/><path d="M17 9h3a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-1v3l-4-3h-3"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  bell: '<path d="M6 16V11a6 6 0 1 1 12 0v5l1.5 2h-15z"/><path d="M10 20.5a2 2 0 0 0 4 0"/>',
  gear: '<circle cx="12" cy="12" r="3.2"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1"/>',
  news: '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M8 8.5h8M8 12h8M8 15.5h5"/>',
  bulb: '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z" fill="currentColor"/>',
  live: '<circle cx="12" cy="12" r="1.8" fill="currentColor"/><path d="M8.5 8.5a5 5 0 0 0 0 7M15.5 8.5a5 5 0 0 1 0 7M5.6 5.6a9 9 0 0 0 0 12.8M18.4 5.6a9 9 0 0 1 0 12.8"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  won: '<circle cx="12" cy="12" r="9"/><path d="M7.5 8.5l2 7 2.5-6 2.5 6 2-7M7 11.5h10"/>',
  spark: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z" fill="currentColor"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z" fill="currentColor"/>',
  twin: '<rect x="3" y="7" width="13" height="13" rx="3"/><path d="M8 7V6a3 3 0 0 1 3-3h7a3 3 0 0 1 3 3v7a3 3 0 0 1-3 3h-2"/>',
  watch: '<rect x="6" y="6" width="12" height="12" rx="3.5"/><path d="M9 6l.6-3h4.8l.6 3M9 18l.6 3h4.8l.6-3"/>',
  phone: '<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/>',
  buds: '<path d="M7 4a3 3 0 0 0-3 3v2a3 3 0 0 0 3 3v8M17 4a3 3 0 0 1 3 3v2a3 3 0 0 1-3 3v8"/>',
  bolt: '<path d="M13 2 4 14h7l-1 8 9-12h-7z" fill="currentColor"/>',
  info: '<circle cx="12" cy="12" r="9.5" fill="currentColor"/><path d="M12 11v6M12 7.5v.5" stroke="#fff"/>',
  shield: '<path d="M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>',
  lock: '<rect x="5" y="10.5" width="14" height="10" rx="2.5" fill="currentColor"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/>',
  filter: '<path d="M4 5h16l-6 7.5V19l-4 2v-8.5z"/>',
  repeat: '<path d="M17 2.5l3 3-3 3"/><path d="M4 11.5v-1a5 5 0 0 1 5-5h11M7 21.5l-3-3 3-3"/><path d="M20 12.5v1a5 5 0 0 1-5 5H4"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  back: '<path d="M15 5l-7 7 7 7"/>',
  mic: '<rect x="9" y="3" width="6" height="11" rx="3" fill="currentColor"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  play: '<path d="M7 4.5v15l12-7.5z" fill="currentColor"/>',
  phone2: '<path d="M5 3.5h3.5l2 5-2.5 1.5a11 11 0 0 0 6 6l1.5-2.5 5 2V19a2 2 0 0 1-2 2A17 17 0 0 1 3 5.5a2 2 0 0 1 2-2z" fill="currentColor"/>',
  pulse: '<path d="M3 12h4l2-5 4 10 2-5h6"/>',
  check: '<path d="M12 2l2.4 2 3.1-.3.9 3 2.7 1.6-1 3 1 3-2.7 1.6-.9 3-3.1-.3L12 22l-2.4-2-3.1.3-.9-3L2.9 15.7l1-3-1-3 2.7-1.6.9-3 3.1.3z" fill="currentColor"/><path d="M8 12l2.8 2.8L16 9.5" stroke="#fff"/>',
  bubble: '<path d="M4 5h16a1.5 1.5 0 0 1 1.5 1.5v9A1.5 1.5 0 0 1 20 17H9l-5 4v-4a1.5 1.5 0 0 1-1.5-1.5v-9A1.5 1.5 0 0 1 4 5z" fill="currentColor"/><path d="M7.5 10h9M7.5 13h6" stroke="#fff"/>',
  help: '<circle cx="12" cy="12" r="9.5" fill="currentColor"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .8-1 1.5v.7M12 17v.3" stroke="#fff"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  menu: '<path d="M4 6.5h16M4 12h16M4 17.5h16"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
  star: '<path d="M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.8L12 16.9 6.8 19.6l1-5.8-4.3-4.1 5.9-.8z"/>',
  skip: '<path d="M4 5v14l8-7zM12 5v14l8-7z" fill="currentColor"/>',
  stop: '<rect x="5.5" y="5.5" width="13" height="13" rx="2.5" fill="currentColor"/>',
  status: '<g fill="currentColor"><rect x="0" y="9" width="3" height="5" rx="1"/><rect x="5" y="6" width="3" height="8" rx="1"/><rect x="10" y="3" width="3" height="11" rx="1"/><rect x="15" y="0" width="3" height="14" rx="1" opacity=".35"/>' +
    '<path d="M33 3.5a10 10 0 0 1 13 0l-1.6 1.7a7.6 7.6 0 0 0-9.8 0zM36 6.8a5.6 5.6 0 0 1 7 0l-1.6 1.7a3.3 3.3 0 0 0-3.8 0zM39.5 10.5l-1.4 1.5 1.4 1.5 1.4-1.5z"/>' +
    '<rect x="52" y="1" width="18" height="12" rx="3.5" fill="none" stroke="currentColor" stroke-width="1.2" opacity=".5"/><rect x="54" y="3" width="12" height="8" rx="2"/></g>',
};
function paintIcons(root = document) {
  root.querySelectorAll('svg[data-i]:not([data-done])').forEach(s => {
    const k = s.dataset.i;
    s.setAttribute('viewBox', k === 'status' ? '0 0 72 14' : '0 0 24 24');
    s.setAttribute('fill', 'none'); s.setAttribute('stroke', 'currentColor');
    s.setAttribute('stroke-width', '1.8'); s.setAttribute('stroke-linecap', 'round'); s.setAttribute('stroke-linejoin', 'round');
    s.innerHTML = P[k] || ''; s.dataset.done = 1;
  });
}
paintIcons();

// ---------- 서버 ----------
async function api(path, opt = {}) {
  const tok = localStorage.getItem('air_token');
  const r = await fetch(path, { ...opt, headers: { 'Content-Type': 'application/json', ...(tok ? { Authorization: `Bearer ${tok}` } : {}) } });
  if (!r.ok) throw new Error(`${r.status}`);
  return r.json();
}
const toast = msg => { const t = $('#toast'); t.textContent = msg; t.classList.add('on'); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove('on'), 2200); };

// ---------- 공통 ----------
const won = n => n >= 1e8 ? `${(n / 1e8).toFixed(2)}억 원` : `${Math.round(n / 1e4).toLocaleString()}만 원`;
const sign = r => `${r > 0 ? '+' : ''}${r.toFixed(2)}%`;
const cls = r => r > 0 ? 'up' : r < 0 ? 'down' : '';
const SLOT = { morning: '아침 브리핑', lunch: '점심 브리핑', close: '장 마감 브리핑', night: '취침 전 브리핑', weekend: '주말 브리핑' };
const SLOT_DESC = { morning: '밤사이 해외 증시 · 보유 종목 · 오늘 일정', lunch: '오전 시장 · 보유 자산 변동', close: '장 마감 현황 · 오늘 투자 결과',
  night: '미국 증시 · 관심 종목', weekend: '주간 자산 변동 · 다음 주 일정' };
const slotOf = (t, weekend) => { if (weekend) return 'weekend'; const h = +t.slice(0, 2); return h < 10 ? 'morning' : h < 15 ? 'lunch' : h < 21 ? 'close' : 'night'; };
const KIND = { summary: ['요약', '#eef0ff', '#4b52d6'], impact: ['자산 영향', '#fff0f3', '#e8344e'], anomaly: ['이상 변동', '#fff4e5', '#e07b00'],
  disclosure: ['공시', '#eaf6ff', '#0a7bd6'], news: ['뉴스', '#effaf1', '#1f9a49'], overseas: ['해외', '#f3eeff', '#6c4cf5'],
  schedule: ['일정', '#f2f2f7', '#55555a'], weekly: ['주간', '#fff0fa', '#c2187a'] };
const tick = () => { const d = new Date(), s = `${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`; $('#clock').textContent = s; $('#wclock').textContent = s; };
tick(); setInterval(tick, 20000);

// ---------- 탭 이동 ----------
function go(tab) {
  $$('.page').forEach(p => p.classList.toggle('on', p.id === `p-${tab}`));
  $$('#tabbar button').forEach(b => b.classList.toggle('on', b.dataset.go === tab));
  $('#composer').classList.toggle('on', tab === 'chat' && $('#chatThread').style.display !== 'none'); mts.fab();
  ({ home: loadHome, alert: loadAlerts, brief: renderSlots })[tab]?.();
}
document.addEventListener('click', e => {
  const g = e.target.closest('[data-go]'); if (g) go(g.dataset.go);
  const l = e.target.closest('[data-live]'); if (l) live.open({});
});

// ---------- 설정 (서버 저장) ----------
let S = { weekday_alarms: ['07:00', '12:10', '18:30', '23:00'], weekend_alarms: ['10:00'], watchlist: [], mode: 'normal', voice: 'default', speech_rate: 1, alerts_enabled: true };
let saveT;
const saveSettings = () => { clearTimeout(saveT); saveT = setTimeout(() => api(`/v1/users/${USER}/settings`, { method: 'PUT', body: JSON.stringify(S) }).catch(() => toast('저장 실패')), 400); };
const MODE = { easy: ['쉬움', '전문 용어를 풀어서 천천히 설명해요'], normal: ['일반', '핵심 숫자와 함께 설명해요'], investor: ['투자자', '군더더기 없이 숫자 위주로 말해요'] };
const offAlarms = new Set(JSON.parse(localStorage.getItem('air_off') || '[]'));

function renderSettings() {
  const times = (key, box) => {
    box.innerHTML = S[key].map((t, i) => `<input type="time" value="${t}" data-k="${key}" data-i="${i}">`).join('') + `<button class="add" data-addt="${key}">＋</button>`;
  };
  times('weekday_alarms', $('#wdTimes')); times('weekend_alarms', $('#weTimes'));
  $$('#modeSeg button').forEach(b => b.classList.toggle('on', b.dataset.m === S.mode));
  $('#modeDesc').textContent = MODE[S.mode][1]; $('#modeLabel').textContent = `설명: ${MODE[S.mode][0]}`;
  $('#rate').value = S.speech_rate; $('#rateVal').textContent = `${(+S.speech_rate).toFixed(1)}x`;
  $('#alertToggle').classList.toggle('on', S.alerts_enabled);
  $('#watchTags').innerHTML = S.watchlist.length ? S.watchlist.map((c, i) => `<span class="stock-tag">${esc(names[c] || c)}<button data-rm="${i}" aria-label="삭제">✕</button></span>`).join('')
    : '<small class="muted">관심 종목을 추가하면 브리핑에 함께 나와요</small>';
}
$('#p-set').addEventListener('change', e => {
  const t = e.target;
  if (t.type === 'time') { S[t.dataset.k][t.dataset.i] = t.value; S[t.dataset.k].sort(); saveSettings(); renderSettings(); }
});
$('#p-set').addEventListener('click', e => {
  const a = e.target.closest('[data-addt]'); if (a) { S[a.dataset.addt].push('09:00'); S[a.dataset.addt].sort(); saveSettings(); renderSettings(); }
  const m = e.target.closest('[data-m]'); if (m) { S.mode = m.dataset.m; saveSettings(); renderSettings(); }
  const r = e.target.closest('[data-rm]'); if (r) { S.watchlist.splice(+r.dataset.rm, 1); saveSettings(); renderSettings(); }
});
$('#rate').oninput = e => { S.speech_rate = +e.target.value; $('#rateVal').textContent = `${S.speech_rate.toFixed(1)}x`; saveSettings(); };
$('#alertToggle').onclick = () => { S.alerts_enabled = !S.alerts_enabled; saveSettings(); renderSettings(); };
$('#addStock').onsubmit = e => { e.preventDefault(); const v = $('#stockIn').value.trim(); if (!v) return; S.watchlist.push(v); $('#stockIn').value = ''; saveSettings(); renderSettings(); };
$('#modePill').onclick = () => { const ks = Object.keys(MODE); S.mode = ks[(ks.indexOf(S.mode) + 1) % 3]; saveSettings(); renderSettings(); toast(`설명 방식: ${MODE[S.mode][0]}`); };
$('#voiceTest').onclick = () => tts.say('안녕하세요, 키워바라예요. 오늘 보유 종목 평가금액은 천이백사십만 원이에요.');
$('#liveSet').onclick = () => { live.close(); go('set'); };
$('#ideaBtn').onclick = () => toast('필요한 기능을 알려주세요!');

// ---------- 음성 합성 (TTS) ----------
const tts = {
  voices: [],
  load() {
    const vs = speechSynthesis?.getVoices?.() || [];
    this.voices = vs.filter(v => v.lang.startsWith('ko'));
    const sel = $('#voiceSel');
    sel.innerHTML = `<option value="default">기본 목소리</option>` + this.voices.map(v => `<option ${v.name === S.voice ? 'selected' : ''}>${esc(v.name)}</option>`).join('');
  },
  say(text, onBoundary) {
    return new Promise(res => {
      if (!('speechSynthesis' in window)) return setTimeout(res, text.length * 85);
      speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = 'ko-KR'; u.rate = S.speech_rate;
      const v = this.voices.find(v => v.name === S.voice); if (v) u.voice = v;
      u.onboundary = onBoundary || null;
      let done = false; const fin = () => { if (!done) { done = true; clearTimeout(guard); res(); } };
      u.onend = fin; u.onerror = fin;
      const guard = setTimeout(fin, 4000 + text.length * 160 / S.speech_rate);  // 음성 엔진이 멈춰도 진행
      speechSynthesis.speak(u);
    });
  },
  stop() { if ('speechSynthesis' in window) speechSynthesis.cancel(); },
};
if ('speechSynthesis' in window) speechSynthesis.onvoiceschanged = () => tts.load();
$('#voiceSel').onchange = e => { S.voice = e.target.value; saveSettings(); };

// ---------- 홈 ----------
const names = {};
async function loadHome() {
  const next = nextAlarm();
  $('#nextTitle').textContent = `${next.today ? '오늘' : '내일'} ${next.time} ${SLOT[next.slot]}`;
  $('#nextSub').textContent = SLOT_DESC[next.slot] + ' · 탭해서 지금 듣기';
  try {
    const { holdings } = await api('/v1/portfolio');
    holdings.forEach(h => names[h.code] = h.name);
    const total = holdings.reduce((a, h) => a + h.value, 0);
    const today = holdings.reduce((a, h) => a + h.value * h.change_rate / (100 + h.change_rate), 0);
    const r = total ? today / (total - today) * 100 : 0;
    $('#assetCard').innerHTML = `<div class="asset-top"><b>${won(total)}</b><span class="${cls(r)}" style="font-weight:600">오늘 ${sign(r)}</span></div>
      <small class="muted">보유 ${holdings.length}종목 · 평가금액</small>` +
      holdings.slice(0, 4).map(h => `<div class="hold"><span>${esc(h.name)}</span><span><span class="${cls(h.change_rate)}">${sign(h.change_rate)}</span>
        <small class="muted" style="margin-left:8px">수익 ${sign(h.profit_rate)}</small></span></div>`).join('');
    renderSettings();
  } catch { $('#assetCard').innerHTML = '<div class="loading">서버에 연결하지 못했어요</div>'; }
}
function nextAlarm() {
  const now = new Date(), hm = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`;
  const we = d => d === 0 || d === 6, day = now.getDay();
  const list = (we(day) ? S.weekend_alarms : S.weekday_alarms).filter(t => !offAlarms.has(t));
  const t = list.find(t => t > hm);
  if (t) return { time: t, slot: slotOf(t, we(day)), today: true };
  const nd = (day + 1) % 7, l2 = we(nd) ? S.weekend_alarms : S.weekday_alarms;
  return { time: l2[0] || '07:00', slot: slotOf(l2[0] || '07:00', we(nd)), today: false };
}
$('#nextCard').onclick = () => live.open({ briefing: true });
const SUGGEST = [['chat', '내 종목 어때?'], ['sun', '밤사이 미국 증시 알려줘'], ['clock', '이번 주 주요 일정'], ['news', 'LG에너지솔루션 공시 있어?'], ['pulse', '오늘 제일 많이 움직인 종목']];
$('#chips').innerHTML = SUGGEST.map(([i, q]) => `<button class="chip" data-q="${esc(q)}"><svg data-i="${i}" style="color:var(--pink)"></svg>${esc(q)}</button>`).join('');
paintIcons($('#chips'));
$('#chips').onclick = e => { const c = e.target.closest('[data-q]'); if (c) live.open({ question: c.dataset.q }); };

// ---------- 대화 (텍스트) ----------
let hist = JSON.parse(localStorage.getItem('air_hist') || '[]'), cur = null;
const saveHist = () => localStorage.setItem('air_hist', JSON.stringify(hist.slice(0, 30)));
function renderHist() {
  $('#histBox').innerHTML = hist.length ? `<div class="group">${hist.map((h, i) => `<button class="row" data-h="${i}"><span class="ic"><svg data-i="bubble" style="color:var(--blue)"></svg></span>
    <span class="tx"><b>${esc(h.title)}</b><small>${new Date(h.at).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: 'numeric', minute: '2-digit' })} · ${h.msgs.length}개 메시지</small></span><span class="chev">›</span></button>`).join('')}</div>`
    : `<div class="empty"><svg data-i="chat"></svg><b>대화 없음</b><span>＋를 눌러 첫 대화를 시작하세요</span></div>`;
  paintIcons($('#histBox'));
}
$('#histBox').onclick = e => { const r = e.target.closest('[data-h]'); if (r) openThread(hist[+r.dataset.h]); };
function openThread(conv) {
  cur = conv || { id: null, title: '새 대화', at: Date.now(), msgs: [] };
  $('#chatList').style.display = 'none'; $('#chatThread').style.display = ''; $('#composer').classList.add('on'); mts.fab();
  $('#thread').innerHTML = ''; cur.msgs.forEach(m => bubble(m.role, m.text));
  $('#infobar').innerHTML = '';
  if (!cur.msgs.length) bubble('ai', '안녕하세요, 키워바라예요. 시세, 내 자산, 뉴스·공시를 물어보세요.', false);
}
function closeThread() { $('#chatThread').style.display = 'none'; $('#chatList').style.display = ''; $('#composer').classList.remove('on'); mts.fab(); renderHist(); }
function bubble(role, text, save = true) {
  const b = document.createElement('div'); b.className = `bub ${role}`; b.textContent = text; $('#thread').append(b);
  $('#p-chat').scrollTop = 1e6;
  if (save && cur) cur.msgs.push({ role, text });
  return b;
}
$('#newChat').onclick = $('#chatNew2').onclick = () => openThread();
$('#chatBack').onclick = closeThread;
$('#msg').oninput = e => $('#sendBtn').classList.toggle('ready', !!e.target.value.trim());
$('#composer').onsubmit = async e => {
  e.preventDefault();
  const q = $('#msg').value.trim(); if (!q) return;
  $('#msg').value = ''; $('#sendBtn').classList.remove('ready');
  bubble('me', q);
  const wait = bubble('ai', '…', false); wait.classList.add('typing');
  try {
    const r = await ask(q, cur);
    wait.remove(); bubble('ai', r.reply);
    $('#infobar').innerHTML = `<span>키움 데이터</span><span>${r.tools_used.length ? '조회: ' + esc(r.tools_used.join(', ')) : '대화'}</span><span>설명: ${MODE[S.mode][0]}</span>`;
  } catch { wait.textContent = '서버에 연결하지 못했어요. 잠시 후 다시 물어봐 주세요.'; }
};
async function ask(q, conv) {
  const r = await api('/v1/chat', { method: 'POST', body: JSON.stringify({ user_id: USER, message: q, session_id: conv?.id || null }) });
  if (conv) {
    conv.id = r.session_id;
    if (!hist.includes(conv)) { conv.title = q.slice(0, 24); hist.unshift(conv); }
    conv.at = Date.now(); saveHist();
  }
  return r;
}
$('#chatSeg').onclick = e => {
  const b = e.target.closest('button'); if (!b) return;
  $$('#chatSeg button').forEach(x => x.classList.toggle('on', x === b));
  $('#chatListBody').style.display = b.dataset.v === 'list' ? '' : 'none';
  $('#chatWatchBody').style.display = b.dataset.v === 'watch' ? '' : 'none';
};
const WCAP = { idle: '무엇이 궁금하세요?', listening: '듣는 중…', thinking: '찾아보는 중…', speaking: '삼성전자 +1.2%', alert: '새 공시가 있어요!' };
$('#watchDemo').onclick = e => {
  const b = e.target.closest('button'); if (!b) return;
  $$('#watchDemo button').forEach(x => x.classList.toggle('on', x === b));
  $('#watchMascot').state = b.dataset.s; $('#watchCap').textContent = WCAP[b.dataset.s];
};

// ---------- 브리핑 ----------
let day = new Date().getDay() % 6 === 0 ? 'weekend' : 'weekday';
function renderSlots() {
  $$('#daySeg button').forEach(b => b.classList.toggle('on', b.dataset.d === day));
  const list = S[`${day}_alarms`];
  $('#slotList').innerHTML = list.map(t => { const s = slotOf(t, day === 'weekend');
    return `<div class="row slot"><time>${t}</time><span class="tx"><b>${SLOT[s]}</b><small>${SLOT_DESC[s]}</small></span>
      <button class="toggle ${offAlarms.has(t) ? '' : 'on'}" data-t="${t}" aria-label="${t} 알람"></button></div>`; }).join('');
}
$('#daySeg').onclick = e => { const b = e.target.closest('button'); if (b) { day = b.dataset.d; renderSlots(); } };
$('#slotList').onclick = e => {
  const t = e.target.closest('[data-t]'); if (!t) return;
  offAlarms.has(t.dataset.t) ? offAlarms.delete(t.dataset.t) : offAlarms.add(t.dataset.t);
  localStorage.setItem('air_off', JSON.stringify([...offAlarms])); renderSlots();
};
function renderItems(box, items, emptyText) {
  box.innerHTML = items.length ? items.map((it, i) => { const [label, bg, fg] = KIND[it.kind] || [it.kind, '#f2f2f7', '#555'];
    return `<div class="item"><span class="tag" style="background:${bg};color:${fg}">${label}</span><div style="flex:1"><b>${esc(it.title)}</b><p>${esc(it.speech)}</p></div>
      <button class="play" data-say="${i}" aria-label="듣기"><svg data-i="play"></svg></button></div>`; }).join('')
    : `<div class="loading">${emptyText}</div>`;
  box._items = items; paintIcons(box);
}
const sayItem = e => { const b = e.target.closest('[data-say]'); if (b) tts.say(e.currentTarget._items[+b.dataset.say].speech); };
$('#briefItems').onclick = sayItem; $('#alertItems').onclick = e => {
  const b = e.target.closest('[data-say]'); if (b) live.open({ question: `${e.currentTarget._items[+b.dataset.say].title} 자세히 알려줘` });
};
$('#briefNow').onclick = () => live.open({ briefing: true });
$('#callPreview').onclick = () => call.ring(nextAlarm().slot);

// ---------- 알림 ----------
async function loadAlerts() {
  try {
    const { alerts } = await api(`/v1/alerts?user_id=${USER}&mark=false`);
    renderItems($('#alertItems'), alerts, '지금은 크게 움직인 종목이나 중요한 공시가 없어요');
    $$('#alertItems .play').forEach(b => b.setAttribute('aria-label', '음성으로 자세히'));
  } catch { $('#alertItems').innerHTML = '<div class="loading">서버에 연결하지 못했어요</div>'; }
}

// ---------- 라이브 대화 ----------
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const live = {
  el: $('#live'), log: $('#liveLog'), m: $('#liveMascot'), o: $('#liveOrb'),
  state: 'idle', conv: null, t0: 0, rec: null, token: 0, lv: 0,
  set(state, label, p) {
    this.state = state;
    const ms = { listening: 'listening', thinking: 'thinking', working: 'working', speaking: 'speaking', idle: 'idle', greet: 'greet', bye: 'greet', briefing: 'speaking' };
    this.m.state = this.o.state = ms[state] || 'idle';
    $('#liveStatus').textContent = label;
    $('#liveBar').style.setProperty('--p', `${p ?? 0}%`);
    const main = $('#liveMain');
    const speaking = state === 'speaking' || state === 'briefing';
    main.querySelector('span').textContent = speaking ? '답변 건너뛰기' : state === 'listening' ? '말하기 끝' : '말하기';
    main.querySelector('svg').dataset.i = speaking ? 'skip' : 'mic'; main.querySelector('svg').removeAttribute('data-done'); paintIcons(main);
  },
  line(role, text) {
    const d = document.createElement('div'); d.className = role; d.textContent = text; this.log.append(d);
    this.log.scrollTop = 1e6; return d;
  },
  async open({ question, briefing }) {
    tts.stop();
    this.el.classList.add('on'); $('#statusbar').classList.add('dark');
    this.log.innerHTML = ''; this.conv = { id: null, title: '라이브 대화', at: Date.now(), msgs: [] };
    this.t0 = Date.now(); const tok = ++this.token;
    $('#liveInput').classList.toggle('on', !SR);
    if (briefing) return this.briefing(tok);
    if (question) return this.send(question, tok);
    this.set('greet', '인사하는 중');
    await this.speak('안녕하세요, 키워바라예요. 무엇이 궁금하세요?', tok);
    if (tok === this.token) this.listen(tok);
  },
  close() {
    this.token++; tts.stop(); this.rec?.abort?.();
    this.el.classList.remove('on'); $('#statusbar').classList.remove('dark');
    if (this.conv?.msgs.length) { if (!hist.includes(this.conv)) hist.unshift(this.conv); saveHist(); renderHist(); }
  },
  async speak(text, tok, label = '말하는 중') {
    if (tok !== this.token) return;
    this.set(this.state === 'briefing' ? 'briefing' : 'speaking', label, 0);
    this.line('ai', text);
    this.conv.msgs.push({ role: 'ai', text });
    const n = text.length;
    await tts.say(text, e => { this.lv = 1; $('#liveBar').style.setProperty('--p', `${Math.min(100, e.charIndex / n * 100)}%`); });
  },
  listen(tok) {
    if (tok !== this.token) return;
    if (!SR) { this.set('idle', '입력해 주세요'); $('#liveText').focus(); return; }
    const rec = this.rec = new SR(); rec.lang = 'ko-KR'; rec.interimResults = true; rec.continuous = false;
    let draft = null, final = '';
    rec.onresult = e => {
      const t = [...e.results].map(r => r[0].transcript).join('');
      final = e.results[e.results.length - 1].isFinal ? t : '';
      draft ||= this.line('me draft', ''); draft.textContent = t; this.lv = 1;
    };
    rec.onend = () => {
      if (tok !== this.token) return;
      if (draft) draft.classList.remove('draft');
      const text = final || draft?.textContent || '';
      if (text.trim()) this.send(text.trim(), tok, true); else this.set('idle', '대기 중');
    };
    rec.onerror = ev => { if (ev.error === 'not-allowed') { $('#liveInput').classList.add('on'); toast('마이크 권한이 없어요. 입력창을 써주세요'); } };
    this.set('listening', '듣는 중');
    try { rec.start(); } catch { this.set('idle', '대기 중'); }
  },
  async send(text, tok, already) {
    if (tok !== this.token) return;
    if (!already) this.line('me', text);
    this.conv.msgs.push({ role: 'me', text });
    this.set('thinking', '생각하는 중', 30);
    const slow = setTimeout(() => tok === this.token && this.set('working', '조회하는 중', 65), 900);
    let r;
    try { r = await ask(text, this.conv); } catch { r = { reply: '서버에 연결하지 못했어요. 잠시 후 다시 물어봐 주세요.', end_conversation: false }; }
    clearTimeout(slow);
    await this.speak(r.reply, tok);
    if (tok !== this.token) return;
    if (r.end_conversation) { this.set('bye', '대화 종료'); setTimeout(() => tok === this.token && this.close(), 1400); }
    else this.listen(tok);
  },
  async briefing(tok) {
    this.set('working', '브리핑 준비 중', 20);
    let b;
    try { b = await api(`/v1/briefing?user_id=${USER}&mark=false`); }
    catch { this.set('idle', '연결 실패'); this.line('ai', '브리핑을 불러오지 못했어요.'); return; }
    renderItems($('#briefItems'), b.items, '전달할 소식이 없어요');
    $('#briefHead').textContent = SLOT[b.slot];
    this.state = 'briefing';
    for (const [i, it] of b.items.entries()) {
      if (tok !== this.token) return;
      await this.speak(it.speech, tok, `${SLOT[b.slot]} ${i + 1}/${b.items.length}`);
    }
    if (tok !== this.token) return;
    this.state = 'speaking';
    await this.speak('궁금한 게 있으면 지금 물어보세요.', tok);
    this.listen(tok);
  },
};
$('#liveClose').onclick = () => live.close();
$('#liveStop').onclick = () => live.close();
$('#liveMain').onclick = () => {
  const s = live.state;
  if (s === 'speaking' || s === 'briefing') tts.stop();          // 건너뛰기: 지금 문장만 넘김
  else if (s === 'listening') live.rec?.stop();
  else live.listen(live.token);
};
$('#liveInput').onsubmit = e => {
  e.preventDefault(); const v = $('#liveText').value.trim(); if (!v) return;
  $('#liveText').value = ''; tts.stop(); live.rec?.abort?.(); live.token++; live.send(v, live.token);
};
// 키워바라 입 모양 대신 음량: 실제 오디오 레벨을 못 받으니 말하는 리듬으로 흉내
(function levelLoop(t) {
  const st = live.state, phase = t / 1000;
  let v = 0;
  if (st === 'speaking' || st === 'briefing') v = Math.max(0, Math.sin(phase * 7.5)) ** .6 * (.55 + .45 * Math.sin(phase * 2.3) ** 2);
  if (st === 'listening') v = live.lv;
  live.lv *= 0.92;
  live.m.level = live.o.level = v;
  const s = Math.floor((Date.now() - live.t0) / 1000);
  if (live.el.classList.contains('on')) $('#liveTimer').textContent = `${String(s / 60 | 0).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
  requestAnimationFrame(levelLoop);
})(0);

// ---------- 전화형 알람 ----------
const call = {
  ring(slot) { $('#callTitle').textContent = SLOT[slot]; $('#call').classList.add('on'); $('#statusbar').classList.add('dark'); navigator.vibrate?.([400, 200, 400]); },
  hide() { $('#call').classList.remove('on'); $('#statusbar').classList.remove('dark'); },
};
$('#callNo').onclick = () => { call.hide(); toast('10분 뒤에 다시 알려드릴게요'); };
$('#callYes').onclick = () => { call.hide(); live.open({ briefing: true }); };

// ---------- 영웅문S# 메인 · 키워바라 버튼 ----------
const mts = {
  show() { $('#mts').classList.add('on'); this.fab(); },
  hide() { $('#mts').classList.remove('on'); this.fab(); },
  fab() {
    const inAir = !$('#mts').classList.contains('on');
    const f = $('#fab');
    f.classList.toggle('in-air', inAir);
    f.classList.toggle('hide', inAir && $('#composer').classList.contains('on'));
    $('#fabSay').textContent = inAir ? '말로 물어보세요' : '물어보세요!';
  },
};
$('#openAir').onclick = $('#openAir2').onclick = () => { mts.hide(); go('home'); };
$('#toMts').onclick = () => mts.show();
$('#fab').onclick = () => live.open({});
$('#airMenu').onclick = () => go('set');
document.addEventListener('click', e => { if (e.target.closest('.mts-dummy')) toast('프로토타입에서는 AIR 메뉴만 동작해요'); });
async function loadMts() {
  try {
    const { holdings } = await api('/v1/portfolio');
    const total = holdings.reduce((a, h) => a + h.value, 0);
    const today = holdings.reduce((a, h) => a + h.value * h.change_rate / (100 + h.change_rate), 0);
    const r = total ? today / (total - today) * 100 : 0;
    $('#mtsTotal').textContent = `${Math.round(total).toLocaleString()}원`;
    $('#mtsToday').className = cls(r); $('#mtsToday').textContent = `오늘 ${today >= 0 ? '+' : ''}${Math.round(today).toLocaleString()}원 (${sign(r)})`;
    $('#mtsHold').innerHTML = holdings.map(h => `<div class="stock"><div><b>${esc(h.name)}</b><small>${h.qty}주 · 수익 <span class="${cls(h.profit_rate)}">${sign(h.profit_rate)}</span></small></div>
      <div class="px"><b class="${cls(h.change_rate)}">${Math.round(h.price).toLocaleString()}</b><small class="${cls(h.change_rate)}" style="display:block">${sign(h.change_rate)}</small></div></div>`).join('');
  } catch { $('#mtsHold').innerHTML = '<div class="loading">서버에 연결하지 못했어요</div>'; }
}

// ---------- 비서 모습: 키워바라 / 기본 오브 ----------
let avatar = localStorage.getItem('air_avatar') || 'mascot';
function applyAvatar() {
  const orb = avatar === 'orb';
  $('#liveMascot').hidden = $('#fabMascot').hidden = orb;
  $('#liveOrb').hidden = $('#fabOrb').hidden = !orb;
  $$('#avatarSeg button').forEach(b => b.classList.toggle('on', b.dataset.a === avatar));
}
$('#avatarSeg').onclick = e => { const b = e.target.closest('[data-a]'); if (!b) return; avatar = b.dataset.a; localStorage.setItem('air_avatar', avatar); applyAvatar(); };
applyAvatar();

// ---------- 시작 ----------
(async () => {
  try { S = { ...S, ...(await api(`/v1/users/${USER}/settings`)) }; } catch {}
  try { const h = await api('/health'); $('#srcInfo').textContent = h.sources.kiwoom === 'real' ? '실시간 키움 데이터' : '데모 데이터 (키움 API 키 없음)'; } catch {}
  tts.load(); renderSettings(); renderHist(); renderSlots(); loadHome(); loadMts(); mts.fab();
})();
