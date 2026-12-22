"""Render the Drawn Origins communication short. Inputs are the four voice WAVs
and an optional 16:9 meadow illustration in the demo folder. No network or GPU.

    python animate_origins.py PATH_TO_DEMO [--meadow FILE]
"""

from __future__ import annotations

import argparse
import subprocess
import wave
from math import cos, pi, sin
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

FPS, W, H = 24, 960, 540
INK, WHITE, PAPER = "#28232a", "#fff9e9", "#fff3d4"
RED, TEAL, SUN, SKY = "#e25036", "#117e79", "#ffba3d", "#b7d4cb"


def ease(t, start, end):
    u = min(1, max(0, (t - start) / (end - start)))
    return u * u * (3 - 2 * u)


def punch(t):
    return ease(t, 0, 0.18) * (1 + 0.11 * sin(18 * t) * (1 - ease(t, 0.14, 0.42)))


class Pen:
    """Local coordinates for each articulated layer, with optional mirroring."""

    def __init__(self, image, x=0, y=0, size=1, side=1):
        self.image = image
        self.draw = ImageDraw.Draw(image)
        self.x, self.y = x, y
        self.size, self.side = size, side

    def local(self, x, y, size=1, side=1):
        return Pen(
            self.image, self.x + x * self.side * self.size, self.y + y * self.size, self.size * size, side * self.side
        )

    def xy(self, x, y):
        return (round(self.x + x * self.size * self.side), round(self.y + y * self.size))

    def dot(self, x, y, r, color, h=None, edge=None, width=3):
        h = r if h is None else h
        cx, cy = self.xy(x, y)
        dx, dy = round(r * self.size), round(h * self.size)
        self.draw.ellipse((cx - dx, cy - dy, cx + dx, cy + dy), color, edge, max(1, round(width * self.size)))

    def line(self, pts, width=4, color=INK):
        points = [self.xy(*pt) for pt in pts]
        w = max(1, round(width * self.size))
        self.draw.line(points, color, w, joint="curve")
        if w > 2:
            for p in (pts[0], pts[-1]):
                self.dot(*p, width * 0.49, color)

    def poly(self, pts, color, edge=None, width=3):
        self.draw.polygon([self.xy(*pt) for pt in pts], color)
        if edge:
            self.line([*pts, pts[0]], width, edge)

    def arc(self, a, b, c, width=3, color=INK):
        pts = [
            tuple((1 - t) ** 2 * x + 2 * t * (1 - t) * y + t * t * z for x, y, z in zip(a, b, c))
            for t in (i / 20 for i in range(21))
        ]
        self.line(pts, width, color)


def rays(p, x, y, t, radius=18, color=RED, angle=0):
    for i in (-1, 0, 1):
        a = angle + i * 0.58
        length = radius * (1.9 + 0.2 * sin(t * 13) - 0.22 * abs(i))
        p.line([(x + r * cos(a), y + r * sin(a)) for r in (radius, length)], 4, color)


def acacia(p):
    p.poly(
        [(-12, 63), (-4, -7), (-53, -46), (-4, -20), (10, -48), (7, -17), (53, -39), (9, -5), (17, 63)],
        "#905234",
        INK,
        4,
    )
    for x, y, r in [(-57, -53, 43), (48, -53, 50), (-8, -68, 58)]:
        p.dot(x, y, r, "#689057", r * 0.55, INK, 4)
        p.dot(x - 6, y - 6, r * 0.77, "#99b660", r * 0.35)


def bird(p, t):
    p.poly([(-12, 4), (-55, -7), (-51, 8), (-22, 18)], TEAL, INK)
    p.dot(-1, 4, 36, TEAL, 25, INK)
    p.dot(18, -12, 22, TEAL, edge=INK)
    p.poly([(37, -15), (59, -7), (37, -2)], SUN, INK)
    p.dot(24, -16, 7, WHITE)
    p.dot(26, -16, 4, INK)
    p.arc((3, 4), (-28, -19), (-44, -27 + 22 * cos(14 * t)), 14, SKY)


def lion(p, t):
    for i in range(12):
        a = i * pi / 6
        p.dot(57 * cos(a), 57 * sin(a), 29, "#ae4c29", edge=INK)
    p.dot(0, 0, 74, "#ae4c29")
    for s in (-1, 1):
        p.dot(42 * s, -40, 18, SUN, edge=INK)
    p.dot(0, 0, 55, SUN, edge=INK)
    for s in (-1, 1):
        p.dot(24 * s, -5, 6, INK, 1 if t % 2.6 < 0.1 else 8)
        p.line([(34 * s, -25), (17 * s, -17)], 5)
        p.dot(12 * s, 22, 17, WHITE)
        p.arc((0, 21), (9 * s, 31), (20 * s, 26), 3)
    p.poly([(-13, 10), (0, 24), (13, 10)], INK)


