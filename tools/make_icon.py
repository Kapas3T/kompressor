#!/usr/bin/env python3
"""Draws the Kompressor icon: a screw press squeezing a waveform.

Run from anywhere:  python3 tools/make_icon.py [size]
Writes assets/kompressor.png (1024 px), assets/kompressor-256.png and assets/kompressor.ico.
With a size (say 384) it only writes a quick preview to assets/kompressor-preview.png.

The press is ray-marched: every part is a signed distance field, evaluated with numpy. The background
and the two waveform strips are painted with Pillow. Needs numpy and Pillow, nothing else.
"""
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ASSETS = Path(__file__).resolve().parent.parent / "assets"

# the app's own lamp colours (hardware.py): what stays, what goes, what is cut
TEAL = np.array([128, 234, 210]) / 255
LIME = np.array([196, 232, 96]) / 255
YELLOW = np.array([244, 186, 32]) / 255
AMBER = np.array([246, 140, 48]) / 255
RED = np.array([236, 70, 56]) / 255


# ---------------------------------------------------------------- vector helpers (arrays of shape (n, 3))

def length(v):
    return np.sqrt((v * v).sum(-1))


def normalize(v):
    return v / length(v)[..., None]


def smin(a, b, k):
    """Union with a fillet of size k."""
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0, 1)
    return b + (a - b) * h - k * h * (1 - h)


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def mix(a, b, t):
    return a + (b - a) * t[..., None]


# ---------------------------------------------------------------- shapes

def round_box(p, centre, half, r):
    q = np.abs(p - centre) - (np.asarray(half) - r)
    return length(np.maximum(q, 0)) + np.minimum(q.max(-1), 0) - r


def cylinder(p, y, r, h, rounding=0.0):
    """Upright, centred on the y axis at height y, radius r, half-height h."""
    d = np.stack([np.hypot(p[:, 0], p[:, 2]) - (r - rounding), np.abs(p[:, 1] - y) - (h - rounding)], -1)
    return np.minimum(d.max(-1), 0) + length(np.maximum(d, 0)) - rounding


def capsule(p, a, b, r):
    pa, ba = p - a, b - a
    h = np.clip(pa @ ba / (ba @ ba), 0, 1)
    return length(pa - h[:, None] * ba) - r


def sphere(p, centre, r):
    return length(p - centre) - r


# ---------------------------------------------------------------- the press

SLAB, BAND, BASE, STEEL = range(4)
TOP = 0.13                        # height of the slab's top face
HUB = np.array([0.0, 0.88, 0.0])  # centre of the ball the handle goes through


def handle_ends():
    """The cross bar, turned 45 degrees so it reads as an X from the front."""
    ends = []
    for angle in (45, 135):
        a = math.radians(angle)
        d = np.array([math.cos(a), 0.0, math.sin(a)])
        ends.append((HUB - d * 0.98, HUB + d * 0.98))
    return ends


HANDLE = handle_ends()


def press(p, materials=False):
    slab = round_box(p, (0, 0.0, 0), (1.0, TOP, 0.70), 0.05)
    band = round_box(p, (0, -0.19, 0), (0.96, 0.075, 0.66), 0.04)
    base = round_box(p, (0, -0.30, 0), (1.0, 0.075, 0.70), 0.045)
    body = smin(slab, smin(cylinder(p, TOP + 0.05, 0.30, 0.05, 0.03), cylinder(p, TOP + 0.12, 0.19, 0.05, 0.02), 0.03), 0.05)

    # the screw: a sine thread around a rod, its field scaled down because the thread makes it steeper
    r = np.hypot(p[:, 0], p[:, 2])
    turn = np.arctan2(p[:, 2], p[:, 0])
    thread = 0.088 + 0.022 * np.sin(p[:, 1] / 0.062 * 2 * math.pi - turn)
    rod = np.maximum(r - thread, np.abs(p[:, 1] - 0.47) - 0.26) * 0.5
    steel = smin(rod, sphere(p, HUB, 0.245), 0.04)
    steel = smin(steel, cylinder(p, 0.66, 0.105, 0.05, 0.02), 0.03)
    for a, b in HANDLE:
        steel = smin(steel, capsule(p, a, b, 0.046), 0.05)
        steel = np.minimum(steel, np.minimum(sphere(p, a, 0.095), sphere(p, b, 0.095)))

    d = np.minimum(np.minimum(body, band), np.minimum(base, steel))
    if not materials:
        return d
    mat = np.full(len(p), SLAB)
    mat[band <= d + 1e-5] = BAND
    mat[base <= d + 1e-5] = BASE
    mat[steel <= d + 1e-5] = STEEL
    return d, mat


