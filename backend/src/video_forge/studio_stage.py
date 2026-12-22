"""Code-drawn performances: a Stage goes in, an original ink cartoon comes out. No GPU, network or credits.

World units: the short side of the frame is always 540 units, and a rig of size 1 stands about 210 units tall
from its foot origin. Everything is a pure function of time, so a shot renders the same on every machine.
Only Pillow is imported at the top because every render worker process loads this module.
"""
import json
import os
import subprocess
import tempfile
import time
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from math import ceil, cos, floor, hypot, pi, sin
from multiprocessing import get_context
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

INK, WHITE, PAPER = "#28232a", "#fff9e9", "#fff3d4"
RED, TEAL, SUN, SKY = "#e25036", "#117e79", "#ffba3d", "#b7d4cb"
SCALE = 2       # supersampling
WORKERS = 6


# ---- timing and noise

def clamp(v, lo=0.0, hi=1.0):
    return min(hi, max(lo, v))


def mix(a, b, u):
    return a + (b - a) * u


def ease(t, start, end):
    u = clamp((t - start) / (end - start))
    return u * u * (3 - 2 * u)


def punch(t):
    return ease(t, 0, 0.18) * (1 + 0.11 * sin(18 * t) * (1 - ease(t, 0.14, 0.42)))


def rough(i, k=0):
    """Repeatable noise in -1..1."""
    v = sin(i * 12.9898 + k * 78.233) * 43758.5453
    return 2 * (v - floor(v)) - 1


def flicker(t, seed=0):
    return 0.5 + 0.22 * sin(t * 9.1 + seed) + 0.17 * sin(t * 14.7 + 2 * seed) + 0.11 * sin(t * 23.3)


# ---- drawing

@lru_cache(maxsize=24)
def halo(radius):
    """Soft round falloff used by glows and contact shadows."""
    return ImageOps.invert(Image.radial_gradient("L")).point(lambda v: round(255 * clamp((v - 74) / 181) ** 1.6)
                                                             ).resize((2 * radius, 2 * radius))


@lru_cache(maxsize=128)
def typeface(px):
    try:
        return ImageFont.truetype("arialbd.ttf", px)
    except OSError:
        return ImageFont.load_default(size=px)


@lru_cache(maxsize=256)
def fitted(text, size, width, height):
    """Largest lettering, at most `size` units, that wraps inside the box. Returns (text, size, width, height)."""
    text = " ".join(text.split())
    while True:
        font = typeface(round(size * 4))
        rows = [""]
        for word in text.split(" "):
            trial = (rows[-1] + " " + word).strip()
            if font.getlength(trial) <= width * 4 or not rows[-1]:
                rows[-1] = trial
            else:
                rows.append(word)
        w = max(font.getlength(r) for r in rows) / 4
        h = len(rows) * size * 1.16
        if (w <= width and h <= height) or size < 7:
            return "\n".join(rows), size, w, h
        size *= 0.93


class Pen:
    """Local coordinates for each articulated layer. A fractional side turns a figure around.
    With a rim the same drawing is laid down fatter in one colour, which lifts ink off dark scenes."""

    def __init__(self, image, x=0, y=0, size=1, side=1, boil=0, rim=None, draw=None):
        self.image, self.draw = image, draw or ImageDraw.Draw(image)
        self.x, self.y, self.size, self.side, self.boil, self.rim = x, y, size, side, boil, rim

    def local(self, x, y, size=1, side=1):
        return Pen(self.image, self.x + x * self.side * self.size, self.y + y * self.size, self.size * size,
                   side * self.side, self.boil, self.rim, self.draw)

    def xy(self, x, y):
        return self.x + x * self.size * self.side, self.y + y * self.size

    def shaky(self, pts):
        """Line boil: four alternating drawings, each a hair different."""
        out = [self.xy(*pt) for pt in pts]
        if self.boil:
            a = 0.42 * self.size
            if len(out) > 6:    # long strokes wander, they do not tremble
                return [(x + a * sin(0.6 * i + 2.1 * self.boil), y + a * cos(0.5 * i + 3.7 * self.boil)) for i, (x, y) in enumerate(out)]
            out = [(x + a * rough(i, self.boil), y + a * rough(i, self.boil + 9)) for i, (x, y) in enumerate(out)]
        return out

    def stroke(self, points, w, color):
        # Pillow's own thick lines vary in width with their angle, so each segment is an exact quad with round joints.
        r = max(1, w) / 2
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            d = hypot(x1 - x0, y1 - y0)
            if d:
                nx, ny = r * (y0 - y1) / d, r * (x1 - x0) / d
                self.draw.polygon([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)], color)
        if w > 2:
            for x, y in points:
                self.draw.ellipse((x - r, y - r, x + r, y + r), color)

    def dot(self, x, y, r, color, h=None, edge=None, width=3):
        h = r if h is None else h
        cx, cy = self.xy(x, y)
        dx, dy = r * self.size, h * self.size
        if self.rim:
            dx, dy, color, edge = dx + self.rim[1], dy + self.rim[1], self.rim[0], None
        if not edge:
            self.draw.ellipse((cx - dx, cy - dy, cx + dx, cy + dy), color)
            return
        # Inked shapes are two offset, slightly uneven discs: the line swells like a brush stroke.
        o = width * self.size * 0.5
        k = self.boil * 1.7
        for grow, shift, fill in ((o, 0, edge), (-o, -0.22 * o, color)):
            if fill:
                self.draw.polygon([(cx + shift + (dx + grow) * cos(a) * (1 + 0.009 * sin(2 * a + k)),
                                    cy + shift + (dy + grow) * sin(a) * (1 + 0.009 * sin(3 * a - k)))
                                   for a in (i * pi / 28 for i in range(56))], fill)

    def ring(self, x, y, r, color, width):
        self.line([(x + r * cos(i * pi / 24), y + r * sin(i * pi / 24)) for i in range(49)], width, color)

    def line(self, pts, width=4, color=INK):
        w = width * self.size
        if self.rim:
            w, color = w + 2 * self.rim[1], self.rim[0]
        self.stroke(self.shaky(pts), w, color)

    def poly(self, pts, color, edge=None, width=3):
        points = self.shaky(pts)
        if self.rim:
            color = edge = self.rim[0]
        self.draw.polygon(points, color)
        if edge:
            w = (width if not self.rim else width + 2 * self.rim[1] / self.size) * self.size
            self.stroke([*points, points[0]], w, edge)

    def arc(self, a, b, c, width=3, color=INK):
        self.line([tuple((1 - t) ** 2 * x + 2 * t * (1 - t) * y + t * t * z for x, y, z in zip(a, b, c))
                   for t in (i / 12 for i in range(13))], width, color)

    def box(self, x, y, w, h, r, color, edge=None, width=3):
        x0, y0 = self.xy(x - w / 2, y - h / 2)
        x1, y1 = self.xy(x + w / 2, y + h / 2)
        g = 0
        if self.rim:
            g, color, edge = self.rim[1], self.rim[0], None
        corners = min(x0, x1) - g, y0 - g, max(x0, x1) + g, y1 + g
        radius = r * self.size + g
        if min(corners[2] - corners[0], corners[3] - corners[1]) < 2 * radius + 2:
            self.draw.rectangle(corners, color, edge, 1)    # Pillow cannot round boxes this small
        else:
            self.draw.rounded_rectangle(corners, radius, color, edge, max(1, round(width * self.size)))

    def text(self, x, y, text, size, color=INK):
        if self.rim or not text:
            return
        px = round(size * self.size)
        if px > 1:
            self.draw.multiline_text(self.xy(x, y), text, color, typeface(px), "mm", px * 0.16, "center")

    def glow(self, x, y, r, color, alpha, h=None):
        """Translucent light or shadow."""
        cx, cy = self.xy(x, y)
        dx = max(2, round(r * self.size))
        dy = max(2, round((r if h is None else h) * self.size))
        mask = halo(64 if dx < 400 else 160).resize((2 * dx, 2 * dy))
        self.image.paste(color, (round(cx) - dx, round(cy) - dy), mask.point(lambda v: round(v * alpha)))


def rays(p, x, y, t, radius=18, color=RED, angle=0.0, count=3):
    for i in range(count):
        i -= (count - 1) / 2
        a = angle + i * 0.58
        length = radius * (1.9 + 0.2 * sin(t * 13) - 0.22 * abs(i))
        p.line([(x + r * cos(a), y + r * sin(a)) for r in (radius, length)], 4, color)


# ---- people

def hand(p, point, stop):
    # The open hand turns edge-on and closes as the index finger extends.
    p.dot(0, 0, 8.5, INK, 9)
    for i in range(4):
        x = (i - 1.5) * 5.5 * stop
        p.line([(0, 3), (x, -5 * stop), (x, -(15 + [1, 5, 4, 0][i]) * stop)], 4)
    p.line([(0, 0), (-12 * stop, -5 * stop)], 5)
    p.line([(0, 0), (18 * point, -4 * point)], 6)


# stance share, half stride, foot lift. Cycle distance is chosen so a planted foot never slides.
GAITS = {"walk": (0.6, 31, 15), "run": (0.36, 46, 27)}


def cycle_length(gait):
    share, stride, _ = GAITS[gait]
    return 2 * stride / share


def legs(p, hip, cycle, gait, w, tuck):
    share, stride, rise = GAITS[gait]
    for i, side in ((0, -1), (1, 1)):
        u = (cycle + i / 2) % 1
        if u < share:
            x, lift = stride * (1 - 2 * u / share), 0
        else:
            v = (u - share) / (1 - share)
            x, lift = stride * (2 * v * v * (3 - 2 * v) - 1), rise * sin(pi * v)
        x, lift = mix(side * 12, x, w), lift * w + tuck
        foot = (x, -3 - lift)
        dx, dy = foot[0] - hip[0], foot[1] - hip[1]
        bend = max(0, (31.2 + 1.3 * w) ** 2 - (hypot(dx, dy) / 2) ** 2) ** 0.5
        d = max(1, hypot(dx, dy))
        knee = (hip[0] + dx / 2 + bend * dy / d, hip[1] + dy / 2 - bend * dx / d)
        toe = lift * 0.32 if u > share else 0
        p.line([hip, knee, foot, (x + 13, -3 - lift + toe)], 7)


def arms(action, t, g, swing, w, gait):
    """Wrist and elbow for the front then back arm, plus how far the front hand points and opens."""
    breath = sin(2.1 * t)
    front = [28, -68 + breath, 22, -93]
    back = [-24, -68 + breath, -20, -92]
    if gait == "run":
        moving = [22 + 30 * swing, -92 - 16 * swing, 16 + 12 * swing, -88], [-16 - 30 * swing, -92 + 16 * swing, -24 - 12 * swing, -88]
    else:
        moving = [14 - 33 * swing, -70 + 3 * abs(swing), 14 - 19 * swing, -93], [-10 + 33 * swing, -70 + 3 * abs(swing), -12 + 19 * swing, -92]
    front, back = [mix(a, b, w) for a, b in zip(front, moving[0])], [mix(a, b, w) for a, b in zip(back, moving[1])]
    pose = {"point": ([89 + 1.5 * sin(5 * t), -118, 49, -111], None, 1, 0),
            "stop": ([71 + 1.5 * sin(6 * t), -138, 46, -90], None, 0, 1),
            "wave": ([64 + 15 * sin(9 * t), -160 + 3 * cos(18 * t), 46, -112], None, 0, 1),
            "talk": ([47 + 11 * sin(3.7 * t), -101 + 13 * sin(5.3 * t), 37, -84],
                     [-40 - 5 * sin(4.3 * t + 1), -92 + 12 * sin(4.3 * t), -33, -80], 0, 0.8),
            "think": ([20, -121 + 1.5 * sin(3 * t), 43, -88], [22, -86, -17, -84], 0.25, 0),
            "celebrate": ([64 + 5 * sin(11 * t), -178, 48, -128], [-64 + 5 * sin(11 * t + 1), -178, -48, -128], 0, 1),
            }.get(action)
    point = stop = 0
    if pose:
        front = [mix(a, b, g) for a, b in zip(front, pose[0])]
        back = [mix(a, b, g) for a, b in zip(back, pose[1] or back)]
        point, stop = pose[2] * g, pose[3] * g
    return front, back, point, stop


