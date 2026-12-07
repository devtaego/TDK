"""원본 8컷 시트 -> 배경 제거된 전신 PNG. 사용: python tools/cutout.py <sheet>"""
import sys, json
import numpy as np
from PIL import Image
from scipy import ndimage as nd

SRC = sys.argv[1]
OUT = __file__.rsplit('tools', 1)[0]
NAMES = ['wave', 'thumbs', 'laptop', 'tablet', 'run', 'coffee', 'sleep', 'search']
CX = [(8, 378), (392, 762), (776, 1146), (1159, 1529)]
CY = [(57, 522), (553, 983)]
IN = 5  # 카드 가장자리 살짝만 (손끝이 카드 끝까지 감)

im = np.asarray(Image.open(SRC).convert('RGB')).astype(np.float32)

def dist(a, bg):
    # 밝기 차는 약하게, 색조 차는 강하게: 흰 머그는 남기고 보라 그림자는 배경으로
    lum = np.abs(a.mean(-1) - bg.mean(-1))
    ca = np.stack([a[..., 0]-a[..., 1], a[..., 2]-a[..., 1]], -1)
    cb = np.stack([bg[..., 0]-bg[..., 1], bg[..., 2]-bg[..., 1]], -1)
    return 0.6*lum + 2.5*np.linalg.norm(ca - cb, axis=-1)

def fit_bg(a, mask):
    h, w = mask.shape
    yy, xx = np.mgrid[0:h, 0:w] / np.array([h, w])[:, None, None]
    A = np.stack([np.ones_like(xx), xx, yy, xx*xx, yy*yy, xx*yy], -1)
    coef, *_ = np.linalg.lstsq(A[mask], a[mask], rcond=None)
    return A @ coef

for i, n in enumerate(NAMES):
    (x0, x1), (y0, y1) = CX[i % 4], CY[i // 4]
    a = im[y0+IN:y1-IN, x0+IN:x1-IN]
    h, w, _ = a.shape
    border = np.concatenate([a[:4].reshape(-1, 3), a[-4:].reshape(-1, 3), a[:, :4].reshape(-1, 3), a[:, -4:].reshape(-1, 3)])
    mask = dist(a, np.median(border, 0)[None, None]) < 30
    for _ in range(2):
        bg = fit_bg(a, mask)
        d = dist(a, bg)
        mask = d < 14
    # 테두리와 이어진 배경만 제거 (K 글자·머그잔 같은 내부 흰색 보존)
    lab, _ = nd.label(d < 34)
    edge = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    bgreg = np.isin(lab, edge[edge > 0])
    fg = ~bgreg
    # 본체와 붙은 덩어리만 유지 (분홍 효과선·zzz·반짝이·김은 코드로 다시 그림)
    lab2, k = nd.label(fg)
    sizes = nd.sum(fg, lab2, range(1, k+1))
    fg = lab2 == (np.argmax(sizes) + 1)
    fg = nd.binary_fill_holes(fg)
    # 발밑 보라 그림자 제거 (그림자는 코드로 다시 그림). 아래 14%에서 밝은 보라만.
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    ys = np.nonzero(fg.any(1))[0]
    low = np.zeros_like(fg); low[int(ys[-1] - (ys[-1]-ys[0])*0.14):] = True
    shadow = low & (b-g > 12) & (a.mean(-1) > 165) & (r-b < 15)
    fg &= ~nd.binary_dilation(shadow, iterations=1)
    lab2, k = nd.label(fg)
    sizes = nd.sum(fg, lab2, range(1, k+1))
    fg = lab2 == (np.argmax(sizes) + 1)
    # 부드러운 가장자리: 경계 근처는 배경과의 차이로 알파
    ring = fg & ~nd.binary_erosion(fg, iterations=2)
    alpha = fg.astype(np.float32)
    alpha[ring] = np.clip((d[ring] - 10) / 40, 0, 1)
    alpha = nd.grey_erosion(alpha, size=2)  # 1px 안쪽으로: 밝은 테두리 번짐 제거
    alpha = nd.gaussian_filter(alpha, 0.6) * fg
    # 가장자리 배경색 번짐 제거 (언프리멀티플라이)
    rgb = a.copy()
    t = np.clip(alpha, 0.05, 1)[..., None]
    rgb = np.where(alpha[..., None] < 0.999, (a - bg*(1-t)) / t, a)
    out = np.dstack([np.clip(rgb, 0, 255), alpha*255]).astype(np.uint8)
    img = Image.fromarray(out, 'RGBA')
    img = img.crop(img.getbbox())
    img.save(f'{OUT}/cut_{n}.png')
    print(n, img.size)
