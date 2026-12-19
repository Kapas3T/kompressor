"""The look: brushed aluminium, lit glass, knobs, a fader, keys. Drawn with Pillow, shown by Tkinter.

Every control is its own small Canvas. mount() hands it the piece of faceplate it sits on, so it
can paint itself with soft shadows on the metal.
"""
import math
import os
import tkinter as tk
import tkinter.font as tkfont
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk

S = 3  # controls are drawn this much larger, then scaled down for smooth edges

INK = (36, 39, 43)
PAPER = (240, 233, 212)
PAPER_OFF = (205, 201, 187)
YELLOW = (244, 186, 32)
GLASS = (10, 21, 22)
PHOSPHOR = (128, 234, 210)
AMBER = (246, 164, 56)
RED = (236, 84, 62)
GREEN = (96, 214, 96)

FONT_FILE = Path(__file__).resolve().parent / "assets" / "fonts" / "UbuntuSans[wdth,wght].ttf"
FONTS = [str(FONT_FILE), "/usr/share/fonts/truetype/ubuntu/UbuntuSans[wdth,wght].ttf", "DejaVuSans.ttf", "segoeui.ttf", "Arial.ttf"]
UI_FONT = "Ubuntu Sans"


def load_ui_font():
    """Windows has no Ubuntu Sans: lend Tk the shipped copy, for this process only. Call before tk.Tk()."""
    if os.name == "nt" and FONT_FILE.is_file():
        import ctypes
        ctypes.windll.gdi32.AddFontResourceExW(str(FONT_FILE), 0x10, 0)  # FR_PRIVATE


def hexa(rgb):
    return "#%02x%02x%02x" % tuple(rgb)


@lru_cache(maxsize=None)
def font(size, weight=500, width=88):
    for name in FONTS:
        try:
            f = ImageFont.truetype(name, size)
        except OSError:
            continue
        try:
            f.set_variation_by_axes([width, weight])
        except (OSError, NotImplementedError):
            pass  # not a variable font
        return f
    return ImageFont.load_default(size)


def fit(text, width, measure):
    """Shorten in the middle so both the start and the end of a file name stay readable."""
    if measure(text) <= width:
        return text
    keep = len(text)
    while keep > 2:
        keep -= 1
        short = text[:(keep + 1) // 2] + "…" + text[len(text) - keep // 2:]
        if measure(short) <= width:
            return short
    return "…"


# ---------------------------------------------------------------- materials

def vertical(w, h, top, bottom):
    ramp = np.linspace(0, 1, h)[:, None, None]
    rgb = np.array(top) * (1 - ramp) + np.array(bottom) * ramp
    return Image.fromarray(np.broadcast_to(rgb, (h, w, 3)).astype(np.uint8), "RGB")


def rounded_mask(w, h, r, scale=S):
    mask = Image.new("L", (w * scale, h * scale), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * scale - 1, h * scale - 1), r * scale, fill=255)
    return mask.resize((w, h), Image.LANCZOS)


def brushed(w, h):
    """Aluminium: noise smeared sideways, lit from above."""
    smear = 220
    noise = np.random.default_rng(4).normal(size=(h, w + smear)).cumsum(axis=1)
    grain = (noise[:, smear:] - noise[:, :-smear]) / math.sqrt(smear) * 3.2
    light = np.linspace(206, 180, h)[:, None] + 7 * np.cos(np.linspace(-1.2, 2.2, w))[None, :]
    base = (light + grain)[..., None] + np.array([0, 1, -1])
    return Image.fromarray(np.clip(base, 0, 255).astype(np.uint8), "RGB")


def glass(w, h):
    """Dark display window with a shadow from its frame and a faint reflection."""
    y = np.arange(h)[:, None, None]
    shade = 1 - 0.55 * np.exp(-y / 5)
    sheen = 9 * np.clip(1 - y / (h * 0.45), 0, 1)
    rgb = np.array(GLASS) * 1.25 * shade + sheen
    return np.broadcast_to(rgb, (h, w, 3)).astype(np.float32).copy()


def glow(layer, radius):
    """Lit things bleed a little light onto the glass."""
    halo = layer.filter(ImageFilter.GaussianBlur(radius))
    halo.putalpha(halo.getchannel("A").point(lambda a: int(a * 0.55)))
    return Image.alpha_composite(halo, layer)