# Brow height at the nose and at the temple, then eye size.
MOODS = {"neutral": (0, 0, 1), "happy": (-3, -1, 1.05), "worried": (-6, 3, 1.1), "shocked": (-9, -8, 1),
         "sad": (-7, 5, 0.9), "angry": (7, -5, 0.95)}


def face(p, t, mood, voice, gaze, blink):
    inner, outer, eye = MOODS[mood]
    shocked = mood == "shocked"
    for side in (-1, 1):
        x = side * 12
        p.dot(x * 1.62, 10, 6, "#ef9a78" if mood == "angry" else "#f5b088", 3)
        if blink and not shocked:
            p.arc((x - 5, -1), (x, 3), (x + 5, -1), 2.6)
        elif mood == "happy" and voice < 0.05:
            p.arc((x - 6, 1), (x, -10), (x + 6, 1), 3.4)
        else:
            if shocked:
                p.dot(x, -2, 11, "white", 14, INK, 2.3)
            p.dot(x + gaze[0] * 2.4, -2 + gaze[1] * 2.4, 4 * eye, INK, 4.6 if shocked else 6.4 * eye)
            p.dot(x + gaze[0] * 2.4 + 1.2, -4 + gaze[1] * 2.4, 1.4, "white")
            if mood == "sad":
                p.line([(x - side * 6, -10), (x + side * 7, -5)], 4, WHITE)
                p.line([(x - side * 6, -8), (x + side * 7, -3)], 2.4)
        if mood in ("neutral", "happy", "shocked"):
            p.arc((x - side * 6, -14 + inner), (x, -19 + (inner + outer) / 2), (x + side * 6, -14 + outer), 2.7)
        else:
            p.line([(x - side * 7, -15 + inner), (x + side * 7, -15 + outer)], 3.4 if mood == "angry" else 2.8)
    if shocked:
        p.dot(1, 20, 5.5 + 2 * voice, INK, 8 + 2.5 * voice)
        p.dot(1, 24, 3.4, RED, 2.6)
    elif voice > 0.05:
        wide = 8.5 - 3 * voice if mood != "happy" else 10
        p.dot(1, 18, wide, INK, 2 + voice * 6.5)
        if voice > 0.45:
            p.dot(1, 19.5 + voice * 3, wide * 0.6, RED, voice * 2.6)
    elif mood == "happy":
        p.poly([(-11, 13), (0, 15), *((0.5 + 11 * cos(a), 13 + 12.5 * sin(a)) for a in (i * pi / 12 for i in range(13)))], INK, INK, 2.4)
        p.dot(1, 21.5, 5.4, RED, 2.6)
    elif mood == "angry":
        p.poly([(-10, 21), (-8, 14), (9, 14), (11, 21)], "white", INK, 2.6)
        for x in (-3, 4):
            p.line([(x, 14), (x, 21)], 1.8)
    elif mood == "worried":
        p.line([(-9, 19), (-5, 16), (-1, 19), (4, 16), (9, 19)], 2.8)
    else:
        curve = {"sad": -7, "neutral": 4}[mood]
        p.arc((-8, 18 - curve * 0.3), (0, 17 + curve), (9, 18 - curve * 0.3), 2.8)


def actor(p, t, rig="scout", action="idle", mood="neutral", outfit="tunic", *, gait="walk", cycle=0.0, w=0.0, g=1.0, n=0):
    """Foot origin. `w` blends into the gait, `g` into the action."""
    friend = rig == "friend"
    if action == "celebrate" and mood == "neutral":
        mood = "happy"
    color = TEAL if friend else RED
    swing = cos(2 * pi * cycle) * w
    party = g if action == "celebrate" else 0
    beat = abs(sin(4.4 * t))
    jump = 24 * beat * party
    squash = 5 * (1 - beat) ** 3 * party
    droop = 4 if mood == "sad" else 0
    if gait == "run":
        lift, lean = w * (9 * abs(sin(2 * pi * cycle + 0.5)) - 6), 17 * w
    else:
        lift, lean = w * (3.4 * abs(sin(2 * pi * cycle)) - 3.4), 5 * w
    lift += 1.3 * sin(2.6 * t + n) * (1 - w) + jump - squash
    lean += {"point": 4, "stop": -4, "think": -2}.get(action, 0) * g + (4 if mood == "angry" else -5 if mood == "shocked" else 0) * (1 - w)
    hip = (0, -64 - lift + 0.4 * squash)
    legs(p, hip, cycle, gait, w, jump * 0.72)
    body = p.local(0, -lift)

    def at(x, y):
        return x + lean * clamp((-64 - y) / 65, 0, 2), y

    front, back, point, stop = arms(action, t, g, swing, w, gait)
    front, back = [[*at(*v[:2]), *at(*v[2:])] for v in (front, back)]
    body.line([at(-8, -114), back[2:], back[:2]], 7)
    if action in ("talk", "celebrate"):
        hand(body.local(*back[:2], 1, -1), 0, stop)
    else:
        body.dot(*back[:2], 7, INK)
    flap = swing * 5 + sin(2.6 * t) * 1.2
    if outfit == "modern":
        body.poly([at(-15, -122), at(16, -122), at(20, -68), at(-19, -68)], color, INK)
        body.poly([at(-9, -122), at(0, -106), at(10, -122)], WHITE, INK, 2)
        body.line([at(1, -104), at(1, -70)], 2.2)
        body.box(*at(11, -84), 9, 8, 2, color, INK, 2)
    else:
        body.poly([at(-13, -123), at(17, -120), at(23 + flap, -62), at(11 + flap, -67), at(flap * 0.7, -56),
                   at(-7 + flap * 0.5, -66), at(-20 + flap * 0.4, -59)], "#ecbd70" if friend else "#ed9960", INK)
        for x, y in [(-7, -95), (9, -80), (7, -106), (-8, -76)]:
            body.dot(*at(x, y), 2.4, INK, 4)
        body.line([at(-16, -86), at(19, -84)], 3.4, "#8a4a2c")
    # A scarf in the same colour identifies each person across eras.
    tail, blow = sin(t * 5 + n), 12 * w * (2 if gait == "run" else 1)
    body.poly([at(0, -120), at(-38 - blow, -121 + 4 * tail - blow * 0.4), at(-52 - blow, -110 + 6 * tail - blow * 0.5),
               at(-40 - blow, -113 + 5 * tail - blow * 0.4), at(-41 - blow, -104 + 5 * tail - blow * 0.4), at(-5, -114)], color, INK, 2)
    body.line([at(-11, -121), at(14, -120)], 13)
    body.line([at(-11, -121), at(14, -120)], 8, color)

    sway = sin(1.3 * t + n * 2)
    talking = action == "talk" and g > 0.5
    voice = clamp(0.62 * abs(sin(8.3 * t + n)) + 0.55 * sin(3.1 * t + 1.3 * n) ** 2 - 0.12) if talking else 0
    nod = 2.2 * sin(6.1 * t) * talking
    jolt = 2 * sin(26 * t) * (mood == "angry") * 0.5
    head = body.local(2 + lean * 1.55 + 1.6 * sway * (1 - w) + jolt - droop, -163 + droop + nod - (4 if mood == "shocked" else 0))
    if friend:
        head.dot(-29, -35, 19, INK)
        head.dot(-29, -33, 14, "#554139")
        head.line([(-35, -23), (-20, -32)], 6, TEAL)
    else:
        lick = 3 * sin(4 * t + n) - 8 * w
        head.arc((-11, -39), (-10, -52), (-25 + lick, -55), 5)
        head.arc((-10, -40), (-1, -51), (6 + lick, -49), 4)
    head.dot(0, 0, 44, WHITE, edge=INK, width=4)
    if friend:
        head.poly([(-41, 1), (-34, -24), (-20, -36), (1, -42), (21, -35), (33, -24), (7, -26), (-14, -15), (-11, -23),
                   (-28, -8)], INK)
    # Eyes wander now and then; thinkers look up and the sad look down.
    glance = ease((t + 1.7 * n) % 4.3, 2.2, 2.5) - ease((t + 1.7 * n) % 4.3, 3.3, 3.6)
    gaze = (1 - 1.3 * glance * (action in ("idle", "talk")), {"think": -1.1 * g}.get(action, 0.9 if mood == "sad" else 0))
    if action == "think":
        gaze = (0.9 * cos(0.9 * t), gaze[1])
    face(head.local(10, 3 + 0.5 * droop), t, mood, voice, gaze, (t + 0.91 * n + 0.4) % 2.87 < 0.105)
    body.line([at(12, -111), front[2:], front[:2]], 7)
    hand(body.local(*front[:2]), point, stop)
    if p.rim:
        return
    # Little cartoon accents carry the mood at thumbnail size.
    if mood == "shocked":
        for i in range(3):
            a = -1.05 + 0.36 * (i - 1)
            far = 76 + 3 * sin(13 * t + i) - 5 * abs(i - 1)
            head.line([(60 * cos(a), 60 * sin(a)), (far * cos(a), far * sin(a))], 4.5, RED)
    elif mood == "worried":
        drip = (t * 0.7 + 0.3 * n) % 1
        y = -14 + 22 * drip
        head.poly([(-47, y - 13), *((-47 + 6.5 * cos(a), y + 6 * sin(a)) for a in (i * pi / 9 - 0.3 for i in range(11)))], "#8ccbd1", INK, 2.2)
    elif mood == "sad":
        drip = (t * 0.55 + 0.4) % 1
        head.dot(29, 10 + 34 * drip, 4 * (1 - 0.4 * drip), "#8ccbd1", 6, INK, 1.8)
    elif mood == "angry":
        for side in (-1, 1):
            puff = (t * 1.4 + side * 0.25) % 1
            for r in (0, 9):
                head.dot(side * (52 + 16 * puff + r), -22 - 8 * puff - r * 0.6, (7 - r * 0.3) * (1 - 0.7 * puff), WHITE, edge=INK, width=2.4)
    if action == "think" and g > 0.4:
        for i in range(3):
            on = ease((t * 0.9) % 2, 0.25 * i, 0.25 * i + 0.2)
            head.dot(38 + 15 * i, -48 - 14 * i, (4 + 2.6 * i) * (0.6 + 0.4 * on), WHITE, edge=INK, width=2.6)
    if party:
        for i in range(10):
            u = (t * 0.55 + i * 0.37) % 1
            q = head.local(rough(i, 3) * 96, -88 + 120 * u, 1 - 0.5 * u)
            r = 6 * cos(7 * t + i)
            q.poly([(-r, -4), (r, -4), (r, 4), (-r, 4)], (RED, SUN, TEAL)[i % 3], INK, 1.6)


# ---- props. Each is drawn around its own centre.

def tree(p, t, _):
    s = 3 * sin(1.4 * t)
    p.poly([(-13, 72), (-4, 0), (-53 + s, -44), (-4, -16), (10 + s, -48), (8, -15), (53 + s, -39), (11, 0), (22, 74), (3, 69), (-20, 75)], "#905234", INK, 4)
    for x, y, r in [(-57, -53, 43), (48, -53, 50), (-8, -70, 58)]:
        x += s * (1.3 - y / 200)
        p.dot(x, y, r, "#689057", r * 0.55, INK, 4)
        p.dot(x - 6, y - 6, r * 0.77, "#99b660", r * 0.35)
    for i in range(5):
        p.arc((-52 + 26 * i + s, -66 - 9 * (i % 2)), (-47 + 26 * i + s, -71 - 9 * (i % 2)), (-41 + 26 * i + s, -66 - 9 * (i % 2)), 2.4, "#689057")


def bird(p, t, _):
    p = p.local(0, 7 * sin(2.6 * t))
    p.poly([(-12, 4), (-55, -7), (-51, 8), (-22, 18)], TEAL, INK)
    p.dot(-1, 4, 36, TEAL, 25, INK)
    p.dot(4, 14, 23, "#5aa79b", 11)
    p.dot(18, -12, 22, TEAL, edge=INK)
    p.poly([(37, -17), (59, -9), (37, -3)], SUN, INK)
    p.dot(24, -16, 7, WHITE)
    p.dot(26, -16, 4 if t % 2.3 > 0.1 else 0.8, INK)
    tip = -27 + 30 * cos(12 * t)
    p.poly([(9, 3), (-10, -8 + tip * 0.45), (-46, tip), (-42, tip * 0.6 + 8), (-20, 12)], SKY, INK)


