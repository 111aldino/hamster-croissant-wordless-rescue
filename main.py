#!/usr/bin/env python3
"""Hamster vs. Croissant: The Wordless Rescue.

A tiny, determined hamster drags a giant bakery croissant across a cozy
kitchen counter. One wordless comedy picture, drawn from scratch with the
Python standard library only: a small supersampling rasterizer (scanline
span fills, alpha via per-channel lookup tables) plus a hand-rolled PNG
encoder. Writes a 1024x1024 PNG to /output/entry.png.
"""

import math
import os
import struct
import sys
import zlib

SS = 2                 # supersampling factor (render 2048, downsample 2x2)
W = 1024 * SS
H = 1024 * SS


def C(hexstr):
    """'#rrggbb' -> (r, g, b) ints."""
    h = hexstr.lstrip('#')
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def mix(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Canvas:
    """Three bytearray planes; spans are filled with slice assignment.

    Alpha fills of a constant colour are a per-channel byte translation,
    so they stay fast without per-pixel Python work.
    """

    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.r = bytearray(w * h)
        self.g = bytearray(w * h)
        self.b = bytearray(w * h)
        self._luts = {}

    def _lut(self, colour, alpha):
        key = (colour, round(alpha, 3))
        lut = self._luts.get(key)
        if lut is None:
            lut = tuple(
                bytes(round(i * (1.0 - alpha) + colour[ch] * alpha)
                      for i in range(256))
                for ch in range(3))
            self._luts[key] = lut
        return lut

    def span(self, y, x0, x1, colour, alpha=1.0):
        if y < 0 or y >= self.h:
            return
        x0 = max(0, int(math.floor(x0)))
        x1 = min(self.w, int(math.ceil(x1)))
        if x1 <= x0:
            return
        base = y * self.w
        n = x1 - x0
        if alpha >= 0.999:
            self.r[base + x0:base + x1] = bytes([colour[0]]) * n
            self.g[base + x0:base + x1] = bytes([colour[1]]) * n
            self.b[base + x0:base + x1] = bytes([colour[2]]) * n
        elif alpha > 0.001:
            lr, lg, lb = self._lut(colour, alpha)
            self.r[base + x0:base + x1] = \
                self.r[base + x0:base + x1].translate(lr)
            self.g[base + x0:base + x1] = \
                self.g[base + x0:base + x1].translate(lg)
            self.b[base + x0:base + x1] = \
                self.b[base + x0:base + x1].translate(lb)

    def vgrad(self, y0, y1, top, bottom, x0=0, x1=None):
        if x1 is None:
            x1 = self.w
        span_h = max(1, y1 - y0)
        for y in range(max(0, y0), min(self.h, y1)):
            self.span(y, x0, x1, mix(top, bottom, (y - y0) / span_h))

    def polygon(self, pts, colour, alpha=1.0):
        """Even-odd scanline polygon fill. pts in canvas pixels."""
        ys = [p[1] for p in pts]
        y_lo = max(0, int(math.floor(min(ys))))
        y_hi = min(self.h - 1, int(math.ceil(max(ys))))
        n = len(pts)
        for y in range(y_lo, y_hi + 1):
            yc = y + 0.5
            nodes = []
            for i in range(n):
                x_a, y_a = pts[i]
                x_b, y_b = pts[(i + 1) % n]
                if (y_a <= yc < y_b) or (y_b <= yc < y_a):
                    t = (yc - y_a) / (y_b - y_a)
                    nodes.append(x_a + t * (x_b - x_a))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self.span(y, nodes[i], nodes[i + 1], colour, alpha)

    def ellipse(self, cx, cy, rx, ry, colour, alpha=1.0, rot=0.0):
        if abs(rot) < 1e-6:
            y_lo = max(0, int(math.floor(cy - ry)))
            y_hi = min(self.h - 1, int(math.ceil(cy + ry)))
            for y in range(y_lo, y_hi + 1):
                t = (y + 0.5 - cy) / ry
                if abs(t) >= 1.0:
                    continue
                dx = rx * math.sqrt(1.0 - t * t)
                self.span(y, cx - dx, cx + dx, colour, alpha)
        else:
            self.polygon(ellipse_pts(cx, cy, rx, ry, rot), colour, alpha)

    def thick_line(self, p0, p1, width, colour, alpha=1.0):
        """Capsule stroke between two points."""
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length * width / 2, dx / length * width / 2
        self.polygon([(p0[0] + nx, p0[1] + ny), (p1[0] + nx, p1[1] + ny),
                      (p1[0] - nx, p1[1] - ny), (p0[0] - nx, p0[1] - ny)],
                     colour, alpha)
        self.ellipse(p0[0], p0[1], width / 2, width / 2, colour, alpha)
        self.ellipse(p1[0], p1[1], width / 2, width / 2, colour, alpha)

    def polyline(self, pts, width, colour, alpha=1.0):
        for a, b in zip(pts, pts[1:]):
            self.thick_line(a, b, width, colour, alpha)


def ellipse_pts(cx, cy, rx, ry, rot=0.0, steps=72):
    cr, sr = math.cos(rot), math.sin(rot)
    pts = []
    for i in range(steps):
        a = 2 * math.pi * i / steps
        ex, ey = rx * math.cos(a), ry * math.sin(a)
        pts.append((cx + ex * cr - ey * sr, cy + ex * sr + ey * cr))
    return pts


def rounded_rect_pts(x0, y0, x1, y1, rad, steps=10):
    pts = []
    for cx, cy, a0 in ((x1 - rad, y0 + rad, -90), (x1 - rad, y1 - rad, 0),
                       (x0 + rad, y1 - rad, 90), (x0 + rad, y0 + rad, 180)):
        for i in range(steps + 1):
            a = math.radians(a0 + 90 * i / steps)
            pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    return pts


def bezier(p0, p1, p2, steps=40):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        pts.append((u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
                    u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]))
    return pts


