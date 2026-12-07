"""Split the night photo into a 'lights off' plate + one small additive tile per light.
clean + all tiles (added) == the original photo, so with every light on at 100% the game
looks exactly like the photo; each light can then be dimmed, switched off, blinked or enlarged.
Groups: led (hanger LEDs), deck (railing dots), lamp (road lamps), beacon (red tower tops).
Also lists background windows (left in the photo; the game dims some of them now and then).
usage: python -I isiklar.py <photo> <out_dir>"""
import sys, json, math
import cv2, numpy as np

src, out = sys.argv[1], sys.argv[2]
im = cv2.imdecode(np.fromfile(src, np.uint8), cv2.IMREAD_COLOR)
H, W = im.shape[:2]
f = im.astype(np.float32) / 255.0
B, G, R = f[..., 0], f[..., 1], f[..., 2]
lum = np.maximum(np.maximum(R, G), B)
white = np.minimum(np.minimum(R, G), B)
l8 = (lum * 255).astype(np.uint8)
small = cv2.resize(l8, (W // 8, H // 8), interpolation=cv2.INTER_AREA)
bgl = cv2.resize(cv2.medianBlur(cv2.medianBlur(small, 9), 9), (W, H), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255.0   # ~70-140 px wide background

SX, OX, OY = 0.5, -200.75, -200.0          # world = photo * 0.5 + offset (SCENES.gece.bgRect)
deckY = lambda x: 1728 + 0.234 * x
WATER = 3460

def comps(mask, min_area=2):
    n, lab, st, cen = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    return [(i, st[i], cen[i]) for i in range(1, n) if st[i][4] >= min_area], lab

lights = []   # dicts: g, cx, cy (photo px), rad
cand = (white > 0.40) & (lum - bgl > 0.20)
cl, lab = comps(cand, 2)
for i, st, (cx, cy) in cl:
    x, y, w, h, a = st
    if cy > deckY(cx) + 30 or cy < 40: continue
    if (h > 2.6 * w and h > 9) or (w > 2.6 * h and w > 9):                 # poles, cables, light trails: only real peaks on them are LEDs
        sub = lum[y:y + h, x:x + w] * (lab[y:y + h, x:x + w] == i)
        pk = (sub == cv2.dilate(sub, np.ones((9, 9), np.uint8))) & (sub > 0.82)
        box = cv2.blur(lum[y:y + h, x:x + w], (13, 13))
        for py_, px_ in zip(*np.nonzero(pk & (sub - box > 0.12))):
            X, Y = x + px_, y + py_
            if any(abs(X - q['cx']) < 6 and abs(Y - q['cy']) < 6 for q in lights): continue
            lights.append({'g': 'deck' if abs(Y - deckY(X)) < 26 else 'led', 'cx': float(X), 'cy': float(Y), 'rad': 2.5, 'a': 20})
        continue
    pix = lab[y:y + h, x:x + w] == i
    warm = float((R[y:y + h, x:x + w][pix] - B[y:y + h, x:x + w][pix]).mean())
    rad = max(1.5, math.sqrt(a / math.pi))
    if abs(cy - deckY(cx)) < 26 and cx < 2420: g = 'deck'
    elif warm > 0.06 and a >= 10: g = 'lamp'
    else: g = 'led'
    lights.append({'g': g, 'cx': float(cx), 'cy': float(cy), 'rad': rad, 'a': int(a)})
# second pass: small dim LEDs further up the hangers
cand2 = (white > 0.26) & (lum - bgl > 0.13) & ~cand
cl2, lab2 = comps(cand2, 2)
for i, st, (cx, cy) in cl2:
    x, y, w, h, a = st
    if cy > deckY(cx) - 20 or cy < 40 or a > 40 or h > 2.6 * w + 2 or w > 2.6 * h + 2: continue
    if B[int(cy), int(cx)] < R[int(cy), int(cx)] - 0.05: continue
    if any(abs(cx - q['cx']) < 7 and abs(cy - q['cy']) < 7 for q in lights): continue
    lights.append({'g': 'led', 'cx': float(cx), 'cy': float(cy), 'rad': max(1.2, math.sqrt(a / math.pi)), 'a': int(a)})
# one entry per lamp head (fragments of a starburst merge into the biggest)
lamps = sorted([l for l in lights if l['g'] == 'lamp'], key=lambda l: -l['a']); keep = []
for l in lamps:
    if all(math.hypot(l['cx'] - q['cx'], l['cy'] - q['cy']) > 18 for q in keep): keep.append(l)
lights = [l for l in lights if l['g'] != 'lamp'] + keep
for (px, py) in [(1818, 213), (2320, 197)]:
    x0, y0 = px - 40, py - 40
    ys, xs = np.nonzero(R[y0:y0 + 80, x0:x0 + 80] > 0.55)
    if len(xs): lights.append({'g': 'beacon', 'cx': xs.mean() + x0, 'cy': ys.mean() + y0, 'rad': max(2.0, math.sqrt(len(xs) / math.pi)), 'a': len(xs)})

# ---------- who owns which pixel (big lights first) ----------
owner = np.zeros((H, W), np.int32)
order = {'lamp': 0, 'beacon': 1, 'deck': 2, 'led': 3}
lights.sort(key=lambda l: (order[l['g']], -l['a']))
for idx, l in enumerate(lights, 1):
    cx, cy, rp, g = l['cx'], l['cy'], l['rad'], l['g']
    r = {'lamp': rp * 10 + 64, 'beacon': 46, 'deck': rp * 3 + 7, 'led': rp * 6 + 9}[g]
    r = int(r); x0, y0 = max(0, int(cx) - r), max(0, int(cy) - r); x1, y1 = min(W, int(cx) + r + 1), min(H, int(cy) + r + 1)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    d = np.hypot(xx - cx, yy - cy)
    rr, gg, bb, ll, bk = (a[y0:y1, x0:x1] for a in (R, G, B, lum, bgl))
    if g == 'lamp': m = (ll - bk > 0.02) & (rr - bb > -0.02)
    elif g == 'beacon': m = (rr > 0.25) & (rr - gg > 0.08) & (ll - bk > 0.03)
    elif g == 'deck': m = (ll - bk > 0.05)
    else: m = (ll - bk > 0.025) & (bb - rr > -0.08)
    m = (m & (d <= r)) | (d <= rp * (2.6 if g == 'lamp' else 2.0) + 3)
    sub = owner[y0:y1, x0:x1]
    sub[m & (sub == 0)] = idx
# a soft one-pixel ring around each light belongs to it too
ring = cv2.dilate(owner.astype(np.float32), np.ones((3, 3), np.uint8), iterations=2).astype(np.int32)
owner = np.where(owner == 0, ring, owner)
kill = (owner > 0).astype(np.uint8) * 255
tower = ((R > 0.35) & (R - G > 0.22) & (R - B > 0.22) & (white < 0.4))
for l in lights:
    if l['g'] == 'beacon': tower[int(l['cy']) - 50:int(l['cy']) + 50, int(l['cx']) - 50:int(l['cx']) + 50] = False
kill[tower] = 0; owner[tower] = 0

clean = cv2.inpaint(im, kill, 7, cv2.INPAINT_TELEA).astype(np.float32)
# with the light off its glow on the surroundings goes too: keep the fill a bit darker, never brighter than the photo
k = kill > 0
soft = cv2.GaussianBlur(clean, (0, 0), 2.2)
clean[k] = np.minimum(soft[k] * 0.94, im.astype(np.float32)[k])
clean = np.clip(clean, 0, 255).astype(np.uint8)
ok, enc = cv2.imencode('.jpg', clean, [cv2.IMWRITE_JPEG_QUALITY, 95])
enc.tofile(out + '/pexels_gece_temiz.jpg')
clean_dec = cv2.imdecode(enc, cv2.IMREAD_COLOR).astype(np.int16)
diff = np.clip(im.astype(np.int16) - clean_dec, 0, 255).astype(np.uint8)
diff[owner == 0] = 0

# ---------- pack one tile per light into an atlas ----------
tiles = []
for idx, l in enumerate(lights, 1):
    ys, xs = np.nonzero(owner == idx) if False else (None, None)
objs = cv2.findNonZero((owner > 0).astype(np.uint8))
# bounding boxes per owner id
ids = owner[owner > 0]; yy, xx = np.nonzero(owner > 0)
bb = {}
for i_, y_, x_ in zip(ids.tolist(), yy.tolist(), xx.tolist()):
    b = bb.get(i_)
    if b is None: bb[i_] = [x_, y_, x_, y_]
    else:
        if x_ < b[0]: b[0] = x_
        if y_ < b[1]: b[1] = y_
        if x_ > b[2]: b[2] = x_
        if y_ > b[3]: b[3] = y_
AW = 2048; px = py = rowh = 0; place = {}
for i_ in sorted(bb, key=lambda i: -(bb[i][3] - bb[i][1])):
    x0, y0, x1, y1 = bb[i_]; w, h = x1 - x0 + 1, y1 - y0 + 1
    if px + w + 1 > AW: px = 0; py += rowh + 1; rowh = 0
    place[i_] = (px, py); px += w + 1; rowh = max(rowh, h)
AH = py + rowh + 1
atlas = np.zeros((AH, AW, 3), np.uint8)
out_l = []
for idx, l in enumerate(lights, 1):
    if idx not in bb: continue
    x0, y0, x1, y1 = bb[idx]; w, h = x1 - x0 + 1, y1 - y0 + 1; ax, ay = place[idx]
    t = diff[y0:y1 + 1, x0:x1 + 1].copy(); t[owner[y0:y1 + 1, x0:x1 + 1] != idx] = 0
    atlas[ay:ay + h, ax:ax + w] = t
    out_l.append([l['g'], round(l['cx'] * SX + OX, 1), round(l['cy'] * SX + OY, 1),
                  round(x0 * SX + OX, 2), round(y0 * SX + OY, 2), ax, ay, w, h])
cv2.imencode('.png', atlas)[1].tofile(out + '/gece_isik_atlas.png')

# ---------- background windows / street lights (stay in the photo) ----------
wins = []
cand = (lum > 0.38) & (lum - bgl > 0.16)
cl, lab = comps(cand, 3)
for i, st, (cx, cy) in cl:
    x, y, w, h, a = st
    if cy < deckY(cx) + 50 or cy > WATER - 15 or a > 140: continue
    if tower[int(cy), int(cx)]: continue
    rad = max(1.5, math.sqrt(a / math.pi)); r = int(rad * 3 + 6)
    ring_ = f[max(0, int(cy) - r):int(cy) + r, max(0, int(cx) - r):int(cx) + r].reshape(-1, 3)
    rl = ring_.max(1); bgc = np.median(ring_[rl <= np.percentile(rl, 35)], 0)[::-1]
    warm = R[int(cy), int(cx)] - B[int(cy), int(cx)]
    wins.append([round(cx * SX + OX, 1), round(cy * SX + OY, 1), round(rad * SX, 2), [int(v * 255) for v in bgc], 1 if warm > 0.25 else 0])
json.dump({'size': [AW, AH], 'lights': out_l, 'win': wins}, open(out + '/gece_isiklar.json', 'w'), separators=(',', ':'))
from collections import Counter
print(Counter(l[0] for l in out_l), 'win', len(wins), 'atlas', AW, AH)
# check: clean + atlas tiles == photo
re = clean_dec.copy()
for idx in bb:
    x0, y0, x1, y1 = bb[idx]
    t = diff[y0:y1 + 1, x0:x1 + 1].astype(np.int16); t[owner[y0:y1 + 1, x0:x1 + 1] != idx] = 0
    re[y0:y1 + 1, x0:x1 + 1] += t
print('max err', int(np.abs(re - im.astype(np.int16))[owner > 0].max()))
dbg = clean.copy()
cv2.imencode('.jpg', dbg)[1].tofile(out + '/debug.jpg')