def lion(p, t, _):
    breath = 1.5 * sin(2.2 * t)
    tip = 12 * sin(2.1 * t)
    p.arc((48, 78), (104, 78), (92 + tip, 24), 13)
    p.arc((48, 78), (104, 78), (92 + tip, 24), 7, SUN)
    p.dot(92 + tip, 18, 11, "#ae4c29", 14, INK)
    p.poly([(-44, 86), (-50, 30), (-30, -10), (32, -10), (56, 34), (58, 86)], SUN, INK, 4)
    p.dot(0, 48, 25, "#ffdf95", 33)
    for s in (-1, 1):
        p.dot(38 * s, 84, 21, SUN, 11, INK, 4)
        p.poly([(9 * s, 34), (12 * s, 86), (28 * s, 86), (27 * s, 34)], SUN)
        p.line([(28 * s, 40), (28 * s, 80)], 3.4)
        p.dot(18 * s, 86, 15, SUN, 10, INK, 4)
        for i in (-4, 4):
            p.line([(18 * s + i, 85), (18 * s + i, 91)], 2.4)
    q = p.local(0, -34 + breath, 0.86)
    for i in range(12):
        a = i * pi / 6 + 0.02 * sin(2 * t + i)
        q.dot(57 * cos(a), 57 * sin(a), 29, "#ae4c29", edge=INK)
    q.dot(0, 0, 74, "#ae4c29")
    for s in (-1, 1):
        q.dot(42 * s, -40, 18, SUN, edge=INK)
        q.dot(42 * s, -39, 9, "#ae4c29")
    q.dot(0, 0, 55, SUN, edge=INK)
    for s in (-1, 1):
        q.dot(24 * s, -5, 6, INK, 1 if t % 2.6 < 0.1 else 8)
        q.dot(24 * s + 2, -8, 1.8, "white", 0.2 if t % 2.6 < 0.1 else 1.8)
        q.line([(34 * s, -25), (17 * s, -17)], 5)
        q.dot(12 * s, 22, 17, WHITE)
        q.arc((0, 21), (9 * s, 31), (20 * s, 26), 3)
    q.poly([(-13, 10), (0, 24), (13, 10)], INK)


def flame(x, y, w, h, t, seed):
    """One lick of fire: full near the base, a swaying point at the tip."""
    tall = h * (1 + 0.09 * sin(9 * t + seed))
    left, right = [], []
    for i in range(13):
        u = i / 12
        half = w * sin(pi * (0.16 + 0.84 * u) ** 0.62) * (1 - 0.25 * u)
        mid = x + u * u * h * 0.13 * sin(5.3 * t + seed) + 0.05 * h * u * sin(7 * u - 8 * t + seed)
        left.append((mid - half, y - tall * u))
        right.append((mid + half, y - tall * u))
    return left + right[::-1]


def fire(p, t, _):
    if not p.rim:
        p.glow(0, 5, 165 + 12 * flicker(t), SUN, 0.42)
    for a, b in (((-44, 56), (36, 40)), ((44, 56), (-36, 40))):
        p.line([a, b], 19)
        p.line([a, b], 13, "#905234")
        p.dot(*a, 5, "#e0a463", 6)
    licks = [(-21, 46, 20, 74, t, 1), (22, 46, 19, 62, t, 3), (0, 48, 31, 116, t, 0)]
    for lick in licks:
        p.poly(flame(*lick), RED, INK, 8)
    for lick in licks:
        p.poly(flame(*lick), RED)
    for x, y, wide, tall, _, seed in licks:
        p.poly(flame(x * 0.85, y, wide * 0.7, tall * 0.68, t, seed), "#f58a32")
    p.poly(flame(0, 47, 14, 48, t, 4), "#ffe08a")
    if not p.rim:
        for i in range(6):
            u = (t * 0.8 + i * 0.17) % 1
            p.dot(rough(i, 5) * 34 + 8 * sin(4 * t + i), -50 - 80 * u, 3.6 * (1 - u) + 0.6, SUN)


def sun(p, t, _):
    if not p.rim:
        p.glow(0, 0, 170, "#ffe7a0", 0.5)
    for i in range(12):
        a = i * pi / 6 + t * 0.16
        r = 82 + 6 * sin(3 * t + i * 2)
        p.poly([(62 * cos(a - 0.13), 62 * sin(a - 0.13)), (r * cos(a), r * sin(a)), (62 * cos(a + 0.13), 62 * sin(a + 0.13))], SUN, INK, 3)
    p.dot(0, 0, 50, SUN, edge=INK, width=4)
    p.dot(-7, -8, 36, "#ffd06b")


def moon(p, t, _):
    if not p.rim:
        p.glow(0, 0, 150, "#fff3d4", 0.34 + 0.04 * sin(1.7 * t))
    p.dot(0, 0, 50, "#ffeebc", edge=INK, width=4)
    p.dot(7, 5, 40, "#f3d995")
    p.dot(-5, -5, 40, "#ffeebc")
    for x, y, r in ((-16, -14, 10), (17, 6, 7), (-6, 22, 6), (12, -24, 4)):
        p.dot(x, y, r, "#e2c27d", r * 0.9)
        p.dot(x + 1.4, y + 1.4, r * 0.75, "#ecd08f", r * 0.7)


def cloud(p, t, _):
    p = p.local(6 * sin(0.7 * t), 0)
    lumps = [(-47, 8, 28), (-14, -12, 38), (28, -4, 33), (58, 11, 23), (5, 14, 32)]
    for x, y, r in lumps:
        p.dot(x, y + 1.5 * sin(1.6 * t + x), r + 2, INK)
    for x, y, r in lumps:
        p.dot(x, y + 1.5 * sin(1.6 * t + x), r - 2, "#dfe9dc")
    for x, y, r in lumps:
        p.dot(x - 3, y - 5 + 1.5 * sin(1.6 * t + x), r - 7, WHITE)


def question(p, t, _):
    p = p.local(0, 4 * sin(3 * t))
    for width, color in ((31, INK), (20, SUN)):
        p.arc((-27, -36), (-27, -75), (6, -71), width, color)
        p.arc((6, -71), (47, -62), (30, -24), width, color)
        p.arc((30, -24), (5, -8), (3, 18), width, color)
        p.dot(3, 52, width * 0.56, color)


def idea(p, t, _):
    rays(p, 0, -12, t, 62, SUN, -pi / 2, 7)
    p.dot(0, -12, 45, "#ffe08a", 46, INK, 4)
    p.poly([(-21, 22), (21, 22), (16, 44), (-16, 44)], "#ffe08a", INK, 4)
    p.dot(0, -10, 37, "#ffe08a", 38)
    p.poly([(-18, 16), (18, 16), (15, 40), (-15, 40)], "#ffe08a")
    p.line([(-9, 36), (-14, -4), (-5, 4), (0, -6), (5, 4), (14, -4), (9, 36)], 3.4, RED)
    p.arc((-29, -22), (-25, -40), (-9, -46), 6, WHITE)
    for i in range(3):
        p.line([(-15 + 3 * (i == 2), 47 + 8 * i), (15 - 3 * (i == 2), 46 + 8 * i)], 9)
        p.line([(-14 + 3 * (i == 2), 47 + 8 * i), (14 - 3 * (i == 2), 46 + 8 * i)], 4, "#9ebcb4")


def alert(p, t, _):
    p = p.local(1.6 * sin(31 * t) * (t % 1.3 < 0.35), 0)
    p.poly([(-19, -72), (19, -74), (11, 20), (-10, 20)], RED, INK, 5)
    p.poly([(-12, -66), (-2, -67), (-4, 8), (-7, 8)], "#f27d5f")
    p.dot(0, 48, 14.5, RED, edge=INK, width=5)
    for side in (-1, 1):
        rays(p, 0, -28, t, 48, RED, 0 if side > 0 else pi)


ARROWS = {"left": pi, "up": -pi / 2, "down": pi / 2}


def arrow(p, t, prop):
    """Draws itself in. The words left, up or down in the text aim it; other text is a caption."""
    words = prop.text.lower().split()
    a = next((v for k, v in ARROWS.items() if k in words), 0)
    grow = ease(t, 0, 0.45)
    nudge = 5 * sin(5 * t)

    def turn(x, y):
        x += nudge
        return x * cos(a) - y * sin(a), x * sin(a) + y * cos(a)

    n = max(2, round(14 * grow))
    shaft = [turn(-74 + 112 * i / 13, 20 * sin(i * pi / 13) * -1 + 8) for i in range(n)]
    tip = turn(-74 + 112 * grow + 32, 8)
    head = [tip, turn(-74 + 112 * grow - 12, -24), turn(-74 + 112 * grow - 5, 8), turn(-74 + 112 * grow - 14, 38)]
    p.line(shaft, 25)
    p.poly(head, RED, INK, 7)
    p.line(shaft, 16, RED)
    p.poly(head, RED)
    if words and not set(words) <= {"left", "right", "up", "down"}:
        caption(p, prop.text, 96 if a in ARROWS.values() and abs(cos(a)) < 0.5 else 62)


def caption(p, text, y, width=190, size=19):
    text, size, w, h = fitted(text, size, width, 60)
    p.box(0, y, w + 22, h + 12, 8, WHITE, INK, 3)
    p.text(0, y, text, size)


def map_card(p, t, prop):
    """A little chart: sea card, wobbly coast, hills and a route that travels to its mark."""
    p.poly([(-143, -98), (149, -92), (147, 106), (-139, 104)], "#c79352")
    p.poly([(-148, -104), (144, -98), (142, 100), (-145, 98)], "#a9d0c8", INK, 5)
    for i in range(11):
        x, y = -128 + (i * 53 + 5 * t) % 250, -86 + (i * 37) % 172
        p.arc((x, y), (x + 5, y - 5 - sin(2 * t + i)), (x + 10, y), 2.4, "#79aea7")

    def land(x, y, rx, ry, seed, grow=0):
        return [(x + (rx * (1 + 0.13 * sin(3 * a + seed) + 0.07 * sin(7 * a + 2 * seed)) + grow) * cos(a),
                 y + (ry * (1 + 0.15 * sin(2 * a + 2 * seed) + 0.08 * sin(5 * a + seed)) + grow) * sin(a))
                for a in (i * pi / 24 for i in range(48))]

    for shape in ((-34, -2, 84, 62, 1.3), (98, 45, 27, 30, 4.1), (92, -58, 24, 16, 2.2)):
        p.poly(land(*shape, 8), "#cfe5d8")
        p.poly(land(*shape), "#ecc277", INK, 3.6)
    p.dot(-74, -12, 17, "#99b660", 15)
    p.dot(-22, 38, 27, "#99b660", 9)
    for x, y in ((-30, 14), (10, 13), (-10, 8)):
        p.poly([(x - 13, y + 11), (x, y - 13), (x + 13, y + 11)], "#c98f5a", INK, 2.6)
    go = ease(t, 0.35, 0.35 + prop.span)
    route = [((1 - u) ** 2 * -84 + 2 * u * (1 - u) * 12 + u * u * 99, (1 - u) ** 2 * 34 + 2 * u * (1 - u) * -72 + u * u * 40)
             for u in (i / 15 for i in range(16))]
    for i, (x, y) in enumerate(route[:round(1 + 15 * go)]):
        p.dot(x, y, 4, RED)
    p.dot(*route[0], 7.5, WHITE, edge=RED, width=5)
    if go < 1:
        u = 15 * go
        i = min(14, int(u))
        x, y = (mix(a, b, u - i) for a, b in zip(route[i], route[i + 1]))
        p.dot(x, y, 8, RED, edge=INK, width=3)
    else:
        q = p.local(*route[-1], punch(t - 0.35 - prop.span) * 1.0)
        for s in (-1, 1):
            q.line([(-9, -9 * s), (9, 9 * s)], 11)
        for s in (-1, 1):
            q.line([(-9, -9 * s), (9, 9 * s)], 6, RED)
    if prop.text:
        caption(p, prop.text, 118)