def cubic(p0, p1, p2, p3, steps=48):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        pts.append((u**3 * p0[0] + 3 * u * u * t * p1[0] +
                    3 * u * t * t * p2[0] + t**3 * p3[0],
                    u**3 * p0[1] + 3 * u * u * t * p1[1] +
                    3 * u * t * t * p2[1] + t**3 * p3[1]))
    return pts


class Painter:
    """Draws in 1024-space; scales coordinates to the supersampled canvas."""

    def __init__(self, canvas):
        self.cv = canvas

    def s(self, v):
        return v * SS

    def pt(self, p):
        return (p[0] * SS, p[1] * SS)

    def pts(self, ps):
        return [self.pt(p) for p in ps]

    def poly(self, ps, colour, alpha=1.0):
        self.cv.polygon(self.pts(ps), colour, alpha)

    def ell(self, cx, cy, rx, ry, colour, alpha=1.0, rot=0.0):
        self.cv.ellipse(cx * SS, cy * SS, rx * SS, ry * SS, colour, alpha, rot)

    def line(self, p0, p1, width, colour, alpha=1.0):
        self.cv.thick_line(self.pt(p0), self.pt(p1), width * SS, colour, alpha)

    def pline(self, ps, width, colour, alpha=1.0):
        self.cv.polyline(self.pts(ps), width * SS, colour, alpha)

    def rrect(self, x0, y0, x1, y1, rad, colour, alpha=1.0):
        self.cv.polygon(
            [(x * SS, y * SS) for x, y in rounded_rect_pts(x0, y0, x1, y1, rad)],
            colour, alpha)


# ---------------------------------------------------------------- scene ---