def hand(p, point, stop):
    # The open hand turns edge-on and closes as the index finger extends.
    p.dot(0, 0, 8.5, INK, 9)
    for i in range(4):
        x = (i - 1.5) * 5.5 * stop
        p.line([(0, 3), (x, -5 * stop), (x, -(15 + [1, 5, 4, 0][i]) * stop)], 4)
    p.line([(0, 0), (-12 * stop, -5 * stop)], 5)
    p.line([(0, 0), (18 * point, -4 * point)], 6)


def actor(p, t, *, friend=False, walk=0, point=0, stop=0, alarm=0, look=1, smile=0, voice=0, modern=False):
    """Foot origin. Gait keeps the supporting foot on the ground."""
    color = TEAL if friend else RED
    phase = t * 7.5
    stride = sin(phase) * walk
    bounce = 3 * abs(stride) + 1.2 * sin(3 * t)
    body = p.local(0, -bounce)
    for side in (-1, 1):
        x = side * (11 + stride * 30)
        lift = max(0, side * cos(phase)) * 14 * walk
        p.line([(0, -64 - bounce), (x * 0.55 + lift, -33 - lift * 0.5), (x, -3 - lift), (x + 12, -3 - lift)], 7)
    body.line([(0, -64), (0, -129)], 8)
    body.line([(0, -116), (-19 + stride * 22, -91), (-24 + stride * 35, -69)], 7)
    body.dot(-24 + stride * 35, -69, 7, INK)
    if modern:
        body.poly([(-16, -121), (16, -121), (19, -69), (-19, -69)], color, INK)
        body.line([(-14, -82), (14, -82)], 5, WHITE)
    else:
        body.poly(
            [(-12, -123), (17, -120), (23, -62), (10, -67), (0, -57), (-6, -66), (-20, -59)],
            "#ecbd70" if friend else "#ed9960",
            INK,
        )
        for x, y in [(-7, -95), (8, -80), (6, -106), (-8, -73)]:
            body.dot(x, y, 2.4, INK, 4)
    # A scarf in the same colour identifies each person across eras.
    tail = sin(t * 5)
    body.poly(
        [
            (0, -120),
            (-38, -121 + 4 * tail),
            (-52, -110 + 6 * tail),
            (-40, -113 + 5 * tail),
            (-41, -104 + 5 * tail),
            (-5, -114),
        ],
        color,
        INK,
        2,
    )
    body.line([(-11, -121), (14, -120)], 13)
    body.line([(-11, -121), (14, -120)], 8, color)

    gesture = point + stop
    rest = 1 - gesture
    wrist = (rest * (28 - 31 * stride) + point * 89 + stop * 71, -68 * rest - 118 * point - 138 * stop)
    elbow = (rest * (22 - 19 * stride) + point * 49 + stop * 46, -94 * rest - 111 * point - 90 * stop)
    body.line([(12, -111), elbow, wrist], 7)
    hand(body.local(*wrist), point, stop)
    head = body.local(2 + 3 * walk, -163 - 3 * alarm)
    if friend:
        head.dot(-29, -35, 19, INK)
        head.dot(-29, -33, 14, "#554139")
        head.line([(-35, -23), (-20, -32)], 6, TEAL)
    else:
        head.arc((-11, -39), (-10, -52), (-25, -55), 5)
        head.arc((-10, -40), (-1, -51), (6, -47), 4)
    head.dot(0, 0, 44, WHITE, edge=INK, width=4)
    if friend:
        head.poly(
            [
                (-41, 1),
                (-34, -24),
                (-20, -36),
                (1, -42),
                (21, -35),
                (33, -24),
                (7, -26),
                (-14, -15),
                (-11, -23),
                (-28, -8),
            ],
            INK,
        )
    face = head.local(look * 10, 3)
    blink = (t + (0.91 if friend else 0)) % 2.87 < 0.105
    for side in (-1, 1):
        x = side * 12
        if blink:
            face.arc((x - 5, -1), (x, 2), (x + 5, -1), 2.6)
        else:
            if alarm > 0.1:
                face.dot(x, -2, 5 + alarm * 6, "white", 7 + alarm * 7, INK, 2.3)
            face.dot(x + look * 2, -2, 4, INK, 6 - 1.5 * alarm)
        y = -14 - alarm * 7
        face.arc((x - side * 6, y - 3 * alarm), (x, y - 4), (x + side * 5, y), 2.5)
        face.dot(x * 1.52, 10, 5, "#f5b088", 2.5)
    if voice > 0.1:
        face.dot(1, 17, 4 + voice * 2, INK, 4 + voice * 4)
    else:
        face.arc((-6, 17), (0, 16 + smile * 9 - alarm * 6), (7, 17), 2.6)