def normals(p):
    e = 4e-4
    k = np.array([[1, -1, -1], [-1, -1, 1], [-1, 1, -1], [1, 1, 1]], float)
    return normalize(sum(k[i] * press(p + k[i] * e)[:, None] for i in range(4)))


# ---------------------------------------------------------------- light

LIGHT = normalize(np.array([-0.55, 1.0, 0.75]))
FOV = 31      # degrees, top to bottom
LIFT = 0.005 # moves the press up (more negative) or down in the frame


def environment(d, gloss):
    """A studio: soft overhead box, a strip light on the left, and the glow of the two waveforms."""
    y = d[:, 1]
    soft = 1 - gloss
    sky = mix(np.array([0.03, 0.03, 0.035]), np.array([0.42, 0.45, 0.50]), smoothstep(-0.15 - 0.2 * soft, 0.9, y))
    sky *= np.clip(1 - 1.4 * d[:, 0], 0.5, 1.6)[:, None]  # brighter towards the window on the left
    box = smoothstep(0.80 - 0.5 * soft, 0.97 - 0.3 * soft, d @ LIGHT)
    strip = np.exp(-((d[:, 0] + 0.85) / (0.07 + 0.35 * soft)) ** 2) * smoothstep(-0.3, 0.3, y) * smoothstep(0.6, -0.2, d[:, 2])
    side = np.exp(-((d[:, 0] - 0.9) / (0.08 + 0.35 * soft)) ** 2) * smoothstep(-0.1, 0.5, y)
    across = np.clip(d[:, 0] * 0.6 + 0.5, 0, 1)
    behind = smoothstep(-0.1, -0.9, d[:, 2]) * smoothstep(-0.25, 0.25, y) * smoothstep(0.95, 0.5, y)  # the loud waveform
    below = smoothstep(0.0, 0.7, d[:, 2]) * smoothstep(0.1, -0.6, y)                                   # the squeezed one
    return (sky + box[:, None] * 2.4 + strip[:, None] * 1.3 + side[:, None] * 0.5
            + behind[:, None] * mix(TEAL, LIME, across) * 1.0
            + below[:, None] * mix(AMBER, RED, across) * 0.8)


def soft_shadow(p, n):
    t = np.full(len(p), 0.02)
    lit = np.ones(len(p))
    start = p + n * 0.004
    for _ in range(40):
        d = press(start + LIGHT * t[:, None])
        lit = np.minimum(lit, np.clip(10 * d / t, 0, 1))
        t += np.clip(d, 0.01, 0.15)
    return lit


def occlusion(p, n):
    ao = np.zeros(len(p))
    for i, h in enumerate((0.02, 0.05, 0.09, 0.14, 0.2)):
        ao += (h - press(p + n * h)) * 0.75 ** i
    return np.clip(1 - 2.2 * ao, 0, 1)


def brushed(p, n):
    """Fine lines running left to right, on the flat top only."""
    rng = np.random.default_rng(7)
    lines = np.convolve(rng.normal(size=6000), np.ones(3) / 3, "same")
    i = ((p[:, 2] + 1) * 2800).astype(int) % len(lines)
    return 1 + 0.06 * lines[i] * (n[:, 1] > 0.9)


def shade(p, d, mat):
    n = normals(p)
    v = -d
    r = d - 2 * (d * n).sum(-1)[:, None] * n
    fresnel = 0.35 + 0.65 * (1 - np.clip((n * v).sum(-1), 0, 1)) ** 4
    lit = soft_shadow(p, n)
    ao = occlusion(p, n)
    diffuse = np.clip(n @ LIGHT, 0, 1) * lit

    #                 slab                 band                  base                 steel
    paint = np.array([[0.065, 0.07, 0.078], [0.012, 0.013, 0.015], [0.075, 0.078, 0.085], [0.02, 0.02, 0.022]])[mat]
    metal = np.array([[0.55, 0.57, 0.62], [0.22, 0.23, 0.25], [0.58, 0.60, 0.64], [0.92, 0.94, 0.98]])[mat]
    gloss = np.array([0.35, 0.55, 0.3, 0.92])[mat]
    reflection = environment(r, gloss) * (0.35 + 0.65 * lit)[:, None]
    colour = paint * (0.25 + 1.2 * diffuse)[:, None] + metal * reflection * fresnel[:, None]
    colour *= (ao * brushed(p, n))[:, None]
    return colour