def draw_room(p):
    cv = p.cv
    # warm plaster wall
    cv.vgrad(0, int(700 * SS), C('#f8e7c8'), C('#f2d3a4'))
    # soft tile backsplash band behind the counter
    for row in range(3):
        y = 556 + row * 48
        for col in range(11):
            x = col * 96 + (48 if row % 2 else 0)
            p.rrect(x + 3, y + 3, x + 93, y + 45, 8, C('#eecfa8'), 0.55)
    # window, top left: morning outside
    p.rrect(64, 58, 372, 408, 26, C('#fff6e6'))
    p.rrect(84, 78, 352, 388, 18, C('#bfe3f2'))
    cv.vgrad(int(78 * SS), int(388 * SS), C('#a8d8f0'), C('#e8f6e9'),
             int(84 * SS), int(352 * SS))
    p.ell(286, 140, 40, 40, C('#ffd94d'))            # sun
    p.ell(286, 140, 58, 58, C('#ffe98a'), 0.45)
    # hills, clipped to the window pane by construction
    hill = [(84, 388)] + [(84 + 268 * i / 24,
                           388 - 46 * math.sin(math.pi * i / 24) - 8)
                          for i in range(25)] + [(352, 388)]
    p.poly(hill, C('#9ed08a'))
    hill2 = [(180, 388)] + [(180 + 172 * i / 20,
                             388 - 34 * math.sin(math.pi * i / 20) - 4)
                            for i in range(21)] + [(352, 388)]
    p.poly(hill2, C('#7fb96e'))
    p.ell(150, 150, 46, 17, C('#ffffff'), 0.9)        # clouds
    p.ell(186, 138, 34, 14, C('#ffffff'), 0.9)
    p.rrect(84, 78, 352, 388, 18, C('#000000'), 0.0)
    p.line((218, 78), (218, 388), 12, C('#fff6e6'))   # mullions
    p.line((84, 233), (352, 233), 12, C('#fff6e6'))
    p.rrect(48, 398, 388, 428, 10, C('#e8c491'))     # sill
    # little plant on the sill
    p.poly([(318, 398), (356, 398), (349, 362), (325, 362)], C('#c96f4a'))
    for dx, dy, rot in ((-16, -26, -0.7), (0, -36, 0.0), (16, -26, 0.7)):
        p.ell(337 + dx, 362 + dy, 10, 24, C('#5da85c'), 1.0, rot)
    # wall clock between window and shelf (dots only, no numerals)
    p.ell(498, 176, 62, 62, C('#b57e4e'))
    p.ell(498, 176, 52, 52, C('#fff8ea'))
    for i in range(12):
        a = math.pi * i / 6
        p.ell(498 + 42 * math.sin(a), 176 - 42 * math.cos(a), 4, 4,
              C('#b57e4e'))
    p.line((498, 176), (498, 140), 7, C('#6b4226'))
    p.line((498, 176), (526, 192), 7, C('#6b4226'))
    p.ell(498, 176, 7, 7, C('#d64541'))
    # shelf, top right, with jam jars
    p.rrect(618, 252, 968, 274, 8, C('#b57e4e'))
    p.rrect(618, 252, 968, 262, 8, C('#c98f5c'))
    for x, jam in ((660, '#d64541'), (742, '#f08c2e'), (824, '#8e4a9e')):
        p.rrect(x, 168, x + 62, 252, 14, C('#fdf3df'), 0.85)
        p.rrect(x + 6, 190, x + 56, 246, 10, C(jam))
        p.rrect(x + 2, 156, x + 60, 176, 7, C('#a33b32'))
        p.ell(x + 20, 212, 7, 22, C('#ffffff'), 0.35)
    p.ell(930, 214, 30, 38, C('#4e9a94'))             # teapot-ish kettle
    p.poly([(902, 196), (874, 176), (896, 222)], C('#4e9a94'))
    p.pline(bezier((958, 190), (992, 200), (958, 236)), 9, C('#3d7f7a'))
    # hanging utensils under the shelf
    for x in (676, 726, 776):
        p.line((x, 274), (x, 322), 6, C('#9a9a9a'))
        p.ell(x, 340, 15, 20, C('#c9ced6'))
    # wooden counter
    cv.vgrad(int(668 * SS), H, C('#c98a52'), C('#a96f3c'))
    p.rrect(-10, 652, 1034, 684, 8, C('#dda15f'))    # counter top lip
    for i, y in enumerate((736, 812, 888, 964)):
        p.line((0, y), (1024, y), 4, C('#8f5a2e'), 0.5)
    for x, y, ln in ((120, 706, 260), (520, 706, 340), (240, 782, 300),
                     (700, 782, 240), (80, 858, 360), (600, 858, 320),
                     (320, 934, 300), (760, 934, 200)):
        p.line((x, y), (x + ln, y), 5, C('#b57a42'), 0.55)
    # morning light pooling from the window
    p.poly([(120, 428), (360, 428), (640, 1024), (60, 1024)],
           C('#ffe9a8'), 0.16)
    p.ell(360, 880, 330, 120, C('#ffdf94'), 0.14)


    # a few big foreground crumbs near the bottom edge
    for x, y, r in ((560, 952, 13), (640, 978, 10), (470, 986, 9),
                    (880, 956, 11)):
        p.ell(x, y + 4, r, r * 0.5, C('#5a3410'), 0.18)
        p.ell(x, y, r, r * 0.72, C('#d99a4e'))
        p.ell(x - r * 0.3, y - r * 0.3, r * 0.45, r * 0.3, C('#f2c078'))