def field(p, t):
    # A separate foreground layer sways across the cached meadow.
    for i in range(60):
        x = 635 + i * 5.7
        height = 16 + 26 * (1 + sin(7.43 * i)) + 14 * cos(3 * i)
        y = 493 + 12 * sin(i * 0.27)
        if i % 2 == 0:
            p.dot(x, y, 21, "#eab855", 7)
        p.arc(
            (x, y),
            (x - 4, y - height * 0.6),
            (x + 8 + 6 * sin(3 * t + i * 0.25), y - height),
            4,
            ["#ba7833", "#f1bd45", "#d78836"][i % 3],
        )


def friend_and_scout(p, t, final=False):
    if final:
        freeze = ease(t, 5.6, 6.03)
        signal = ease(t, 6.65, 7.15)
        x = 550 + 40 * freeze - 85 * ease(t, 6.35, 6.97)
        walk = 1 - freeze
    else:
        freeze, signal = 0, 0
        x = 385 + 70 * max(0, t - 3.57)
        walk = 1
    p.dot(247, 470, 72, "#c79352", 10)
    if final or t >= 3.57:
        p.dot(x, 434, 72, "#c79352", 10)
    actor(p.local(247, 470, 1.56), t, alarm=ease(t, 0.8, 1.3), stop=float(final) * (1 - signal), point=signal)
    if final or t >= 3.57:
        actor(
            p.local(x, 434, 1.23),
            t,
            friend=True,
            walk=walk,
            look=1 - 2 * ease(t, 5.95, 6.23) * float(final) + 2 * signal,
            alarm=freeze,
            smile=1 - freeze,
        )
    if final:
        if t < 6.57:
            rays(p, 355, 231, t, 17)
        if 6.05 < t < 6.98:
            rays(p, x, 172, t, 24, RED, -pi / 2)
        if t > 7.23:
            # The pointing arm now gives the listener a precise target.
            for i in range(round(15 * ease(t, 7.23, 7.99))):
                if i < 2 or i > 8:
                    p.dot(432 + i * 20, 290 + i * 5, 3.8, INK)
            if t > 7.92:
                rays(p, 757, 349, t, 35, RED, -2.36)
    elif 0.8 < t < 3.51:
        rays(p, 308, 154, t, 24, RED, -1)
        if t > 1.92:
            rays(p, 752, 345, t, 38, RED, -2.3)
    field(p, t)


def no_word(p, t):
    p.dot(476, 499, 381, "#edcc92", 16)
    actor(p.local(208, 495, 1.85), t, alarm=0.7, voice=0.7 * max(0, sin(17 * t)))
    actor(p.local(750, 495, 1.75, -1), t, friend=True, alarm=0.4)
    if t <= 7.15:
        return
    q = p.local(486, 191, punch(t - 7.15))
    q.dot(-138, 83, 11, WHITE, edge=INK)
    q.dot(-115, 63, 18, WHITE, edge=INK)
    q.dot(0, 0, 133, WHITE, 116, INK, 5)
    if t < 8.4:
        q.arc((-23, -24), (-22, -59), (11, -48), 11)
        q.arc((11, -48), (46, -29), (7, -5), 11)
        q.line([(7, -5), (3, 12)], 11)
        q.dot(3, 36, 7, INK)
    else:
        for i in range(-5, 6):
            h = 10 + abs(44 * cos(i * 0.9) * sin(t * 5 + i * 0.7))
            q.line([(i * 13, -h), (i * 13, h)], 7, TEAL)
        if t >= 9.3:
            end = ease(t, 9.3, 9.56)
            q.line([(-74, 64), (-74 + 148 * end, 64 - 128 * end)], 13, RED)