def render_press(size):
    """RGBA image of the press, size x size, its edges smoothed by drawing at twice the size."""
    n = size * 2
    cam = np.array([0.0, 2.75, 5.0])
    target = np.array([0.0, 0.16, 0.0])
    forward = normalize(target - cam)
    right = normalize(np.cross(forward, [0, 1, 0]))
    up = np.cross(right, forward)
    scale = math.tan(math.radians(FOV) / 2)
    ys, xs = np.mgrid[0:n, 0:n]
    u = ((xs + 0.5) / n * 2 - 1) * scale
    w = (1 - (ys + 0.5) / n * 2) * scale + LIFT
    d = normalize((forward + u.reshape(-1, 1) * right + w.reshape(-1, 1) * up))

    # only march rays that enter the box around the press
    lo, hi = np.array([-1.15, -0.42, -1.15]), np.array([1.15, 1.15, 1.15])
    with np.errstate(divide="ignore", invalid="ignore"):
        t1, t2 = (lo - cam) / d, (hi - cam) / d
    near = np.minimum(t1, t2).max(-1)
    far = np.maximum(t1, t2).min(-1)
    todo = np.flatnonzero(far > np.maximum(near, 0))
    hit = np.zeros(len(d), bool)
    depth = np.zeros(len(d))
    active, t_active = todo, np.maximum(near[todo], 0)
    for _ in range(220):
        if not len(active):
            break
        p = cam + d[active] * t_active[:, None]
        dist = press(p)
        done = dist < 2e-4 * t_active
        hit[active[done]] = True
        depth[active[done]] = t_active[done]
        t_active = t_active + dist * 0.85
        keep = ~done & (t_active < far[active])
        active, t_active = active[keep], t_active[keep]

    rgb = np.zeros((len(d), 3))
    idx = np.flatnonzero(hit)
    p = cam + d[idx] * depth[idx, None]
    _, mat = press(p, materials=True)
    rgb[idx] = shade(p, d[idx], mat)
    rgb = rgb / (1 + rgb * 0.35)  # roll off the highlights
    rgb = np.clip(rgb, 0, 1) ** (1 / 2.2)
    image = np.dstack([rgb.reshape(n, n, 3) * 255, hit.reshape(n, n) * 255]).astype(np.uint8)
    im = Image.fromarray(image, "RGBA")
    return im.resize((size, size), Image.LANCZOS), project(cam, forward, right, up, scale, size)


def project(cam, forward, right, up, scale, size):
    def to_pixel(point):
        v = np.asarray(point, float) - cam
        z = v @ forward
        u, w = v @ right / z / scale, (v @ up / z - LIFT) / scale
        return (u + 1) / 2 * size, (1 - w) / 2 * size
    return to_pixel


# ---------------------------------------------------------------- the flat parts

def gradient_row(width, stops):
    x = np.linspace(0, 1, width)
    out = np.zeros((width, 3))
    positions = np.linspace(0, 1, len(stops))
    for c in range(3):
        out[:, c] = np.interp(x, positions, [s[c] for s in stops])
    return out


def speech(count, seed, squeeze):
    """Bar heights 0..1 that look like talk: bursts and gaps. squeeze > 0 flattens them like a compressor."""
    rng = np.random.default_rng(seed)
    envelope = np.zeros(count)
    x = 0
    while x < count:
        burst = rng.integers(3, 9)
        span = len(envelope[x:x + burst])
        envelope[x:x + burst] = rng.uniform(0.45, 1.0) * np.sin(np.linspace(0.3, math.pi - 0.3, span))
        x += burst + rng.integers(1, 3)
    bars = np.clip(envelope * rng.uniform(0.75, 1.0, count), 0.06, 1)
    return bars ** (1 - squeeze) * (1 - 0.2 * squeeze)