class Plate:
    """The faceplate being built: metal first, then recesses, then everything engraved in one go."""
    K = 2

    def __init__(self, w, h):
        self.w, self.h = w, h
        self.image = brushed(w, h)
        self._ink = Image.new("L", (w * self.K, h * self.K), 0)
        self._draw = ImageDraw.Draw(self._ink)

    def text(self, x, y, text, size=14, weight=500, anchor="la", alpha=235):
        self._draw.text((x * self.K, y * self.K), text, font=font(size * self.K, weight), fill=alpha, anchor=anchor)

    def line(self, x1, y1, x2, y2, width=1.0, alpha=220):
        self._draw.line([v * self.K for v in (x1, y1, x2, y2)], fill=alpha, width=round(width * self.K))

    def dial_scale(self, cx, cy, r, ticks, labels=(), size=12):
        """Marks around a knob; ticks is how many, labels are spread over the same 270 degrees."""
        for i in range(ticks):
            a = math.radians(-135 + 270 * i / (ticks - 1))
            self.line(cx + r * math.sin(a), cy - r * math.cos(a), cx + (r + 6) * math.sin(a), cy - (r + 6) * math.cos(a), 1.5)
        for i, label in enumerate(labels):
            a = math.radians(-135 + 270 * i / (len(labels) - 1))
            self.text(cx + (r + 18) * math.sin(a), cy - (r + 16) * math.cos(a), str(label), size, anchor="mm")

    def groove(self, x1, y1, x2, y2):
        d = ImageDraw.Draw(self.image)
        ox, oy = (1, 0) if x1 == x2 else (0, 1)
        d.line((x1, y1, x2, y2), fill=(128, 131, 130))
        d.line((x1 + ox, y1 + oy, x2 + ox, y2 + oy), fill=(224, 226, 223))

    def recess(self, x, y, w, h, r=6, depth=3):
        """A bevelled hole for a window: dark lip above, bright lip below."""
        ow, oh = w + 2 * depth, h + 2 * depth
        self.image.paste(vertical(ow, oh, (96, 99, 99), (233, 235, 232)), (x - depth, y - depth), rounded_mask(ow, oh, r + depth))
        self.image.paste(Image.new("RGB", (w, h), GLASS), (x, y), rounded_mask(w, h, r))

    def screw(self, cx, cy, r=8):
        d = r * 2 * S
        disc = Image.new("RGBA", (d + 4 * S, d + 4 * S), (0, 0, 0, 0))
        g = ImageDraw.Draw(disc)
        g.ellipse((0, 0, d + 4 * S - 1, d + 4 * S - 1), fill=(110, 113, 112, 255))
        g.ellipse((2 * S, 2 * S, d + 2 * S, d + 2 * S), fill=(206, 208, 205, 255))
        g.ellipse((3 * S, 4 * S, d + S, d + 2 * S), fill=(176, 179, 177, 255))
        c, q = d / 2 + 2 * S, r * 0.52 * S
        g.polygon([(c + q * math.sin(math.radians(a)), c + q * math.cos(math.radians(a))) for a in range(15, 375, 60)],
                  fill=(44, 46, 48, 255))
        disc = disc.resize((2 * r + 4, 2 * r + 4), Image.LANCZOS)
        self.image.paste(disc, (round(cx - r - 2), round(cy - r - 2)), disc)

    def chip(self, x, y, colour):
        self.recess(x, y, 18, 12, 3, 2)
        self.image.paste(Image.new("RGB", (12, 6), colour), (x + 3, y + 3))

    def finish(self):
        ink = self._ink.resize((self.w, self.h), Image.LANCZOS)
        light = Image.new("L", ink.size, 0)
        light.paste(ink.point(lambda a: int(a * 0.6)), (0, 1))
        self.image.paste(Image.new("RGB", ink.size, (246, 247, 244)), (0, 0), light)
        self.image.paste(Image.new("RGB", ink.size, INK), (0, 0), ink)
        return self.image


# ---------------------------------------------------------------- controls

class Control(tk.Canvas):
    focusable = True

    def __init__(self, parent, w, h, command=None):
        super().__init__(parent, width=w, height=h, highlightthickness=0, bd=0, takefocus=int(self.focusable),
                         cursor="hand2" if command else "")
        self.w, self.h, self.command = w, h, command
        self.backdrop = Image.new("RGB", (w, h), (190, 192, 188))
        self._picture = self.create_image(0, 0, anchor="nw")
        self.bind("<FocusIn>", lambda e: self.redraw())
        self.bind("<FocusOut>", lambda e: self.redraw())

    def mount(self, plate, x, y):
        self.backdrop = plate.crop((x, y, x + self.w, y + self.h))
        self.configure(width=self.w, height=self.h)
        self.place(x=x, y=y)
        self.redraw()

    def redraw(self):
        self._photo = ImageTk.PhotoImage(self.render())
        self.itemconfigure(self._picture, image=self._photo)

    def focused(self):
        return self.focusable and self.focus_get_safe() is self

    def focus_get_safe(self):
        try:
            return self.focus_get()
        except KeyError:  # focus sits in a widget Tkinter did not make
            return None

    def layer(self):
        image = Image.new("RGBA", (self.w * S, self.h * S), (0, 0, 0, 0))
        return image, ImageDraw.Draw(image)

    def on_metal(self, layer):
        out = self.backdrop.convert("RGBA")
        out.alpha_composite(layer.resize((self.w, self.h), Image.LANCZOS))
        return out.convert("RGB")


class Adjustable(Control):
    """Shared by knobs and the fader: wheel, arrow keys, Shift for fine steps, double-click to reset."""

    def __init__(self, parent, w, h, command, lo, hi, step, default):
        super().__init__(parent, w, h, command)
        self.lo, self.hi, self.limit, self.step, self.default = lo, hi, hi, step, default
        self.value = default
        for seq, direction in [("<Button-4>", 1), ("<Button-5>", -1), ("<Up>", 1), ("<Right>", 1), ("<Down>", -1), ("<Left>", -1)]:
            self.bind(seq, lambda e, d=direction: self.nudge(d, e.state & 1))
        self.bind("<MouseWheel>", lambda e: self.nudge(1 if e.delta > 0 else -1, e.state & 1))
        self.bind("<Double-Button-1>", lambda e: self.user_set(self.default))

    def set(self, value):
        if value != self.value:
            self.value = value
            self.redraw()

    def user_set(self, value):
        value = round(min(max(value, self.lo), max(self.limit, self.lo)), 4)
        if value != self.value:
            self.set(value)
            self.command(value)

    def nudge(self, direction, fine):
        self.user_set(self.value + direction * self.step * (0.1 if fine else 1))
        return "break"


@lru_cache(maxsize=None)
def _knob_body(size, pad, cap):
    """The parts that do not turn: shadow, black skirt and spun aluminium cap, lit from the top left."""
    n = (size + 2 * pad) * S
    c, r = n / 2, size / 2 * S
    body = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    ImageDraw.Draw(body).ellipse((c - r, c - r + pad * S * 0.55, c + r, c + r + pad * S * 0.55), fill=(0, 0, 0, 150))
    body = body.filter(ImageFilter.GaussianBlur(pad * S * 0.28))
    y, x = np.mgrid[0:n, 0:n] - c
    dist, angle = np.hypot(x, y), np.arctan2(y, x)

    def disc(radius, shade, tint):
        rgba = np.zeros((n, n, 4), np.float32)
        rgba[..., :3] = np.clip(shade[..., None] + np.array(tint), 0, 255)
        rgba[..., 3] = np.clip(radius - dist + 0.5, 0, 1) * 255
        body.alpha_composite(Image.fromarray(rgba.astype(np.uint8), "RGBA"))

    slope = (-x - y) / (r * 2)
    disc(r, 34 + 34 * slope, (0, 1, 4))
    disc(r * 0.80, 18 + 10 * slope, (0, 1, 3))
    if cap:
        rings = 5 * np.sin(dist / S * 2.6)
        spun = 188 + 42 * np.cos(2 * (angle + math.pi / 4)) + rings
        disc(r * 0.76, 120 + 70 * slope, (0, 1, 0))
        disc(r * 0.735, spun, (0, 1, -1))
    else:
        disc(r * 0.76, 46 - 26 * slope, (0, 1, 3))
        disc(r * 0.72, 40 + 22 * slope, (0, 1, 3))
    return body