def draw_props(p):
    # empty plate the croissant escaped from, right side
    p.ell(806, 724, 128, 34, C('#000000'), 0.13)
    p.ell(806, 712, 132, 38, C('#fdf8ee'))
    p.ell(806, 710, 100, 27, C('#f1e4cb'))
    p.ell(806, 708, 72, 18, C('#e7d5b4'))
    for x, y, r in ((772, 704, 6), (812, 712, 5), (842, 702, 4), (792, 716, 4)):
        p.ell(x, y, r, r * 0.7, C('#c98a4a'))
    # big teal mug for scale, far right, partly cropped
    p.ell(952, 742, 86, 20, C('#000000'), 0.13)
    p.rrect(892, 584, 1010, 736, 20, C('#3f8f8a'))
    p.rrect(892, 584, 1010, 612, 14, C('#57a8a2'))
    p.ell(951, 592, 56, 13, C('#6b4226'))            # coffee
    p.ell(935, 590, 20, 5, C('#8a5a33'), 0.8)
    p.pline(bezier((1006, 624), (1062, 660), (1006, 700)), 16, C('#357a75'))
    p.rrect(906, 624, 926, 712, 9, C('#ffffff'), 0.22)
    for x in (932, 968):                             # steam curls
        p.pline(cubic((x, 566), (x - 16, 532), (x + 16, 506), (x, 472)),
                7, C('#ffffff'), 0.55)


def croissant_spine():
    """Centre line of the giant croissant, near tip to far tip."""
    return cubic((372, 724), (440, 520), (680, 420), (888, 584), steps=64)


