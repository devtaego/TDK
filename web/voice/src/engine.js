/* AIR 엔진: 가상 데이터 · 개인화 선별 · 브리핑 문장 · 대화 의도 (DOM 없음, node에서도 실행) */
(function (root) {
  'use strict';
  var ME = '건';
  var HOLD = [
    { code: '005930', name: '삼성전자', al: ['삼성전자', '삼전', '삼성'], qty: 40, avg: 68500, sig: 1.6, y: -0.8, w: 3.1, p: { pre: 71200, am: 71900, noon: 72300, close: 72800 } },
    { code: '000660', name: 'SK하이닉스', al: ['sk하이닉스', '에스케이하이닉스', '하이닉스', '하닉'], qty: 8, avg: 165000, sig: 2.4, y: 1.1, w: 8.4, p: { pre: 182000, am: 191500, noon: 192000, close: 193500 } },
    { code: '035420', name: 'NAVER', al: ['naver', '네이버'], qty: 5, avg: 225000, sig: 2.0, y: -0.5, w: -4.0, p: { pre: 214000, am: 212500, noon: 211000, close: 209500 } },
    { code: '005380', name: '현대차', al: ['현대자동차', '현대차', '현차', '현대', '현대 자동차'], qty: 4, avg: 230000, sig: 1.5, y: 0.9, w: 0.6, p: { pre: 238000, am: 238500, noon: 239000, close: 238500 } }
  ];
  var WATCH = [
    { code: '035720', name: '카카오', al: ['카카오'], sig: 2.5, y: 0.3, w: -5.1, p: { pre: 41000, am: 40100, noon: 39800, close: 39200 } },
    { code: '012450', name: '한화에어로스페이스', al: ['한화에어로스페이스', '한화에어로', '한화'], sig: 2.8, y: -1.2, w: 3.4, p: { pre: 410000, am: 414000, noon: 417500, close: 421000 } }
  ];
  var US = [
    { name: '엔비디아', al: ['엔비디아', 'nvidia'], ov: 3.1, live: 1.2, px: 182.4 },
    { name: '테슬라', al: ['테슬라', 'tesla'], ov: -1.8, live: 0.6, px: 391.2 }
  ];
  var IDX = { spx: { n: 'S&P 500', ov: 0.4, live: 0.2 }, ndx: { n: '나스닥', ov: 0.9, live: 0.3 }, dji: { n: '다우', ov: -0.1, live: 0.0 }, sox: { n: '필라델피아 반도체 지수', ov: 2.1, live: 0.8 } };
  var FX = { v: 1382, d: -4 };
  var KR = { kospi: { y: 0.3, am: 0.6, noon: 0.8, close: 1.1, lv: 2618.4 }, kosdaq: { y: -0.2, am: -0.4, noon: -0.3, close: -0.6, lv: 741.2 } };
  var NEWS = [
    { id: 'n4', code: '005380', at: 0, imp: 0.5, kind: '뉴스', title: '11월 미국 판매가 1년 전보다 4% 늘었다는 소식', easy: '미국에서 차가 작년보다 더 많이 팔렸대요.', inv: '11월 미국 판매 전년비 +4%, 하이브리드 비중 확대(가상).' },
    { id: 'n2', code: '005930', at: 0, imp: 0.55, kind: '뉴스', title: '외국인 5거래일 연속 순매수', easy: '외국인 투자자들이 5일째 계속 사고 있어요.', inv: '외국인 5거래일 연속 순매수, 누적 약 8천억 원(가상).' },
    { id: 'n3', code: '035420', at: 1, imp: 0.7, kind: '뉴스', title: 'AI 검색 유료화 일정 연기 보도', easy: '돈을 받기로 했던 AI 검색 서비스를 늦춘다는 보도가 나왔어요.', inv: 'AI 검색 유료화 내년 2분기로 연기 보도, 단기 매출 기대 조정(가상).' },
    { id: 'n1', code: '000660', at: 1, imp: 0.92, kind: '공시', past: { cat: '공급계약', rets: [4.1, 2.3, -1.2, 3.0] }, title: '북미 고객사와 HBM 장기 공급 계약 체결 공시', easy: '큰 미국 고객과 오랫동안 반도체를 팔기로 계약했다고 공식 발표했어요.', inv: 'HBM 장기 공급계약 공시, 규모 약 2조 1천억 원으로 최근 매출의 3.2% 수준(가상).' },
    { id: 'n5', code: '035720', at: 2, imp: 0.62, kind: '뉴스', title: '계열사 지분 매각 검토 보도', easy: '자회사 지분 일부를 팔지 고민 중이라는 보도가 나왔어요.', inv: '계열사 지분 매각 검토 보도, 회사 측 "확정된 바 없음"(가상).' }
  ];
  var SCHED = {
    today: [{ t: '오전 10시', n: '중국 11월 수출입 지표', imp: 2 }, { t: '밤 10시 30분', n: '미국 11월 ISM 서비스업 지수', imp: 2 }],
    week: [{ t: '수요일(9일) 새벽', n: '미국 FOMC 금리 결정', imp: 3, why: '미국 기준금리가 정해지는 날이라 시장이 크게 움직일 수 있어요' }, { t: '목요일(10일) 밤', n: '미국 11월 소비자물가(CPI) 발표', imp: 3, why: '물가가 예상보다 높으면 금리 인하 기대가 줄어들 수 있어요' }],
    next: [{ t: '화요일', n: '미국 11월 소매판매', imp: 2 }, { t: '목요일', n: '마이크론 실적 발표', imp: 2, why: '메모리 업황을 보여줘서 SK하이닉스·삼성전자와 관련이 커요' }, { t: '금요일', n: '일본은행 금리 결정', imp: 2 }]
  };
  // 팀 AIR DB(Supabase air 스키마) 2026-12-07 조회값. 서버 연결 시에는 /v1 API가 같은 표를 실시간으로 읽는다
  // r: 그 발표 다음 거래일 업종이 시장 대비 평소보다 몇 배 움직였나 (1일, 다른 발표와 겹치지 않은 날), n: 표본, st: 결합 별점, ok: 근거 충분(ready)
  var KRSCHED = [
    { d: '2026-12-08', n: '국제수지 발표', im: {} },
    { d: '2026-12-09', n: '국민소득 발표', im: {} },
    { d: '2026-12-15', n: '통화량 발표', im: {} },
    { d: '2026-12-22', n: '생산자물가 발표', k: 'PPI', im: { '005930': ['전기·전자', 0.97, 28, 1, 1], '000660': ['전기·전자', 0.97, 28, 1, 1], '005380': ['운송장비·부품', 1.97, 33, 2, 1], '012450': ['운송장비·부품', 1.97, 33, 2, 1], '035420': ['IT서비스', null, 0, 1, 0], '035720': ['IT서비스', null, 0, 1, 0] } },
    { d: '2026-12-31', n: '소비자물가 발표', k: 'CPI', im: { '005930': ['전기·전자', 1.38, 25, 2.5, 1], '000660': ['전기·전자', 1.38, 25, 2.5, 1], '005380': ['운송장비·부품', 1.35, 27, 2.5, 1], '012450': ['운송장비·부품', 1.35, 27, 2.5, 1], '035420': ['IT서비스', 1.16, 1, 3, 0], '035720': ['IT서비스', 1.16, 1, 3, 0] } },
    { d: '2027-01-14', n: '한국은행 기준금리 결정', k: 'RATE', im: { '005930': ['전기·전자', 1.11, 14, 2, 1], '000660': ['전기·전자', 1.11, 14, 2, 1], '005380': ['운송장비·부품', 0.50, 17, 2, 1], '012450': ['운송장비·부품', 0.50, 17, 2, 1], '035420': ['IT서비스', null, 0, 3, 0], '035720': ['IT서비스', null, 0, 3, 0] } }
  ];
  var BASERATE = { rate: 3.25, before: 3.0, since: '11월 26일' };
  var TERMS = {
    '공시': '회사가 투자자에게 중요한 일을 공식적으로 알리는 거예요.',
    'hbm': '인공지능 서버에 들어가는 고성능 메모리 반도체예요. SK하이닉스의 주력 제품이에요.',
    '평가손익': '지금 팔면 얼마를 벌거나 잃는지 계산한 금액이에요.',
    '수익률': '산 금액에 비해 지금 평가금액이 몇 퍼센트 달라졌는지예요.',
    '순매수': '산 양이 판 양보다 많다는 뜻이에요.',
    '변동성': '주가가 평소에 얼마나 크게 오르내리는지예요. 키바는 이걸 기준으로 이상 변동을 찾아요.',
    '금통위': '한국은행이 기준금리를 정하는 회의예요.',
    'fomc': '미국 중앙은행이 금리를 정하는 회의예요. 전 세계 증시에 영향을 줘요.',
    '코스피': '우리나라 대표 기업들이 모인 주식시장, 또는 그 지수예요.',
    '코스닥': '중소·벤처 기업 중심의 주식시장이에요.',
    '환율': '달러 1개를 사려면 원화가 얼마 필요한지예요.',
    '필라델피아 반도체': '미국 반도체 회사들의 주가를 모은 지수예요. 우리 반도체 주식의 아침 분위기를 미리 보여줘요.'
  };
  var SLOTS = {
    morning: { label: '아침 브리핑', day: '평일', time: '06:30', snap: 'pre', type: 'call', ctx: '러닝·출근 준비' },
    commute: { label: '출근길 질문', day: '평일', time: '08:20', snap: 'pre', type: 'talk', ctx: '지하철 이동 중' },
    work: { label: '이상 변동 알림', day: '평일', time: '10:40', snap: 'am', type: 'alert', ctx: '사무실 근무 중' },
    lunch: { label: '점심 브리핑', day: '평일', time: '12:20', snap: 'noon', type: 'call', ctx: '점심시간' },
    evening: { label: '퇴근길 브리핑', day: '평일', time: '18:40', snap: 'close', type: 'call', ctx: '퇴근길' },
    night: { label: '취침 전 브리핑', day: '평일', time: '23:00', snap: 'close', type: 'call', ctx: '취침 전' },
    sat: { label: '주간 브리핑', day: '토', time: '11:00', snap: 'week', type: 'call', ctx: '주말 이동 중' },
    sun: { label: '다음 주 일정', day: '일', time: '20:00', snap: 'week', type: 'call', ctx: '주말 휴식' }
  };
  var SNAPI = { pre: 0, am: 1, noon: 2, close: 3, week: 4 };

  // ---------- 표기
  function won(v) { return Math.round(v).toLocaleString('ko-KR') + '원'; }
  function kmoney(v) {
    v = Math.abs(Math.round(v));
    if (v >= 1e8) { var e = Math.floor(v / 1e8), m = Math.round((v % 1e8) / 1e4); return e + '억' + (m ? ' ' + m.toLocaleString('ko-KR') + '만' : '') + ' 원'; }
    if (v >= 1e4) { var man = Math.floor(v / 1e4), ch = Math.round((v % 1e4) / 1000); if (ch === 10) { man++; ch = 0; } return man + '만' + (ch ? ' ' + ch + '천' : '') + ' 원'; }
    return (Math.round(v / 100) * 100).toLocaleString('ko-KR') + '원';
  }
  function pct(p, d) { return Math.abs(p).toFixed(d == null ? 1 : d) + '%'; }
  function spct(p) { return (p > 0 ? '+' : p < 0 ? '−' : '') + Math.abs(p).toFixed(2) + '%'; }
  function josa(w, a, b) { var c = w.charCodeAt(w.length - 1); if (c >= 0xAC00 && c <= 0xD7A3) return w + ((c - 0xAC00) % 28 ? a : b); return w + b; }
  function upw(p, mode) { if (Math.abs(p) < 0.05) return mode === 'easy' ? '거의 그대로예요' : '보합입니다'; if (mode === 'easy') return p >= 0 ? '올랐어요' : '떨어졌어요'; return p >= 0 ? '올랐습니다' : '하락했습니다'; }
  function mv(p, end) { if (Math.abs(p) < 0.05) return end ? '거의 그대로예요' : '거의 그대로고'; return p >= 0 ? (end ? '올랐어요' : '올랐고') : (end ? '떨어졌어요' : '떨어졌고'); }
  function norm(t) { return String(t).toLowerCase().replace(/\s+/g, ''); }

  // ---------- 시점별 값
  function all() { return HOLD.concat(WATCH); }
  function find(code) { var a = all(); for (var i = 0; i < a.length; i++) if (a[i].code === code) return a[i]; return null; }
  function priceAt(s, snap) { if (s.rt && snap !== 'week') return s.rt.cur; return snap === 'pre' || snap === 'week' ? (snap === 'week' ? s.p.close : s.p.pre) : s.p[snap]; }
  function chgAt(s, snap) { if (s.rt && snap !== 'week') return s.rt.chg; if (snap === 'pre') return s.y; if (snap === 'week') return s.w; return (s.p[snap] / s.p.pre - 1) * 100; }
  function dwonAt(s, snap) { if (!s.qty) return 0; var px = priceAt(s, snap), c = chgAt(s, snap); return s.qty * (px - px / (1 + c / 100)); }
  // 시간대별 기대 변동 폭: 일간 변동성 × 경과 시간 비중(장 초반 변동이 커서 제곱근보다 조금 큼)
  var TF = { pre: 1, am: 0.62, noon: 0.75, close: 1, week: 2.2 };
  function sigAt(s, snap) { return s.sig * (TF[snap] || 1); }
  function portfolio(snap) {
    var val = 0, cost = 0, d = 0;
    HOLD.forEach(function (s) { var px = priceAt(s, snap); val += s.qty * px; cost += s.qty * s.avg; d += dwonAt(s, snap); });
    return { val: val, cost: cost, pl: val - cost, ret: (val / cost - 1) * 100, d: d, dp: d / (val - d) * 100 };
  }
  // 과거 같은 종류 공시 뒤 3거래일 주가 반응 (서버는 DART 공시 + 키움 일봉으로 계산, 여기선 가상 값)
  function precLine(p, mode) {
    var n = p.rets.length, ups = p.rets.filter(function (r) { return r > 0; }).length, avg = p.rets.reduce(function (a, b) { return a + b; }, 0) / n;
    var lo = Math.min.apply(null, p.rets), hi = Math.max.apply(null, p.rets);
    if (mode === 'pro') return '과거 동일 유형 공시 ' + n + '건, 3거래일 평균 ' + (avg >= 0 ? '+' : '−') + Math.abs(avg).toFixed(1) + '%, 상승 ' + ups + '건, 범위 ' + (lo >= 0 ? '+' : '−') + Math.abs(lo).toFixed(1) + '~+' + hi.toFixed(1) + '%.';
    if (mode === 'easy') return '예전에 이 회사가 비슷한 공시를 ' + n + '번 냈을 때, 사흘 뒤 주가는 ' + ups + '번 올랐고 평균 ' + Math.abs(avg).toFixed(1) + '% ' + (avg >= 0 ? '올랐어요' : '떨어졌어요') + '. 앞으로도 그렇다는 뜻은 아니에요.';
    return '지난 3년간 같은 종류의 공시가 ' + n + '번 있었는데, 3거래일 동안 ' + ups + '번 올랐고 평균 ' + Math.abs(avg).toFixed(1) + '% ' + (avg >= 0 ? '올랐어요' : '떨어졌어요') + '. 참고용 과거 기록이에요.';
  }
  function newsFor(code, snap) { var i = SNAPI[snap]; return NEWS.filter(function (n) { return n.code === code && n.at <= Math.min(i, 3); }); }

  // ---------- 개인화 선별
  function rank(snap, opt, delivered) {
    opt = opt || {}; delivered = delivered || {};
    var P = portfolio(snap), rows = [];
    var list = (opt.hold === false ? [] : HOLD).concat(opt.watch === false ? [] : WATCH.filter(function (w) { return !opt.watchList || opt.watchList.indexOf(w.code) >= 0; }));
    list.forEach(function (s) {
      var c = chgAt(s, snap), dw = dwonAt(s, snap);
      var impact = s.qty ? Math.abs(dw) / P.val * 100 : 0;
      var anom = Math.abs(c) / sigAt(s, snap);
      var ns = opt.news === false ? [] : newsFor(s.code, snap).filter(function (n) { return !delivered['n:' + n.id]; });
      var nimp = ns.reduce(function (m, n) { return Math.max(m, n.imp); }, 0);
      var prevPx = delivered['s:' + s.code], px = priceAt(s, snap);
      var since = prevPx != null && snap !== 'week' ? (px / prevPx - 1) * 100 : null;
      var dup = since != null && Math.abs(since) < 1 && !nimp;
      var score = 0.4 * Math.min(impact / 0.6, 1) + 0.35 * Math.min(anom / 2, 1) + 0.25 * nimp - (dup ? 0.35 : 0);
      rows.push({ s: s, c: c, dw: dw, impact: impact, anom: anom, nimp: nimp, news: ns.sort(function (a, b) { return b.imp - a.imp; })[0] || null, dup: dup, since: since, score: Math.max(0, score), held: !!s.qty });
    });
    rows.sort(function (a, b) { return b.score - a.score; });
    var K = { easy: 2, normal: 3, pro: 4 }[opt.mode || 'normal'];
    var n = 0;
    rows.forEach(function (r) {
      if (r.dup) { r.inc = false; r.why = '이미 전달 · 새 변화 적음'; return; }
      if (r.score < 0.2) { r.inc = false; r.why = '변화 작음'; return; }
      if (n >= K) { r.inc = false; r.why = '우선순위 밖 (' + K + '개까지)'; return; }
      n++; r.inc = true;
      r.why = r.anom >= 1.8 ? '평소의 ' + r.anom.toFixed(1) + '배 변동' : r.nimp >= 0.6 ? '중요 ' + r.news.kind : r.held ? '자산 영향 ' + r.impact.toFixed(2) + '%p' : '관심 종목 변동';
    });
    return rows;
  }

  // ---------- 문장
  var REF = { pre: '어제', am: '지금 전날보다', noon: '지금 전날보다', close: '오늘', week: '이번 주' };
  function stockLine(r, snap, mode) {
    var s = r.s, c = r.c, px = priceAt(s, snap), out = [];
    var since = false && r.since != null && Math.abs(r.since) >= 1 ? (mode === 'easy' ? ' 지난번에 알려드린 뒤로 ' + pct(r.since) + ' 더 ' + (r.since >= 0 ? '올랐어요.' : '떨어졌어요.') : ' 지난 브리핑 이후 ' + pct(r.since) + ' 추가 ' + (r.since >= 0 ? '상승.' : '하락.')) : '';
    var who = r.held ? '' : '관심 종목 ';
    if (mode === 'easy') {
      out.push(who + josa(s.name, '은', '는') + ' ' + REF[snap] + ' ' + pct(c) + ' ' + upw(c, mode) + '.' + since);
      if (r.anom >= 1.8) out.push('평소보다 ' + (r.anom >= 2.6 ? '세 배 가까이' : '두 배쯤') + ' 크게 움직인 거예요.');
      if (r.held) out.push(ME + ' 님 계좌로 치면 ' + kmoney(r.dw) + ' ' + (r.dw >= 0 ? '늘었어요.' : '줄었어요.'));
      if (r.news) out.push('이유를 보면, ' + r.news.easy + (r.news.kind === '공시' ? ' 공시는 회사가 중요한 일을 공식적으로 알리는 거예요.' : ''));
    } else if (mode === 'pro') {
      out.push(who + s.name + ' ' + won(px) + ', ' + REF[snap] + ' ' + spct(c) + '.' + since);
      out.push((snap === 'am' || snap === 'noon' ? '이 시간대 평소 변동 폭 ' : '평소 변동성 ') + sigAt(s, snap).toFixed(1) + '% 대비 ' + r.anom.toFixed(1) + '배' + (r.held ? ', 평가금액 ' + (r.dw >= 0 ? '+' : '−') + kmoney(r.dw) + ', 포트폴리오 기여 ' + (r.dw >= 0 ? '+' : '−') + r.impact.toFixed(2) + '%p.' : '.'));
      if (r.held) out.push('평균 매입가 ' + won(s.avg) + ' 기준 수익률 ' + spct((px / s.avg - 1) * 100) + '.');
      if (r.news) out.push(r.news.kind + ', ' + r.news.inv);
    } else {
      out.push(who + josa(s.name, '은', '는') + ' ' + won(px) + '으로, ' + REF[snap] + ' ' + pct(c) + ' ' + mv(c, true) + '.' + since.replace('추가 상승.', '더 올랐어요.').replace('추가 하락.', '더 떨어졌어요.'));
      if (r.anom >= 1.8) out.push('평소보다 ' + r.anom.toFixed(1) + '배 크게 움직인 거예요.');
      if (r.held) out.push('평가금액으로는 ' + kmoney(r.dw) + ' ' + (r.dw >= 0 ? '늘었고요.' : '줄었고요.'));
      if (r.news) out.push(r.news.kind === '공시' ? '공시가 하나 나왔는데요, ' + r.news.title.replace(/ 공시$/, '') + '이에요.' : '관련해서 ' + josa(r.news.title, '이', '가') + ' 있었어요.');
    }
    return out.join(' ') + (r.news && r.news.past ? ' ' + precLine(r.news.past, mode) : '');
  }
  function usLine(mode, live) {
    var k = live ? 'live' : 'ov', I = IDX;
    if (mode === 'easy') {
      var ups = ['spx', 'ndx', 'dji'].filter(function (x) { return I[x][k] > 0; }).length;
      return (live ? '지금 미국 증시는 ' : '밤사이 미국 증시는 ') + (ups >= 2 ? '대체로 올랐어요.' : '대체로 떨어졌어요.') + ' 기술 회사가 많은 나스닥이 ' + pct(I.ndx[k]) + ' ' + upw(I.ndx[k], mode) + '. 반도체 회사들은 ' + pct(I.sox[k]) + ' ' + upw(I.sox[k], mode).replace(/요$/, '요.') + ' 반도체 주식을 가진 ' + ME + ' 님께는 ' + (I.sox[k] >= 0 ? '좋은' : '아쉬운') + ' 소식이에요.';
    }
    if (mode === 'normal') {
      var o = (live ? '지금 미국 증시는 ' : '밤사이 미국 증시는 ') + 'S&P 500이 ' + pct(I.spx[k]) + ' ' + mv(I.spx[k]) + ', 나스닥은 ' + pct(I.ndx[k]) + ' ' + mv(I.ndx[k], true) + '. 다우는 ' + (Math.abs(I.dji[k]) < 0.05 ? '거의 그대로고요.' : pct(I.dji[k]) + ' ' + (I.dji[k] >= 0 ? '올랐고요.' : '떨어졌고요.'));
      o += ' 반도체 지수가 ' + pct(I.sox[k]) + ' ' + (I.sox[k] >= 0 ? '올라서, 반도체 종목엔 좋은 흐름이에요.' : '내려서, 반도체 종목은 조심해서 보셔야겠어요.');
      if (!live) o += ' 원·달러 환율은 ' + FX.v.toLocaleString('ko-KR') + '원이에요.';
      return o;
    }
    var t = (live ? '미국 증시 장중, ' : '미국 증시 마감, ') + ['spx', 'ndx', 'dji'].map(function (x) { return I[x].n + ' ' + (mode === 'pro' ? spct(I[x][k]) : Math.abs(I[x][k]) < 0.05 ? '보합' : pct(I[x][k]) + (I[x][k] >= 0 ? ' 상승' : ' 하락')); }).join(', ') + '. ' + I.sox.n + ' ' + (mode === 'pro' ? spct(I.sox[k]) : pct(I.sox[k]) + (I.sox[k] >= 0 ? ' 상승' : ' 하락')) + '.';
    if (!live) t += ' 원·달러 환율은 ' + FX.v.toLocaleString('ko-KR') + '원' + (mode === 'pro' ? ', 전일 대비 ' + Math.abs(FX.d) + '원 ' + (FX.d < 0 ? '하락해 외국인 수급에 우호적입니다.' : '상승.') : '입니다.');
    if (mode === 'pro' && !live) t += ' 반도체 강세로 SK하이닉스와 삼성전자 시초가에 우호적인 환경입니다.';
    return t;
  }
  function krLine(snap, mode) {
    var a = KR.kospi[snap], b = KR.kosdaq[snap], when = snap === 'close' ? '오늘 장 마감, ' : '오전 시장, ';
    if (mode === 'easy') return (snap === 'close' ? '오늘 우리 주식시장은 ' : '오늘 오전 우리 주식시장은 ') + '큰 회사들이 모인 코스피가 ' + pct(a) + ' ' + upw(a, mode) + '. 코스닥은 ' + pct(b) + ' ' + upw(b, mode) + '.';
    if (mode === 'pro') return when + '코스피 ' + (KR.kospi.lv * (1 + a / 100)).toFixed(1) + ', ' + spct(a) + '. 코스닥 ' + (KR.kosdaq.lv * (1 + b / 100)).toFixed(1) + ', ' + spct(b) + '. 반도체 대형주 중심 외국인 순매수.';
    return (snap === 'close' ? '오늘 장은 ' : '오전 장은 ') + '코스피가 ' + pct(a) + ' ' + mv(a) + ', 코스닥은 ' + pct(b) + ' ' + mv(b, true) + '.';
  }
  function pfLine(snap, mode) {
    var P = portfolio(snap), when = snap === 'week' ? '이번 주' : snap === 'close' ? '오늘' : '오늘 들어';
    if (mode === 'easy') return when + ' ' + ME + ' 님 주식은 모두 ' + kmoney(P.d) + ' ' + (P.d >= 0 ? '늘었어요.' : '줄었어요.') + ' 처음 산 돈보다 ' + kmoney(P.pl) + ' ' + (P.pl >= 0 ? '많아요.' : '적어요.');
    if (mode === 'pro') return '포트폴리오 평가금액 ' + won(P.val) + ', ' + when + ' ' + (P.d >= 0 ? '+' : '−') + won(Math.abs(P.d)) + ' (' + spct(P.dp) + '). 누적 평가손익 ' + (P.pl >= 0 ? '+' : '−') + won(Math.abs(P.pl)) + ', 수익률 ' + spct(P.ret) + '.';
    return '지금 보유 자산은 ' + kmoney(P.val) + '이에요. ' + when + ' ' + kmoney(P.d) + ' ' + (P.d >= 0 ? '늘었고' : '줄었고') + ', 전체 수익률은 ' + (P.ret >= 0 ? '' : '마이너스 ') + pct(P.ret) + '예요.';
  }
  function schedLine(list, head, mode) {
    if (!list.length) return '';
    var last = list[list.length - 1].n;
    return head + ' ' + list.map(function (x) { return x.t + ' ' + x.n; }).join(', ') + josa(last, '이', '가').slice(last.length) + (mode === 'pro' ? ' 예정돼 있습니다.' : mode === 'easy' ? ' 있어요.' : ' 예정돼 있어요.');
  }
  function krDate(d) { var p = d.split('-'); var x = new Date(+p[0], +p[1] - 1, +p[2]), t = new Date(2026, 11, 7); var n = Math.round((x - t) / 864e5); return n === 0 ? '오늘' : n === 1 ? '내일' : n === 2 ? '모레' : (+p[1]) + '월 ' + (+p[2]) + '일에'; }
  function krEvLine(ev, mode, codes) {
    var head = krDate(ev.d) + ' ' + josa(ev.n, '이', '가') + ' 있어요.';
    var mine = (codes || HOLD.map(function (h) { return h.code; })).filter(function (c) { return ev.im[c]; });
    var ok = mine.filter(function (c) { return ev.im[c][4] && ev.im[c][2] >= 10; });
    if (!ok.length) return head + (mine.length && mode !== 'easy' ? ' 내 종목 업종에 대한 과거 반응 기록은 아직 부족해요.' : '');
    ok.sort(function (a, b) { return (ev.im[b][3] - ev.im[a][3]) || (ev.im[b][1] - ev.im[a][1]); });
    var top = ev.im[ok[0]], sec = top[0], r = top[1];
    var who = ok.filter(function (c) { return ev.im[c][0] === sec; }).map(function (c) { return find(c).name; }).join('·');
    if (mode === 'pro') return head + ' ' + who + ': 과거 이 발표 다음 날 ' + sec + ' 업종 반응은 평소의 ' + r.toFixed(1) + '배, 표본 ' + top[2] + '회, 별 ' + top[3] + '개.';
    var feel = r >= 1.5 ? (mode === 'easy' ? '평소보다 확실히 크게 움직였어요' : '평소보다 ' + r.toFixed(1) + '배 크게 움직였어요') : r >= 1.15 ? (mode === 'easy' ? '평소보다 조금 더 크게 움직였어요' : '평소보다 ' + r.toFixed(1) + '배 움직였어요') : '평소와 비슷하게 움직였어요';
    return head + ' 과거 이 발표 다음 날, ' + josa(who, '이', '가') + ' 속한 ' + sec + ' 업종은 ' + feel + '. ' + top[2] + '번의 기록이에요.' + (r >= 1.15 ? ' 지난 기록이라 이번에도 그렇다는 뜻은 아니에요.' : '');
  }
  function krSched(t, mode, s) {
    var want = /(금통위|금리)/.test(t) ? 'RATE' : /생산자\s?물가/.test(t) ? 'PPI' : /(소비자\s?)?물가/.test(t) ? 'CPI' : '';
    var codes = s ? [s.code] : null;
    var list = KRSCHED.filter(function (e) { return !want || e.k === want || (want === 'CPI' && /물가/.test(t) && !/소비자/.test(t) && e.k === 'PPI'); });
    if (!list.length) return '';
    var first = list[0], out = [krEvLine(first, mode, codes)];
    var hasMine = function (e) { return (codes || HOLD.map(function (h) { return h.code; })).some(function (c) { return e.im[c] && e.im[c][4]; }); };
    if (!hasMine(first)) { var nx = list.slice(1).filter(hasMine)[0]; if (nx) out.push(krEvLine(nx, mode, codes)); }
    return out.join(' ');
  }
  function baseRateLine() { return '한국은행 기준금리는 지금 연 ' + BASERATE.rate + '%예요. ' + BASERATE.since + '에 ' + BASERATE.before + '%에서 ' + (BASERATE.rate - BASERATE.before) + '%포인트 올린 거예요.'; }
  function krNextKey(mode) { var e = KRSCHED.filter(function (x) { return HOLD.some(function (h) { return x.im[h.code] && x.im[h.code][4] && x.im[h.code][1] >= 1.15; }); })[0]; return e ? krEvLine(e, mode) : ''; }
  function keyEvent(mode) {
    var k = SCHED.week.filter(function (x) { return x.imp >= 3; });
    if (!k.length) return '';
    if (mode === 'pro') return '주요 이벤트: ' + k.map(function (x) { return x.t + ' ' + x.n; }).join(', ') + '. 이벤트 전후 변동성 확대 유의.';
    var lst = k.map(function (x) { return x.t + ' ' + x.n; }).join(', 그리고 '); return '이번 주 가장 중요한 일정은 ' + josa(lst, '이에요', '예요') + '. ' + (mode === 'easy' && k[0].why ? k[0].why + '.' : '');
  }
  var GREET = {
    morning: '좋은 아침이에요, ' + ME + ' 님. 키바예요. 아침 브리핑 시작할게요.',
    lunch: ME + ' 님, 키바예요. 점심 브리핑 해 드릴게요.',
    evening: '퇴근길 브리핑입니다. 오늘도 수고 많으셨어요.',
    night: '취침 전 브리핑이에요. 짧게 정리해 드릴게요.',
    sat: '주말 잘 보내고 계세요? 이번 주 정리해 드릴게요.',
    sun: '다음 주 미리 보기예요.',
    work: ME + ' 님, 보유 종목에 평소와 다른 움직임이 있어요.'
  };
  var MODETAIL = { easy: ' 오늘은 쉽게 풀어서 말씀드릴게요.', normal: '', pro: ' 투자자 모드로 핵심 수치 위주로 갑니다.' };

  function lead(j, n, mode) { if (mode === 'pro') return ''; if (j === 0) return n > 1 ? '눈여겨볼 종목부터 말씀드릴게요. ' : ''; if (j === n - 1) return '마지막으로, '; return '이어서, '; }
  // 브리핑: [{k:섹션, t:문장, ref:종목코드}]
  function briefing(slot, opt, delivered) {
    opt = opt || {}; var mode = opt.mode || 'normal', S = SLOTS[slot], snap = S.snap, info = opt.info || {};
    var segs = [], rows = rank(snap, opt, delivered), ch = sinceChanges(snap, delivered), last = delivered && delivered._last;
    function add(k, t, ref) { if (t) segs.push({ k: k, t: t, ref: ref || null }); }
    add('인사', GREET[slot] + (slot === 'work' ? '' : MODETAIL[mode]));
    if (slot !== 'work' && slot !== 'sat' && slot !== 'sun') add('지난번 이후', sinceLine(ch, last, mode));
    var picks = rows.filter(function (r) { return r.inc; });
    if (slot === 'work') {
      var r = rows.filter(function (x) { return x.s.code === '000660'; })[0];
      add('이상 변동', stockLine(r, snap, mode), r.s.code);
      add('내 자산', pfLine(snap, mode));
      add('마무리', '더 궁금한 건 바로 물어보세요. 끝내려면 "그만"이라고 말해 주세요.');
      return { segs: segs, rows: rows, label: SLOTS[slot].label };
    }
    if (slot === 'morning') {
      if (info.overseas !== false) add('해외 증시', usLine(mode, false));
      picks.forEach(function (r, j) { add('보유·관심 종목', lead(j, picks.length, mode) + stockLine(r, snap, mode), r.s.code); });
      if (info.sched !== false) { add('오늘 일정', schedLine(SCHED.today, '오늘은', mode)); add('중요 일정', keyEvent(mode)); add('국내 일정', krNextKey(mode)); }
    } else if (slot === 'lunch' || slot === 'evening') {
      add('국내 시장', krLine(snap, mode));
      add('내 자산', pfLine(snap, mode));
      picks.forEach(function (r, j) { add('보유·관심 종목', lead(j, picks.length, mode) + stockLine(r, snap, mode), r.s.code); });
      if (slot === 'evening' && info.sched !== false) add('중요 일정', keyEvent(mode));
    } else if (slot === 'night') {
      if (info.overseas !== false) add('미국 증시', usLine(mode, true));
      if (info.watch !== false) add('관심 해외 종목', US.filter(function (u) { return !opt.watchList || opt.watchList.indexOf(u.name) >= 0; }).map(function (u) { return u.name + ' ' + (mode === 'pro' ? spct(u.live) : pct(u.live) + ' ' + (u.live >= 0 ? (mode === 'easy' ? '오르는 중이에요' : '상승 중') : (mode === 'easy' ? '내리는 중이에요' : '하락 중'))); }).join(', ') + '.');
      picks.filter(function (r) { return !r.held; }).forEach(function (r) { add('관심 종목', stockLine(r, snap, mode), r.s.code); });
      if (info.sched !== false) add('오늘 밤 일정', schedLine([SCHED.today[1]], '오늘은', mode));
    } else if (slot === 'sat') {
      add('주간 자산', pfLine('week', mode));
      picks.forEach(function (r, j) { add('이번 주 종목', lead(j, picks.length, mode) + stockLine(r, 'week', mode), r.s.code); });
      var missed = NEWS.filter(function (n) { return !delivered || !delivered['n:' + n.id]; });
      if (missed.length && info.news !== false) add('놓친 소식', (mode === 'easy' ? '이번 주에 못 들으신 소식도 있어요. ' : '이번 주 미전달 소식 ' + missed.length + '건. ') + missed.slice(0, 2).map(function (n) { return find(n.code).name + ', ' + (mode === 'easy' ? n.easy : n.title); }).join(' 그리고 ') + (mode === 'easy' ? '' : '.'));
    } else if (slot === 'sun') {
      add('다음 주 일정', schedLine(SCHED.next, '다음 주에는', mode));
      if (mode !== 'pro') add('한마디', mode === 'easy' ? 'FOMC는 미국이 금리를 정하는 회의라서 주식시장이 크게 움직일 수 있어요.' : '수요일 FOMC 전후로 변동성이 커질 수 있습니다.');
      else add('체크', 'CPI와 FOMC가 연달아 있어 금리 경로 재평가 구간입니다. 목요일 마이크론 가이던스는 메모리 업황 지표로 확인이 필요합니다.');
    }
    add('마무리', '브리핑은 여기까지예요. 궁금한 게 있으면 바로 물어보세요.');
    return { segs: segs, rows: rows, label: SLOTS[slot].label };
  }
  function sinceChanges(snap, delivered) {
    if (!delivered || !delivered._last || snap === 'week') return [];
    return all().filter(function (s) { return delivered['s:' + s.code] != null; }).map(function (s) { return { s: s, d: (priceAt(s, snap) / delivered['s:' + s.code] - 1) * 100 }; })
      .filter(function (x) { return Math.abs(x.d) >= 1; }).sort(function (a, b) { return Math.abs(b.d) - Math.abs(a.d); });
  }
  function sinceLine(ch, last, mode) {
    if (!ch.length) return '';
    var top = ch.slice(0, 3);
    if (mode === 'pro') return '직전 전달 시점 대비: ' + top.map(function (x) { return x.s.name + ' ' + spct(x.d); }).join(', ') + '.';
    return '지난번에 알려드린 뒤로 달라진 것부터 말씀드릴게요. ' + top.map(function (x, i) { return josa(x.s.name, '이', '가') + ' ' + pct(x.d) + ' 더 ' + (i === top.length - 1 ? (x.d >= 0 ? '올랐어요.' : '떨어졌어요.') : (x.d >= 0 ? '올랐고, ' : '떨어졌고, ')); }).join('');
  }
  function markDelivered(brief, snap, delivered) {
    delivered._last = brief.label || delivered._last;
    brief.segs.forEach(function (g) {
      if (!g.ref) return;
      var s = find(g.ref); delivered['s:' + g.ref] = priceAt(s, snap);
      newsFor(g.ref, snap).forEach(function (n) { delivered['n:' + n.id] = true; });
    });
  }

  // ---------- 대화
  var ALIAS = [];
  all().forEach(function (s) { s.al.forEach(function (a) { ALIAS.push({ a: norm(a), s: s }); }); });
  US.forEach(function (u) { u.al.forEach(function (a) { ALIAS.push({ a: norm(a), s: u, us: true }); }); });
  ALIAS.sort(function (x, y) { return y.a.length - x.a.length; });
  function hangulCount(t) { return (String(t).match(/[가-힣]/g) || []).length; }
  // '삼성'처럼 두 글자 별칭은 뒤에 다른 회사 이름이 이어지면(삼성SDS·삼성물산·삼성바이오…) 그 종목으로 보지 않음
  var SUF2 = /^([a-z&]|전기|물산|생명|화재|중공업|바이오|에스|카드|증권|엔지|씨앤|웰스|메디|이앤|중|건설|화학|우)/;
  function findStock(t) { var n = norm(t); for (var i = 0; i < ALIAS.length; i++) { var a = ALIAS[i].a, j = n.indexOf(a); if (j < 0) continue; if (a.length <= 2 && SUF2.test(n.slice(j + a.length))) continue; return ALIAS[i]; } return null; }
  // ---------- 받아쓰기 보정: 자모 단위로 비슷한 말을 종목명·핵심어로 바꿈 (삼천→삼전, 하이닉쓰→하이닉스, 엔비디야→엔비디아)
  var CHO = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ', JUNG = 'ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ', JONG = ' ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ';
  function jamo(w) { var o = ''; for (var i = 0; i < w.length; i++) { var c = w.charCodeAt(i) - 0xAC00; if (c < 0 || c > 11171) { o += w[i]; continue; } o += CHO[Math.floor(c / 588)] + JUNG[Math.floor(c % 588 / 28)] + (c % 28 ? JONG[c % 28] : ''); } return o; }
  function lev(a, b) { var m = a.length, n = b.length, d = [], i, j; for (j = 0; j <= n; j++) d[j] = j; for (i = 1; i <= m; i++) { var prev = d[0]; d[0] = i; for (j = 1; j <= n; j++) { var tmp = d[j]; d[j] = Math.min(d[j] + 1, d[j - 1] + 1, prev + (a[i - 1] === b[j - 1] ? 0 : 1)); prev = tmp; } } return d[n]; }
  var KEYW = ['수익률', '엔비디아', '테슬라', '코스피', '코스닥', '나스닥', '일정', '공시', '뉴스', '포트폴리오', '비중', '환율', '미국', '브리핑', '이어서', '건너뛰기', '천천히', '에프오엠씨', '에이치비엠'];
  var VOC = []; ALIAS.forEach(function (x) { if (/^[가-힣]{3,}$/.test(x.a) || /^(삼전|하닉|현차)$/.test(x.a)) VOC.push({ w: x.a, j: jamo(x.a) }); }); KEYW.forEach(function (w) { VOC.push({ w: w, j: jamo(w) }); });
  var SAFE = /^(현재|삼성|현대|한화|오늘|내일|어제|이번|다음|지금|얼마|몇주|그거|그건|일정은|뉴스는)$/;
  function fix(t) {
    return String(t).split(/(\s+)/).map(function (tk) {
      if (!/[가-힣]{2,}/.test(tk) || SAFE.test(tk) || /^현재/.test(tk)) return tk;
      var best = null;
      for (var k = 0; k < VOC.length; k++) {
        var v = VOC[k], L = v.w.length;
        if (tk.indexOf(v.w) === 0) return tk;
        for (var pl = Math.max(2, L - 1); pl <= Math.min(tk.length, L + 1); pl++) {
          var pre = tk.slice(0, pl); if (!/^[가-힣]+$/.test(pre)) continue;
          var d = lev(jamo(pre), v.j), lim = L <= 2 ? 1 : L === 3 ? 2 : 3;
          if (d <= lim && (!best || d < best.d || (d === best.d && L > best.L))) best = { d: d, w: v.w, L: L, pl: pl };
        }
      }
      return best && !/^(원|만|억|천)/.test(tk.slice(best.pl)) ? best.w + tk.slice(best.pl) : tk;
    }).join('');
  }
  var YES = /^(응|네|예|어|그래|좋아|계속|이어|들을래|ㅇㅇ|웅|오케이|ok)/;
  var NO = /^(아니|아뇨|됐어|괜찮아|안\s?들을|그만)/;

  function converse(text, st) {
    var raw = String(text || ''), f0 = fix(raw);
    if (f0 !== raw && !findStock(raw) && findStock(f0)) { var rf = converse0(f0, st); if (rf.intent !== 'unknown') { rf.fixed = f0; return rf; } }
    var r0 = converse0(text, st);
    if (r0.intent !== 'unknown' && r0.intent !== 'nostock') return r0;
    var f = fix(String(text || ''));
    if (f === String(text || '')) return r0;
    var r1 = converse0(f, st);
    if (r1.intent === 'unknown') return r0;
    r1.fixed = f; return r1;
  }
  // 주문 말 받아쓰기 변형을 대표 꼴로 (서버 app/order_intent.py normalize 와 같은 규칙). 종목 이름 '사조산업'은 건드리지 않게 끝·띄어쓰기 앞에서만
  function ordNorm(t, stock) {  // stock: 문장에 종목 이름이 그대로 있음 → '하이닉스 정리해 줘'도 매도
    var END = '(?=$|\\s|[.,!?~])', B = '(?:(?<![가-힣])|(?<=[주개]))';  // '회사 조사'·'사조산업' 같은 말 안의 '사'는 건드리지 않음
    t = String(t || '')
      // '두 호가 올려'가 받아쓰기에 '좆까 올려'처럼 적히는 것 (12/10): 올려·내려 앞이면 호가로
      .replace(/(?:좆|좃|졷|조|ㅈ)\s?까(?=\s*(?:만큼\s*)?(?:더\s*)?(?:올|내|위|아래|높|낮))/g, '호가')
      .replace(new RegExp(B + '사\\s?(조|죠|주라고?|주쇼|줘요|줘라|줘봐|주십시오|주실래요?|줄래요)' + END, 'g'), '사줘')
      .replace(new RegExp(B + '팔\\s?(아|어)\\s?(조|죠|주라|줘요|줘라|줘봐|버려|버리자|치워|라)?' + END, 'g'), '팔아줘')
      .replace(/(매수|매도)\s?(좀\s?)?(해\s?줘|해\s?주세요|해\s?줄래요?|해\s?봐|해라|해요|하자|할게|할께|진행|부탁|좀|해)/g, '$1해')
      .replace(/(구매|구입|매입)\s?(좀\s?)?(해\s?줘|해|하자|할게|할께)/g, '매수해')
      .replace(/(처분|매각)\s?(좀\s?)?(해\s?줘|해|하자|할게|할께)/g, '매도해')
      // '두 주 구매'·'10주 매수'처럼 수량 뒤 동사 없이 끝나는 말도 주문 (12/10 '삼성전자 얼마니' → '두주 구매')
      .replace(/((?:\d+|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|스무)\s?주\s?(?:만\s?)?)(구매|구입|매입|매수)\s*[.!?~]*$/, '$1매수해')
      .replace(/((?:\d+|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|스무)\s?주\s?(?:만\s?)?)(매도|처분|매각)\s*[.!?~]*$/, '$1매도해');
    if (!/(뉴스|공시|소식|내용|요약|브리핑|일정|정보|대화)/.test(t))  // '뉴스 다 정리해 줘'는 주문이 아님
      t = t.replace(/(전부|다|전량|몽땅|싹\s?다|싹|주식|\d+\s?주|(한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)\s?주)\s?(정리|털어)\s?(해\s?줘|해|줘|버려|하자)?/g, '$1 매도해');
    if (stock && !/(뉴스|공시|소식|내용|요약|브리핑|일정|정보|대화)/.test(t))
      t = t.replace(/(정리|털어)\s?(해\s?줘|해\s?주세요|해\s?줄래|해|줘|버려|하자)\s*[.!?~]*$/, '매도해');
    for (var i = 0; i < 3; i++) t = t.replace(/(\s+(응|어|네|예|좀|빨리|지금|당장|제발|그래|키바야?)|\s*(부탁해요?|부탁합니다|부탁할게요?))[.,!?~]*\s*$/, '');  // 끝 군더더기
    return t.trim();
  }
  function converse0(text, st) {
    // st: {snap, mode, last:{intent, ref}, pendingResume, hasRest}
    var t = String(text || '').trim().replace(/^(헤이|해이|에이|hey)\s?(키바|기바|kiba)[\s,.!?]*/i, '').replace(/^(키바|기바)야[\s,.!?]*/, '').replace(/에이치\s?비\s?엠/g, 'HBM').replace(/에프\s?오\s?엠\s?씨/g, 'FOMC').replace(/에스\s?케이/g, 'SK').replace(/삼천(?=\s?(몇|은|는|이|주|얼마|왜|어때|수익|뉴스))/g, '삼전').replace(/하이\s?닉스|하이닉수|하인닉스|하니닉스/g, '하이닉스').replace(/삼성\s?전자/g, '삼성전자').replace(/(\d|몇)\s?쭈/g, '$1주').replace(/[.?!]+$/, ''), n = norm(t), mode = st.mode, snap = st.snap;
    if (!t) return { say: '잘 못 들었어요. 다시 한번 말씀해 주세요.', intent: 'none' };
    if (st.pendingResume) {
      if (YES.test(t)) return { say: '', intent: 'resume', act: 'resume' };
      if (NO.test(t) && !/그만해|종료|끝/.test(t)) return { say: '알겠어요. 브리핑은 여기서 멈출게요. 더 궁금한 게 있으면 말씀하세요.', intent: 'noresume', act: 'drop' };
    }
    if (/(그만|종료|끝내|끝낼|됐어|고마워|수고|끊어)/.test(t) || /^(키바\s?)?(꺼|꺼라|꺼\s?줘|종료\s?해\s?줘|꺼\s?주세요|끄자|끄기|ㄲ)(요)?$/.test(t)) return { say: '네, 대화를 마칠게요. ' + (SLOTS[st.slot] && SLOTS[st.slot].snap === 'pre' ? '좋은 하루 보내세요.' : '언제든 다시 불러 주세요.'), intent: 'end', act: 'end' };
    // 주문 말은 '사 줘·팔아 줘·매수해 줘·주문 화면'처럼 시키는 말일 때만. "외국인 매수 어때?", "팔아야 돼?" 같은 질문은 주문 화면을 열지 않음
    var ORDQ = /(외국인|기관|개인|연기금|순)\s?(이|은|들)?\s?(매수|매도)|(매수|매도|팔아야|사야)\s?(했|하나|해야|할까|돼|되나|어때|중|세|량|우위|많)/;
    var ORDV = /(사\s?줘|사\s?줄래|사\s?주세요|사\s?달라|사\s?줄\s?수|담아\s?줘|팔아\s?달라|살래|사고\s?싶|팔아\s?줘|팔아\s?주세요|팔래|팔고\s?싶|살\s?[게께]|팔\s?[게께]|(^|\s|[가-힣a-z0-9])(사|팔)자(?![가-힣])|사\s?(둬|놔|놓아|두자|볼까|보자|볼게)|(매수|매도)\s?(해|할래|하고|주문|걸어|넣어)|주문\s?(해|할래|화면|창|넣|걸)|호가\s?(창|화면)?\s?(좀\s?)?(보여|열어|띄워|켜|볼래|보자)|\d+\s?주\s?(사|팔|매수|매도)|(한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|스무)\s?주\s?(사|팔)|(매수|매도)\s?(\d+|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|스무)\s?주|(팔아|매수|매도)\s*[.!]?$|자동\s?매매)/;
    var t0 = t; t = ordNorm(t, !!findStock(t));  // 받아쓰기 변형(사조·사죠·팔아 버려·구매해·처분해…)과 끝 군더더기를 주문 말 하나로 맞춤
    if (!(ORDV.test(t) && !ORDQ.test(t))) t = t0;
    if (ORDV.test(t) && !ORDQ.test(t)) {
      // 주문은 대신 하지 않음. 종목을 알면 영웅문 주문 화면을 그 종목으로 열어 단계만 줄여 줌
      if (/자동\s?매매/.test(t)) return { say: '자동매매는 키바가 하지 않아요. 주문은 영웅문 화면에서 직접 해 주세요.', intent: 'order' };
      // 가격 조건 주문(…되면·떨어지면·넘으면 팔아줘)은 하지 않음: 지금 거는 지정가로 채우면 생각과 다르게 바로 체결될 수 있음
      if (/(되면|떨어지면|내려가면|빠지면|오르면|올라가면|넘으면|넘어가면|도달하면|닿으면|이하면|이상이면|밑으로|아래로\s?가면|예약|감시|스톱|손절|익절)/.test(t)) return { say: '가격 조건을 걸어 두는 주문은 키바가 하지 않아요. 지금 거는 지정가나 시장가 주문만 화면에 채워 드릴 수 있어요.', intent: 'order' };
      // 종목을 말하지 않았으면 '그거 사 줘·주문 화면'이나 수량만 말한 '두 주 사 줘'일 때 바로 앞 대화의 종목 (12/10: '삼성전자 얼마니?' 뒤 '두 주 구매해 줘'가 종목을 몰랐음)
      // 앞 종목으로 넘어가는 건 주문·수량·가격 말을 다 지우고 남는 이름이 없을 때만 (12/10: '키움증권 한 주 매수해 줘'가 앞에 말한 하이닉스로 열림). 남으면 아래 '정보만' 답 → 화면이 서버에서 종목을 찾음
      var rest0 = t.replace(/[\d,.영일이삼사오육칠팔구십백천만억]+\s?(만\s?)?원/g, '').replace(/(그거|그\s?종목|이거|이\s?종목|주문\s?(화면|창)?|호가|시장가|지정가|현재가|(\d[\d,]*|[영일이삼사오육칠팔구십백천만]+|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|스무|스물)\s?(주|개|원)|매수|매도|구매|구입|사\s?줘|사\s?주세요|살래|사자|사고\s?싶어|팔아\s?줘|팔아|팔래|해\s?줘|해\s?주세요|해|줘|좀|요|으로|로|에|을|를|만|더|키바야?|[\s.,!?~])/g, '');
      var oh = findStock(t) || (st.last && st.last.ref && rest0.length < 2 && /(그거|그 종목|이거|이 종목|주문\s?(화면|창)|호가|(\d+|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|스무)\s?주)/.test(t) ? findStock(st.last.ref) : null);
      if (oh && !oh.us) {
        var oc = orderCmd(t, { side: /(팔|매도)/.test(t) ? 'sell' : 'buy', type: 'limit', qty: 0, price: 0, hold: oh.s.qty || 0, tick: 1 });
        var fill = oc.patch.qty > 0;
        return { say: oh.s.name + ' 주문 화면을 열게요. ' + (fill ? '말씀하신 대로 채워 둘 테니 확인 버튼은 직접 눌러 주세요.' : '수량과 가격을 말로 하거나 눌러서 정해 주세요. 마지막 확인은 직접 눌러 주세요.'), intent: 'order', act: 'order', ref: oh.s.al[0], q: t, code: oh.s.code, side: /(팔|매도)/.test(t) ? 'sell' : 'buy', fill: oc.patch, confirm: oc.act === 'confirm' };
      }
      return { say: '키바는 정보만 알려드리고 주문은 하지 않아요. 주문은 영웅문 화면에서 직접 해 주세요.', intent: 'order' };
    }
    // 다시 말해 달라는 말만 있을 때만 앞 답을 다시 읽음 (12/10: '한 번 더 하면 돼. 삼전 얼마니'가 앞 FOMC 답을 다시 읽고 카드만 삼성전자였음)
    if (/(다시|한\s?번\s?더|뭐라고)/.test(t) && st.lastSay && !findStock(t) && t.replace(/다시|한\s?번\s?더|한\s?번만|뭐라고|말해|얘기해|들려|읽어|해|줘|줄래|주세요|주실래|요|했어|했지|라고|좀|키바|[\s?.!,]/g, '').length <= 2) return { say: st.lastSay, intent: 'repeat' };
    var m2 = /(쉽게|쉬운|어려워)/.test(t) ? 'easy' : /(자세히|전문|투자자\s?모드|숫자로|보통|일반\s?모드)/.test(t) ? 'normal' : null;
    if (m2 && !/뭐야|뜻/.test(t)) {
      var again = st.last && st.last.q ? converse0(st.last.q, Object.assign({}, st, { mode: m2, pendingResume: false, last: st.last.ref ? { ref: st.last.ref } : null })) : null;
      return { say: (again && again.say ? (m2 === 'easy' ? '쉽게 다시 말씀드릴게요. ' : '자세히 다시 말씀드릴게요. ') + again.say : (m2 === 'easy' ? '네, 다음 질문은 쉬운 말로 답해 드릴게요.' : '네, 다음 질문은 자세히 답해 드릴게요.')), intent: 'mode', act: 'mode', mode: m2 };
    }
    if (/(건너뛰|건너 뛰|넘어가|다음\s?거|스킵|패스)/.test(t) && st.hasRest) return { say: '', intent: 'skip', act: 'skip' };
    // "잠깐, 삼성전자는?"처럼 뒤에 질문이 붙으면 멈춤이 아니라 그 질문으로 받음
    var tq = t.replace(/^(잠깐만?|잠시만?|저기요?|아니)\s*[,.!~]?\s*/, '');
    if (tq !== t && hangulCount(tq) >= 3 && !/(멈춰|기다려|스톱|정지|잠깐)/.test(tq)) t = tq;
    else if (/(잠깐|멈춰|일시\s?정지|스톱|기다려)/.test(t)) return { say: '네, 잠시 멈출게요. "계속"이라고 하시면 이어서 읽어 드릴게요.', intent: 'pause', act: 'pause' };
    if (/(천천히|느리게|빨리|빠르게)/.test(t) && !/(얼마|왜)/.test(t)) { var slow = /(천천히|느리게)/.test(t); return { say: slow ? '네, 조금 천천히 말할게요.' : '네, 조금 빠르게 말할게요.', intent: 'rate', act: 'rate', delta: slow ? -0.15 : 0.15 }; }
    if (/(계속|이어서|브리핑\s?(계속|이어))/.test(t) && st.hasRest) return { say: '', intent: 'resume', act: 'resume' };
    if (/브리핑/.test(t) && /(해|들려|시작|틀어|부탁|줘|다시|듣고|들을)/.test(t) && !/(언제|몇\s?시|설정|그만|멈춰|끝|계속|이어)/.test(t)) return { say: '', intent: 'brief', act: 'brief' };
    if (/(뭐야|뜻|무슨\s?말|뭔데|뭐예요|뭐에요|설명해)/.test(t)) {
      var keys = Object.keys(TERMS).sort(function (a, b) { return b.length - a.length; });
      for (var i = 0; i < keys.length; i++) if (n.indexOf(norm(keys[i])) >= 0) return { say: TERMS[keys[i]], intent: 'term', q: t };
    }
    var QTY = /(몇\s?주|몇\s?개|수량|보유량|얼마나\s?(갖|가지|들고|사)|주\s?(갖고|가지고|들고)\s?있|(갖고|가지고|들고)\s?있는|[가-힣](?<!거래)(?<!물)(?<!판매)(?<!생산)량(\s|$|[?.!])|(^|\s)양(\s|$|[?.!]))/;
    if (/기준\s?금리/.test(t) && /(몇|얼마|지금|현재)/.test(t) && !/(언제|발표|결정|일정)/.test(t)) return { say: baseRateLine(), intent: 'rate0', q: t };
    if (!/(미국|연준|fomc)/i.test(t) && /(금통위|금리\s?(결정|발표)|물가\s?(발표|지표)|소비자\s?물가|생산자\s?물가|국내\s?(일정|발표))/.test(t) || (/(금리|물가)/.test(t) && /(영향|발표|결정|언제)/.test(t) && !/(미국|연준|fomc)/i.test(t))) { var fs = findStock(t), kl = krSched(t, mode, fs && !fs.us ? fs.s : null); if (kl) return { say: kl, intent: 'krsched', q: t }; }
    var hit = findStock(t);
    if (!hit && (QTY.test(t) || /(뭐\s?(갖고|가지고|들고)\s?있|보유\s?(종목|목록)|어떤\s?종목\s?(갖|가지|있))/.test(t))) return { say: '지금 갖고 계신 건 ' + HOLD.map(function (x) { return x.name + ' ' + x.qty + '주'; }).join(', ') + '예요.' + (mode === 'easy' ? '' : ' 관심 종목으로 ' + WATCH.filter(function (x) { return !x.temp; }).map(function (x) { return x.name; }).join(', ') + '도 보고 있어요.'), intent: 'qty', q: t };
    if (!hit && /(그거|그건|거기|그 종목|걔|아까 그)/.test(t) && st.last && st.last.ref) hit = findStock(st.last.ref);
    if (hit) {
      var s = hit.s;
      if (hit.us) {
        var v = snap === 'close' ? s.live : s.ov;
        return { say: s.name + (mode === 'easy' ? '는 ' + (snap === 'close' ? '지금 미국 장에서 ' : '어젯밤 미국 장에서 ') + pct(v) + ' ' + upw(v, mode) + '.' : (mode === 'pro' ? ' ' + s.px + '달러, ' + spct(v) + '.' : '는 ' + s.px + '달러로, ' + pct(v) + ' ' + mv(v, true) + '.')), intent: 'us', ref: s.al[0], q: t };
      }
      var r = rank(snap, { mode: mode })
        .filter(function (x) { return x.s.code === s.code; })[0];
      if (/(왜|뉴스|공시|이유|이슈|소식|예전|과거|비슷한)/.test(t)) {
        var ns = newsFor(s.code, snap);
        if (!ns.length) return { say: josa(s.name, '은', '는') + ' ' + (mode === 'easy' ? '오늘 특별한 소식은 없어요. 시장 전체 흐름을 따라 움직이고 있어요.' : (mode === 'pro' ? '현재 확인된 주요 뉴스·공시 없음.' : '지금 확인된 주요 뉴스나 공시는 없어요. 시장 흐름을 따라 움직이는 것으로 보여요.')), intent: 'news', ref: s.al[0], q: t };
        var nn = ns.sort(function (a, b) { return b.imp - a.imp; })[0];
        var cg = chgAt(s, snap), why = /(왜|이유|원인)/.test(t);
        var head = why ? josa(s.name, '은', '는') + ' ' + REF[snap] + ' ' + pct(cg) + ' ' + mv(cg, true) + '. ' + (nn.kind === '공시' ? '오늘 나온 공시 영향으로 보여요. ' : '관련 보도가 영향을 준 것으로 보여요. ') : s.name + ' 관련해서 ' + nn.kind + '가 있었어요. ';
        return { say: head + (mode === 'easy' ? nn.easy : mode === 'pro' ? nn.inv : josa(nn.title, '이에요', '예요') + '.') + (nn.past ? ' ' + precLine(nn.past, mode) : ''), intent: 'news', ref: s.al[0], q: t };
      }
      if (QTY.test(t) && !/(수익|벌|손익|손해|잃)/.test(t)) {
        if (!s.qty) return { say: josa(s.name, '은', '는') + ' 갖고 계신 주식은 없고, 관심 종목으로만 보고 있어요.', intent: 'qty', ref: s.al[0], q: t };
        var pq = priceAt(s, snap), vq = s.qty * pq;
        return { say: mode === 'pro' ? s.name + ' ' + s.qty + '주 보유, 평균 매입가 ' + won(s.avg) + ', 평가금액 ' + won(vq) + '.' : josa(s.name, '은', '는') + ' ' + s.qty + '주 갖고 계세요. ' + (mode === 'easy' ? '지금 가격으로 ' + kmoney(vq) + '어치예요.' : '평균 ' + won(s.avg) + '에 사셨고, 지금 가격으로 평가금액은 ' + won(vq) + '이에요.'), intent: 'qty', ref: s.al[0], q: t };
      }
      if (/(수익|벌|손익|손해|잃)/.test(t)) {
        if (!s.qty) return { say: josa(s.name, '은', '는') + ' 관심 종목이라 보유 수익률은 없어요. ' + REF[snap] + ' ' + pct(r.c) + ' ' + upw(r.c, mode) + '.', intent: 'ret', ref: s.al[0], q: t };
        var px = priceAt(s, snap), pl = s.qty * (px - s.avg), rr = (px / s.avg - 1) * 100;
        return { say: mode === 'easy' ? josa(s.name, '은', '는') + ' ' + s.qty + '주 갖고 계시고, 평가 손익은 ' + (pl >= 0 ? '플러스 ' : '마이너스 ') + kmoney(Math.abs(pl)) + '이에요.' + ' 퍼센트로는 ' + (rr < 0 ? '마이너스 ' : '') + pct(rr) + '예요.' : mode === 'pro' ? s.name + ' ' + s.qty + '주, 평균 매입가 ' + won(s.avg) + ', 평가손익 ' + (pl >= 0 ? '+' : '−') + won(Math.abs(pl)) + ', 수익률 ' + spct(rr) + '.' : josa(s.name, '은', '는') + ' ' + s.qty + '주 갖고 계세요. 평균 매입가가 ' + won(s.avg) + '이라, 지금 평가손익은 ' + (pl >= 0 ? '플러스 ' : '마이너스 ') + won(Math.abs(pl)) + ', 수익률은 ' + (rr < 0 ? '마이너스 ' : '') + pct(rr) + '예요.', intent: 'ret', ref: s.al[0], q: t };
      }
      return { say: stockLine(r, snap, mode), intent: 'price', ref: s.al[0], q: t };
    }
    if (/(제일|가장|젤)\s?(많이)?\s?(오른|올랐|상승)/.test(t) || /(제일|가장|젤)\s?(많이)?\s?(내린|내렸|떨어|하락)/.test(t)) {
      var dn = /(내린|내렸|떨어|하락)/.test(t), arr = HOLD.concat(WATCH.filter(function (x) { return !x.temp; })).map(function (x) { return { s: x, c: chgAt(x, snap) }; }).sort(function (a, b) { return dn ? a.c - b.c : b.c - a.c; }), b0 = arr[0];
      return { say: (mode === 'pro' ? '' : REF[snap] + ' ') + (dn ? '가장 많이 떨어진 건 ' : '가장 많이 오른 건 ') + (b0.s.qty ? '' : '관심 종목 ') + josa(b0.s.name, '이에요', '예요') + '. ' + pct(b0.c) + ' ' + mv(b0.c, true) + '.' + (arr[1] ? ' 그다음은 ' + arr[1].s.name + '로, ' + pct(arr[1].c) + ' ' + mv(arr[1].c, true) + '.' : ''), intent: 'top', ref: b0.s.al[0], q: t };
    }
    if (/(손해|손실|마이너스|물린|잃고\s?있)/.test(t) && /(종목|뭐|어떤|있어|있나)/.test(t)) {
      var los = HOLD.filter(function (x) { return priceAt(x, snap) < x.avg; });
      if (!los.length) return { say: '지금 산 가격보다 내려 있는 종목은 없어요.', intent: 'loss', q: t };
      return { say: '산 가격보다 내려가 있는 종목은 ' + los.map(function (x) { var pl = x.qty * (priceAt(x, snap) - x.avg); return x.name + '로, ' + kmoney(pl) + ' 손실'; }).join(', ') + '이에요.', intent: 'loss', ref: los[0].al[0], q: t };
    }
    if (/(비중|비율|얼마나\s?차지|포트폴리오)/.test(t)) {
      var P0 = portfolio(snap), wv = HOLD.map(function (x) { return { s: x, w: x.qty * priceAt(x, snap) / P0.val * 100 }; }).sort(function (a, b) { return b.w - a.w; });
      return { say: '비중이 큰 순서로 ' + wv.map(function (x) { return x.s.name + ' ' + Math.round(x.w) + '%'; }).join(', ') + '예요.' + (wv[0].w > 40 && mode !== 'pro' ? ' ' + wv[0].s.name + ' 비중이 꽤 큰 편이에요.' : ''), intent: 'weight', q: t };
    }
    if (/(내일|모레)\s?(일정|뭐\s?있)/.test(t) || /(중요한|큰)\s?(일정|이벤트)/.test(t)) return { say: keyEvent(mode) || '이번 주에는 큰 일정이 없어요.', intent: 'sched', q: t };
    if (/(주가|시세|얼마야|얼마예요|얼마에요)/.test(t) && !/(수익|벌|자산|잔고|계좌|내\s?돈)/.test(t)) return { say: '그 종목은 지금 보유나 관심 목록에 없어서 알려드리기 어려워요. 영웅문에서 관심 종목으로 추가하면 브리핑에도 넣어 드릴게요. 지금은 ' + HOLD.map(function (h) { return h.name; }).join(', ') + '를 물어보실 수 있어요.', intent: 'nostock', q: t };
    if (/(수익률|수익|얼마\s?벌|손익|오늘\s?어때|어때\s?오늘|성적)/.test(t)) return { say: pfLine(snap, mode), intent: 'pf', q: t };
    if (/(자산|잔고|계좌|총\s?얼마|내\s?돈|얼마\s?있)/.test(t)) return { say: pfLine(snap, mode), intent: 'pf', q: t };
    if (/(미국|해외|나스닥|뉴욕|미장|s&p|다우|환율)/i.test(t)) return { say: usLine(mode, snap === 'close'), intent: 'us', q: t };
    if (/(코스피|코스닥|시장|장\s?(어때|분위기)|국내)/.test(t)) return { say: snap === 'pre' ? '아직 장 시작 전이에요. 어제 코스피는 ' + pct(KR.kospi.y) + ' ' + upw(KR.kospi.y, mode) + '.' : krLine(snap === 'week' ? 'close' : snap, mode), intent: 'kr', q: t };
    if (/(뉴스|공시|소식|이슈)/.test(t)) {
      var top = NEWS.filter(function (x) { return x.at <= Math.min(SNAPI[snap], 3); }).sort(function (a, b) { return b.imp - a.imp; }).slice(0, 2);
      return { say: '중요도 순으로 말씀드릴게요. ' + top.map(function (x) { return find(x.code).name + ', ' + (mode === 'easy' ? x.easy : x.title + '.'); }).join(' 다음은 '), intent: 'news', q: t };
    }
    if (/(일정|이벤트|발표|이번\s?주|다음\s?주|캘린더)/.test(t)) return { say: /다음\s?주/.test(t) ? schedLine(SCHED.next, '다음 주에는', mode) : schedLine(SCHED.today.concat(SCHED.week), '확인해 둘 일정은', mode), intent: 'sched', q: t };
    // 시연 한마디 (12/10 사용자): '우리 몇 등 할 것 같아?' → 1등이요. 종목 순위 질문(삼성전자 시총 몇 등)은 제외
    if (CHEER.test(t) && !findStock(t)) return { say: CHEER_SAY, intent: 'cheer' };
    if (GREET.test(t)) return { say: GREET_SAY, intent: 'cheer' };  // 시연 첫 마디: '키바야, 안녕' → 심사위원 인사 (12/10 사용자). 말 전체가 인사일 때만
    if (/(너\s?(누구|이름)|이름이\s?뭐|누구야|자기소개)/.test(t)) return { say: '저는 키움의 음성 투자 비서 키바예요. 키움의 키, 카피바라의 바를 따서 지었어요. 느긋해 보여도 시장 소식은 놓치지 않아요.', intent: 'name' };
    if (/(뭐\s?할\s?수|도움|사용법|어떻게\s?써)/.test(t)) return { say: '보유 종목 시세, 수익률, 뉴스와 공시, 미국 증시, 경제 일정을 물어보실 수 있어요. 예를 들면 "삼전 몇 주 있어?"나 "하이닉스 왜 올랐어?"처럼요.', intent: 'help' };
    return { say: '', intent: 'unknown', q: t };
  }

  // 서버(키움 잔고·현재가)에서 받은 실제 보유 종목으로 교체. list: [{code,name,qty,avg_price,price,change_rate}]
  function setHoldings(list) {
    if (!Array.isArray(list) || !list.length) return 0;
    var next = list.filter(function (h) { return h && h.code && +h.price > 0; }).map(function (h) {
      var old = find(String(h.code)), cur = Math.abs(+h.price), base = cur / (1 + (+h.change_rate || 0) / 100);
      var nm = String(h.name || h.code);
      return { code: String(h.code), name: nm, al: old ? old.al : [nm.toLowerCase().replace(/\s/g, ''), nm], qty: +h.qty || 0, avg: Math.abs(+h.avg_price) || cur,
        sig: old ? old.sig : 1.8, y: old ? old.y : 0, w: old ? old.w : 0, p: { pre: base, am: cur, noon: cur, close: cur }, rt: { cur: cur, chg: +h.change_rate || 0 }, live: true };
    });
    if (!next.length) return 0;
    HOLD.splice.apply(HOLD, [0, HOLD.length].concat(next));
    for (var i = WATCH.length - 1; i >= 0; i--) if (next.some(function (h) { return h.code === WATCH[i].code; })) WATCH.splice(i, 1);
    reAlias();
    return next.length;
  }
  function reAlias() {
    ALIAS.length = 0;
    all().forEach(function (x) { x.al.forEach(function (a) { ALIAS.push({ a: norm(a), s: x }); }); });
    US.forEach(function (u) { u.al.forEach(function (a) { ALIAS.push({ a: norm(a), s: u, us: true }); }); });
    ALIAS.sort(function (x, y) { return y.a.length - x.a.length; });
  }
  // 보유·관심에 없는 종목을 말로 주문할 때: 서버가 찾아 준 종목을 관심 목록 끝에 잠깐 붙여 주문 화면을 열 수 있게
  function addStock(h) {
    if (!h || !h.code || !(+h.price > 0)) return null;
    var old = find(String(h.code)); if (old) return old;
    var cur = Math.abs(+h.price), base = cur / (1 + (+h.change_rate || 0) / 100), nm = String(h.name || h.code);
    var st = { code: String(h.code), name: nm, al: [nm.toLowerCase().replace(/\s/g, ''), nm], qty: 0, avg: cur, sig: 1.8, y: 0, w: 0, p: { pre: base, am: cur, noon: cur, close: cur }, rt: { cur: cur, chg: +h.change_rate || 0 }, live: true, temp: true };
    WATCH.push(st); reAlias(); return st;
  }
  // 실시간 체결 한 건 반영. 바뀌었으면 true
  function tick(code, price, chg) {
    var st = find(String(code)); if (!st || !(+price > 0)) return false;
    var old = st.rt ? st.rt.cur : null;
    st.rt = { cur: +price, chg: +chg || 0, prev: old }; st.live = true;
    return old !== +price;
  }
  var ORIG = JSON.stringify(all().map(function (x) { return x.p; }));
  function applySnapshot(snap) {
    var n = 0, list = snap && Array.isArray(snap.stocks) ? snap.stocks : [];
    list.forEach(function (q) {
      var st = find(String(q.code || '')), cur = Math.abs(+q.cur), base = Math.abs(+q.base);
      if (!st || !isFinite(cur) || !isFinite(base) || cur <= 0 || base <= 0) return;
      st.p = { pre: base, am: cur, noon: cur, close: cur }; st.live = true; n++;
    });
    return n;
  }
  function resetSnapshot() { var o = JSON.parse(ORIG); all().forEach(function (x, i) { x.p = o[i]; x.live = false; }); }

  // ---------- 주문 화면 음성 입력: 말로 종목·매수/매도·수량·가격을 채우고 조절. 주문 전송은 하지 않음(마지막 확인은 사람이 화면에서 누름)
  var KDIG = { '영': 0, '공': 0, '일': 1, '이': 2, '삼': 3, '사': 4, '오': 5, '육': 6, '륙': 6, '칠': 7, '팔': 8, '구': 9 };
  var KNAT = [['스무', 20], ['스물', 20], ['열', 10], ['아홉', 9], ['여덟', 8], ['일곱', 7], ['여섯', 6], ['다섯', 5], ['네', 4], ['넷', 4], ['세', 3], ['셋', 3], ['두', 2], ['둘', 2], ['한', 1], ['하나', 1]];
  function sinoNum(w) {  // '십팔만오천' → 185000, '18만5천' → 185000
    w = w.replace(/[\s,]/g, ''); if (!w) return null;
    if (/^\d+(\.\d+)?$/.test(w)) return +w;
    var total = 0, sec = 0, cur = 0, ok = false, m, U = { '십': 10, '백': 100, '천': 1000 };
    var re = /(\d+(?:\.\d+)?)|([영공일이삼사오육륙칠팔구])|([십백천])|(만|억)/g;
    while ((m = re.exec(w))) {
      ok = true;
      if (m[1]) cur = +m[1];
      else if (m[2]) cur = KDIG[m[2]];
      else if (m[3]) { sec += (cur || 1) * U[m[3]]; cur = 0; }
      else { total += (sec + cur || 1) * (m[4] === '만' ? 1e4 : 1e8); sec = 0; cur = 0; }
    }
    return ok ? total + sec + cur : null;
  }
  function qtyNum(w) {  // '열 주', '다섯', '20', '스물다섯'
    w = w.replace(/\s/g, '');
    if (/^[\d,]+$/.test(w)) return +w.replace(/,/g, '');
    var n = 0, rest = w, hit = true;
    while (rest && hit) { hit = false; for (var i = 0; i < KNAT.length; i++) if (rest.indexOf(KNAT[i][0]) === 0) { n += KNAT[i][1]; rest = rest.slice(KNAT[i][0].length); hit = true; break; } }
    if (n && !rest) return n;
    var v = sinoNum(w); return v != null && v > 0 ? Math.round(v) : null;
  }
  var NUMW = '[\\d,.]+|[영공일이삼사오육륙칠팔구십백천만억\\d,.\\s]+|(?:스무|스물|열|아홉|여덟|일곱|여섯|다섯|네|넷|세|셋|두|둘|한|하나)+';
  var TNW = '\\d+|하나|한|둘|두|셋|세|넷|네|다섯|여섯|일곱|여덟|아홉|열';
  function krTick(p) { return p < 2000 ? 1 : p < 5000 ? 5 : p < 20000 ? 10 : p < 50000 ? 50 : p < 200000 ? 100 : p < 500000 ? 500 : 1000; }  // 국내 주식 호가 단위 (2023년 개편)
  function priceLimits(prev) { var hi = prev * 1.3, lo = prev * 0.7, th = krTick(hi), tl = krTick(lo); return [Math.ceil(lo / tl - 1e-9) * tl, Math.floor(hi / th + 1e-9) * th]; }  // [하한가, 상한가]
  var CHEER = /(몇\s?등|몇\s?위)\s?(이나|쯤|정도)?\s?(할|하겠|할까|될까|먹|예상|같아|것\s?같|거\s?같)/, CHEER_SAY = '1등이요. 제가 옆에서 응원할게요.';
  var GREET = /^(헤이\s*)?(키바야?|기바야?)?[\s,.!~]*(안녕|안녕하세요|안녕하십니까|안뇽|하이|헬로|반가워|반가워요|반갑습니다)[\s,.!?~]*(키바야?)?[\s,.!?~]*$/, GREET_SAY = '안녕하세요, 김건 팀장님! 키바예요. 궁금한 거 편하게 물어보세요.';
  function orderCmd(text, o) {
    // o: {side, type, qty, price, hold(보유 수량), buyMax, tick, px, sheet('confirm'이면 확인 창이 열림)}. 반환 {patch, say, act}  act: 'confirm'(확인 창 열기) | 'close' | 'back' | 'nosend' | null
    var t = ordNorm(String(text || '').replace(/키바야?\s*,?\s*/g, '').trim()), patch = {}, says = [], m;  // '처분해'·'팔아 버려'도 매도로
    if (!t) return { patch: patch, say: '', act: null };
    var n = t.replace(/\s/g, '');
    if (/(되면|떨어지면|내려가면|오르면|올라가면|넘으면|도달하면|닿으면|예약|감시|스톱|손절|익절)/.test(t)) return { patch: patch, say: '가격 조건을 걸어 두는 주문은 할 수 없어요. 지금 거는 지정가나 시장가만 돼요.', act: null };
    // 그만두는 말 (12/9 주문 화면 점검: '종료·끝·꺼·됐어·홈으로'는 안 먹고 '주문 취소'는 확인 창을 열던 것)
    // 확인 창이 열려 있으면 창만 닫고(close), 아니면 주문 화면을 나가 키바로(back). 키바 대화 끝내기(converse end)와는 따로
    if (/미체결/.test(t)) return { patch: patch, say: '미체결 주문 취소는 영웅문 화면에서 직접 해 주세요.', act: null };
    var sheet = o.sheet === 'confirm';
    if (sheet && /(취소|아니|아냐|안\s?해|안\s?할|안\s?살|안\s?팔|닫아|그만|됐어|잠깐|다시\s?할게)/.test(t)) return { patch: patch, say: '', act: 'close' };
    if (/(취소|뒤로|나가|그만|닫아|종료|끝내|끝낼|^끝(이야|이에요|요)?$|\s끝$|됐어|됐다|홈으로|처음으로|안\s?할래|안\s?할게|안\s?살래|안\s?팔래|안\s?해)/.test(t) || /(^|\s|키바\s?)(꺼|꺼\s?줘|꺼라|끄자)(요)?$/.test(t)) return { patch: patch, say: '', act: sheet ? 'close' : 'back' };
    if (/다른\s?(종목|거|주식|회사)/.test(t)) return { patch: patch, say: '어떤 종목으로 바꿀까요? 종목 이름을 말씀해 주세요.', act: null };
    if (/(매도|팔)/.test(t)) patch.side = 'sell'; else if (/(매수|사\s?줘|살래|사자|사\b|살게)/.test(t)) patch.side = 'buy';
    // 12/10 사용자: '시장가로 (바꿔 줘)'도 말로 바꿈. 주문은 여전히 확인 버튼·비밀번호를 손으로 눌러야 나감. 지금 가격으로 바로 체결된다고 알려 줌
    if (/시장가/.test(n)) { patch.type = 'market'; says.push('지금 가격으로 바로 체결돼요'); }
    else if (/(지정가|현재가)/.test(n)) { patch.type = 'limit'; if (/현재가/.test(n) && o.px) patch.price = o.px; }
    var side = patch.side || o.side, ez = !!o.easy, max = side === 'sell' ? (o.hold || 0) : (o.buyMax == null ? 9999 : o.buyMax);
    // 질문: 몇 주까지 살·팔 수 있는지, 지금 몇 주인지, 모두 얼마인지 (값은 바꾸지 않음)
    if (side === 'buy' && o.buyMax == null && (/(몇\s?주|얼마|최대).{0,6}(살|팔)\s?수/.test(t) || /(최대|전부|다\s?사)/.test(t))) return { patch: patch, say: '살 수 있는 돈을 아직 못 불러왔어요. 몇 주 ' + (ez ? '살지' : '매수할지') + ' 말씀해 주세요.', act: null };
    if (/(몇\s?주|얼마|최대).{0,6}(살|팔)\s?수/.test(t)) return { patch: patch, say: '최대 ' + max + '주까지 ' + (side === 'sell' ? '팔' : '살') + ' 수 있어요.', act: null };
    if (/(지금|현재)\s?몇\s?주/.test(t)) return { patch: patch, say: '지금 ' + (o.qty || 0) + '주로 넣어 뒀어요.', act: null };
    if (/(총|전체|모두|다\s?해서|합계|금액).{0,4}얼마/.test(t)) { var p0 = o.type === 'market' ? (o.px || o.price || 0) : (o.price || o.px || 0); return { patch: patch, say: (o.qty || 0) + '주, 모두 ' + won((o.qty || 0) * p0) + (o.type === 'market' ? '쯤' : '') + '이에요.', act: null }; }
    // 호가 올리고 내리기 (12/10 사용자: '호가 두 개 내려 줘'). '두 호가·두 칸·2틱 올려', '호가 두 개 내려'. 가격대별 호가 단위(KRX)로 한 칸씩
    var tmv = t.match(new RegExp('(?:(' + TNW + ')\\s*(?:호가|칸|틱|단계)|호가\\s*(' + TNW + ')?\\s*(?:개|칸|틱|단계|호가)?)\\s*(?:만큼\\s*)?(?:더\\s*)?(올려|올리|위로|높여|높게|내려|내리|아래로|낮춰|낮게)'));
    if (tmv) {
      var tk0 = Math.min(50, qtyNum(tmv[1] || tmv[2] || '1') || 1), up0 = /(올려|올리|위로|높여|높게)/.test(tmv[3]), p1 = o.price || o.px || 0;
      if (p1 > 0) { for (var ti = 0; ti < tk0; ti++) p1 = up0 ? p1 + krTick(p1) : Math.max(1, p1 - krTick(p1 - 1)); patch.price = p1; patch.type = 'limit'; }
      t = t.replace(tmv[0], ' ');  // '두 개'가 수량으로 잡히지 않게
    }
    // 수량 ('주'·'개' 둘 다, '하나 더'처럼 단위 없이도)
    var U = '(?:주|개)', CNT = '(?:하나|둘|셋|넷|다섯|여섯|일곱|여덟|아홉|열|한|두|세|네)';
    if (((m = t.match(new RegExp('(' + NUMW + ')\\s*' + U + '\\s*(더|추가|늘려)'))) || (m = t.match(new RegExp('(' + CNT + ')\\s*(더|추가|늘려)')))) && qtyNum(m[1])) patch.qty = (o.qty || 0) + qtyNum(m[1]);
    else if (((m = t.match(new RegExp('(' + NUMW + ')\\s*' + U + '\\s*(빼|줄여|덜)'))) || (m = t.match(new RegExp('(' + CNT + ')\\s*(빼|줄여|덜)')))) && qtyNum(m[1])) patch.qty = Math.max(0, (o.qty || 0) - qtyNum(m[1]));
    else if ((m = t.match(new RegExp('(' + NUMW + ')\\s*개'))) && qtyNum(m[1])) patch.qty = qtyNum(m[1]);
    // 수량
    if (patch.qty != null) { }
    else if ((m = t.match(new RegExp('(' + NUMW + ')\\s*주\\s*(더|추가|늘려)'))) && qtyNum(m[1])) patch.qty = (o.qty || 0) + qtyNum(m[1]);
    else if ((m = t.match(new RegExp('(' + NUMW + ')\\s*주\\s*(빼|줄여|덜)'))) && qtyNum(m[1])) patch.qty = Math.max(0, (o.qty || 0) - qtyNum(m[1]));
    else if ((m = t.match(new RegExp('(' + NUMW + ')\\s*주(?![가-힣]*식)'))) && qtyNum(m[1])) patch.qty = qtyNum(m[1]);
    else if (/(최대|전부|전량|다\s?(팔|사))/.test(t)) patch.qty = max;
    else if (/(절반|반만|반\s?(팔|사))/.test(t)) {
      if (Math.floor(max / 2) < 1) return { patch: patch, say: max + '주라 반으로 나눌 수 없어요.', act: null };
      patch.qty = Math.floor(max / 2); if (max % 2) says.push(max + '주의 절반을 내림해서 ' + patch.qty + '주로 넣었어요');
    }
    if (patch.qty != null && max != null && patch.qty > max) { patch.qty = max; says.push(side === 'sell' ? '보유 수량까지만 넣었어요' : '넣을 수 있는 만큼만 넣었어요'); }
    // 가격
    var tk = o.tick || 1;
    if ((m = t.match(new RegExp('(' + NUMW + ')\\s*원'))) && sinoNum(m[1]) > 0) { patch.price = Math.round(sinoNum(m[1]) / tk) * tk; patch.type = 'limit'; }
    // 상한가·하한가(전일 종가 ±30%) 밖 가격은 끝에서 멈춤 (12/10 사용자: 가능한 범위를 벗어나면 막기)
    if (patch.price != null && o.prev > 0) { var lim = priceLimits(o.prev); if (patch.price > lim[1]) { patch.price = lim[1]; says.push('상한가까지만 넣었어요'); } else if (patch.price < lim[0]) { patch.price = lim[0]; says.push('하한가까지만 넣었어요'); } }
    if (patch.qty == null && /(^|\s)(0|영|공)\s?주(?![가-힣]*식)/.test(t)) return { patch: patch, say: '수량은 1주부터 넣을 수 있어요.', act: null };
    var changed = Object.keys(patch).length > 0;
    // 확인 창은 '주문해 줘·넣어·보내·진행'처럼 분명히 말할 때만. '열 주로 해 줘'처럼 값만 바꾸는 말로는 열지 않음
    var wantSend = /(주문|넣어|보내|진행|체결|확인\s?창|^(네\s?)?확인(해\s?줘|할게|해요|이요)?$|ㄱㄱ)/.test(t.replace(/[\s.!?]+$/, '')) && !/(얼마|뭐|어떻게)/.test(t);
    if (!changed && !wantSend) return { patch: patch, say: '주문 화면에서는 "10주", "5주 더", "18만 5천 원", "호가 두 개 내려", "시장가로", "매도로"처럼 말해 주세요.', act: null };
    var f = Object.assign({}, o, patch), parts = [];
    if (patch.side) parts.push(ez ? (f.side === 'sell' ? '파는 주문' : '사는 주문') : (f.side === 'sell' ? '매도' : '매수'));
    if (patch.type || patch.price != null) parts.push(f.type === 'market' ? (ez ? '지금 가격' : '시장가') : (ez ? kmoney(f.price) : won(f.price) + ' 지정가'));
    if (patch.qty != null) parts.push(f.qty + '주');
    var lastP = parts.length ? parts[parts.length - 1] : '', lc = lastP.charCodeAt(lastP.length - 1) - 0xAC00, ro = lc >= 0 && lc < 11172 && lc % 28 && lc % 28 !== 8 ? '으로' : '로';  // 받침 있으면 '으로' (ㄹ 받침은 '로')
    var say = (parts.length ? parts.join(', ') + ro + (ez ? ' 바꿨어요. ' : ' 맞췄어요. ') : '') + (says.length ? says.join('. ') + '. ' : '');
    if (wantSend) {
      if (!(f.qty > 0)) return { patch: patch, say: say + '수량을 먼저 말씀해 주세요.', act: null };
      return { patch: patch, say: say + '확인 창을 열었어요. 내용을 보고 확인 버튼을 직접 눌러 주세요.', act: 'confirm' };
    }
    if (changed && f.qty > 0) say += '주문하려면 "주문해 줘"라고 말씀해 주세요.';
    return { patch: patch, say: say.trim(), act: null };
  }
  var api = { tick: tick, setHoldings: setHoldings, KRSCHED: KRSCHED, krSched: krSched, applySnapshot: applySnapshot, resetSnapshot: resetSnapshot, HOLD: HOLD, WATCH: WATCH, US: US, NEWS: NEWS, SCHED: SCHED, SLOTS: SLOTS, IDX: IDX, KR: KR, FX: FX, TERMS: TERMS, ME: ME,
    won: won, kmoney: kmoney, pct: pct, spct: spct, priceAt: priceAt, chgAt: chgAt, dwonAt: dwonAt, portfolio: portfolio, rank: rank, briefing: briefing, markDelivered: markDelivered, sinceChanges: sinceChanges, converse: converse, find: find, findStock: findStock, addStock: addStock, fix: fix, newsFor: newsFor, orderCmd: orderCmd, ordNorm: ordNorm, qtyNum: qtyNum, sinoNum: sinoNum };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.Air = api;
})(this);