class Knob(Adjustable):
    """Turn by dragging up/down or left/right. `choices` makes it click between fixed values."""
    pad = 9

    def __init__(self, parent, size, command, hi=1.0, step=0.1, default=0.0, taper=1, choices=None, cap=False):
        self.size, self.taper, self.choices, self.cap = size, taper, choices, cap
        self._dial = None
        super().__init__(parent, size + 2 * self.pad, size + 2 * self.pad, command, 0, hi, step, default)
        self.bind("<ButtonPress-1>", self._grab)
        self.bind("<B1-Motion>", self._turn)

    def set_range(self, hi, limit):
        self.limit = limit
        if hi != self.hi:
            self.hi = hi
            self.redraw()

    def turn_of(self, value):
        if self.choices:
            return self.choices.index(value) / (len(self.choices) - 1)
        return min(max(value / self.hi, 0), 1) ** (1 / self.taper) if self.hi > 0 else 0

    def nudge(self, direction, fine):
        if not self.choices:
            return super().nudge(direction, fine)
        i = min(max(self.choices.index(self.value) + direction, 0), len(self.choices) - 1)
        self.user_set(self.choices[i])
        return "break"

    def user_set(self, value):
        if not self.choices:
            super().user_set(round(value, 2))
        elif value != self.value:
            self.set(value)
            self.command(value)

    def _grab(self, e):
        self.focus_set()
        self._dial = self.turn_of(self.value)
        self._from = e.x, e.y

    def _turn(self, e):
        if self._dial is None:
            return
        moved = (e.x - self._from[0]) - (e.y - self._from[1])
        self._from = e.x, e.y
        self._dial = min(max(self._dial + moved / 240 * (0.1 if e.state & 1 else 1), 0), 1)
        if self.choices:
            self.user_set(self.choices[round(self._dial * (len(self.choices) - 1))])
        else:
            self.user_set(self._dial ** self.taper * self.hi)

    def render(self):
        layer = _knob_body(self.size, self.pad, self.cap).copy()
        d = ImageDraw.Draw(layer)
        c, r = self.w * S / 2, self.size / 2 * S
        turn = math.radians(-135 + 270 * self.turn_of(self.value))
        at = lambda a, k: (c + r * k * math.sin(a), c - r * k * math.cos(a))
        flutes = max(24, self.size // 2)
        for i in range(flutes):
            a = turn + 2 * math.pi * (i + 0.5) / flutes
            lit = int(58 + 46 * math.cos(a + math.pi / 4))
            d.line((*at(a, 0.83), *at(a, 0.985)), fill=(lit, lit + 1, lit + 4, 255), width=S)
            d.line((*at(a + 0.05, 0.83), *at(a + 0.05, 0.985)), fill=(8, 8, 10, 255), width=S)
        d.line((*at(turn, 0.80), *at(turn, 0.99)), fill=YELLOW, width=round(3.4 * S))
        d.line((*at(turn, 0.30), *at(turn, 0.70)), fill=INK if self.cap else YELLOW, width=round(2.6 * S))
        if self.focused():
            d.ellipse((c - r - 4 * S, c - r - 4 * S, c + r + 4 * S, c + r + 4 * S), outline=(*YELLOW, 255), width=round(1.5 * S))
        return self.on_metal(layer)


class Fader(Adjustable):
    def __init__(self, parent, w, command, lo, hi, step, default, marks):
        self.marks, self.edge = marks, 16
        super().__init__(parent, w, 62, command, lo, hi, step, default)
        self.bind("<ButtonPress-1>", self._slide)
        self.bind("<B1-Motion>", self._slide)

    def _x(self, value):
        return self.edge + (self.w - 2 * self.edge) * min(max((value - self.lo) / (self.hi - self.lo), 0), 1)

    def _slide(self, e):
        self.focus_set()
        t = (e.x - self.edge) / (self.w - 2 * self.edge)
        self.user_set(round(self.lo + t * (self.hi - self.lo)))

    def render(self):
        layer, d = self.layer()
        for mark in self.marks:
            x = self._x(mark) * S
            d.line((x, 15 * S, x, 21 * S), fill=(*INK, 230), width=round(1.5 * S))
            d.text((x, 7 * S), f"{mark}".replace("-", "−"), font=font(12 * S), fill=(*INK, 235), anchor="mm")
        y = 41
        d.rounded_rectangle((8 * S, (y - 4) * S, (self.w - 8) * S, (y + 4) * S), 4 * S, fill=(236, 238, 235, 255))
        d.rounded_rectangle((8 * S, (y - 5) * S, (self.w - 8) * S, (y + 3) * S), 4 * S, fill=(22, 24, 26, 255))
        x = self._x(self.value)
        shadow = Image.new("RGBA", layer.size, (0, 0, 0, 0))
        ImageDraw.Draw(shadow).rounded_rectangle(((x - 12) * S, (y - 12) * S, (x + 13) * S, (y + 19) * S), 3 * S, fill=(0, 0, 0, 150))
        layer.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(2.2 * S)))
        cap = vertical(24 * S, 34 * S, (66, 68, 72), (22, 23, 26)).convert("RGBA")
        cap.putalpha(rounded_mask(24 * S, 34 * S, 3 * S, 1))
        layer.alpha_composite(cap, (round((x - 12) * S), (y - 18) * S))
        for dx in (-8, -5, 5, 8):
            d.line(((x + dx) * S, (y - 15) * S, (x + dx) * S, (y + 13) * S), fill=(12, 12, 14, 255), width=S)
        d.line((x * S, (y - 17) * S, x * S, (y + 15) * S), fill=YELLOW, width=round(2.4 * S))
        if self.focused():
            d.rounded_rectangle(((x - 14) * S, (y - 20) * S, (x + 14) * S, (y + 18) * S), 4 * S, outline=YELLOW, width=round(1.5 * S))
        return self.on_metal(layer)