def draw_croissant(p):
    spine = croissant_spine()
    n = len(spine)
    # ground shadows (the crescent rests on its two tips)
    p.ell(600, 772, 320, 46, C('#5a3410'), 0.20)
    p.ell(862, 720, 110, 30, C('#5a3410'), 0.18)
    p.ell(396, 772, 100, 28, C('#5a3410'), 0.18)
    lobes = 7
    shapes = []
    for i in range(lobes):
        t = i / (lobes - 1)
        idx = min(n - 1, int(t * (n - 1)))
        cx, cy = spine[idx]
        j = min(n - 1, idx + 2)
        k = max(0, idx - 2)
        ang = math.atan2(spine[j][1] - spine[k][1], spine[j][0] - spine[k][0])
        plump = math.sin(math.pi * (0.06 + 0.88 * t))
        ry = 30 + 104 * plump ** 1.1
        rx = 66 + 62 * plump
        shapes.append((cx, cy, rx, ry, ang + math.pi / 2, plump))
    # dark outline pass: slightly larger lobes fuse into one silhouette
    for cx, cy, rx, ry, rot, plump in shapes:
        p.ell(cx, cy, rx + 6, ry + 6, C('#8a4d16'), 1.0, rot)
    # body pass: one shared golden surface, gentle tint along the arc
    for cx, cy, rx, ry, rot, plump in shapes:
        p.ell(cx, cy, rx, ry, mix(C('#d18336'), C('#e8a84e'), plump),
              1.0, rot)
    # global shading as smooth bands along the spine (one pastry, no discs)
    def band(lo, hi, colour, alpha):
        top = [(cx + math.cos(rot) * ry * hi, cy + math.sin(rot) * ry * hi)
               for cx, cy, rx, ry, rot, plump in shapes]
        bot = [(cx + math.cos(rot) * ry * lo, cy + math.sin(rot) * ry * lo)
               for cx, cy, rx, ry, rot, plump in reversed(shapes)]
        p.poly(top + bot, colour, alpha)

    band(-0.66, -0.08, C('#b26a26'), 0.22)
    band(-0.66, -0.38, C('#9c5518'), 0.18)
    band(0.10, 0.66, C('#f6c26a'), 0.24)
    band(0.36, 0.66, C('#ffdf9c'), 0.24)
    # soft fold curves between lobes, upper half only
    for i in range(1, lobes):
        t = (i - 0.5) / (lobes - 1)
        idx = min(n - 1, int(t * (n - 1)))
        cx, cy = spine[idx]
        j = min(n - 1, idx + 2)
        k = max(0, idx - 2)
        ang = math.atan2(spine[j][1] - spine[k][1], spine[j][0] - spine[k][0])
        plump = math.sin(math.pi * (0.06 + 0.88 * t))
        ry = (30 + 104 * plump ** 1.1) * 0.9
        ux, uy = math.cos(ang + math.pi / 2), math.sin(ang + math.pi / 2)
        p.pline(bezier((cx - ux * ry * 0.25, cy - uy * ry * 0.25),
                       (cx + math.cos(ang) * 36, cy + math.sin(ang) * 36),
                       (cx + ux * ry, cy + uy * ry)), 7, C('#9c5518'), 0.34)
    # toasted speckles + buttery sparkle
    spots = [(430, 560), (520, 486), (618, 452), (712, 452), (800, 492),
             (470, 620), (580, 540), (690, 528), (380, 656), (862, 540)]
    for x, y in spots:
        p.ell(x, y, 10, 6, C('#b96a28'), 0.28, 0.4)
    for x, y, r in ((560, 420, 17), (742, 428, 13), (452, 512, 11)):
        p.poly([(x, y - r), (x + r * 0.28, y - r * 0.28), (x + r, y),
                (x + r * 0.28, y + r * 0.28), (x, y + r),
                (x - r * 0.28, y + r * 0.28), (x - r, y),
                (x - r * 0.28, y - r * 0.28)], C('#fff3c4'), 0.95)


class ShiftPainter:
    """Painter wrapper applying an offset + uniform scale (for the hamster)."""

    def __init__(self, base, ox, oy, k):
        self.base = base
        self.ox, self.oy, self.k = ox, oy, k

    def _pt(self, pt):
        return (pt[0] * self.k + self.ox, pt[1] * self.k + self.oy)

    def poly(self, ps, colour, alpha=1.0):
        self.base.poly([self._pt(q) for q in ps], colour, alpha)

    def ell(self, cx, cy, rx, ry, colour, alpha=1.0, rot=0.0):
        q = self._pt((cx, cy))
        self.base.ell(q[0], q[1], rx * self.k, ry * self.k, colour, alpha, rot)

    def line(self, p0, p1, width, colour, alpha=1.0):
        self.base.line(self._pt(p0), self._pt(p1), width * self.k,
                       colour, alpha)

    def pline(self, ps, width, colour, alpha=1.0):
        self.base.pline([self._pt(q) for q in ps], width * self.k,
                        colour, alpha)

    def rrect(self, x0, y0, x1, y1, rad, colour, alpha=1.0):
        a, b = self._pt((x0, y0)), self._pt((x1, y1))
        self.base.rrect(a[0], a[1], b[0], b[1], rad * self.k, colour, alpha)


