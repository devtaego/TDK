// 키워바라 움짤 프레임 녹화: 헤드리스 Chrome에서 실제 엔진을 프레임 단위로 돌려 투명 PNG로 저장
// 사용: (서버 실행 중) node mascot/tools/record.mjs [http://localhost:8000]
// 다음: python mascot/tools/build_gif.py
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync, rmSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const BASE = process.argv[2] || 'http://localhost:8000';
const OUT = join(dirname(fileURLToPath(import.meta.url)), '..', 'gif', 'frames');
const STATES = ['idle', 'greet', 'listening', 'thinking', 'working', 'speaking', 'alert', 'sleep', 'showcase'];
const ELS = (process.argv[3] || 'mascot,orb').split(',');
const CHROME = ['C:/Program Files/Google/Chrome/Application/chrome.exe', 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/usr/bin/google-chrome'].find(existsSync);
const PORT = 9333, profile = join(tmpdir(), 'kiwoobara-rec');

const chrome = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, '--hide-scrollbars',
  '--force-device-scale-factor=2', '--window-size=500,500', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', 'about:blank'], { stdio: 'ignore' });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let target;
for (let k = 0; k < 50 && !target; k++) {
  await sleep(200);
  try { target = (await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json()).find(t => t.type === 'page'); } catch {}
}
if (!target) { chrome.kill(); throw new Error('Chrome 디버깅 포트에 연결하지 못했어요'); }

const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise(r => ws.onopen = r);
let id = 0; const pending = new Map(), events = [];
ws.onmessage = e => { const m = JSON.parse(e.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); } else events.push(m); };
const send = (method, params = {}) => new Promise((res, rej) => {
  const i = ++id; pending.set(i, m => m.error ? rej(new Error(`${method}: ${m.error.message}`)) : res(m.result)); ws.send(JSON.stringify({ id: i, method, params }));
});
const evalJs = async expr => {
  const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
};

await send('Page.enable'); await send('Runtime.enable');
await send('Emulation.setDefaultBackgroundColorOverride', { color: { r: 0, g: 0, b: 0, a: 0 } });
try {
  for (const el of ELS) for (const st of STATES) {
    const dir = join(OUT, `${el}_${st}`); rmSync(dir, { recursive: true, force: true }); mkdirSync(dir, { recursive: true });
    events.length = 0;
    await send('Page.navigate', { url: `${BASE}/mascot/tools/record.html?state=${st}&el=${el}&fps=25` });
    await sleep(300);
    for (let k = 0; k < 100 && !(await evalJs("location.search.includes('state=" + st + "&el=" + el + "') && typeof prep === 'function'").catch(() => false)); k++) await sleep(100);
    if (process.env.DEBUG) console.log(await evalJs('location.href + " " + document.readyState + " " + typeof prep'));
    const clip = await evalJs('prep()');
    for (let f = 0; f < clip.frames; f++) {
      await evalJs('frame()');
      const { data } = await send('Page.captureScreenshot', { format: 'png', clip: { x: clip.x, y: clip.y, width: clip.width, height: clip.height, scale: 1 } });
      writeFileSync(join(dir, `${String(f).padStart(3, '0')}.png`), Buffer.from(data, 'base64'));
    }
    console.log(el, st, clip.frames, 'frames');
  }
} finally { ws.close(); chrome.kill(); }