def number(v):
    for cutoff, unit in ((1e9, "B"), (1e6, "M"), (1e4, "K")):
        if abs(v) >= cutoff:
            return f"{v / {'B': 1e9, 'M': 1e6, 'K': 1e3}[unit]:.3g}{unit}"
    return f"{v:,.4g}" if abs(v) < 1000 else f"{v:,.0f}"


def bars(p, t, prop):
    p.poly([(-146, -106), (154, -102), (152, 114), (-143, 112)], "#c79352")
    p.poly([(-152, -112), (148, -108), (146, 108), (-149, 106)], WHITE, INK, 5)
    values = prop.values
    names = [s.strip() for s in prop.text.split(",")] if prop.text else []
    top, low = max(0, *values), min(0, *values) if values else 0
    span = (top - low) or 1
    tall, base = (132, 72) if names else (150, 92)
    if low < 0:
        tall, base = tall - 24, base - 22
    zero = base + (low / span) * tall
    for i in (1, 2, 3):
        p.line([(-134, base - tall * i / 3), (132, base - tall * i / 3)], 1.6, "#e9d6ae")
    slot = 262 / max(1, len(values))
    for i, v in enumerate(values):
        x = -132 + slot * (i + 0.5)
        up = ease(t, 0.12 + 0.13 * i, 0.62 + 0.13 * i)
        size = (v / span) * tall * up * (1 + 0.06 * sin(9 * t) * (1 - ease(t, 0.7 + 0.13 * i, 1.3 + 0.13 * i)))
        half = min(28, slot * 0.36)
        color = (TEAL, SUN, RED, "#7ba58c")[i % 4]
        if abs(size) > 1:
            p.poly([(x - half, zero), (x - half, zero - size), (x + half, zero - size), (x + half, zero)], color, INK, 3.6)
        if up > 0.6:
            label = number(v)
            fit = fitted(label, 17, slot * 0.98, 20)
            p.text(x, zero - size + (-13 if v >= 0 else 13), label, fit[1])
        if i < len(names) and names[i]:
            text, height, _, _ = fitted(names[i], 14, slot * 0.92, 30)
            p.text(x, 90, text, height)
    p.line([(-136, zero), (134, zero)], 5)


def sheet(p, color=WHITE):
    p.poly([(-146, -106), (154, -102), (152, 114), (-143, 112)], "#c79352")
    p.poly([(-152, -112), (148, -108), (146, 108), (-149, 106)], color, INK, 5)


def names_of(prop):
    return [s.strip() for s in prop.text.split(",") if s.strip()]


def along(points, u):
    """The first part of a path, u from 0 to 1, with an exact end point. Every leg takes the same time."""
    u = clamp(u) * (len(points) - 1)
    i = min(len(points) - 2, int(u))
    return [*points[:i + 1], tuple(mix(a, b, u - i) for a, b in zip(points[i], points[i + 1]))]


def linechart(p, t, prop):
    """A line that draws itself from left to right. The numbers appear as it reaches them."""
    sheet(p)
    values = prop.values
    names = [s.strip() for s in prop.text.split(",")] if prop.text else []
    low, high = min(values), max(values)
    top, base = -66, 48 if names else 66
    left, right = -106, 118
    for i in range(4):
        y = mix(base, top, i / 3)
        p.line([(left - 26, y), (right + 14, y)], 1.6, "#e9d6ae")
    p.line([(left - 26, -96), (left - 26, base + 26), (right + 18, base + 26)], 5)
    points = [(mix(left, right, i / max(1, len(values) - 1)), mix(base, top, (v - low) / (high - low) if high > low else 0.5))
              for i, v in enumerate(values)]
    go = ease(t, 0.15, 0.15 + prop.span)
    path = along(points, go)
    p.poly([*path, (path[-1][0], base + 24), (left, base + 24)], "#f6dcb4")
    p.line(path, 12)
    p.line(path, 6, RED)
    slot = (right - left) / max(1, len(values) - 1)
    for i, (x, y) in enumerate(points):
        there = ease(go * (len(points) - 1), i - 0.06, i) if i else ease(t, 0.05, 0.2)
        if there < 0.05:
            continue
        p.dot(x, y, 7.5 * there, SUN, edge=INK, width=3.4)
        text = number(values[i])
        # In a valley the number goes below, clear of the line.
        valley = 0 < i < len(values) - 1 and values[i - 1] > values[i] < values[i + 1]
        p.text(clamp(x, -118, 118), y + (17 if valley else -20), text, fitted(text, 17, slot * 0.98, 20)[1])
        if i < len(names) and names[i]:
            text, size, _, _ = fitted(names[i], 14, slot * 0.95, 28)
            p.text(clamp(x, -120, 120), 91, text, size)


def timeline(p, t, prop):
    """Moments in order on one line. Names sit above and below in turn, so long ones have room."""
    sheet(p)
    names, values = names_of(prop), prop.values
    count = max(len(names), len(values), 2)
    left, right = (-92, 92) if count < 5 else (-106, 106)
    go = ease(t, 0.1, 0.1 + prop.span)
    end = mix(left - 26, right + 22, go)
    p.line([(left - 26, 0), (end, 0)], 7)
    if go > 0.97:
        p.line([(right + 10, -10), (right + 23, 0), (right + 10, 10)], 6)
    slot = (right - left) / (count - 1)
    for i in range(count):
        x = left + slot * i
        on = punch((end - x) / 60) if end > x else 0
        if on < 0.05:
            continue
        up = -1 if i % 2 == 0 else 1
        p.line([(x, 0), (x, up * 26 * on)], 4)
        p.dot(x, 0, 8.5 * on, (RED, TEAL, SUN)[i % 3], edge=INK, width=3.6)
        q = p.local(x, up * 30, min(1, on))
        room = min(2 * slot - 8 if count > 2 else slot, 2 * (138 - abs(x)), 130)
        y = 0
        if i < len(values):
            # Years are written without separators.
            text = f"{values[i]:.0f}" if float(values[i]).is_integer() and abs(values[i]) < 1e4 else number(values[i])
            q.text(0, up * 11, text, fitted(text, 21, room, 26)[1], RED)
            y = 23
        if i < len(names):
            text, size, _, h = fitted(names[i], 16, room, 44)
            q.text(0, up * (y + h / 2), text, size)


def route(p, t, prop):
    """A journey through named places. The marker travels and each name appears on arrival."""
    p.poly([(-146, -106), (154, -102), (152, 114), (-143, 112)], "#c79352")
    p.poly([(-152, -112), (148, -108), (146, 108), (-149, 106)], "#a9d0c8", INK, 5)
    for i in range(9):
        x, y = -134 + (i * 59 + 4 * t) % 256, -94 + (i * 43) % 186
        p.arc((x, y), (x + 5, y - 5 - sin(2 * t + i)), (x + 10, y), 2.4, "#79aea7")
    # One wide country under every stop.
    for grow, color, edge in ((8, "#cfe5d8", None), (0, "#ecc277", INK)):
        p.poly([((124 + grow + 7 * sin(3 * a + 1) + 4 * sin(7 * a)) * cos(a), (80 + grow + 8 * sin(2 * a + 2) + 4 * sin(5 * a)) * sin(a))
                for a in (i * pi / 32 for i in range(64))], color, edge, 3.6)
    p.dot(-52, 40, 26, "#99b660", 11)
    p.dot(46, -46, 22, "#99b660", 9)
    names = names_of(prop)[:6]
    count = max(2, len(names))
    stops = [(mix(-88, 88, i / (count - 1)), (30, -26, 24, -30, 28, -22)[i]) for i in range(count)]
    path = []
    for i, (a, b) in enumerate(zip(stops, stops[1:])):
        bend = -20 if i % 2 == 0 else 20
        path += [(mix(a[0], b[0], u), mix(a[1], b[1], u) + bend * 4 * u * (1 - u) * 0.5) for u in (j / 12 for j in range(12))]
    path.append(stops[-1])
    go = ease(t, 0.3, 0.3 + prop.span)
    done = along(path, go)
    for i, (x, y) in enumerate(path[:len(done) - 1]):
        if i % 2 == 0:
            p.dot(x, y, 3.8, RED)
    slot = 176 / (count - 1)
    for i, (x, y) in enumerate(stops):
        p.dot(x, y, 7, WHITE, edge=RED if go * (count - 1) >= i - 0.02 else INK, width=4.6)
    for i, (x, y) in enumerate(stops[:len(names)]):
        on = ease(go * (count - 1), i - 0.12, i) if i else 1
        if on > 0.3:
            text, size, w, h = fitted(names[i], 16, min(1.7 * slot if count > 2 else 130, 2 * (140 - abs(x)), 120), 34)
            down = 1 if y > 0 else -1
            q = p.local(x, y + down * (20 + h / 2), on)
            q.box(0, 0, w + 14, h + 7, 6, WHITE, INK, 2.6)
            q.text(0, 0, text, size)
    # A map pin whose tip marks the place.
    x, y = done[-1]
    q = p.local(x, y - 5 * abs(sin(7 * t)) * (0 < go < 1))
    q.poly([(0, 0), (-10, -17), (-11.5, -27), (-6, -36), (0, -38), (6, -36), (11.5, -27), (10, -17)], RED, INK, 3.4)
    q.dot(0, -26, 4.6, WHITE)


def versus(p, t, prop):
    """Two sides. With two numbers they become columns that show the difference."""
    names, values = (names_of(prop) + ["", ""])[:2], prop.values[:2]
    sheet(p)
    for i, color, tint in ((0, TEAL, "#d3e5d9"), (1, RED, "#f8d9c4")):
        side = 2 * i - 1
        come = 1 - ease(t, 0.12 * i, 0.4 + 0.12 * i)
        if come > 0.98:
            continue
        # Each half slides out from the middle of the sheet.
        inner, outer = side * 3, side * mix(142, 3, come)
        p.poly([(inner, -102), (outer, -102), (outer, 100), (inner, 100)], tint)
        x = side * 74
        if come > 0.2:
            continue
        text, size, _, _ = fitted(names[i], 23, 96, 60)
        if len(values) == 2:
            top = max(abs(v) for v in values) or 1
            up = ease(t, 0.5, 0.5 + min(1.4, prop.span))
            tall = 104 * abs(values[i]) / top * up
            if tall > 1:
                p.poly([(x - 30, 54), (x - 30, 54 - tall), (x + 30, 54 - tall), (x + 30, 54)], color, INK, 4)
            shown = count_text(values[i] * up, values[i])
            p.text(x, 54 - tall - 15, shown, fitted(shown, 23, 124, 28)[1])
            p.line([(x - 48, 54), (x + 48, 54)], 5)
            text, size, _, _ = fitted(names[i], 19, 126, 36)
            p.text(x, 78, text, size)
        else:
            p.text(x, -4, text, size)
            p.line([(x - 42, 34), (x - 42 + 84 * ease(t, 0.5, 0.9), 33)], 6, color)
    p.line([(0, -104), (0, 102)], 4)
    on = punch(t - 0.3)
    if on > 0.05:
        q = p.local(0, -78 if len(values) == 2 else -4, on)
        q.dot(0, 0, 21, SUN, edge=INK, width=4)
        q.text(0, 0, "VS", 18)


def count_text(now, goal):
    """A running number written the way its final value is written, so the digits do not jump about."""
    if abs(goal) >= 1e9:
        return number(now)
    places = 0 if float(goal).is_integer() else min(2, len(f"{goal:.6g}".partition(".")[2]))
    return f"{now:,.{places}f}"


def counter(p, t, prop):
    """Counts up, or from the first value to the second."""
    first, last = (prop.values[0], prop.values[1]) if len(prop.values) > 1 else (0, prop.values[0])
    p.poly([(-126, -56), (134, -52), (132, 68), (-123, 66)], "#c79352")
    p.poly([(-132, -62), (128, -58), (126, 62), (-129, 60)], SUN, INK, 5)
    go = ease(t, 0.1, 0.1 + prop.span)
    text = count_text(mix(first, last, go), last)
    widest = max((count_text(first, last), count_text(last, last)), key=len)
    size = fitted(widest, 62, 234, 80)[1]
    done = t - 0.1 - prop.span
    q = p.local(-2, -12 if prop.text else 0, 1 + (0.08 * sin(14 * done) * (1 - ease(done, 0, 0.5)) if done > 0 else 0))
    q.text(0, 0, text, size)
    if prop.text:
        words, size, _, _ = fitted(prop.text, 20, 232, 26)
        p.text(-2, 39, words, size)


