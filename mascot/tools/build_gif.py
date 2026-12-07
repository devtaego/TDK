"""녹화 프레임(mascot/gif/frames/<상태>/*.png) -> 움짤
- kiwoobara_<상태>.gif / air-orb_<상태>.gif   : 흰 배경 (카톡·PPT·노션용)
- kiwoobara_<상태>.webp / air-orb_<상태>.webp : 투명 배경 (앱·웹·Figma용)
사용: python mascot/tools/build_gif.py
"""
from pathlib import Path
from PIL import Image

GIF_DIR = Path(__file__).resolve().parent.parent / 'gif'
FPS, GIF_W, WEBP_W, PAD = 25, 240, 320, 6

for d in sorted((GIF_DIR / 'frames').iterdir()):
    frames = [Image.open(p).convert('RGBA') for p in sorted(d.glob('*.png'))]
    if not frames or '_' not in d.name:  # 예전 형식(상태 이름만) 폴더는 건너뜀
        continue
    el, st = d.name.split('_', 1)
    name = f"{'kiwoobara' if el == 'mascot' else 'air-orb'}_{st}"
    # 모든 프레임을 덮는 영역으로 잘라 여백 최소화 (점프·효과 포함)
    box = None
    for f in frames:
        b = f.getchannel('A').point(lambda a: 255 if a > 8 else 0).getbbox()
        if b: box = b if not box else (min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3]))
    w, h = frames[0].size
    box = (max(0, box[0] - PAD), max(0, box[1] - PAD), min(w, box[2] + PAD), min(h, box[3] + PAD))
    frames = [f.crop(box) for f in frames]
    size = lambda W: (W, round(frames[0].height * W / frames[0].width))

    webp = [f.resize(size(WEBP_W), Image.LANCZOS) for f in frames]
    webp[0].save(GIF_DIR / f'{name}.webp', save_all=True, append_images=webp[1:], duration=1000 // FPS,
                 loop=0, quality=88, method=5)

    gif = []
    for f in frames:
        bg = Image.new('RGBA', f.size, (255, 255, 255, 255)); bg.alpha_composite(f)
        gif.append(bg.convert('RGB').resize(size(GIF_W), Image.LANCZOS))
    # 전체 프레임 공통 팔레트 → 프레임마다 색이 깜빡이지 않게
    strip = Image.new('RGB', (gif[0].width, gif[0].height * min(12, len(gif))))
    for k, g in enumerate(gif[::max(1, len(gif) // 12)][:12]): strip.paste(g, (0, k * g.height))
    pal = strip.quantize(colors=255, method=Image.Quantize.MEDIANCUT)
    q = [g.quantize(palette=pal, dither=Image.Dither.FLOYDSTEINBERG) for g in gif]
    q[0].save(GIF_DIR / f'{name}.gif', save_all=True, append_images=q[1:], duration=1000 // FPS, loop=0, optimize=True)
    print(name, len(frames), 'frames', size(GIF_W), 'gif /', size(WEBP_W), 'webp')
