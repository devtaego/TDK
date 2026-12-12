"""컷아웃 -> 공통 캔버스로 정렬 + 리그(목 높이, 머리 중심, 눈 위치) 추출 -> rig.json"""
import json
import numpy as np
from PIL import Image
from scipy import ndimage as nd

OUT = __file__.rsplit('tools', 1)[0]
NAMES = ['wave', 'thumbs', 'laptop', 'tablet', 'run', 'coffee', 'sleep', 'search']
W, H, FOOT = 400, 420, 410   # 모든 포즈 발바닥을 같은 높이에
# 머리 원 (x/W, y/H, 반지름/W) — 자동 검출이 팔·소품과 헷갈려 눈으로 맞춤
HEAD = {'wave': (.507, .365, .30), 'thumbs': (.49, .356, .30), 'laptop': (.443, .476, .27),
        'tablet': (.493, .356, .30), 'run': (.55, .365, .29), 'coffee': (.467, .43, .31),
        'sleep': (.633, .69, .25), 'search': (.483, .413, .29)}
rig = {'w': W, 'h': H, 'foot': FOOT / H, 'poses': {}}

for n in NAMES:
    im = Image.open(f'{OUT}/cut_{n}.png')
    a = np.asarray(im)
    al = a[..., 3] > 128
    cx = nd.center_of_mass(al)[1]
    ox, oy = int(round(W/2 - cx)), FOOT - im.height
    canvas = Image.new('RGBA', (W, H)); canvas.paste(im, (ox, oy))
    canvas.save(f'{OUT}/pose_{n}.png', optimize=True)
    c = np.asarray(canvas).astype(int); r, g, b, A = (c[..., i] for i in range(4))
    vis = A > 128
    navy = vis & (b > r + 25) & (r < 90) & (g < 90)
    ys, xs = np.nonzero(vis)
    top, bot = ys.min(), ys.max()
    # 목: 스카프(남색) 맨 윗줄. 발(남색)과 헷갈리지 않게 위쪽 70%만
    nys = np.nonzero(navy[:int(top + (bot-top)*0.7)].sum(1) > 6)[0]
    neck = nys.min() if len(nys) else int(top + (bot-top)*0.45)
    head = vis[:neck]
    hy, hx = nd.center_of_mass(head)
    hr = np.ptp(np.nonzero(head.any(0))[0]) / 2
    # 눈: 머리 안의 작고 둥근 검은 점
    dark = vis & (r < 70) & (g < 60) & (b < 70) & (np.abs(b - r) < 25)
    dark[neck:] = False
    lab, k = nd.label(dark)
    eyes = []
    for sl, i in zip(nd.find_objects(lab), range(1, k+1)):
        hh, ww = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        area = (lab[sl] == i).sum()
        if 4 <= hh <= 22 and 0.6 < ww/hh < 1.6 and area > 0.55*hh*ww and area > 12:
            ey, ex = nd.center_of_mass(lab == i)
            eyes.append([round(ex/W, 4), round(ey/H, 4), round(max(hh, ww)/2/W, 4)])
    hx, hy, hr = HEAD[n]
    rig['poses'][n] = {'hx': hx, 'hy': hy, 'hr': hr, 'top': round(top/H, 4),
                       'eyes': [[float(v) for v in e] for e in eyes]}
    print(n, rig['poses'][n])
json.dump(rig, open(f'{OUT}/rig.json', 'w'), indent=1)