def bubble(p, t, prop):
    text, size, w, h = fitted(prop.text, 27, prop.room, 150)
    rx, ry = w / 2 + 27, h / 2 + 20
    tx, ty = prop.aim
    d = max(1, hypot(tx, ty))
    reach = min(d, max(rx * abs(tx) / d, ry * abs(ty) / d) + 44)
    tip = (tx / d * reach, ty / d * reach)
    # The tail leaves the edge that faces the speaker.
    if abs(ty) * rx > abs(tx) * ry * 0.7:
        x = clamp(tip[0] * 0.5, -rx + 34, rx - 34)
        root = [(x - 14, ry * 0.8 * (1 if ty > 0 else -1)), (x + 14, ry * 0.8 * (1 if ty > 0 else -1))]
    else:
        root = [(rx * 0.85 * (1 if tx > 0 else -1), -12), (rx * 0.85 * (1 if tx > 0 else -1), 12)]
    p.box(5, 7, 2 * rx, 2 * ry, 26, "#c79352")
    p.poly([root[0], tip, root[1]], WHITE, INK, 9)
    p.box(0, 0, 2 * rx + 4, 2 * ry + 4, 27, WHITE, INK, 4.5)
    p.poly([root[0], tip, root[1]], WHITE)
    p.text(0, 0, text, size)


def label(p, t, prop):
    text, size, w, h = fitted(prop.text, 32, prop.room, 130)
    x, y = w / 2 + 24, h / 2 + 14
    p.poly([(-x + 6, -y + 9), (x + 6, -y + 5), (x + 4, y + 8), (-x + 8, y + 9)], "#c79352")
    p.poly([(-x, -y + 2), (x, -y - 2), (x - 2, y), (-x + 3, y + 2)], SUN, INK, 4.5)
    p.text(0, 0, text, size)


# drawing, half width, half height above and below the centre
PROPS = {"tree": (tree, 105, 106, 74), "bird": (bird, 60, 40, 40), "lion": (lion, 105, 112, 96), "fire": (fire, 56, 74, 60),
         "sun": (sun, 88, 88, 88), "moon": (moon, 54, 54, 54), "cloud": (cloud, 84, 52, 50), "question": (question, 48, 88, 64),
         "idea": (idea, 100, 130, 70), "alert": (alert, 100, 80, 66), "arrow": (arrow, 82, 60, 60), "bubble": (bubble, 0, 0, 0),
         "label": (label, 0, 0, 0), "map": (map_card, 154, 108, 112), "bars": (bars, 156, 115, 116),
         "linechart": (linechart, 156, 115, 116), "timeline": (timeline, 156, 115, 116), "route": (route, 156, 115, 116),
         "versus": (versus, 156, 115, 116), "counter": (counter, 136, 65, 70)}
GROUNDED = {"tree", "lion", "fire"}
CARDS = {"map", "bars", "linechart", "timeline", "route", "versus", "counter"}
# What a diagram cannot do without: names in the text, separated by commas, and numbers.
NEEDS = {"bars": (0, 1, "The bar chart on this stage needs at least one value."),
         "linechart": (0, 2, "The line chart on this stage needs at least two values."),
         "timeline": (2, 2, "The timeline on this stage needs at least two moments. Write their names with commas between them, or give years."),
         "route": (2, 0, "The route on this stage needs at least two places. Write their names with commas between them."),
         "versus": (2, 0, "The comparison on this stage needs two names with a comma between them."),
         "counter": (0, 1, "The counter on this stage needs a value to count to.")}
FAR = ["sun", "moon", "cloud"]


# ---- places. `d` is the camera drift in units: far layers take most of it, the actors' plane none.

@lru_cache(maxsize=4)
def sky(size, stops):
    """Vertical gradient; stops are ((position, colour), ...)."""
    strip = Image.new("RGB", (1, 256))
    colors = [(at, tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))) for at, c in stops]
    for y in range(256):
        u = y / 255
        i = next((i for i in range(len(colors) - 1) if u <= colors[i + 1][0]), len(colors) - 2)
        (a, ca), (b, cb) = colors[i], colors[i + 1]
        strip.putpixel((0, y), tuple(round(mix(m, n, clamp((u - a) / (b - a)))) for m, n in zip(ca, cb)))
    return strip.resize(size, Image.Resampling.BILINEAR)


def ridge(p, w, h, y, amp, length, seed, shift, color, edge=None):
    top = [(x, y - amp * (sin((x + shift) / length + seed) + 0.5 * sin((x + shift) / length * 2.3 + 2 * seed)))
           for x in range(-30, w + 45, 15)]
    p.poly([(-30, h + 9), *top, (w + 40, h + 9)], color)
    if edge:
        p.line(top, 3, edge)


def tufts(p, w, y0, y1, t, colors, count, seed, tall=24.0, shift=0.0):
    """Swaying grass, each clump a fan of tapered blades."""
    for i in range(count):
        v = (i + 0.5) / count
        y = mix(y0, y1, v)
        s = 0.45 + 0.75 * v
        x = (i * 0.618 + 0.1 * rough(i, seed)) % 1 * (w + 80) - 40 + shift * s
        for j in range(4):
            lean = (j - 1.5) * 7 + 5 * sin(2.2 * t + x * 0.02 + j * 0.5)
            up = tall * s * (0.75 + 0.3 * rough(i * 5 + j, seed))
            bx = x + (j - 1.5) * 4 * s
            p.poly([(bx - 2.4 * s, y), (bx + lean * 0.35 * s, y - up * 0.6), (bx + lean * s, y - up), (bx + 2.4 * s, y)], colors[(i + j) % len(colors)])


def flock(p, x, y, t, color=INK, count=4):
    for i in range(count):
        q = p.local(x + 26 * i + 6 * sin(t + i), y + 13 * (i % 3) + 4 * sin(1.3 * t + i), 0.9 - 0.12 * (i % 3))
        f = 7 * sin(7 * t + 1.7 * i)
        q.arc((-13, -5 - f), (-5, -7), (0, 0), 3, color)
        q.arc((0, 0), (5, -7), (13, -5 - f), 3, color)


def drifting_clouds(p, w, h, t, d, color, seed=0, y=0.13):
    for i in range(3):
        s = 1.0 - 0.2 * i
        q = p.local((i * 0.41 * (w + 300) + 7 * t * s + 0.7 * d + 90 * seed) % (w + 300) - 150, h * (y + 0.085 * i), s)
        for x, yy, rx, ry in ((0, 0, 74, 13), (-22, -12, 34, 18), (18, -17, 39, 24), (48, -4, 26, 13)):
            q.dot(x, yy, rx, color, ry)


def paper(p, w, h, t, d, skip):
    side = min(w, h)
    p.dot(w * 0.5 + d, h * 0.47, side * 0.43 + 4 * sin(0.8 * t), "#fbe3b0")
    p.dot(w * 0.5 + d * 1.2, h * 0.47, side * 0.36 + 4 * sin(0.8 * t + 1), "#fcebc4")
    p.dot(w * 0.5, h * 0.99, w * 0.66, "#edcc92", h * 0.13)
    p.arc((w * 0.04, h * 0.915), (w * 0.5, h * 0.838), (w * 0.96, h * 0.915), 2.6, "#c79352")
    for i in range(13):
        x = (0.07 + 0.86 * ((i * 0.618) % 1)) * w + 6 * sin(0.6 * t + i) + d * (0.4 + 0.1 * (i % 5))
        y = (0.06 + 0.052 * i) * h + 6 * cos(0.7 * t + 2 * i)
        color = ("#e9a27d", "#8dbcae", "#f0c56d")[i % 3]
        a = 0.5 * t + i
        if i % 3 == 0:
            p.line([(x - 6 * cos(a), y - 6 * sin(a)), (x + 6 * cos(a), y + 6 * sin(a))], 3, color)
            p.line([(x + 6 * sin(a), y - 6 * cos(a)), (x - 6 * sin(a), y + 6 * cos(a))], 3, color)
        elif i % 3 == 1:
            p.ring(x, y, 5, color, 2.8)
        else:
            p.arc((x - 11, y), (x - 5, y - 9 * cos(a)), (x, y), 2.8, color)
            p.arc((x, y), (x + 5, y + 9 * cos(a)), (x + 11, y), 2.8, color)


def savanna(p, w, h, t, d, skip):
    if "sun" not in skip:
        x, y = w * 0.73 + d, h * 0.36 - 1.2 * t
        p.glow(x, y, 210, "#fff3d4", 0.75)
        p.dot(x, y, 66, "#ffdb8c")
        p.dot(x, y, 55, "#fff0c4")
    drifting_clouds(p, w, h, t, d, "#ffedc6")
    for x, y, r, k in ((0.13, 0.62, 118, 46), (0.52, 0.62, 84, 30), (0.95, 0.62, 130, 58)):
        x = x * w + 0.8 * d
        p.poly([(x - r, y * h), (x - r * 0.72, y * h - k), (x + r * 0.55, y * h - k * 1.06), (x + r, y * h)], "#eeb371")
        p.poly([(x + r * 0.2, y * h), (x + r * 0.3, y * h - k * 1.04), (x + r * 0.55, y * h - k * 1.06), (x + r, y * h)], "#e39f5f")
    ridge(p, w, h, 0.615 * h, 6, 110, 1, -0.6 * d, "#d99a4e")
    for i, (x, s) in enumerate(((0.07, 0.30), (0.33, 0.22), (0.41, 0.17), (0.62, 0.26), (0.9, 0.2))):
        acacia_far(p.local(x * w + 0.55 * d, 0.61 * h, s), t + i)
    ridge(p, w, h, 0.655 * h, 7, 150, 2.4, -0.4 * d, "#e8b352")
    ridge(p, w, h, 0.74 * h, 9, 210, 0.4, -0.25 * d, "#f0c263")
    ridge(p, w, h, 0.87 * h, 8, 260, 3.1, -0.1 * d, "#e5ad4b")
    p.glow(0.86 * w + 0.35 * d, 0.7 * h, 95, "#8f5328", 0.5, 10)
    tufts(p, w, 0.665 * h, 0.8 * h, t, ("#c98a35", "#d99d41", "#b97a33"), 30, 1, 20, 0.3 * d)
    tree(p.local(0.86 * w + 0.35 * d, 0.7 * h - 72 * 1.35, 1.35), t, None)
    tufts(p.local(0.86 * w - 40 + 0.35 * d, 0), 0, 0.703 * h, 0.71 * h, t, ("#c98a35", "#b97a33"), 5, 3, 17)
    flock(p, 0.18 * w + 9 * t + 0.6 * d, 0.2 * h, t, "#7a4a35")


def acacia_far(p, t):
    p.poly([(-7, 0), (-3, -70), (-50, -118), (4, -84), (44, -118), (8, -66), (10, 0)], "#a05c38")
    for x, y, r in ((-46, -122, 52), (44, -124, 56), (0, -140, 58)):
        p.dot(x + 3 * sin(1.3 * t), y, r, "#8d9a4c", r * 0.42)


def savanna_front(p, w, h, t, d):
    tufts(p, w, h * 1.0, h * 1.06, t, ("#a9672c", "#c98433", "#8f5328"), 26, 7, 46, -0.7 * d)


def building(p, x, base, wide, tall, color, trim, t, n, edge):
    p.poly([(x, base), (x, base - tall), (x + wide, base - tall), (x + wide, base)], color, edge, 3.4)
    cols, rows = max(2, int(wide / 30)), max(2, int((tall - 26) / 40))
    for a in range(cols):
        for b in range(rows):
            u = x + (a + 0.5) * wide / cols
            v = base - tall + 24 + 40 * b
            lit = rough(n * 31 + a * 7 + b, floor(t / 1.7 + rough(a, b + n))) > 0.72
            p.poly([(u - 8, v - 11), (u + 8, v - 11), (u + 8, v + 11), (u - 8, v + 11)], "#ffe08a" if lit else trim, edge, 2.2)
            if edge:
                p.line([(u - 8, v), (u + 8, v)], 1.6)