def draw_rope_and_bow(p):
    # red ribbon tied across the near tip: a crossed binding wrap
    p.line((404, 660), (354, 752), 15, C('#c93b37'))
    p.line((354, 656), (410, 754), 19, C('#d64541'))
    p.line((358, 654), (408, 746), 5, C('#f08a84'), 0.85)
    # bow on top of the binding
    bx, by = 352, 624
    p.poly([(bx, by), (bx - 54, by - 32), (bx - 60, by + 24)], C('#d64541'))
    p.poly([(bx, by), (bx + 56, by - 36), (bx + 62, by + 20)], C('#e05550'))
    p.ell(bx, by, 16, 16, C('#b93330'))
    p.pline(bezier((bx - 6, by + 12), (bx - 28, by + 54), (bx - 14, by + 86)),
            11, C('#d64541'))
    # two taut strands down to the hamster's paws
    p.line((368, 756), (300, 820), 13, C('#c93b37'))
    p.line((388, 768), (312, 842), 13, C('#d64541'))
    p.line((368, 752), (302, 814), 4, C('#f08a84'), 0.8)


def draw_hamster(p):
    # ground shadow + slip marks
    p.ell(196, 902, 128, 26, C('#5a3410'), 0.22)
    for i, (x, y) in enumerate(((268, 896), (306, 906), (344, 914))):
        p.line((x, y), (x + 34, y + 4), 6, C('#8f5a2e'), 0.55)
    fur = C('#e8a35c')
    fur_dark = C('#cf8438')
    cream = C('#fff1dc')
    pink = C('#f2a7a0')
    # tail puff
    p.ell(282, 806, 26, 24, cream)
    # far hind leg, braced back and slipping
    p.pline([(238, 838), (292, 872)], 30, fur_dark)
    p.ell(306, 880, 30, 15, pink, 1.0, 0.25)
    # body leaning into the pull, head low to the left
    p.ell(196, 792, 104, 88, fur, 1.0, -0.62)
    p.ell(168, 824, 72, 58, cream, 1.0, -0.62)       # belly
    p.ell(238, 736, 62, 46, fur_dark, 0.55, -0.62)   # back shading
    # near hind leg dug in
    p.pline([(176, 856), (150, 896)], 32, fur)
    p.ell(140, 902, 34, 16, pink, 1.0, -0.1)
    for dx in (-18, 0, 18):                          # toes
        p.ell(140 + dx, 910, 8, 7, pink)
    # head with stuffed cheeks
    p.ell(112, 724, 76, 68, fur, 1.0, -0.3)
    p.ell(64, 760, 54, 46, cream)                    # cheek pouch L
    p.ell(150, 776, 48, 42, cream)                   # cheek pouch R
    p.ell(104, 742, 52, 44, cream, 0.85)             # muzzle blaze
    p.ell(84, 768, 20, 13, C('#f6b8a0'), 0.75)       # effort blush
    # ears, flattened with effort
    p.ell(158, 656, 30, 34, fur_dark, 1.0, 0.5)
    p.ell(158, 658, 17, 20, pink, 1.0, 0.5)
    p.ell(96, 648, 27, 31, fur, 1.0, -0.4)
    p.ell(96, 650, 15, 18, pink, 1.0, -0.4)
    # determined squeezed-shut eye + angled brow
    p.pline(bezier((64, 716), (84, 706), (104, 716)), 8, C('#4a2c14'))
    p.line((58, 692), (108, 704), 10, C('#8a5426'))
    # nose, whiskers, gritted buck teeth
    p.ell(52, 742, 11, 9, C('#e56b7a'))
    for dy, tilt in ((-8, -14), (2, 0), (12, 14)):
        p.line((58, 744 + dy), (6, 740 + dy + tilt), 3, C('#ffffff'), 0.85)
    p.rrect(58, 766, 84, 792, 5, C('#ffffff'))
    p.line((71, 766), (71, 792), 3, C('#d8c9ae'))
    p.pline(bezier((48, 762), (70, 772), (96, 764)), 6, C('#8a5426'))
    # front paws gripping the ribbon strands (elbows bent with effort)
    p.pline([(196, 800), (238, 816), (274, 802)], 26, fur)
    p.ell(280, 800, 18, 16, pink)
    p.pline([(206, 836), (248, 842), (286, 828)], 26, fur_dark)
    p.ell(292, 825, 18, 16, pink)
    # flying sweat drops
    for x, y, r, rot in ((196, 640, 13, 0.7), (248, 676, 10, 0.9),
                         (150, 612, 9, 0.5)):
        p.poly([(x, y - r * 1.7), (x + r, y + r * 0.6), (x - r, y + r * 0.6)],
               C('#7ec8e8'))
        p.ell(x, y + r * 0.35, r, r * 0.85, C('#7ec8e8'))
        p.ell(x - r * 0.3, y + r * 0.2, r * 0.35, r * 0.3, C('#dff4ff'))