class Clickable(Control):
    """Acts on release, so you can slide off to change your mind. Space and Return work too."""
    label = ""

    def __init__(self, parent, w, h, command):
        super().__init__(parent, w, h, command)
        self.down, self.enabled = False, True
        self.bind("<ButtonPress-1>", lambda e: self._press(True))
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<space>", self._key)
        self.bind("<Return>", self._key)

    def _press(self, down):
        self.down = down and self.enabled
        self.redraw()

    def _release(self, e):
        was_down = self.down
        self._press(False)
        if was_down and 0 <= e.x < self.w and 0 <= e.y < self.h:
            self.activate()

    def _key(self, e):
        if self.enabled:
            self.activate()
        return "break"

    def activate(self):
        self.command()


class Key(Clickable):
    def __init__(self, parent, w, h, label, command, colour=(224, 225, 221), size=15):
        self.label, self.colour, self.size = label, colour, size
        super().__init__(parent, w, h, command)

    def set(self, label=None, enabled=None):
        label = self.label if label is None else label
        enabled = self.enabled if enabled is None else enabled
        if (label, enabled) != (self.label, self.enabled):
            self.label, self.enabled = label, enabled
            self.configure(cursor="hand2" if enabled else "")
            self.redraw()

    def render(self):
        layer, d = self.layer()
        w, h = self.w * S, self.h * S
        d.rounded_rectangle((0, S, w - 1, h - 1), 7 * S, fill=(238, 240, 237, 255))
        d.rounded_rectangle((0, 0, w - 1, h - 1 - S), 7 * S, fill=(28, 30, 32, 255))
        drop = 2 if self.down else 0
        lit = 0.86 if self.down else 1.0
        colour = np.array(self.colour) * lit
        cw, ch = w - 6 * S, h - (8 if not self.down else 7) * S
        edge = Image.new("RGBA", (cw, ch + (2 - drop) * S), (*(colour * 0.55).astype(int), 255))
        edge.putalpha(rounded_mask(cw, edge.height, 5 * S, 1))
        layer.alpha_composite(edge, (3 * S, (3 + drop) * S))
        cap = vertical(cw, ch, np.minimum(colour * 1.10 + 6, 255), colour * 0.90).convert("RGBA")
        cap.putalpha(rounded_mask(cw, ch, 5 * S, 1))
        layer.alpha_composite(cap, (3 * S, (3 + drop) * S))
        d.text((w / 2, (3 + drop) * S + ch / 2), self.label, font=font(self.size * S, 600),
               fill=(*INK, 255 if self.enabled else 95), anchor="mm")
        if self.focused():
            d.rounded_rectangle((S, S, w - 2 * S, h - 2 * S), 7 * S, outline=YELLOW, width=2 * S)
        return self.on_metal(layer)


class TickBox(Clickable):
    def __init__(self, parent, w, label, command):
        self.label, self.value = label, True
        super().__init__(parent, w, 34, command)

    def set(self, value):
        if value != self.value:
            self.value = value
            self.redraw()

    def activate(self):
        self.set(not self.value)
        self.command(self.value)

    def render(self):
        layer, d = self.layer()
        d.rounded_rectangle((S, 3 * S, 31 * S, 33 * S), 5 * S, fill=(238, 240, 237, 255))
        d.rounded_rectangle((S, 2 * S, 31 * S, 31 * S), 5 * S, fill=(28, 30, 32, 255))
        colour = np.array(YELLOW if self.value else (150, 152, 150)) * (0.85 if self.down else 1)
        cap = vertical(24 * S, 23 * S, np.minimum(colour * 1.08 + 8, 255), colour * 0.92).convert("RGBA")
        cap.putalpha(rounded_mask(24 * S, 23 * S, 3 * S, 1))
        layer.alpha_composite(cap, (4 * S, 5 * S))
        if self.value:
            d.line([(9.5 * S, 16.5 * S), (14 * S, 21.5 * S), (23 * S, 10.5 * S)], fill=INK, width=round(3.2 * S), joint="curve")
        d.text((41 * S, 18 * S), self.label, font=font(16 * S, 600), fill=(246, 247, 244, 170), anchor="lm")
        d.text((41 * S, 17 * S), self.label, font=font(16 * S, 600), fill=(*INK, 240), anchor="lm")
        if self.focused():
            d.rounded_rectangle((0, S, 32 * S, 32 * S), 6 * S, outline=YELLOW, width=2 * S)
        return self.on_metal(layer)