def car(p, t, color):
    p.dot(0, 3, 74, "#474d5c", 7)
    p.poly([(-70, -10), (-70, -30), (-46, -35), (-30, -58), (24, -58), (42, -35), (68, -30), (71, -10)], color, INK, 4)
    p.poly([(-37, -35), (-25, -52), (-4, -52), (-4, -35)], SKY, INK, 3)
    p.poly([(4, -35), (4, -52), (20, -52), (32, -35)], SKY, INK, 3)
    p.dot(68, -23, 5, "#ffe08a", 5, INK, 2)
    for x in (-40, 40):
        p.dot(x, -8, 14, INK)
        p.dot(x, -8, 6.5, WHITE)
        a = t * 14
        p.line([(x - 5 * cos(a), -8 - 5 * sin(a)), (x + 5 * cos(a), -8 + 5 * sin(a))], 2)


def city(p, w, h, t, d, skip):
    if "sun" not in skip:
        p.glow(0.76 * w + d, 0.2 * h, 150, "#fff3d4", 0.7)
        p.dot(0.76 * w + d, 0.2 * h, 42, "#ffd676")
    drifting_clouds(p, w, h, t, d, "#eef4e6", 1, 0.1)
    base, high = 0.62 * h, h / 540
    for i in range(int(w / 74) + 3):
        building(p, i * 74 - 80 + 0.7 * d, base, 66, (150 + 78 * rough(i, 2)) * high ** 1.15, "#a3c0b6", "#c4dbcf", t, i, None)
    tones = (("#dc9a6c", "#f6dfb0"), ("#ecc277", "#7fb0ab"), ("#8db5a6", "#e4eed8"), ("#c9755a", "#f6dfb0"), ("#f0d9a6", "#7fb0ab"))
    for i in range(int(w / 132) + 3):
        building(p, i * 132 - 130 + 0.4 * d, base, 116 + 12 * rough(i, 4), (128 + 48 * rough(i, 9)) * high ** 0.9, *tones[i % 5], t, i + 40, INK)
    p.poly([(-20, base), (w + 20, base), (w + 20, 0.65 * h), (-20, 0.65 * h)], "#d9b98a", INK, 3)
    p.poly([(-20, 0.65 * h), (w + 20, 0.65 * h), (w + 20, 0.765 * h), (-20, 0.765 * h)], "#5d6675", INK, 3)
    for i in range(int(w / 84) + 3):
        x = i * 84 - 60 + 0.25 * d
        p.poly([(x, 0.703 * h), (x + 42, 0.703 * h), (x + 39, 0.711 * h), (x - 3, 0.711 * h)], "#f1e4bd")
    span = w + 320
    car(p.local((t * 118 + 0.55 * w) % span - 160, 0.697 * h, 0.72, 1), t, SUN)
    car(p.local(w + 160 - (t * 96 + 0.2 * w) % span, 0.753 * h, 0.9, -1), t, "#5aa79b")
    p.poly([(-20, 0.765 * h), (w + 20, 0.765 * h), (w + 20, h + 9), (-20, h + 9)], "#efd09a", INK, 3)
    p.poly([(-20, 0.768 * h), (w + 20, 0.768 * h), (w + 20, 0.785 * h), (-20, 0.785 * h)], "#fae6bd")
    p.line([(-20, 0.787 * h), (w + 20, 0.787 * h)], 2.4, "#c79a62")
    for i in range(-9, 10):
        p.line([(w / 2 + i * 0.11 * w + 0.1 * d, 0.79 * h), (w / 2 + i * 0.2 * w, h + 5)], 2.4, "#d9b57d")
    p.line([(-20, 0.88 * h), (w + 20, 0.88 * h)], 2.4, "#d9b57d")


def night(p, w, h, t, d, skip):
    for i in range(70):
        x, y = (i * 0.618 % 1) * (w + 40) - 20 + 0.9 * d, abs(rough(i, 3)) * 0.56 * h
        r = 1.1 + 0.9 * abs(rough(i, 5)) + 0.9 * (sin(2.6 * t + 2.1 * i) > 0.6)
        if i % 9 == 0:
            r = 3.6 + 1.6 * sin(3 * t + i)
            p.poly([(x, y - 2 * r), (x + r * 0.45, y - r * 0.45), (x + 2 * r, y), (x + r * 0.45, y + r * 0.45), (x, y + 2 * r),
                    (x - r * 0.45, y + r * 0.45), (x - 2 * r, y), (x - r * 0.45, y - r * 0.45)], "#fff3d4")
        else:
            p.dot(x, y, r, "#e8eed8")
    if "moon" not in skip:
        moon(p.local(0.76 * w + 0.9 * d, 0.21 * h, 0.95), t, None)
    s = (t + 3.2) % 5
    if s < 0.7:
        x, y = 0.2 * w + 330 * s, 0.09 * h + 105 * s
        p.line([(x - 62 * (1 - s), y - 20 * (1 - s)), (x, y)], 3, "#fff3d4")
    drifting_clouds(p, w, h, t, d, "#4d6c90", 2, 0.3)
    ridge(p, w, h, 0.57 * h, 20, 120, 0.7, -0.7 * d, "#466689")
    ridge(p, w, h, 0.62 * h, 13, 90, 2.0, -0.5 * d, "#3d5a7b")
    for i in range(int(w / 58) + 2):
        q = p.local(i * 58 - 20 + 18 * rough(i, 8) + 0.45 * d, 0.655 * h, 0.55 + 0.17 * rough(i, 6))
        pine(q, t + i, "#2f4967", None)
    ridge(p, w, h, 0.655 * h, 5, 130, 1.1, -0.35 * d, "#5b7f93")
    ridge(p, w, h, 0.76 * h, 8, 190, 4.0, -0.2 * d, "#6e94a0")
    ridge(p, w, h, 0.89 * h, 7, 240, 2.6, -0.1 * d, "#5f8595")
    tufts(p, w, 0.68 * h, 0.84 * h, t, ("#46697e", "#517788", "#87a9ac"), 26, 4, 17, 0.2 * d)


def night_front(p, w, h, t, d):
    tufts(p, w, h, h * 1.05, t, ("#2c435d", "#38546f", "#243850"), 24, 5, 40, -0.7 * d)
    for i in range(9):
        x = (i * 0.618 % 1) * w + 26 * sin(0.7 * t + 2 * i)
        y = (0.66 + 0.3 * abs(rough(i, 11))) * h + 15 * sin(0.9 * t + 3 * i)
        on = clamp(sin(1.8 * t + 1.9 * i) + 0.35)
        if on > 0.05:
            p.glow(x, y, 17, "#ffe08a", 0.75 * on)
            p.dot(x, y, 2.4, "#fff3b0")


def cave(p, w, h, t, d, skip):
    lit = flicker(t)
    side = min(w, h)
    for i, color in enumerate(("#85543a", "#9a6442", "#b0774c", "#c08657")):
        r = side * (0.86 - 0.16 * i) + 10 * lit
        p.dot(0.5 * w + 0.6 * d, 0.55 * h, r * (1.25 if w > h else 0.85), color, r * (0.86 if w > h else 1.15))
    for i in range(12):
        x, y = (i * 0.618 % 1) * w + 0.6 * d, (0.12 + 0.045 * i) * h
        p.arc((x - 22, y), (x - 6, y - 10 * rough(i, 1)), (x + 15, y + 5), 3, "#8a5539")
    # Paintings on the lit wall.
    q = p.local(0.27 * w + 0.6 * d, 0.31 * h, 0.95 if w > h else 0.8)
    rust = "#7c3322"
    q.poly([(-62, 10), (-54, -18), (-28, -38), (0, -30), (34, -26), (52, -8), (48, 16), (20, 14), (-26, 18), (-50, 20)], rust)
    for x, y in ((-44, 40), (-28, 38), (26, 38), (42, 40)):
        q.line([(x, 8), (x + 4, 26), (x, y)], 6, rust)
    q.arc((-56, -8), (-72, -14), (-66, -30), 5, rust)
    q.arc((48, -6), (66, 2), (62, 20), 3.6, rust)
    q = p.local(0.73 * w + 0.6 * d, 0.27 * h, 0.95 if w > h else 0.8)
    for i in range(3):
        g = q.local(-54 + 52 * i, 12 * (i % 2), 0.9)
        g.dot(0, 0, 27, "#d5a06d", 29)
        g.dot(0, 5, 9, rust, 10)
        for j in range(5):
            a = -pi / 2 + (j - 2) * 0.42
            g.line([(6 * cos(a), 5 + 6 * sin(a)), (21 * cos(a), 5 + (23 if j else 19) * sin(a))], 5, rust)
    p.dot(0.5 * w, 1.0 * h, 0.78 * w, "#6d432f", 0.265 * h)
    p.dot(0.5 * w, 1.01 * h, 0.7 * w, "#b27b50", 0.245 * h)
    p.dot(0.5 * w, 1.02 * h, 0.52 * w, "#c48f5e", 0.2 * h)
    for i in range(9):
        x, y = (0.06 + i * 0.618 % 0.9) * w, (0.83 + 0.02 * (i % 8)) * h
        p.dot(x, y, 9 + 4 * rough(i, 2), "#8a5a3f", 4)
    edge = "#3a2828"
    for s in (0, 1):
        pts = [(s * w + (1 - 2 * s) * (0.075 * w + 13 * rough(i, 20 + s) - (0.045 * w) * sin(i * pi / 9)) + 0.15 * d, i * h / 9)
               for i in range(10)]
        out = s * (w + 60) - 30
        p.poly([(out, -9), *pts, (out, h + 9)], edge)
    p.poly([(-20, -20), (w + 20, -20), (w + 20, 24), (-20, 24)], edge)
    for i in range(int(w / 52) + 2):
        x = i * 52 - 10 + 0.15 * d
        k = (44 + 34 * rough(i, 12)) * (h / 540) ** 0.6
        p.poly([(x - 30, 16), (x - 7, 16 + k * 0.6), (x, 20 + k), (x + 8, 16 + k * 0.6), (x + 30, 16)], edge)
        if i % 4 == 1:
            u = (t * 0.55 + 0.21 * i) % 1
            p.dot(x, 24 + k + (0.72 * h - k) * u * u, 3, "#a9d0c8", 5 * (1 + u))


def cave_front(p, w, h, t, d):
    for i in range(16):
        u = (0.16 * t * (1 + 0.4 * abs(rough(i, 4))) + i * 0.618) % 1
        p.dot((i * 0.381 % 1) * w + 20 * sin(1.7 * t + i), h * (1.0 - 0.85 * u), 2.7 * (1 - u) + 0.8, ("#ffba3d", "#f58a32")[i % 2])


def pine(p, t, color, cap="#fffdf4", edge=None):
    s = 2 * sin(1.2 * t)
    p.poly([(-6, 0), (-5, -30), (5, -30), (6, 0)], "#7a4b38" if cap else color, edge, 3)
    for i in range(3):
        y, r = -20 - 34 * i, 42 - 10 * i
        dx = s * (i + 1) * 0.5
        p.poly([(-r, y), (dx, y - 56), (r, y), (r * 0.4, y - 6), (0, y + 3), (-r * 0.4, y - 6)], color, edge, 3)
        if cap:
            p.poly([(-r * 0.52, y - 27), (dx, y - 56), (r * 0.52, y - 27), (r * 0.18, y - 32), (0, y - 24), (-r * 0.2, y - 32)], cap)