def choices(p, t):
    point = ease(t, 0.46, 0.91)
    p.dot(482, 592, 629, "#f1cb85", 125)
    for i in range(round(12 * ease(t, 0.78, 1.56))):
        x = 323 + i * 26
        p.dot(x, 337 - 49 * sin(i * pi / 11), 4, TEAL)
    if 1.53 < t < 2.88:
        a = p.local(644, 331, punch(t - 1.53))
        a.arc((-18, -12), (-18, -35), (4, -31), 7)
        a.arc((4, -31), (31, -21), (5, 0), 7)
        a.line([(5, 0), (2, 9)], 7)
        a.dot(2, 22, 4, INK)
    actor(p.local(121, 535, 1.62), t, point=point, alarm=0.52)
    actor(
        p.local(827, 535, 1.5, -1),
        t,
        friend=True,
        look=1 - 1.6 * ease(t, 1.53, 2.4) + 1.6 * ease(t, 2.5, 2.8),
        alarm=0.95 * ease(t, 4.55, 5),
    )
    if 0.89 < t < 1.53:
        rays(p, 303, 337, t, 14)
    if 1.73 < t < 2.82:
        rays(p, 772, 213, t, 20, TEAL, -2.17)
    for i, start in enumerate([2.91, 3.6, 4.58]):
        if t <= start:
            continue
        x = [249, 480, 711][i]
        scale = punch(t - start)
        # Each interpretation lands in its own thought bubble.
        q = p.local(x, 139 + 9 * sin(t * 3 + i), scale)
        q.dot(0, 7, 99, "#d7ad73")
        q.dot(0, 0, 99, WHITE, edge=RED if i == 2 else INK, width=5)
        if i == 0:
            acacia(q.local(0, 7, 0.77))
        elif i == 1:
            bird(q.local(0, 5, 1.18), t)
        else:
            lion(q.local(0, 0, 0.91), t)
            if t > 4.9:
                rays(q, 100, -52, t, 21, RED, -0.52)
    if t > 2.66:
        for x, y, r in [(742, 270, 6), (720, 258, 10)]:
            p.dot(x, y, r, WHITE, edge=INK, width=2)


def warning(p, t):
    alarm = ease(t, 0.67, 1.23)
    signal = ease(t, 3.3, 4.27)
    voice = punch(t - 2.17) * (1 - ease(t, 2.8, 3.1))
    p.dot(338, 263, 289, "#ffdf95")
    actor(p.local(301, 851, 3.97), t, alarm=alarm, stop=signal, voice=voice)
    if 1.11 < t < 2.16:
        rays(p, 456, 131, t, 57, RED, -0.61)
    if voice > 0.04:
        rays(p, 448, 270, t, 94 * voice, RED, 0.06)
    if signal > 0.91:
        rays(p, 618, 248, t, 44, RED, -0.85)


def memory(p, t):
    p.poly([(0, 90), (960, 90), (960, 450), (0, 450)], INK)
    shift = 64 * t + 197 * ease(t, 1.89, 2.68)
    for i in range(34):
        x = (i * 32 - shift) % 1088 - 64
        for y in (100, 422):
            p.poly([(x, y), (x + 16, y), (x + 16, y + 17), (x, y + 17)], PAPER)
    for i in range(5):
        x = i * 322 - shift + 18
        p.poly([(x, 130), (x + 303, 130), (x + 303, 408), (x, 408)], "#f5d399")
        q = p.local(x + 149, 270)
        if i % 3 == 0:
            actor(q.local(-20, 122, 1.17), 1, point=1, alarm=0.54)
        elif i % 3 == 1:
            lion(q.local(0, 0, 1.19), 0.5)
        else:
            actor(q.local(28, 114, 1.12, -1), 1, friend=True, alarm=0.76, stop=1)
    if t > 1.58:
        s = punch(t - 1.58)
        p.dot(480, 270, 162 * s, None, edge=RED, width=16 * s)
        p.line([(480 - 109 * s, 270 + 109 * s), (480 + 109 * s, 270 - 109 * s)], 16 * s, RED)