class Switch(Clickable):
    """Two-way slide switch with a name on each side."""

    def __init__(self, parent, left, right, command):
        self.labels, self.value = (left, right), False
        self.side = [math.ceil(font(15, 600).getlength(t)) + 12 for t in (left, right)]
        super().__init__(parent, sum(self.side) + 64, 32, command)

    def set(self, value):
        if value != self.value:
            self.value = value
            self.redraw()

    def activate(self):
        self.set(not self.value)
        self.command(self.value)

    def render(self):
        layer, d = self.layer()
        x = self.side[0]
        for on, label, tx, anchor in [(not self.value, self.labels[0], x - 10, "rm"), (self.value, self.labels[1], x + 74, "lm")]:
            d.text((tx * S, 16 * S), label, font=font(15 * S, 600), fill=(*INK, 245 if on else 120), anchor=anchor)
        d.rounded_rectangle((x * S, 5 * S, (x + 64) * S, 28 * S), 6 * S, fill=(238, 240, 237, 255))
        d.rounded_rectangle((x * S, 4 * S, (x + 64) * S, 27 * S), 6 * S, fill=YELLOW if self.value else (26, 28, 30))
        lever = vertical(32 * S, 19 * S, (232, 234, 231), (140, 143, 142)).convert("RGBA")
        lever.putalpha(rounded_mask(32 * S, 19 * S, 4 * S, 1))
        lx = x + (30 if self.value else 2)
        layer.alpha_composite(lever, (lx * S, 6 * S))
        for i in range(5):
            gx = lx + 8 + i * 4
            d.line((gx * S, 10 * S, gx * S, 21 * S), fill=(92, 95, 95, 255), width=S)
            d.line(((gx + 1) * S, 10 * S, (gx + 1) * S, 21 * S), fill=(246, 247, 244, 255), width=S)
        if self.focused():
            d.rounded_rectangle(((x - 2) * S, 2 * S, (x + 66) * S, 30 * S), 7 * S, outline=YELLOW, width=2 * S)
        return self.on_metal(layer)


# ---------------------------------------------------------------- displays

SEGMENTS = {"a": (0, 0, 1, 0), "b": (1, 0, 1, 1), "c": (1, 1, 1, 2), "d": (0, 2, 1, 2), "e": (0, 1, 0, 2), "f": (0, 0, 0, 1), "g": (0, 1, 1, 1)}
DIGITS = {"0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd", "6": "afgedc", "7": "abc",
          "8": "abcdefg", "9": "abcdfg", "-": "g", " ": ""}


def _segment(x, y, u, box):
    """One lit bar as a six-sided polygon, leaning like the real thing."""
    x1, y1, x2, y2 = box
    dx, dy = x2 - x1, y2 - y1
    t, g = 0.11, 0.05
    points = [(g, 0), (g + t, t), (1 - g - t, t), (1 - g, 0), (1 - g - t, -t), (g + t, -t)]
    out = []
    for along, across in points:
        px, py = x1 + dx * along + dy * across, y1 + dy * along + dx * across
        out.append((x + (px + (2 - py) * 0.09) * u, y + py * u))
    return out


class Readout(Control):
    """Seven-segment number with its unit."""
    focusable = False

    def __init__(self, parent, w, cells, unit="", h=32):
        self.text, self.cells, self.unit = "", cells, unit
        super().__init__(parent, w, h)

    def set(self, text):
        if text != self.text:
            self.text = text
            self.redraw()

    def render(self):
        layer, d = self.layer()
        u = (self.h - 15) / 2 * S
        x = (self.w - 8) * S
        if self.unit:
            f = font(13 * S, 500)
            d.text((x, (self.h - 7) * S), self.unit, font=f, fill=(*PHOSPHOR, 190), anchor="rs")
            x -= f.getlength(self.unit) + 5 * S
        digits = 0
        for ch in reversed(self.text.rjust(self.cells + sum(c in ".:" for c in self.text))):
            if ch in ".:":
                x -= 0.42 * u
                for cy in ([2] if ch == "." else [0.6, 1.4]):
                    cx = x + (0.12 + (2 - cy) * 0.09) * u
                    d.ellipse((cx - 0.13 * u, 7.5 * S + (cy - 0.13) * u, cx + 0.13 * u, 7.5 * S + (cy + 0.13) * u), fill=PHOSPHOR)
                continue
            x -= 1.42 * u
            digits += 1
            for name, box in SEGMENTS.items():
                lit = name in DIGITS[ch]
                d.polygon(_segment(x + 0.1 * u, 7.5 * S, u, box), fill=(*PHOSPHOR, 255 if lit else 16))
        return on_glass(self, glow(layer, 2 * S))


def on_glass(control, layer):
    out = control.backdrop.copy()
    pane = Image.fromarray(glass(control.w, control.h).astype(np.uint8), "RGB").convert("RGBA")
    pane.alpha_composite(layer.resize((control.w, control.h), Image.LANCZOS))
    out.paste(pane.convert("RGB"), (0, 0), rounded_mask(control.w, control.h, 5))
    return out


class Display(Control):
    """Glass strip with one or two lines of text. Tk draws the text, so any script in a file name shows."""
    focusable = False

    def __init__(self, parent, w, h, size=14, lines=1, anchor="w"):
        super().__init__(parent, w, h)
        self.font = tkfont.Font(root=parent, family=UI_FONT, size=-size)
        self.lines = [self.create_text(12 if anchor == "w" else w / 2, h / 2 + (i - (lines - 1) / 2) * (size + 6),
                                       anchor=anchor, font=self.font, fill=hexa(PHOSPHOR)) for i in range(lines)]

    def set(self, *texts):
        for item, text in zip(self.lines, texts):
            self.itemconfigure(item, text=fit(text, self.w - 20, self.font.measure))

    def render(self):
        return on_glass(self, self.layer()[0])