def draw_trail(p):
    # tiny paw prints + crumbs: the escape route from the plate
    prints = [(742, 806), (682, 838), (618, 822), (556, 854), (496, 838),
              (438, 866), (384, 852)]
    for i, (x, y) in enumerate(prints):
        rot = 0.5 if i % 2 else -0.4
        p.ell(x, y, 13, 9, C('#8f5a2e'), 0.5, rot)
        for dx in (-11, 0, 11):
            p.ell(x + dx, y - 13, 4.5, 4.5, C('#8f5a2e'), 0.5)
    crumbs = [(700, 776, 8), (640, 800, 6), (576, 786, 9), (512, 812, 6),
              (452, 796, 7), (398, 824, 6), (352, 806, 8), (300, 838, 6)]
    for x, y, r in crumbs:
        p.ell(x, y, r, r * 0.72, C('#d99a4e'))
        p.ell(x - r * 0.3, y - r * 0.3, r * 0.45, r * 0.3, C('#f2c078'))


def render():
    cv = Canvas(W, H)
    p = Painter(cv)
    draw_room(p)
    draw_props(p)
    draw_trail(p)
    draw_croissant(p)
    draw_rope_and_bow(p)
    # hamster scaled up a touch and nudged right so nothing clips
    draw_hamster(ShiftPainter(p, -4, -49, 1.08))
    return cv


def downsample(cv):
    """2x2 box downsample to 1024x1024 RGB rows."""
    rows = []
    w = cv.w
    for y in range(1024):
        top = (2 * y) * w
        bot = (2 * y + 1) * w
        row = bytearray(1024 * 3)
        for x in range(1024):
            i = top + 2 * x
            j = bot + 2 * x
            o = 3 * x
            row[o] = (cv.r[i] + cv.r[i + 1] + cv.r[j] + cv.r[j + 1] + 2) >> 2
            row[o + 1] = (cv.g[i] + cv.g[i + 1] + cv.g[j] + cv.g[j + 1] + 2) >> 2
            row[o + 2] = (cv.b[i] + cv.b[i + 1] + cv.b[j] + cv.b[j + 1] + 2) >> 2
        rows.append(bytes(row))
    return rows


def png_bytes(rows):
    def chunk(tag, data):
        return (struct.pack('>I', len(data)) + tag + data +
                struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff))

    raw = b''.join(b'\x00' + row for row in rows)
    ihdr = struct.pack('>IIBBBBB', 1024, 1024, 8, 2, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) +
            chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b''))


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else '/output/entry.png'
    data = png_bytes(downsample(render()))
    parent = os.path.dirname(os.path.abspath(out))
    os.makedirs(parent, exist_ok=True)
    with open(out, 'wb') as fh:
        fh.write(data)


if __name__ == '__main__':
    main()
