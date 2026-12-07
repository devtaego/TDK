// AIR 기본 음성 오브 (캐릭터 없는 버전). 시리·빅스비처럼 빛 덩어리가 듣고·생각하고·말한다.
// <script src="air-orb.js"></script>
// <air-orb state="listening" size="160"></air-orb>
// state: idle | greet | listening | thinking | working | speaking | alert | sleep   (air-mascot과 같음)
// el.level = 0..1  마이크/TTS 음량
(() => {
const COLORS = [[228, 0, 127], [122, 31, 209], [58, 91, 255], [255, 122, 195]];  // 키움 핑크·보라·파랑·연핑크
// 상태별 성격: 크기, 빛이 흐르는 속도, 밝기
const MOOD = {
  idle:      { s: .86, spin: .25, glow: .55 },
  greet:     { s: .95, spin: .6,  glow: .8 },
  listening: { s: .92, spin: .45, glow: .75 },
  thinking:  { s: .8,  spin: 1.8, glow: .7 },
  working:   { s: .8,  spin: 1.3, glow: .65 },
  speaking:  { s: .9,  spin: .7,  glow: .8 },
  alert:     { s: .95, spin: .9,  glow: .95 },
  sleep:     { s: .7,  spin: .1,  glow: .3 },
};
class Spring {
  constructor(x, k = 70, c = 12) { Object.assign(this, { x, t: x, v: 0, k, c }); }
  step(dt) { this.v += ((this.t - this.x) * this.k - this.v * this.c) * dt; this.x += this.v * dt; }
}

class AirOrb extends HTMLElement {
  static observedAttributes = ['size', 'state'];
  level = 0;
  #lv = 0; #t = 0; #phase = 0; #raf = 0; #last = 0; #visible = true; #rip = []; #ripT = 0; #pulseT = 0;
  #s = { size: new Spring(.86), spin: new Spring(.25, 30, 10), glow: new Spring(.55, 40, 10) };

  constructor() {
    super();
    const r = this.attachShadow({ mode: 'open' });
    r.innerHTML = `<style>:host{--size:160px;display:inline-block;width:var(--size);height:var(--size);position:relative}
      canvas{width:100%;height:100%;display:block}</style><canvas></canvas>`;
    this.cv = r.querySelector('canvas'); this.ctx = this.cv.getContext('2d');
  }
  connectedCallback() {
    this.setAttribute('role', 'img');
    if (!this.hasAttribute('state')) this.setAttribute('state', 'idle');
    this.inited = Promise.resolve();
    if (this.hasAttribute('manual')) return;  // 움짤 녹화용
    this.io = new IntersectionObserver(([e]) => { this.#visible = e.isIntersecting; }); this.io.observe(this);
    this.#last = performance.now();
    const loop = now => { if (this.#visible) this.#frame(Math.min(.05, (now - this.#last) / 1000)); this.#last = now; this.#raf = requestAnimationFrame(loop); };
    this.#raf = requestAnimationFrame(loop);
  }
  disconnectedCallback() { cancelAnimationFrame(this.#raf); this.io?.disconnect(); }
  attributeChangedCallback(n, _, v) {
    if (n === 'size') this.style.setProperty('--size', `${parseInt(v) || 160}px`);
    if (n === 'state') { this.setAttribute('aria-label', `AIR ${v}`); if (v === 'greet' || v === 'alert') this.#pulseT = 0.0001; }
  }
  get state() { return this.getAttribute('state'); } set state(v) { this.setAttribute('state', v); }
  async ready() { await this.inited; }
  step(dt) { this.#frame(dt); }

  #frame(dt) {
    this.#t += dt;
    const t = this.#t, st = MOOD[this.state] ? this.state : 'idle', m = MOOD[st], s = this.#s;
    this.#lv += ((+this.level || 0) - this.#lv) * Math.min(1, dt * 16);
    const L = this.#lv;
    const breathe = Math.sin(t * (st === 'sleep' ? 1.1 : 2)) * (st === 'sleep' ? .04 : .02);
    // 인사·알림: 통통 튀는 맥박
    let pulse = 0;
    if (this.#pulseT > 0) { this.#pulseT += dt; pulse = Math.sin(this.#pulseT * 14) * Math.exp(-this.#pulseT * 4) * .12; if (this.#pulseT > 1.2) this.#pulseT = st === 'alert' ? .0001 : 0; }
    s.size.t = m.s + breathe + L * (st === 'listening' ? .14 : .1) + pulse;
    s.spin.t = m.spin + L * .8; s.glow.t = m.glow + L * .25;
    for (const k in s) s[k].step(dt);
    this.#phase += s.spin.x * dt;  // 속도가 바뀌어도 색 위치가 튀지 않게 누적
    // 듣는 중: 소리가 들어오면 바깥으로 퍼지는 물결
    if (st === 'listening' && (this.#ripT -= dt) < 0 && L > .15) { this.#rip.push(0); this.#ripT = .35 - L * .2; }
    this.#rip = this.#rip.map(r => r + dt * .9).filter(r => r < 1);

    const dpr = Math.min(devicePixelRatio || 1, 3), w = Math.round(this.clientWidth * dpr) || 1;
    if (this.cv.width !== w) { this.cv.width = this.cv.height = w; }
    const c = this.ctx, C = w / 2, R = w * .3 * s.size.x;
    c.clearRect(0, 0, w, w);

    // 바깥 후광
    const halo = c.createRadialGradient(C, C, R * .6, C, C, R * 1.65);
    halo.addColorStop(0, `rgba(228,0,127,${.28 * s.glow.x})`); halo.addColorStop(.5, `rgba(122,31,209,${.12 * s.glow.x})`); halo.addColorStop(1, 'rgba(122,31,209,0)');
    c.fillStyle = halo; c.fillRect(0, 0, w, w);
    for (const r of this.#rip) {
      c.beginPath(); c.arc(C, C, R * (1.02 + r * .6), 0, Math.PI * 2);
      c.strokeStyle = `rgba(228,0,127,${(1 - r) * .45})`; c.lineWidth = w * .012 * (1 - r); c.stroke();
    }

    // 본체: 색 덩어리 4개가 서로 돌며 섞임 (겉은 매끈한 원)
    c.save();
    c.beginPath(); c.arc(C, C, R, 0, Math.PI * 2); c.clip();
    c.fillStyle = '#2b0f4f'; c.fillRect(0, 0, w, w);
    c.globalCompositeOperation = 'lighter';
    COLORS.forEach(([r, g, b], i) => {
      const a = this.#phase * (i % 2 ? -1 : 1) * (.6 + i * .15) + i * 1.7;
      const ox = C + Math.cos(a) * R * .38, oy = C + Math.sin(a * 1.13) * R * .32;
      const gr = c.createRadialGradient(ox, oy, 0, ox, oy, R * (.85 + .1 * Math.sin(t * 1.3 + i)));
      gr.addColorStop(0, `rgba(${r},${g},${b},.72)`); gr.addColorStop(1, `rgba(${r},${g},${b},0)`);
      c.fillStyle = gr; c.fillRect(0, 0, w, w);
    });
    c.globalCompositeOperation = 'source-over';
    // 유리구슬 같은 입체 하이라이트
    const hl = c.createRadialGradient(C - R * .35, C - R * .45, 0, C - R * .35, C - R * .45, R * .9);
    hl.addColorStop(0, 'rgba(255,255,255,.55)'); hl.addColorStop(.35, 'rgba(255,255,255,.12)'); hl.addColorStop(1, 'rgba(255,255,255,0)');
    c.fillStyle = hl; c.fillRect(0, 0, w, w);
    const rim = c.createRadialGradient(C, C, R * .7, C, C, R * 1.05);
    rim.addColorStop(0, 'rgba(255,255,255,0)'); rim.addColorStop(1, 'rgba(255,200,235,.35)');
    c.fillStyle = rim; c.fillRect(0, 0, w, w);
    c.restore();

    // 생각 중: 구슬 위를 도는 빛줄기
    if (st === 'thinking' || st === 'working') {
      const a0 = t * (st === 'thinking' ? 4 : 6);
      c.beginPath(); c.arc(C, C, R * 1.12, a0, a0 + Math.PI * .7);
      c.strokeStyle = 'rgba(255,170,220,.85)'; c.lineWidth = w * .014; c.lineCap = 'round'; c.stroke();
    }
    // 잠자기: 어둡게
    if (st === 'sleep') { c.fillStyle = 'rgba(20,10,40,.25)'; c.beginPath(); c.arc(C, C, R, 0, Math.PI * 2); c.fill(); }
  }
}
customElements.define('air-orb', AirOrb);
})();
