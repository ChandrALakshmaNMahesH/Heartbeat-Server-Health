"""Email animations in the style of the heartbeat GIFs: navy grid, glowing trace, dot at the head. 360x180."""
import math, sys, os
from PIL import Image, ImageDraw, ImageFilter
W, H, SS = 360, 180, 3
BG = (11, 42, 74); GRID = (22, 58, 92)
AMBER, RED, GREEN, BLUE, GREY = (247, 168, 50), (240, 95, 85), (60, 200, 130), (90, 170, 255), (150, 165, 185)
OUT = sys.argv[1] if len(sys.argv) > 1 else "."
COLORS = int(os.environ.get("COLORS", 24))
STEPS = int(os.environ.get("STEPS", 12))
HOLD = int(os.environ.get("HOLD", 6))

def base():
    im = Image.new("RGB", (W * SS, H * SS), BG); d = ImageDraw.Draw(im)
    for x in range(0, W, 30): d.line([(x * SS, 0), (x * SS, H * SS)], fill=GRID, width=SS)
    for y in range(0, H, 30): d.line([(0, y * SS), (W * SS, y * SS)], fill=GRID, width=SS)
    return im

def mix(a, b, t): return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

def glow_line(im, pts, col, width=3, glow=True, fade=True):
    """pts in 1x coords; older segments fade towards the background."""
    if len(pts) < 2: return
    lay = Image.new("RGB", im.size, (0, 0, 0)); g = ImageDraw.Draw(lay)
    n = len(pts)
    for i in range(n - 1):
        t = (i / max(1, n - 2)) if fade else 1
        c = mix(mix(BG, col, 0.35), col, t)
        g.line([(pts[i][0] * SS, pts[i][1] * SS), (pts[i + 1][0] * SS, pts[i + 1][1] * SS)], fill=c, width=width * SS)
    if glow:
        im.paste(_add(im, lay.filter(ImageFilter.GaussianBlur(6 * SS)), 0.9))
    mask = lay.convert("L").point(lambda v: 255 if v > 8 else 0)
    im.paste(lay, (0, 0), mask)

def _add(a, b, k):
    from PIL import ImageChops
    return ImageChops.add(a, Image.eval(b, lambda v: int(v * k)))

def dot(im, x, y, col, r=5, halo=1.0):
    lay = Image.new("RGB", im.size, (0, 0, 0)); g = ImageDraw.Draw(lay)
    g.ellipse([(x - r * 1.8) * SS, (y - r * 1.8) * SS, (x + r * 1.8) * SS, (y + r * 1.8) * SS], fill=mix((0, 0, 0), col, 0.35 * halo))
    im.paste(_add(im, lay.filter(ImageFilter.GaussianBlur(4 * SS)), 1.0))
    ImageDraw.Draw(im).ellipse([(x - r) * SS, (y - r) * SS, (x + r) * SS, (y + r) * SS], fill=col)

def dashed(im, y, col, label):
    d = ImageDraw.Draw(im)
    for x in range(0, W, 12): d.line([(x * SS, y * SS), ((x + 6) * SS, y * SS)], fill=mix(BG, col, 0.6), width=2 * SS)
    from PIL import ImageFont
    try: f = ImageFont.truetype("DejaVuSans-Bold.ttf", 11 * SS)
    except OSError: f = ImageFont.load_default()
    d.text((10 * SS, (y - 16) * SS), label, fill=mix(BG, col, 0.85), font=f)