def snow(p, w, h, t, d, skip):
    drifting_clouds(p, w, h, t, d, "#f4f3ea", 1, 0.09)
    for i, (x, r, k) in enumerate(((0.12, 190, 0.33), (0.6, 230, 0.4), (0.93, 180, 0.3), (0.36, 170, 0.24))):
        x, y, k = x * w + 0.8 * d, 0.63 * h, k * h
        p.poly([(x - r, y), (x - r * 0.35, y - k * 0.68), (x, y - k), (x + r * 0.4, y - k * 0.6), (x + r, y)], ("#9dbac8", "#8fafc0", "#a6c1cd", "#b4ccd4")[i])
        p.poly([(x, y - k), (x + r * 0.4, y - k * 0.6), (x + r, y), (x + r * 0.2, y), (x + r * 0.08, y - k * 0.5)], ("#86a8ba", "#7a9db0", "#90b0c0", "#a1bdc8")[i])
        p.poly([(x - r * 0.24, y - k * 0.77), (x, y - k), (x + r * 0.25, y - k * 0.75), (x + r * 0.12, y - k * 0.7), (x + r * 0.03, y - k * 0.79), (x - r * 0.1, y - k * 0.68)], "#fffdf4")
    ridge(p, w, h, 0.63 * h, 8, 120, 0.6, -0.6 * d, "#d6e5e7")
    for i in range(int(w / 62) + 2):
        pine(p.local(i * 62 - 20 + 16 * rough(i, 8) + 0.5 * d, 0.66 * h, 0.6 + 0.2 * rough(i, 6)), t + i, ("#5d8f8a", "#6d9d95")[i % 2])
    ridge(p, w, h, 0.665 * h, 6, 150, 2.2, -0.35 * d, "#eef3ef")
    for x, s in ((0.05, 1.5), (0.955, 1.75)):
        p.glow(x * w + 0.25 * d, 0.75 * h, 60 * s, "#8fafc0", 0.5, 9 * s)
        pine(p.local(x * w + 0.25 * d, 0.75 * h, s), t, "#3f7772", edge=INK)
    ridge(p, w, h, 0.78 * h, 7, 230, 0.2, -0.2 * d, "#fbfaf2")
    ridge(p, w, h, 0.9 * h, 6, 200, 3.4, -0.1 * d, "#e6eeec")
    for i in range(12):
        x, y = (i * 0.618 % 1) * w, (0.8 + 0.016 * i) * h
        p.arc((x - 14, y), (x, y - 5), (x + 14, y), 2.6, "#bcd2d8")
    fall(p, w, h, t, 60, 1.6, 34, 1)


def fall(p, w, h, t, count, r, speed, seed):
    for i in range(count):
        s = 0.75 + 0.4 * abs(rough(i, seed))
        y = (i * 0.381 * h * 1.3 + speed * s * t) % (h + 20) - 10
        x = ((i * 0.618 % 1) * (w + 40) + 13 * sin(1.1 * t + i) + 9 * t * s) % (w + 40) - 20
        p.dot(x, y, (r + 1) * s, "#a9c3cd")
        p.dot(x - 0.4, y - 0.5, r * s, "#fffefa")


def snow_front(p, w, h, t, d):
    ridge(p, w, h, 0.985 * h, 7, 90, 1, 0.5 * d, "#fffefa")
    fall(p, w, h, t, 34, 3.4, 78, 2)


def boat(p, t):
    q = p.local(0, 3 * sin(1.6 * t))
    a = 3 * sin(1.6 * t + 0.8)
    q.line([(0, 0), (a, -92)], 5)
    q.poly([(a + 5, -90), (a * 0.6 + 54, -26), (5, -20)], WHITE, INK, 3.4)
    q.poly([(a - 5, -80), (a * 0.6 - 36, -26), (-4, -20)], RED, INK, 3.4)
    q.poly([(-52, -14), (56, -14), (38, 13), (-36, 13)], "#905234", INK, 4)
    q.line([(-45, -4), (48, -4)], 3, "#c98f5a")


def palm(p, t):
    s = 4 * sin(1.3 * t)
    p.poly([(-13, 0), (-4, -60), (8 + s, -128), (18 + s, -126), (12, -58), (14, 0)], "#a4683f", INK, 4)
    for i in range(5):
        y = -18 - 24 * i
        p.line([(-9 + 3.4 * i + s * i / 6, y), (11 + 1.6 * i + s * i / 6, y - 3)], 2.6)
    x, y = 12 + s, -128
    for i, (dx, rise, drop) in enumerate(((-34, -52, -14), (52, -46, -8), (-74, -38, 22), (84, -34, 26), (-58, -14, 58), (66, -10, 60))):
        dx += 3 * sin(1.6 * t + i)
        spine = [(x + dx * u, y + 2 * u * (1 - u) * rise * 1.5 + u * u * drop) for u in (j / 10 for j in range(11))]
        over = [(a, b - 11 * sin(pi * j / 10) ** 0.7) for j, (a, b) in enumerate(spine)]
        under = [(a, b + (13 if j % 2 else 5) * sin(pi * j / 10) ** 0.7) for j, (a, b) in enumerate(spine)]
        p.poly(over + under[::-1], ("#5f9a63", "#7bb06b")[i % 2], INK, 3.2)
        p.line(spine[:-1], 2, "#3f7747")
    for x, y in ((6, -120), (21, -118)):
        p.dot(x + s, y, 8, "#7a4b38", edge=INK)


def sea(p, w, h, t, d, skip):
    horizon, beach = 0.5 * h, 0.775 * h
    if "sun" not in skip:
        p.glow(0.24 * w + d, 0.27 * h, 190, "#fff6d8", 0.8)
        p.dot(0.24 * w + d, 0.27 * h, 44, "#ffd676")
    drifting_clouds(p, w, h, t, d, "#fdfaea", 1, 0.1)
    p.poly([(w * 0.62 + 0.9 * d, horizon + 2), (w * 0.7 + 0.9 * d, horizon - 30), (w * 0.78 + 0.9 * d, horizon - 21), (w * 0.86 + 0.9 * d, horizon - 45),
            (w + 40 + 0.9 * d, horizon + 2)], "#93bdb0")
    p.poly([(-20, horizon), (w + 20, horizon), (w + 20, h), (-20, h)], "#5fafaa")
    tones = ("#55a5a2", "#469895", "#5fafaa", "#3a8c8a", "#54a4a0", "#76bcb2")
    for k, color in enumerate(tones):
        v = ((k + 0.4) / 6) ** 1.35
        y, amp, length = mix(horizon, beach, v), 1.5 + 6 * v, 20 + 44 * v
        push = (12 + 22 * v) * t * (1 if k % 2 else -0.6) + 60 * k
        if k == 3:
            boat(p.local(0.63 * w + 0.5 * d + 5 * t, y + 1, 0.8), t)
        p.poly([(-30, h), *((x, y - amp * abs(sin((x + push) / length)) ** 1.4) for x in range(-30, w + 40, 10)), (w + 40, h)], color)
        for i in range(int(w / 150) + 1):
            x = (i * 171 + 47 * k + push * 0.5) % (w + 60) - 30
            p.line([(x, y + 7 + 6 * v), (x + 14 + 22 * v, y + 7 + 6 * v)], 1.6 + 1.4 * v, "#d9ece0")
    wash = 9 * sin(1.1 * t)
    for off, color in ((-13, "#d9ece0"), (-4, "#fffdf4"), (5, "#d3a768"), (13, "#f0d198")):
        rise = wash * (0.4 if off > 8 else 1)
        p.poly([(-30, h + 9), *((x, beach + off + rise + 5 * sin(x / 57 + 0.5 * t) + 3 * sin(x / 23 - 0.4 * t)) for x in range(-30, w + 40, 12)), (w + 40, h + 9)], color)
    for i in range(26):
        x, y = (i * 0.618 % 1) * w, (0.84 + 0.0062 * i) * h
        p.dot(x, y, 2 + rough(i, 1), "#d3a768", 1.4)
    p.glow(0.93 * w + 0.15 * d, 0.86 * h, 70, "#8a5a3f", 0.4, 9)
    palm(p.local(0.93 * w + 0.15 * d, 0.86 * h, 1.5), t)
    flock(p, 0.36 * w - 8 * t + 0.8 * d, 0.19 * h, t, "#4c5560", 3)


def sea_front(p, w, h, t, d):
    for x, s in ((0.06, 1), (0.8, 0.8)):
        q = p.local(x * w - 0.4 * d, 0.985 * h, s)
        q.dot(0, 0, 15, "#f3b08d", 11, INK, 3)
        for i in (-6, 0, 6):
            q.line([(i * 1.4, -7), (i * 0.4, 7)], 2)


def dusty(p, w, h, t, d):
    """Floating motes keep a still picture alive."""
    for i in range(14):
        x = ((i * 0.618 % 1) * (w + 40) + 9 * t * (0.6 + abs(rough(i, 2)))) % (w + 40) - 20
        p.glow(x, (0.1 + 0.8 * abs(rough(i, 9))) * h + 12 * sin(0.8 * t + i), 7, "#fff9e9", 0.5 + 0.3 * sin(1.4 * t + i))


# painter, foreground, where the ground starts, rim behind ink, sky
PLACES = {
    "paper": (paper, None, None, None, ((0, "#fff6dc"), (1, "#fdebc2"))),
    "savanna": (savanna, savanna_front, 0.76, None, ((0, "#f6bd6c"), (0.62, "#ffe9b8"), (1, "#ffe9b8"))),
    "city": (city, None, 0.84, None, ((0, "#a9d0cb"), (0.6, "#eaf0dc"), (1, "#eaf0dc"))),
    "night": (night, night_front, 0.76, "#b9d0d6", ((0, "#1f2d4f"), (0.35, "#2f4a72"), (0.62, "#6386a0"), (1, "#6386a0"))),
    "cave": (cave, cave_front, 0.82, "#f1cf9c", ((0, "#6d432f"), (1, "#6d432f"))),
    "snow": (snow, snow_front, 0.78, None, ((0, "#b7d3dd"), (0.6, "#f3f1e4"), (1, "#f3f1e4"))),
    "sea": (sea, sea_front, 0.86, None, ((0, "#a5d6d4"), (0.5, "#fdf0d2"), (1, "#fdf0d2"))),
    "asset": (None, dusty, None, "#fff9e9", None),
}


# ---- staging

def travel(age, span, distance):
    """Eased start and stop. Returns progress along the path and how fully the actor is striding."""
    if not distance or age <= 0:
        return 0.0, 0.0
    if age >= span:
        return 1.0, 0.0
    ramp = min(0.4, span / 3)
    if age < ramp:
        s = age * age / (2 * ramp)
    elif age > span - ramp:
        s = span - ramp - (span - age) ** 2 / (2 * ramp)
    else:
        s = age - ramp / 2
    return s / (span - ramp), clamp(min(age, span - age) / (ramp * 0.6))


def blocking(a, n, crowd, t, duration, w, h):
    """Turn normalised actor data into a pose in world units that keeps every face in frame."""
    age = t - a.at * duration
    if age < 0:
        return None
    size = a.size
    foot = a.y * h
    if h > w:
        size = min(size * (1.3, 1.3, 1.15, 1, 0.85)[crowd], w * 0.66 / 92)
        if a.y > 1:     # a close-up keeps the head where it was framed in landscape
            foot = (a.y - 163 * a.size / 540) * h + 163 * size
    foot = min(max(foot, 0.05 * h + 214 * size), 0.72 * h + 163 * size)

    def column(x, hidden):
        # Off stage means just out of sight, so nobody keeps the viewer waiting.
        if x < 0:
            return -hidden * size
        if x > 1:
            return w + hidden * size
        margin = min(52 * size, w / 2)
        return clamp(x * w, margin, w - margin)

    x0, x1 = column(a.x, 62), column(a.to_x, 90)
    distance = abs(x1 - x0) / size
    left = max(0.01, (1 - a.at) * duration)
    still = a.action not in ("walk", "run")
    room = left * (0.6 if still else 1)
    gait = "run" if a.action == "run" or distance / cycle_length("walk") / room > 2 else "walk"
    span = min(room, distance / cycle_length(gait) / (1.45 if gait == "run" else 0.85) + 0.4)
    done, stride = travel(age, span, distance)
    side = 1 if a.facing == "right" else -1
    settled = max(age - (span if distance else 0), 0)
    if distance:
        heading = 1 if x1 > x0 else -1
        side = mix(heading, side, ease(age, span - 0.05, span + 0.2)) if side != heading else side
    # An action that is already under way on the first frame gives an honest thumbnail.
    begun = a.at == 0 and not distance
    act = 0 if not still else mix(0.55, 1, ease(settled, 0, 0.35)) if begun else ease(settled, 0.05, 0.45)
    return SimpleNamespace(a=a, n=n, x=mix(x0, x1, done), foot=foot, size=size, side=side if abs(side) > 0.12 else 0.12, act=act,
                           gait=gait, cycle=distance * done / cycle_length(gait), stride=stride,
                           pop=punch(age) if a.at > 0 and 0 <= a.x <= 1 else 1)