def waveform_strip(size, box, bars, stops, glow_strength):
    """Dark glass band with lit bars, plus the light it throws around it. Returns two RGBA layers."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    k = 3
    strip = Image.new("RGBA", (size * k, size * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(strip)
    radius = h * 0.16 * k
    d.rounded_rectangle([x0 * k, y0 * k, x1 * k, y1 * k], radius, fill=(14, 16, 18, 255))
    d.rounded_rectangle([x0 * k, y0 * k, x1 * k, y1 * k], radius, outline=(70, 74, 78, 255), width=max(1, round(size / 340 * k)))

    lit = Image.new("RGBA", (size * k, size * k), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lit)
    colours = gradient_row(len(bars), stops)
    pitch = (w - h * 0.24) / len(bars)
    mid = (y0 + y1) / 2
    for i, (height, colour) in enumerate(zip(bars, colours)):
        cx = x0 + h * 0.12 + pitch * (i + 0.5)
        half = max(height * (h * 0.40), pitch * 0.3)
        rgb = tuple(int(c * 255) for c in colour)
        ld.rounded_rectangle([(cx - pitch * 0.3) * k, (mid - half) * k, (cx + pitch * 0.3) * k, (mid + half) * k],
                             pitch * 0.3 * k, fill=(*rgb, 255))
    lit = lit.resize((size, size), Image.LANCZOS)
    strip = strip.resize((size, size), Image.LANCZOS)
    halo = lit.filter(ImageFilter.GaussianBlur(size * 0.012))
    strip = Image.alpha_composite(strip, halo)
    strip = Image.alpha_composite(strip, lit)
    glow = lit.filter(ImageFilter.GaussianBlur(size * 0.06))
    glow.putalpha(glow.getchannel("A").point(lambda a: int(min(255, a * glow_strength))))
    return strip, glow


def background(size):
    """The tile: graphite, lit a little from the top, with the waveforms' colours bleeding into it."""
    y, x = np.mgrid[0:size, 0:size] / size
    base = mix(np.array([0.20, 0.21, 0.23]), np.array([0.07, 0.075, 0.085]), y)
    teal = np.exp(-(((x - 0.22) / 0.42) ** 2 + ((y - 0.18) / 0.38) ** 2))
    warm = np.exp(-(((x - 0.85) / 0.4) ** 2 + ((y - 0.92) / 0.32) ** 2))
    rgb = base + teal[..., None] * (TEAL * 0.22) + warm[..., None] * (RED * 0.26)
    rgb += np.random.default_rng(3).normal(0, 0.004, rgb.shape)
    tile = Image.fromarray((np.clip(rgb, 0, 1) * 255).astype(np.uint8), "RGB").convert("RGBA")

    k = 4
    inset, radius = size * 0.035, size * 0.2
    box = [inset * k, inset * k, (size - inset) * k, (size - inset) * k]
    mask = Image.new("L", (size * k, size * k), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius * k, fill=255)
    mask = mask.resize((size, size), Image.LANCZOS)
    rim = Image.new("L", (size * k, size * k), 0)
    ImageDraw.Draw(rim).rounded_rectangle(box, radius * k, outline=255, width=round(size * 0.004 * k))
    rim = rim.resize((size, size), Image.LANCZOS)
    rim = Image.fromarray((np.asarray(rim) * np.clip(1.2 - y * 1.6, 0.1, 1) * 0.55).astype(np.uint8))
    tile = Image.composite(Image.new("RGBA", tile.size, (255, 255, 255, 255)), tile, rim)
    tile.putalpha(mask)

    shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    shadow.putalpha(mask.point(lambda a: a * 0.55).filter(ImageFilter.GaussianBlur(size * 0.012)))
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.alpha_composite(shadow, (0, round(size * 0.008)))
    return canvas, tile, mask


def icon(size):
    canvas, tile, mask = background(size)
    press_layer, to_pixel = render_press(size)

    # the loud waveform rises behind the slab, the squeezed one runs under it
    left, _ = to_pixel((-0.86, TOP, -0.70))
    right, top_edge = to_pixel((0.86, TOP, -0.70))
    _, front_low = to_pixel((0, -0.375, 0.70))
    upper, upper_glow = waveform_strip(size, (left, size * 0.155, right, top_edge + size * 0.12), speech(34, 11, 0.0),
                                       [TEAL, TEAL, LIME, YELLOW], 1.6)
    lower, lower_glow = waveform_strip(size, (left + size * 0.03, front_low - size * 0.06, right - size * 0.03, front_low + size * 0.1),
                                       speech(34, 11, 0.85), [YELLOW, AMBER, RED, RED], 1.8)

    drop = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    drop.putalpha(press_layer.getchannel("A").point(lambda a: a * 0.75).filter(ImageFilter.GaussianBlur(size * 0.02)))

    art = tile.copy()
    for layer in (upper_glow, lower_glow, upper):
        art.alpha_composite(layer)
    art.alpha_composite(drop, (0, round(size * 0.02)))
    art.alpha_composite(lower)
    art.alpha_composite(press_layer)
    art.putalpha(Image.fromarray(np.minimum(np.asarray(art.getchannel("A")), np.asarray(mask))))
    canvas.alpha_composite(art)
    return canvas


def main():
    ASSETS.mkdir(exist_ok=True)
    if len(sys.argv) > 1:
        icon(int(sys.argv[1])).save(ASSETS / "kompressor-preview.png")
        return
    big = icon(1024)
    big.save(ASSETS / "kompressor.png", optimize=True)
    big.resize((256, 256), Image.LANCZOS).save(ASSETS / "kompressor-256.png", optimize=True)
    # small sizes get a touch of sharpening so the press still reads in a taskbar
    sizes = (256, 128, 64, 48, 40, 32, 24, 20, 16)
    images = [big.resize((s, s), Image.LANCZOS) for s in sizes]
    images = [im.filter(ImageFilter.UnsharpMask(1, 60, 2)) if im.width <= 64 else im for im in images]
    images[0].save(ASSETS / "kompressor.ico", sizes=[(s, s) for s in sizes], append_images=images[1:])


if __name__ == "__main__":
    main()