def finish(frames, path, durations):
    small = [f.resize((W, H), Image.LANCZOS) for f in frames]
    step = max(1, len(small) // 6)
    pick = small[::step] + [small[-1]]
    mosaic = Image.new("RGB", (W, H * len(pick)))
    for i, f in enumerate(pick): mosaic.paste(f, (0, i * H))
    pal = mosaic.quantize(colors=COLORS, method=Image.FASTOCTREE)
    q = [f.quantize(palette=pal, dither=Image.NONE) for f in small]
    q[0].save(path, save_all=True, append_images=q[1:], duration=durations, loop=0, optimize=True, disposal=1)
    print(os.path.basename(path), os.path.getsize(path), "bytes", len(q), "frames")

def usage_series(seed, start, end, n=60, wob=6):
    import random; r = random.Random(seed); pts = []
    for i in range(n):
        t = i / (n - 1); base_v = start + (end - start) * (1 - math.cos(t * math.pi)) / 2
        pts.append((60 + t * (W - 90), base_v + r.uniform(-wob, wob) * (0.5 + 0.5 * math.sin(i * 1.3))))
    return pts

def threshold_anim(name, col, thr_y, label, series, end_col=None, tick=False):
    frames, durs = [], []
    steps = STEPS
    for k in range(1, steps + 1):
        im = base(); dashed(im, thr_y, col if not tick else AMBER, label)
        m = max(2, int(len(series) * k / steps)); pts = series[:m]
        # colour: grey below threshold, accent above (or green at the end for resolved)
        c = end_col or col
        glow_line(im, pts, c)
        dot(im, pts[-1][0], pts[-1][1], c)
        frames.append(im); durs.append(110)
    for k in range(HOLD):  # hold with a pulsing head
        im = base(); dashed(im, thr_y, col if not tick else AMBER, label); c = end_col or col
        glow_line(im, series, c); pulse = 0.5 + 0.5 * math.sin(k / HOLD * 2 * math.pi)
        dot(im, series[-1][0], series[-1][1], c, r=5 + 2 * pulse, halo=0.6 + 0.6 * pulse)
        if tick:
            d = ImageDraw.Draw(im); cx, cy = W - 22, 40
            d.ellipse([(cx - 13) * SS, (cy - 13) * SS, (cx + 13) * SS, (cy + 13) * SS], outline=GREEN, width=3 * SS)
            d.line([((cx - 6) * SS, cy * SS), ((cx - 1) * SS, (cy + 5) * SS), ((cx + 7) * SS, (cy - 6) * SS)], fill=GREEN, width=3 * SS, joint="curve")
        frames.append(im); durs.append(110)
    durs[-1] = 600
    finish(frames, os.path.join(OUT, name), durs)

# warning: rises above the 75 % line;  critical: above the 90 % line;  resolved: falls back below
threshold_anim("alert-warning.gif", AMBER, 62, "75%", usage_series(3, 140, 48, wob=7))
threshold_anim("alert-critical.gif", RED, 40, "90%", usage_series(5, 135, 22, wob=6))
threshold_anim("alert-resolved.gif", GREEN, 62, "75%", usage_series(7, 38, 128, wob=6), end_col=GREEN, tick=True)

# server down: signal pulses travel towards the server, then the line goes flat and a red cross blinks
def server_down():
    frames, durs = [], []
    def server(im, led):
        d = ImageDraw.Draw(im); x0, y0 = 250, 46
        for i in range(3):
            y = y0 + i * 30
            d.rounded_rectangle([x0 * SS, y * SS, (x0 + 84) * SS, (y + 24) * SS], radius=5 * SS, fill=(19, 56, 95), outline=(60, 95, 135), width=2 * SS)
            for j in range(3): d.line([((x0 + 34 + j * 14) * SS, (y + 8) * SS), ((x0 + 34 + j * 14) * SS, (y + 16) * SS)], fill=(70, 105, 145), width=3 * SS)
            dot(im, x0 + 14, y + 12, led if led else (60, 80, 100), r=4, halo=1.0 if led else 0)
    flat = [(8 + i * 4, 90) for i in range(58)]
    for k in range(14):
        im = base(); alive = k < 6
        pts = []
        for x, y in flat:
            if alive:
                ph = (x - k * 22) % 120
                y = 90 - (26 * math.exp(-((ph - 60) / 7) ** 2)) + (10 * math.exp(-((ph - 72) / 5) ** 2))
            pts.append((x, y))
        glow_line(im, pts, GREEN if alive else RED, fade=not alive)
        server(im, GREEN if alive else (RED if k % 2 == 0 else None))
        if not alive:
            d = ImageDraw.Draw(im); cx, cy = 215, 90; a = 9
            col = RED if k % 2 == 0 else mix(BG, RED, 0.5)
            d.line([((cx - a) * SS, (cy - a) * SS), ((cx + a) * SS, (cy + a) * SS)], fill=col, width=4 * SS)
            d.line([((cx - a) * SS, (cy + a) * SS), ((cx + a) * SS, (cy - a) * SS)], fill=col, width=4 * SS)
        frames.append(im); durs.append(160 if alive else 260)
    finish(frames, os.path.join(OUT, "server-down.gif"), durs)
server_down()

# report: bars grow one by one, then a trend line is drawn over them
def report():
    frames, durs = [], []
    vals = [0.45, 0.62, 0.55, 0.74, 0.68, 0.82, 0.77, 0.9]
    xs = [30 + i * 40 for i in range(len(vals))]
    def bars(im, upto, frac):
        d = ImageDraw.Draw(im)
        for i, v in enumerate(vals):
            h = v * 120 * (1 if i < upto else frac if i == upto else 0)
            if h <= 0: continue
            d.rounded_rectangle([(xs[i] - 12) * SS, (160 - h) * SS, (xs[i] + 12) * SS, 160 * SS], radius=4 * SS, fill=mix(BG, BLUE, 0.55 + 0.05 * i))
    for k in range(len(vals)):
        im = base(); bars(im, k, 1.0); frames.append(im); durs.append(110)
    pts = [(xs[i], 160 - vals[i] * 120 - 10) for i in range(len(vals))]
    for k in range(2, len(pts) + 1, 2):
        im = base(); bars(im, len(vals), 1); glow_line(im, pts[:k], GREEN, fade=False); dot(im, *pts[k - 1], GREEN)
        frames.append(im); durs.append(120)
    for k in range(6):
        im = base(); bars(im, len(vals), 1); glow_line(im, pts, GREEN, fade=False); p = 0.5 + 0.5 * math.sin(k / 6 * 2 * math.pi)
        dot(im, *pts[-1], GREEN, r=5 + 2 * p, halo=0.6 + 0.6 * p); frames.append(im); durs.append(120)
    durs[-1] = 900
    finish(frames, os.path.join(OUT, "report.gif"), durs)
report()