def city(p, t):
    p.dot(749, 118, 69, "#ffd676")
    for x in range(-30, 980, 110):
        y = 147 + 47 * sin(x * 3.1)
        p.poly([(x, 340), (x, y), (x + 104, y), (x + 104, 340)], "#9ebcb4")
        for a in range(3):
            for b in range(3):
                u = x + 13 + 30 * a
                v = y + 17 + 39 * b
                p.poly([(u, v), (u + 17, v), (u + 17, v + 21), (u, v + 21)], "#c9e2d6")
    p.poly([(0, 322), (960, 322), (960, 540), (0, 540)], "#e5bd88")
    p.poly([(542, 322), (960, 322), (960, 540), (365, 540)], "#596172")
    for i in range(6):
        x = 510 + 90 * i
        p.poly([(x, 397), (x + 45, 397), (x + 14, 457), (x - 37, 457)], WHITE)
    freeze = ease(t, 4.73, 5.53)
    x = 272 + 115 * ease(t, 3.09, 5.52) - 43 * ease(t, 5.56, 6.04)
    smile = ease(t, 7.38, 7.98)
    for px, py in [(125, 470), (x, 430)]:
        p.dot(px, py, 69, "#c19968", 10)
    actor(
        p.local(125, 470, 1.58),
        t,
        modern=True,
        alarm=ease(t, 4.06, 4.58) * (1 - smile),
        smile=smile,
        stop=ease(t, 4.6, 5.2) * (1 - smile),
    )
    actor(
        p.local(x, 430, 1.35),
        t,
        modern=True,
        friend=True,
        walk=1 - freeze,
        look=1 - 2 * freeze + 2 * ease(t, 6.08, 6.38) - 2 * smile,
        alarm=freeze * (1 - smile),
        smile=smile,
    )
    if 4.86 < t < 5.67:
        rays(p, 248, 241, t, 18)
    if 7.65 < t < 8.7:
        rays(p, x - 62, 162, t, 22, TEAL, -2)
    if 5.26 < t < 7.72:
        # Passing traffic approaches in perspective.
        u = (t - 5.26) / 2.46
        q = p.local(723 + 152 * u, 318 + 685 * u**3, (0.21 + 1.97 * u * u) * ease(u, 0, 0.15))
        q.dot(0, 56, 131, "#384357", 18)
        for side in (-1, 1):
            q.line([(82 * side, 23), (82 * side, 49)], 32, INK)
        q.poly(
            [(-111, 37), (-111, -27), (-79, -36), (-54, -91), (62, -91), (87, -33), (111, -21), (111, 37)], SUN, INK, 5
        )
        q.poly([(-65, -36), (-46, -79), (51, -79), (69, -36)], SKY, INK, 4)
        q.line([(-38, -48), (-18, -67)], 6, WHITE)
        q.line([(-18, -48), (-8, -57)], 5, WHITE)
        q.line([(-30, 11), (30, 11)], 9)
        for side in (-1, 1):
            q.dot(77 * side, 0, 16, WHITE, edge=INK, width=4)


def frame(shot, t, meadow):
    scale = meadow.width / W
    if (shot == 0 and t < 6.4) or (shot == 2 and t >= 5.4):
        image = meadow.copy()
        friend_and_scout(Pen(image, size=scale), t, shot == 2)
    else:
        image = Image.new("RGB", meadow.size, SKY if shot == 3 and t >= 3.0 else PAPER)
        p = Pen(image, size=scale)
        if shot == 0:
            no_word(p, t)
        elif shot == 1:
            choices(p, t)
        elif shot == 2:
            warning(p, t)
        elif t < 3.0:
            memory(p, t)
        else:
            city(p, t)
    return image


def render(root, meadow, shot):
    with wave.open(str(root / "voice" / f"{shot:03d}.wav"), "rb") as wav:
        duration = wav.getnframes() / wav.getframerate()
    frames = round(duration * FPS)
    path = root / "clips" / f"{shot:03d}.mp4"
    if path.exists():
        raise FileExistsError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-n",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{meadow.width}x{meadow.height}",
        "-r",
        str(FPS),
        "-i",
        "pipe:0",
        "-an",
        "-vf",
        "scale=1920:1080:flags=lanczos",
        "-c:v",
        "libx264",
        "-threads",
        "6",
        "-crf",
        "16",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(path),
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as encoder:
        for index in range(frames):
            encoder.stdin.write(frame(shot, index / FPS, meadow).tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise subprocess.CalledProcessError(encoder.returncode, cmd)
    print(f"{path}  {frames} frames  {duration:.3f}s voice", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("demo", type=Path)
    parser.add_argument("--meadow", type=Path)
    args = parser.parse_args()
    with Image.open(args.meadow or args.demo / "meadow" / "grassland.jpg") as source:
        meadow = ImageOps.fit(source.convert("RGB"), (3 * W, 3 * H), Image.Resampling.LANCZOS)
    for shot in range(4):
        render(args.demo, meadow, shot)


if __name__ == "__main__":
    main()