class Meter(Control):
    """Moving-needle gauge: how hard the audio is being squeezed."""
    focusable = False

    def __init__(self, parent, w, h):
        self.value = self.shown = 0.0
        self._job = None
        super().__init__(parent, w, h)

    def set(self, value):
        self.value = value
        if self._job is None:
            self._swing()

    def _swing(self):
        self._job = None
        gap = self.value - self.shown
        if abs(gap) < 0.004:
            if gap:
                self.shown = self.value
                self.redraw()
            return
        self.shown += gap * 0.35
        self.redraw()
        self._job = self.after(16, self._swing)

    def render(self):
        layer, d = self.layer()
        w, h = self.w * S, self.h * S
        face = vertical(w, h, (250, 240, 208), (232, 214, 168)).convert("RGBA")
        layer.paste(face, (0, 0))
        cx, cy, r = w / 2, h * 1.30, h * 0.88
        at = lambda t, k: (cx + r * k * math.sin(math.radians(-48 + 96 * t)), cy - r * k * math.cos(math.radians(-48 + 96 * t)))
        arc = lambda a, b, colour, width: d.line([at(a + (b - a) * i / 40, 1) for i in range(41)], fill=colour, width=width, joint="curve")
        arc(0, 0.7, INK, round(1.6 * S))
        arc(0.7, 1, (190, 48, 34), round(5 * S))
        for i in range(11):
            red = i >= 7
            d.line((*at(i / 10, 1), *at(i / 10, 1.09 if i % 5 else 1.13)), fill=(190, 48, 34) if red else INK, width=round(1.6 * S))
        for t, label in [(0.16, "light"), (0.5, "medium"), (0.84, "heavy")]:
            x, y = at(t, 1.26)
            d.text((x, y), label, font=font(13 * S, 600), fill=(190, 48, 34) if t > 0.7 else INK, anchor="mm")
        d.line((*at(self.shown, 0.2), *at(self.shown, 1.08)), fill=(20, 20, 22), width=round(1.8 * S))
        d.rectangle((0, h - 13 * S, w, h), fill=(34, 36, 38))
        d.rectangle((0, 0, w, 3 * S), fill=(120, 104, 70, 90))
        out = self.backdrop.copy()
        out.paste(layer.convert("RGB").resize((self.w, self.h), Image.LANCZOS), (0, 0), rounded_mask(self.w, self.h, 5))
        return out


def paper_entry(parent, **kw):
    """Text on a paper label."""
    return tk.Entry(parent, bd=0, highlightthickness=0, relief="flat", font=(UI_FONT, -15), bg=hexa(PAPER), fg="#22252a",
                    insertbackground="#22252a", selectbackground="#b9cbd6", selectforeground="#22252a",
                    readonlybackground=hexa(PAPER), disabledbackground=hexa(PAPER_OFF), disabledforeground="#8b897f", **kw)


# ---------------------------------------------------------------- the rack of files

LEDS = {"": (70, 74, 76), "busy": YELLOW, "Done": GREEN, "Failed": RED}


@lru_cache(maxsize=None)
def led(kind):
    n, colour = 18 * S, LEDS[kind]
    image = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    if kind:
        ImageDraw.Draw(image).ellipse((3 * S, 3 * S, n - 3 * S, n - 3 * S), fill=(*colour, 190))
        image = image.filter(ImageFilter.GaussianBlur(2 * S))
    d = ImageDraw.Draw(image)
    d.ellipse((4 * S, 4 * S, n - 4 * S, n - 4 * S), fill=(12, 13, 14, 255))
    d.ellipse((5 * S, 5 * S, n - 5 * S, n - 5 * S), fill=(*colour, 255))
    d.ellipse((6.5 * S, 6 * S, 9.5 * S, 8.5 * S), fill=(255, 255, 255, 150))
    return image.resize((18, 18), Image.LANCZOS)


