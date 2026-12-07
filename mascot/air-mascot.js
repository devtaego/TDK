// 키워바라(AIR 마스코트): WebGL 메시 변형으로 한 장짜리 그림을 관절처럼 움직인다 (2.5D).
// <script src="air-mascot.js"></script>
// <air-mascot state="idle" size="220"></air-mascot>
// state: idle | greet | listening | thinking | working | speaking | alert | sleep
// el.level = 0..1  마이크/TTS 음량 (듣기·말하기 반응)
(() => {
const BASE = new URL('.', document.currentScript.src).href;
const POSE = { idle: 'coffee', greet: 'wave', listening: 'tablet', thinking: 'search',
  working: 'laptop', speaking: 'thumbs', alert: 'run', sleep: 'sleep' };
const RIG = fetch(BASE + 'rig.json').then(r => r.json());
const IMGS = {};
const loadImg = n => IMGS[n] ||= new Promise((ok, err) => {
  const i = new Image(); i.onload = () => ok(i); i.onerror = err; i.src = `${BASE}pose_${n}.png`;
});
const REDUCED = matchMedia('(prefers-reduced-motion: reduce)');

const VS = `
attribute vec2 a_uv;
uniform vec2 u_size; uniform vec3 u_head; uniform vec4 u_view; uniform vec2 u_sq;
uniform float u_rot, u_yaw, u_pitch, u_lean, u_breath, u_hop, u_foot, u_bodyYaw;
varying vec2 v_uv; varying float v_head, v_nx;
void main(){
  vec2 p = a_uv * u_size, hc = u_head.xy; float hr = u_head.z;
  float d = length(p - hc);
  float w = 1.0 - smoothstep(hr*0.92, hr*1.3, d);           // 머리 가중치 (목에서 부드럽게 끊김)
  float bulge = max(0.0, 1.0 - d*d/(hr*hr));                 // 얼굴 앞쪽일수록 많이 밀림 = 고개 돌림
  p += vec2(u_yaw*0.17, u_pitch*0.13) * hr * bulge;
  vec2 piv = hc + vec2(0.0, hr*0.85), q = p - piv; float a = u_rot*w;
  p = piv + vec2(q.x*cos(a) - q.y*sin(a), q.x*sin(a) + q.y*cos(a));
  float cx = u_size.x*0.5, bx = (p.x - cx)/(u_size.x*0.4);
  p.x += u_bodyYaw * u_size.x*0.035 * max(0.0, 1.0 - bx*bx) * (1.0 - w);  // 몸통 입체감
  float h = u_foot - p.y;
  p.x = cx + (p.x - cx) * u_sq.x * (1.0 - u_breath*0.012);
  p.y = u_foot - h * u_sq.y * (1.0 + u_breath*0.024);
  p.x += u_lean * h*h / (u_size.y*0.8);                      // 발은 고정, 위로 갈수록 휘어짐
  p.y -= u_hop;
  v_uv = a_uv; v_head = w; v_nx = clamp((a_uv.x*u_size.x - hc.x)/hr, -1.0, 1.0);
  vec2 c = (p - u_view.xy) / u_view.zw;
  gl_Position = vec4(c.x*2.0 - 1.0, 1.0 - c.y*2.0, 0.0, 1.0);
}`;
const FS = `
precision highp float;  // VS와 공유하는 uniform 정밀도 일치 (불일치 시 링크 실패)
uniform sampler2D u_tex; uniform vec2 u_size; uniform vec3 u_eye0, u_eye1; uniform float u_blink, u_yaw;
varying vec2 v_uv; varying float v_head, v_nx;
vec2 blink(vec2 px, vec3 e){                                  // 눈 주변을 세로로 눌러 감기게
  vec2 o = px - e.xy; float bx = e.z*1.9, by = e.z*2.6;
  if (e.z <= 0.0 || abs(o.x) > bx || abs(o.y) > by) return px;
  float f = 1.0 / max(1.0 - u_blink, 0.07);
  o.y = mix(o.y, clamp(o.y*f, -by, by), smoothstep(bx, bx*0.6, abs(o.x)));
  return e.xy + o;
}
void main(){
  vec2 px = blink(blink(v_uv*u_size, u_eye0), u_eye1);
  vec4 c = texture2D(u_tex, px/u_size);
  c.rgb *= 1.0 + 0.07*u_yaw*v_nx*v_head;                      // 고개 돌린 쪽이 살짝 밝게
  gl_FragColor = c;
}`;

class Spring {
  constructor(x = 0, k = 90, c = 13) { Object.assign(this, { x, t: x, v: 0, k, c }); }
  step(dt) { this.v += ((this.t - this.x) * this.k - this.v * this.c) * dt; this.x += this.v * dt; }
}
const rnd = (a, b) => a + Math.random() * (b - a);

const CSS = `
:host{--size:220px;display:inline-block;width:var(--size);aspect-ratio:1.16/1.12;position:relative;contain:layout}
canvas{position:absolute;inset:0;width:100%;height:100%}
.shadow{position:absolute;left:50%;width:46%;height:6%;margin-left:-23%;border-radius:50%;
  background:radial-gradient(closest-side,rgba(20,10,50,.38),transparent);pointer-events:none}
.fx{position:absolute;inset:0;pointer-events:none;font-family:system-ui,sans-serif}
.fx>*{position:absolute;opacity:0;transition:opacity .35s}
:host([state=thinking]) .bubble,:host([state=sleep]) .zzz,:host([state=idle]) .steam,
:host([state=greet]) .spark,:host([state=speaking]) .spark,:host([state=alert]) .bang,
:host([state=listening]) .waves{opacity:1}
.bubble{width:30%;height:17%;transform:translate(-10%,-100%)}
.bubble b{position:absolute;inset:0;background:#fff;border-radius:999px;box-shadow:0 3px 10px rgba(40,20,90,.18);
  display:flex;align-items:center;justify-content:center;gap:9%}
.bubble i{width:13%;aspect-ratio:1;border-radius:50%;background:#7a63c9;animation:dot 1.1s ease-in-out infinite}
.bubble i:nth-child(2){animation-delay:.15s}.bubble i:nth-child(3){animation-delay:.3s}
.bubble s,.bubble u{position:absolute;background:#fff;border-radius:50%;box-shadow:0 2px 6px rgba(40,20,90,.15)}
.bubble s{width:14%;aspect-ratio:1;left:2%;bottom:-22%}.bubble u{width:8%;aspect-ratio:1;left:-8%;bottom:-48%}
@keyframes dot{0%,60%,100%{transform:none;opacity:.5}30%{transform:translateY(-45%);opacity:1}}
.zzz span{position:absolute;color:#e8417a;font-weight:800;font-size:calc(var(--size)*.1);animation:zz 3s ease-out infinite;opacity:0}
.zzz span:nth-child(2){animation-delay:1s;font-size:calc(var(--size)*.08)}.zzz span:nth-child(3){animation-delay:2s;font-size:calc(var(--size)*.065)}
@keyframes zz{0%{opacity:0;transform:translate(0,0) rotate(-10deg) scale(.6)}20%{opacity:1}100%{opacity:0;transform:translate(calc(var(--size)*.12),calc(var(--size)*-.22)) rotate(12deg) scale(1.1)}}
.steam span{position:absolute;width:calc(var(--size)*.035);height:calc(var(--size)*.09);border-radius:50%;
  border-left:calc(var(--size)*.012) solid rgba(255,255,255,.85);animation:steam 2.6s ease-in-out infinite;opacity:0}
.steam span:nth-child(2){left:calc(var(--size)*.04);animation-delay:1.3s}
@keyframes steam{0%{opacity:0;transform:translateY(0) scaleX(1)}30%{opacity:.9}100%{opacity:0;transform:translateY(calc(var(--size)*-.12)) scaleX(-1)}}
.spark span{position:absolute;width:calc(var(--size)*.07);aspect-ratio:1;background:#ffc93c;
  clip-path:polygon(50% 0,62% 38%,100% 50%,62% 62%,50% 100%,38% 62%,0 50%,38% 38%);animation:spark 1.6s ease-in-out infinite;transform:scale(0)}
.spark span:nth-child(2){left:calc(var(--size)*.07);top:calc(var(--size)*.06);width:calc(var(--size)*.045);animation-delay:.5s}
.spark span:nth-child(3){left:calc(var(--size)*-.02);top:calc(var(--size)*.1);width:calc(var(--size)*.035);animation-delay:1s}
@keyframes spark{0%,100%{transform:scale(0) rotate(0)}40%{transform:scale(1) rotate(45deg)}70%{transform:scale(.2) rotate(90deg)}}
.bang span{position:absolute;width:calc(var(--size)*.022);height:calc(var(--size)*.07);background:#e8417a;border-radius:9px;
  transform-origin:50% 260%;animation:bang .55s ease-in-out infinite alternate}
.bang span:nth-child(1){transform:rotate(-35deg)}.bang span:nth-child(3){transform:rotate(35deg)}
@keyframes bang{to{height:calc(var(--size)*.085);opacity:.6}}
.waves span{position:absolute;width:calc(var(--size)*.1);aspect-ratio:1;border-radius:50%;border:calc(var(--size)*.014) solid transparent;
  border-right-color:#e8417a;transform:scale(calc(.6 + var(--lv,0)*.9));opacity:calc(.25 + var(--lv,0)*.75)}
.waves span:nth-child(2){left:calc(var(--size)*.035);transform:scale(calc(.9 + var(--lv,0)*1.3));opacity:calc(var(--lv,0)*.8)}
@media (prefers-reduced-motion:reduce){.fx *{animation-duration:4s!important}}
`;

class AirMascot extends HTMLElement {
  static observedAttributes = ['state', 'size'];
  level = 0;
  #lv = 0; #pose = null; #want = 'coffee'; #swapAt = 0; #t = 0; #raf = 0; #last = 0; #visible = true;
  #s = { rot: new Spring(0, 70, 11), yaw: new Spring(0, 45, 10), pitch: new Spring(0, 55, 11),
    lean: new Spring(0, 50, 9), sx: new Spring(1, 300, 13), sy: new Spring(1, 300, 13) };
  #hop = 0; #vy = 0; #breath = 0; #blinkT = 9; #nextBlink = 2; #glance = 0; #nextGlance = 0;
  #tilt = 1; #nextTilt = 0; #nextHop = 0; #cool = 0;

  constructor() {
    super();
    const r = this.attachShadow({ mode: 'open' });
    r.innerHTML = `<style>${CSS}</style><div class="shadow"></div><canvas></canvas>
      <div class="fx"><div class="bubble"><b><i></i><i></i><i></i></b><s></s><u></u></div>
      <div class="zzz"><span>z</span><span>z</span><span>z</span></div><div class="steam"><span></span><span></span></div>
      <div class="spark"><span></span><span></span><span></span></div><div class="bang"><span></span><span></span><span></span></div>
      <div class="waves"><span></span><span></span></div></div>`;
    this.cv = r.querySelector('canvas'); this.shadowEl = r.querySelector('.shadow');
    this.fx = Object.fromEntries([...r.querySelectorAll('.fx>*')].map(e => [e.className, e]));
  }

  connectedCallback() { this.inited = this.#setup(); }
  async #setup() {
    this.setAttribute('role', 'img');
    if (!this.hasAttribute('state')) this.setAttribute('state', 'idle');
    this.rig = await RIG;
    this.#initGL();
    if (this.hasAttribute('manual')) return;  // 움짤 녹화용: step(dt)로 직접 프레임 진행
    this.io = new IntersectionObserver(([e]) => { this.#visible = e.isIntersecting; });
    this.io.observe(this);
    this.#last = performance.now();
    const loop = now => { this.#frame(Math.min(0.05, (now - this.#last) / 1000)); this.#last = now; this.#raf = requestAnimationFrame(loop); };
    this.#raf = requestAnimationFrame(loop);
    Object.values(POSE).forEach(loadImg);  // 나머지 포즈 미리 로드
  }
  disconnectedCallback() { cancelAnimationFrame(this.#raf); this.io?.disconnect(); }
  async ready() {
    await this.inited;
    await Promise.all(Object.values(POSE).map(n => loadImg(n).then(img => this.#texFor(n, img))));
  }
  step(dt) { this.#frame(dt); }

  attributeChangedCallback(name, _, v) {
    if (name === 'size') this.style.setProperty('--size', `${parseInt(v) || 220}px`);
    if (name !== 'state') return;
    const s = POSE[v] ? v : 'idle';
    this.setAttribute('aria-label', `키워바라 ${s}`);
    const pose = POSE[s];
    if (pose === this.#want) return;
    this.#want = pose;
    if (!this.#pose) return;
    // 포즈 전환: 꾹 눌렸다가(squash) 바뀌면서 튀어오름(stretch)
    this.#s.sy.t = 0.84; this.#s.sx.t = 1.12; this.#swapAt = this.#t + 0.13;
  }
  get state() { return this.getAttribute('state'); }
  set state(v) { this.setAttribute('state', v); }

  #initGL() {
    const gl = this.gl = this.cv.getContext('webgl', { premultipliedAlpha: true, alpha: true, antialias: true });
    const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s)); return s; };
    const p = this.prog = gl.createProgram();
    gl.attachShader(p, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(p, sh(gl.FRAGMENT_SHADER, FS)); gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    gl.useProgram(p);
    const N = 48, M = 50, uv = [], idx = [];
    for (let j = 0; j <= M; j++) for (let i = 0; i <= N; i++) uv.push(i / N, j / M);
    for (let j = 0; j < M; j++) for (let i = 0; i < N; i++) {
      const a = j * (N + 1) + i, b = a + 1, c = a + N + 1, d = c + 1; idx.push(a, b, c, b, d, c);
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(uv), gl.STATIC_DRAW);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(idx), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(p, 'a_uv'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    this.nIdx = idx.length;
    this.u = {}; for (const n of ['size', 'head', 'view', 'sq', 'rot', 'yaw', 'pitch', 'lean', 'breath', 'hop', 'foot', 'bodyYaw', 'eye0', 'eye1', 'blink', 'tex'])
      this.u[n] = gl.getUniformLocation(p, 'u_' + n);
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
    this.tex = {};
    const { w, h } = this.rig;
    this.view = [-0.08 * w, -0.12 * h, 1.16 * w, 1.12 * h];
  }

  #texFor(name, img) {
    const gl = this.gl;
    if (this.tex[name]) return this.tex[name];
    const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
    for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]])
      gl.texParameteri(gl.TEXTURE_2D, k, v);
    return this.tex[name] = t;
  }

  #jump(v) { if (this.#hop <= 0) { this.#vy = v; this.#s.sy.v += v / 90; this.#s.sx.v -= v / 160; } }

  // 상태별 '의도': 매 프레임 스프링 목표값만 정하고, 실제 움직임은 스프링이 자연스럽게 따라감
  #behave(dt) {
    const s = this.#s, t = this.#t, L = this.#lv, st = this.state;
    const k = REDUCED.matches ? 0.35 : 1;
    let br = 0.3, ba = 1, glanceAmp = 0.5, gMin = 2, gMax = 4.5, rot = 0, pitch = 0, lean = 0, sy = 1, sx = 1;
    if ((this.#nextTilt -= dt) < 0) { this.#tilt = -this.#tilt; this.#nextTilt = rnd(2.2, 4); }
    switch (st) {
      case 'idle': rot = 0.03 * Math.sin(t * 0.5); pitch = -0.08 + 0.06 * Math.sin(t * 0.33); glanceAmp = 0.75; break;
      case 'greet': br = 0.45; glanceAmp = 0.1;
        lean = 0.05 * Math.sin(t * 5.6); rot = 0.13 * Math.sin(t * 5.6 + 0.7);
        if ((this.#nextHop -= dt) < 0) { this.#jump(150); this.#nextHop = 1.5; } break;
      case 'listening': glanceAmp = 0.2; gMin = 2.5;
        rot = 0.15 * this.#tilt; pitch = 0.3 + L * 0.45 * (0.5 + 0.5 * Math.sin(t * 9)); sy = 1 + L * 0.02; break;
      case 'thinking': br = 0.25; glanceAmp = 0.95; gMin = 0.8; gMax = 1.8;
        pitch = -0.3 + 0.08 * Math.sin(t * 0.9); rot = 0.12 * Math.sin(t * 0.8) - this.#glance * 0.08; lean = 0.02 * Math.sin(t * 0.6); break;
      case 'working': br = 0.35; glanceAmp = 0.3;
        rot = 0.018 * Math.sin(t * 14); pitch = 0.18 + 0.06 * Math.sin(t * 13); break;
      case 'speaking': br = 0.35; glanceAmp = 0.25; gMin = 1.5;
        pitch = L * 0.55 - 0.05; rot = 0.07 * Math.sin(t * 2.7) + L * 0.06; sy = 1 + L * 0.045; sx = 1 - L * 0.02;
        if (L > 0.8 && (this.#cool -= dt) < 0) { this.#jump(90); this.#cool = 0.9; } break;
      case 'alert': br = 0.6; glanceAmp = 0; lean = 0.05; rot = 0.08 * Math.sin(t * 11);
        if ((this.#nextHop -= dt) < 0) { this.#jump(230); this.#nextHop = 0.55; } break;
      case 'sleep': br = 0.16; ba = 2.4; glanceAmp = 0; rot = 0.03 * Math.sin(t * 0.3); break;
    }
    if ((this.#nextGlance -= dt) < 0) {
      this.#glance = Math.random() < 0.35 ? 0 : rnd(-1, 1) * glanceAmp;  // 가끔은 정면(사용자) 보기
      this.#nextGlance = rnd(gMin, gMax);
    }
    s.yaw.t = this.#glance * k; s.rot.t = (rot + this.#glance * 0.1) * k; s.pitch.t = pitch * k; s.lean.t = lean * k;
    if (this.#t >= this.#swapAt) { s.sy.t = 1 + (sy - 1) * k; s.sx.t = 1 + (sx - 1) * k; }
    this.#breath += dt * Math.PI * 2 * br; this.breathAmp = ba * k;
  }

  #frame(dt) {
    if (!this.#visible || !this.gl) return;
    this.#t += dt;
    const s = this.#s;
    this.#lv += ((+this.level || 0) - this.#lv) * Math.min(1, dt * 18);
    this.style.setProperty('--lv', this.#lv.toFixed(3));
    // 포즈 교체 (처음 1회 + 전환 squash 바닥에서)
    if ((!this.#pose || (this.#want !== this.#pose && this.#t >= this.#swapAt))) {
      const want = this.#want;
      loadImg(want).then(img => { this.#texFor(want, img); });
      if (this.tex[want]) {
        const first = !this.#pose;
        this.#pose = want;
        if (!first) { s.sy.t = 1; s.sx.t = 1; s.sy.v += 4.5; s.sx.v -= 2.5; this.#jump(110); }
      }
    }
    if (!this.#pose) return;
    this.#behave(dt);
    for (const sp of Object.values(s)) sp.step(dt);
    // 점프 물리 + 착지 squash
    if (this.#hop > 0 || this.#vy > 0) {
      this.#vy -= 1500 * dt; this.#hop += this.#vy * dt;
      if (this.#hop <= 0) { this.#hop = 0; s.sy.v -= Math.min(6, -this.#vy / 70); s.sx.v += Math.min(4, -this.#vy / 110); this.#vy = 0; }
    }
    // 눈 깜빡임 (가끔 두 번)
    this.#blinkT += dt;
    if ((this.#nextBlink -= dt) < 0) { this.#blinkT = 0; this.#nextBlink = Math.random() < 0.2 ? 0.28 : rnd(2, 5); }
    const blink = this.#blinkT < 0.16 ? Math.sin(Math.PI * this.#blinkT / 0.16) : 0;

    const gl = this.gl, { w, h, foot } = this.rig, P = this.rig.poses[this.#pose], u = this.u;
    const dpr = Math.min(devicePixelRatio || 1, 3), cw = Math.round(this.clientWidth * dpr), ch = Math.round(this.clientHeight * dpr);
    if (this.cv.width !== cw || this.cv.height !== ch) { this.cv.width = cw; this.cv.height = ch; }
    gl.viewport(0, 0, cw, ch); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
    gl.bindTexture(gl.TEXTURE_2D, this.tex[this.#pose]);
    gl.uniform2f(u.size, w, h); gl.uniform4f(u.view, ...this.view);
    gl.uniform3f(u.head, P.hx * w, P.hy * h, P.hr * w);
    gl.uniform2f(u.sq, s.sx.x, s.sy.x);
    gl.uniform1f(u.rot, s.rot.x); gl.uniform1f(u.yaw, s.yaw.x); gl.uniform1f(u.pitch, s.pitch.x);
    gl.uniform1f(u.lean, s.lean.x); gl.uniform1f(u.bodyYaw, s.yaw.x * 0.6);
    gl.uniform1f(u.breath, Math.sin(this.#breath) * this.breathAmp);
    gl.uniform1f(u.hop, this.#hop); gl.uniform1f(u.foot, foot * h);
    const e = P.eyes || [], eye = i => e[i] ? [e[i][0] * w, e[i][1] * h, e[i][2] * w] : [0, 0, 0];
    gl.uniform3f(u.eye0, ...eye(0)); gl.uniform3f(u.eye1, ...eye(1)); gl.uniform1f(u.blink, blink * 0.95);
    gl.drawElements(gl.TRIANGLES, this.nIdx, gl.UNSIGNED_SHORT, 0);

    // 그림자 + 효과를 머리 위치에 붙임
    const [vx, vy, vw, vh] = this.view, X = x => (x - vx) / vw * 100, Y = y => (y - vy) / vh * 100;
    const sh = this.shadowEl.style, hs = Math.max(0.55, 1 - this.#hop / 220);
    sh.top = `${Y(foot * h) - 3}%`; sh.transform = `scale(${hs * s.sx.x})`; sh.opacity = hs;
    const hx = P.hx * w + s.yaw.x * 10 + s.lean.x * 120, hy = P.hy * h - this.#hop, hr = P.hr * w;
    const place = (el, x, y) => { el.style.left = `${X(x)}%`; el.style.top = `${Y(y)}%`; };
    place(this.fx.bubble, hx + hr * 0.55, hy - hr * 0.85);
    place(this.fx.zzz, hx + hr * 0.5, hy - hr * 0.7);
    place(this.fx.spark, hx + hr * 0.75, hy - hr * 1.05);
    place(this.fx.bang, hx + hr * 0.7, hy - hr * 1.1);
    place(this.fx.waves, hx - hr * 1.25, hy - hr * 0.1);
    place(this.fx.steam, 0.7 * w, 0.5 * h - this.#hop);
  }
}
customElements.define('air-mascot', AirMascot);
})();