def placed(prop, w, h, ground, cast):
    """Where a prop sits, kept inside the frame and off thin air."""
    x, y, s = prop.x * w, prop.y * h, prop.size
    _, half, up, down = PROPS[prop.kind]
    room = 0
    aim = (0, 60)
    if prop.kind in ("bubble", "label"):
        room = min(250 if prop.kind == "bubble" else 330, (w * 0.86) / s - 54)
        _, _, tw, th = fitted(prop.text, 27 if prop.kind == "bubble" else 32, room, 150 if prop.kind == "bubble" else 130)
        half, up = tw / 2 + 30, th / 2 + 24
        down = up
    s = min(s, w * 0.94 / (2 * half), h * 0.9 / (up + down))
    if ground and prop.kind in GROUNDED:
        y = max(y, ground * h - down * s)
    x = clamp(x, half * s + 0.02 * w, w - half * s - 0.02 * w)
    y = clamp(y, up * s + 0.03 * h, h * 0.97 - down * s)
    if cast and prop.kind == "bubble":
        near = min(cast, key=lambda c: (c.a.action != "talk", hypot(c.x - x, c.foot - 163 * c.size - y)))
        dx, dy = near.x - x, near.foot - 163 * near.size - y
        reach = max(0, 1 - 58 * near.size / max(1, hypot(dx, dy)))     # stop short of the face
        aim = (dx * reach / s, dy * reach / s)
    return x, y, s, aim, room


@lru_cache(maxsize=4)
def grain(size):
    """Paper tooth and a soft vignette, multiplied over the finished drawing."""
    import random
    w, h = size
    noise = Image.frombytes("L", (512, 512), random.Random(7).randbytes(512 * 512)).filter(ImageFilter.GaussianBlur(0.8))
    tile = Image.new("L", size)
    for x in range(0, w, 512):
        for y in range(0, h, 512):
            tile.paste(noise, (x, y))
    tile = tile.point(lambda v: 247 + round((clamp(v, 60, 196) - 60) / 17))
    shade = Image.radial_gradient("L").resize((round(w * 1.1), round(h * 1.1))).crop(
        (round(w * 0.05), round(h * 0.05), round(w * 0.05) + w, round(h * 0.05) + h)).point(lambda v: 255 - round(max(0, v - 120) * 0.2))
    return Image.merge("RGB", [ImageChops.multiply(tile, shade)] * 3)


def frame(stage, t, duration, size=(1920, 1080), background=None):
    """Draw one moment. `background` is a Pillow image and is only needed for the asset backdrop."""
    width, height = size
    unit = min(size) / 540 * SCALE
    canvas_size = (width * SCALE, height * SCALE)
    w, h = round(canvas_size[0] / unit), round(canvas_size[1] / unit)
    duration = max(0.1, duration)
    u = clamp(t / duration)
    paint, front, ground, rim, stops = PLACES[stage.backdrop]
    # The camera leans the way the story moves, then pushes in a touch.
    heading = sum(a.to_x - a.x for a in stage.actors) or 1
    drift = (0.5 - u) * min(30, 9 * duration) * (1 if heading > 0 else -1)
    if paint:
        image = sky(canvas_size, stops).copy()
        p = Pen(image, size=unit)
        paint(p, w, h, t, drift, {prop.kind for prop in stage.props})
    else:
        if background is None:
            raise ValueError("The asset backdrop needs a background image")
        # Slow float crop, so the picture glides instead of stepping pixel by pixel.
        fit = max(width / background.width, height / background.height)
        zoom = 1.05 + 0.05 * u
        bw, bh = width / fit / zoom, height / fit / zoom
        x = (background.width - bw) * (0.5 - drift / 120)
        y = (background.height - bh) * 0.5
        image = background.convert("RGB").resize(canvas_size, Image.Resampling.BICUBIC, (x, y, x + bw, y + bh))
        p = Pen(image, size=unit)
    p.boil = 1 + int(t * 8) % 4
    lifted = p.local(0, 0)
    lifted.rim = (rim, 2.6 * unit) if rim else None

    def twice(draw):
        if rim:
            draw(lifted)
        draw(p)

    cast = [c for i, a in enumerate(stage.actors) if (c := blocking(a, i, len(stage.actors), t, duration, w, h))]

    def show(prop):
        age = t - prop.at * duration
        if age < 0:
            return
        x, y, s, aim, room = placed(prop, w, h, ground, cast)
        spec = SimpleNamespace(text=prop.text, values=prop.values, aim=aim, room=room,
                               span=clamp((1 - prop.at) * duration * 0.55, 0.4, 2.6))
        pop = punch(age) if prop.at > 0 else 1
        if pop < 0.04:
            return
        if prop.kind in GROUNDED and ground:
            down = PROPS[prop.kind][3]
            p.glow(x, y + (down - 4) * s, 74 * s, INK, 0.42, 12 * s)
            y += down * s * (1 - pop)
        bob = 3 * sin(1.7 * t + x) if prop.kind in CARDS | {"bubble", "label"} else 0
        # Diagrams and arrows draw themselves in; the other props only need a running clock.
        clock = age if prop.kind in CARDS | {"arrow"} else t
        twice(lambda pen: PROPS[prop.kind][0](pen.local(x, y + bob, s * pop), clock, spec))

    def play(c):
        if c.pop < 0.04:
            return
        p.glow(c.x, c.foot, 62 * c.size, INK, 0.5, 9.5 * c.size)
        twice(lambda pen: actor(pen.local(c.x, c.foot, c.size * c.pop, c.side), t, c.a.rig, c.a.action, c.a.mood, c.a.outfit,
                                gait=c.gait, cycle=c.cycle, w=c.stride, g=c.act, n=c.n))

    def foreground():
        if front and all(c.size < 2.6 for c in cast):
            front(p.local(0, 0), w, h, t, drift)

    for kind in FAR:
        for prop in stage.props:
            if prop.kind == kind:
                show(prop)
    cards = [prop for prop in stage.props if prop.kind in CARDS]
    if cards:       # grass and snow stay off the chart
        foreground()
    for prop in cards:
        show(prop)
    # Whatever stands lower in the frame is nearer.
    standing = [(c.foot, play, c) for c in cast]
    for prop in stage.props:
        if prop.kind in GROUNDED:
            _, y, s, _, _ = placed(prop, w, h, ground, cast)
            standing.append((y + PROPS[prop.kind][3] * s, show, prop))
    for _, draw, thing in sorted(standing, key=lambda item: item[0]):
        draw(thing)
    if not cards:
        foreground()
    for prop in stage.props:
        if prop.kind not in GROUNDED | CARDS and prop.kind not in FAR:
            show(prop)
    zoom = 1.012 + 0.03 * u
    bw, bh = canvas_size[0] / zoom, canvas_size[1] / zoom
    x, y = (canvas_size[0] - bw) * (0.5 + 0.3 * sin(0.4 * t)), (canvas_size[1] - bh) * (0.5 + 0.25 * cos(0.5 * t))
    image = image.resize(size, Image.Resampling.HAMMING, (x, y, x + bw, y + bh))
    return ImageChops.multiply(image, grain(size))


def portrait(rig, path):
    """Reference sheet: the whole figure, friendly, on plain paper."""
    if rig not in ("scout", "friend"):
        raise ValueError("Only the drawn rigs, scout and friend, have a built-in reference sheet")
    image = Image.new("RGB", (1024 * SCALE, 1024 * SCALE), PAPER)
    p = Pen(image, size=1024 / 540 * SCALE, boil=1)
    p.dot(270, 499, 128, "#edcc92", 13)
    actor(p.local(272, 499, 2.02), 0.5, rig)     # open eyes make the better model sheet
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.resize((1024, 1024), Image.Resampling.LANCZOS).save(path, "PNG")
    return path


# ---- rendering

_scene = {}


def flat(picture):
    """Upright, and transparent parts show paper instead of the black that is usually stored under them."""
    # Phones store a turned photo with a note about it. Browsers and ffmpeg follow the note, Pillow does not.
    picture = ImageOps.exif_transpose(picture)
    if not picture.has_transparency_data:
        return picture.convert("RGB")
    picture = picture.convert("RGBA")
    return Image.alpha_composite(Image.new("RGBA", picture.size, PAPER), picture).convert("RGB")


def _load(spec, duration, size, background):
    """Runs once in each worker process."""
    picture = None
    if background:
        with Image.open(background) as source:
            picture = flat(source)
        picture.thumbnail((size[0] * SCALE, size[1] * SCALE * 2))
    _scene.update(stage=json.loads(spec, object_hook=lambda d: SimpleNamespace(**d)), duration=duration, size=size, background=picture)


def _draw(t):
    s = _scene
    return frame(s["stage"], t, s["duration"], s["size"], s["background"]).tobytes()


def perform(pid, cut, shot, work, poll):
    """Render the shot's stage to H.264 and file it as a visual. `poll` raises InterruptedError to cancel."""
    from video_forge.studio_render import import_asset, run
    from video_forge.studio_store import media, uid
    stage = shot.stage
    if stage is None:
        raise ValueError("This shot has no stage yet. Choose a backdrop, actors or props, or switch it to another picture source.")
    if stage.backdrop == "asset" and not stage.background:
        raise ValueError("Pick a project image for the stage background, or choose a drawn backdrop.")
    for prop in stage.props:
        names, numbers, problem = NEEDS.get(prop.kind, (0, 0, ""))
        # Either is enough for a timeline, because years alone make sense.
        if prop.kind == "timeline":
            missing = max(len(names_of(prop)), len(prop.values)) < 2
        else:
            missing = len(names_of(prop)) < names or len(prop.values) < numbers
        if problem and missing:
            raise ValueError(problem)
        if prop.kind in ("bubble", "label") and not prop.text.strip():
            raise ValueError(f"The {prop.kind} on this stage needs text.")
    poll()
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    background = None
    if stage.backdrop == "asset":
        background = media(pid, stage.background)
        if background.suffix in (".mp4", ".mov", ".webm"):
            still = work / f"{uid()}.png"
            run("ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(background), "-frames:v", "1", str(still), timeout=60)
            background = still
    size = (1080, 1920) if cut.aspect == "9:16" else (1920, 1080)
    count = max(1, ceil(shot.duration * cut.fps - 1e-6))
    path = work / f"{uid()}.mp4"
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}", "-r", str(cut.fps),
           "-i", "pipe:0", "-an", "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-threads", "6",
           "-preset", "veryfast", "-crf", "16", "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709",
           "-color_trc", "bt709", "-movflags", "+faststart", str(path)]
    args = (stage.model_dump_json(), shot.duration, size, str(background) if background else None)
    workers = min(WORKERS, max(1, (os.cpu_count() or 2) - 1), count)
    # Explicit spawn: safe from a server thread, where forking or sharing state would not be.
    pool = ProcessPoolExecutor(workers, mp_context=get_context("spawn"), initializer=_load, initargs=args)
    encoder = None
    try:
        with tempfile.TemporaryFile() as log:
            encoder = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=log, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            waiting = deque()
            checked = time.monotonic()
            failed = 0
            for i in range(count + 1):
                if i < count:
                    waiting.append(pool.submit(_draw, i / cut.fps))
                while waiting and not failed and (len(waiting) >= workers * 2 or i == count):
                    picture = waiting.popleft().result()
                    if time.monotonic() - checked > 0.4:
                        poll()
                        checked = time.monotonic()
                    try:
                        encoder.stdin.write(picture)
                    except OSError:     # ffmpeg gave up; its own words are more useful
                        failed = encoder.wait(timeout=30) or 1
                if failed:
                    break
            if not failed:
                encoder.stdin.close()
                failed = encoder.wait(timeout=120)
            if failed:
                log.seek(0)
                raise ValueError(log.read().decode("utf8", "replace")[-400:] or "Encoding the stage failed")
        poll()
        receipt = dict(provider="stage", stage=stage.model_dump(), aspect=cut.aspect, fps=cut.fps, frames=count, cost_credits=0)
        return import_asset(pid, path, "visual", receipt)
    finally:
        if encoder and encoder.poll() is None:
            encoder.kill()
            encoder.wait()
        if encoder:
            try:
                encoder.stdin.close()
            except OSError:
                pass
        pool.shutdown(wait=True, cancel_futures=True)
        path.unlink(missing_ok=True)