class Rack(tk.Frame):
    """The list. Each file is a slot with a lamp and a paper label for its output name."""
    ROW = 42
    LABEL = 300

    def __init__(self, parent, on_select):
        super().__init__(parent, bg="#141618", bd=0)
        self.canvas = tk.Canvas(self, bg="#141618", highlightthickness=0, bd=0, yscrollincrement=1)
        self.canvas.place(x=0, y=0)
        self.bar = tk.Canvas(self, bg="#0c0d0e", highlightthickness=0, bd=0, cursor="hand2")
        self.on_select = on_select
        self.files, self.selected, self.empty_text = [], None, ""
        self.w = self.h = 10
        self._name_font = None
        self.canvas.bind("<ButtonPress-1>", self._click)
        self.canvas.bind("<Configure>", lambda e: self.scroll(0))
        for widget in (self.canvas, self.bar):
            self.bind_wheel(widget)
        self.bar.bind("<ButtonPress-1>", self._drag_bar)
        self.bar.bind("<B1-Motion>", self._drag_bar)

    def columns(self):
        """x positions: name, right edges of duration/format/size, label, status."""
        label = self.w - 14 - 84 - self.LABEL
        return {"name": 42, "duration": label - 190, "format": label - 116, "size": label - 26, "label": label, "status": label + self.LABEL + 14}

    def bind_wheel(self, widget):
        widget.bind("<Button-4>", lambda e: self.scroll(-self.ROW))
        widget.bind("<Button-5>", lambda e: self.scroll(self.ROW))
        widget.bind("<MouseWheel>", lambda e: self.scroll(-self.ROW if e.delta > 0 else self.ROW))

    def resize(self, w, h):
        self.w, self.h = w - 14, h
        self.canvas.configure(width=self.w, height=h)
        self.bar.configure(width=14, height=h)
        self.bar.place(x=self.w, y=0)
        self._art = {kind: ImageTk.PhotoImage(self._slot(kind)) for kind in ("plain", "selected")}
        self._leds = {kind: ImageTk.PhotoImage(led(kind)) for kind in LEDS}
        self.rebuild()

    def _slot(self, kind):
        w, h, cols = self.w, self.ROW, self.columns()
        if kind == "selected":
            image = brushed(w, h).convert("RGB")
        else:
            image = vertical(w, h, (58, 61, 64), (44, 46, 49))
        d = ImageDraw.Draw(image)
        d.line((0, 0, w, 0), fill=(236, 238, 235) if kind == "selected" else (84, 87, 90))
        d.line((0, h - 1, w, h - 1), fill=(14, 15, 16))
        if kind == "selected":
            d.rectangle((0, 1, 4, h - 2), fill=YELLOW)
        # holder with the paper label slid in
        x, y, lw, lh = cols["label"], 6, self.LABEL, h - 12
        image.paste(vertical(lw + 6, lh + 4, (150, 153, 152), (96, 99, 99)), (x - 3, y - 2), rounded_mask(lw + 6, lh + 4, 4))
        ImageDraw.Draw(image).rectangle((x, y, x + lw - 1, y + lh - 1), fill=PAPER)
        ImageDraw.Draw(image).line((x, y, x + lw - 1, y), fill=(180, 173, 152))
        return image

    def set_files(self, files, empty_text):
        for f in self.files:
            if f not in files:
                f.entry.destroy()
        self.files, self.empty_text = files, empty_text
        self.rebuild()

    def rebuild(self):
        c = self.canvas
        c.delete("all")
        if self._name_font is None:
            self._name_font = tkfont.Font(root=c, family=UI_FONT, size=-15)
        cols = self.columns()
        if not self.files:
            c.create_text(self.w / 2, self.h / 2, text=self.empty_text, fill="#b9bcb8", font=(UI_FONT, -16), width=self.w - 80, justify="center")
        for i, f in enumerate(self.files):
            y, mid, tag = i * self.ROW, i * self.ROW + self.ROW // 2, f"row{i}"
            c.create_image(0, y, anchor="nw", tags=(tag, f"{tag}-slot"))
            c.create_image(22, mid, tags=(tag, f"{tag}-led"))
            name = fit(f.display, cols["duration"] - 60 - cols["name"], self._name_font.measure)
            c.create_text(cols["name"], mid, text=name, anchor="w", font=self._name_font, tags=(tag, f"{tag}-text", f"{tag}-name"))
            for key in ("duration", "format", "size"):
                c.create_text(cols[key], mid, anchor="e", font=(UI_FONT, -15), tags=(tag, f"{tag}-text", f"{tag}-{key}"))
            c.create_text(cols["status"], mid, anchor="w", font=(UI_FONT, -14), tags=(tag, f"{tag}-text", f"{tag}-status"))
            c.create_window(cols["label"] + 8, mid, window=f.entry, anchor="w", width=self.LABEL - 50, height=24)
            c.create_text(cols["label"] + self.LABEL - 8, mid, text=".mp3", anchor="e", fill="#7d786a", font=(UI_FONT, -14))
            self.update_row(i)
        c.configure(scrollregion=(0, 0, self.w, max(len(self.files) * self.ROW, self.h)))
        self.scroll(0)

    def update_row(self, i):
        c, f, tag = self.canvas, self.files[i], f"row{i}"
        chosen = f is self.selected
        c.itemconfigure(f"{tag}-slot", image=self._art["selected" if chosen else "plain"])
        c.itemconfigure(f"{tag}-led", image=self._leds[f.status if f.status in LEDS else "busy"])
        c.itemconfigure(f"{tag}-text", fill=hexa(INK) if chosen else "#dfe1dd")
        for key, text in f.details().items():
            c.itemconfigure(f"{tag}-{key}", text=text)

    def update_file(self, f):
        if f in self.files:
            self.update_row(self.files.index(f))

    def select(self, f):
        before, self.selected = self.selected, f
        for each in (before, f):
            self.update_file(each)

    def see(self, i):
        top = self.canvas.canvasy(0)
        self.scroll(min(0, i * self.ROW - top) + max(0, (i + 1) * self.ROW - top - self.h))

    def row_center(self, i):
        return round(i * self.ROW + self.ROW / 2 - self.canvas.canvasy(0))

    def row_text(self, i):
        return [self.canvas.itemcget(f"row{i}-{key}", "text") for key in ("name", "duration", "format", "size", "status")]

    def _click(self, e):
        i = int(self.canvas.canvasy(e.y) // self.ROW)
        if 0 <= i < len(self.files):
            self.on_select(self.files[i])

    def scroll(self, pixels):
        self.canvas.yview_scroll(round(pixels), "units")
        self.bar.delete("all")
        total, top = len(self.files) * self.ROW, self.canvas.canvasy(0)
        if total > self.h:
            y1 = top / total * self.h
            y2 = y1 + max(self.h * self.h / total, 24)
            self.bar.create_rectangle(3, y1 + 2, 11, y2 - 2, fill="#8f9392", outline="#c9ccc9")
            for k in (-4, 0, 4):
                self.bar.create_line(5, (y1 + y2) / 2 + k, 10, (y1 + y2) / 2 + k, fill="#4a4d4e")
        return "break"

    def _drag_bar(self, e):
        total = max(len(self.files) * self.ROW, 1)
        self.scroll(e.y / self.h * total - self.h / 2 - self.canvas.canvasy(0))


# ---------------------------------------------------------------- the waveform

def clock(seconds, decimals=0):
    seconds = round(seconds, decimals)
    m, s = divmod(seconds, 60)
    h, m = divmod(int(m), 60)
    tail = f"{s:0{3 + decimals if decimals else 2}.{decimals}f}"
    return f"{h}:{m:02}:{tail}" if h else f"{m}:{tail}"


class Scope(tk.Canvas):
    """Waveform behind glass. Teal stays, amber is a blank that goes, hatched red is trimmed off."""
    RULER = 20
    CURVE = 0.4  # flattens loudness so quiet noise and the threshold line are visible

    def __init__(self, parent, on_click):
        super().__init__(parent, highlightthickness=0, bd=0, bg=hexa(GLASS), cursor="crosshair")
        self.w, self.h = 10, 60
        self.view = (0.0, 1.0)
        self._cursor = None
        self.duration, self.peaks, self.keep, self.region, self.threshold = 0.0, None, [], (0, 0), -40
        self._picture = self.create_image(0, 0, anchor="nw")
        self.create_text(0, 0, tags="note", fill=hexa(PHOSPHOR), font=(UI_FONT, -16))
        self.create_line(0, 0, 0, 0, tags="play", fill="#ffffff", width=2, state="hidden")
        self.create_line(0, 0, 0, 0, tags="hover", fill=hexa(YELLOW), width=1, state="hidden")
        self.create_rectangle(0, 0, 0, 0, tags="tagbox", fill=hexa(YELLOW), outline="", state="hidden")
        self.create_text(0, 0, tags="tag", fill=hexa(INK), font=(UI_FONT, -13), state="hidden")
        self.bind("<Motion>", lambda e: self._hover(e.x))
        self.bind("<Leave>", lambda e: self._hover(None))
        self.bind("<ButtonPress-1>", lambda e: self.peaks is not None and on_click(min(max(self.time_at(e.x), 0), self.duration)))
        for seq, way in [("<Button-4>", 1), ("<Button-5>", -1)]:
            self.bind(seq, lambda e, d=way: self._wheel(e, d))
        self.bind("<MouseWheel>", lambda e: self._wheel(e, 1 if e.delta > 0 else -1))

    def mount(self, x, y, w, h):
        self.w, self.h = w, h
        self.configure(width=w, height=h)
        self.place(x=x, y=y)
        self.coords("note", w / 2, (h - self.RULER) / 2)
        self.redraw()

    def load(self, peaks, duration):
        self.peaks, self.duration, self.view = peaks, duration, (0, duration)
        self._hover(self._cursor)

    def update_cuts(self, keep, region, threshold):
        self.keep, self.region, self.threshold = keep, region, threshold
        self.redraw()

    def note(self, text):
        self.itemconfigure("note", text=text)

    def time_at(self, x):
        a, b = self.view
        return a + (b - a) * x / self.w

    def x_at(self, t):
        a, b = self.view
        return (t - a) / (b - a) * self.w

    def _hover(self, x):
        self._cursor = x
        state = "hidden" if x is None or self.peaks is None else "normal"
        for tag in ("hover", "tagbox", "tag"):
            self.itemconfigure(tag, state=state)
        if state == "hidden":
            return
        self.coords("hover", x, 0, x, self.h)
        zoomed = (self.view[1] - self.view[0]) < 120
        self.itemconfigure("tag", text=clock(min(max(self.time_at(x), 0), self.duration), 2 if zoomed else 0))
        half = 34 if zoomed else 28
        tx = min(max(x, half), self.w - half)
        self.coords("tag", tx, 11)
        self.coords("tagbox", tx - half, 2, tx + half, 20)

    def playhead(self, t):
        if t is None:
            self.itemconfigure("play", state="hidden")
            return
        a, b = self.view
        if b - a < self.duration and not a <= t <= b:  # zoomed in: turn the page
            self._show(t, b - a)
        x = self.x_at(t)
        self.coords("play", x, 0, x, self.h - self.RULER)
        self.itemconfigure("play", state="normal")

    def _show(self, start, length):
        length = min(max(length, min(1.0, self.duration)), self.duration)
        start = min(max(start, 0), self.duration - length)
        self.view = (start, start + length) if length < self.duration else (0, self.duration)
        self.redraw()

    def _wheel(self, e, way):
        if self.peaks is None:
            return
        a, b = self.view
        if e.state & 1:
            self._show(a - way * (b - a) * 0.15, b - a)
        else:
            t, length = self.time_at(e.x), (b - a) / 1.3 ** way
            length = min(max(length, min(1.0, self.duration)), self.duration)
            self._show(t - length * e.x / self.w, length)
        self._hover(e.x)
        return "break"

    def redraw(self):
        self._photo = ImageTk.PhotoImage(self.render())
        self.itemconfigure(self._picture, image=self._photo)

    def _share(self, edges, spans):
        """How much of each pixel column falls inside the spans, 0..1."""
        if not spans:
            return np.zeros(len(edges) - 1)
        times = np.array(spans, float).ravel()
        total = np.concatenate([[0], np.cumsum(np.diff(times) * (np.arange(len(times) - 1) % 2 == 0))])
        return np.clip(np.diff(np.interp(edges, times, total)) / np.diff(edges), 0, 1)

    def render(self):
        w, h = self.w, self.h - self.RULER
        rgb = glass(w, self.h)
        if self.peaks is not None and self.duration > 0:
            edges = np.linspace(*self.view, w + 1)
            kept = self._share(edges, self.keep)
            inside = self._share(edges, [self.region] if self.region[1] > self.region[0] else [])
            blank, gone = np.clip(inside - kept, 0, 1), 1 - inside

            y, x = np.mgrid[0:h, 0:w]
            rgb[:h] += (blank * 0.16)[None, :, None] * np.array(AMBER) + (gone * 0.14)[None, :, None] * np.array(RED)
            hatch = ((x + y) % 9 < 2) * gone[None, :] * 0.20
            rgb[:h] += hatch[..., None] * np.array(RED)

            at = np.clip((edges / 0.01).astype(int), 0, len(self.peaks) - 1)
            tall = np.maximum.reduceat(self.peaks, at[:-1])
            mid = (h - 1) / 2
            height = np.minimum(tall, 1) ** self.CURVE * (mid - 5)
            colour = kept[:, None] * np.array(PHOSPHOR) + blank[:, None] * np.array(AMBER) * 0.85 + gone[:, None] * np.array(RED) * 0.6
            cover = np.clip(height[None, :] - np.abs(y - mid) + 0.5, 0, 1)
            fall = 1 - 0.35 * np.abs(y - mid) / mid
            rgb[:h] += (colour[None] * fall[..., None] - rgb[:h]) * cover[..., None]

            line = 10 ** (self.threshold / 20 * self.CURVE) * (mid - 5)
            for row in (round(mid - line), round(mid + line)):
                rgb[row, (np.arange(w) % 8) < 5] = np.array(YELLOW) * 0.9
        rgb[h:] *= 0.6
        image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
        if self.duration > 0:
            self._ruler(ImageDraw.Draw(image), w, h)
        return image

    def _ruler(self, d, w, h):
        a, b = self.view
        step = next((s for s in (0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600) if (b - a) / s <= w / 70), 7200)
        dim = tuple(int(c * 0.65) for c in PHOSPHOR)
        for k in range(math.ceil(a / step), math.floor(b / step) + 1):
            x = self.x_at(k * step)
            d.line((x, h, x, h + 5), fill=dim)
            if 16 < x < w - 16:
                d.text((x, h + 12), clock(k * step, 1 if step < 1 else 0), font=font(12), fill=dim, anchor="mm")
        if b - a < self.duration:  # where we are in the whole file
            d.rectangle((a / self.duration * w, self.h - 3, max(b / self.duration * w, a / self.duration * w + 4), self.h), fill=PHOSPHOR)
