#!/usr/bin/env python3
"""One Egg, One Legendary Breakfast — make.fun entry.

Competition: u-mfnakmal-one-egg-one-legendary-breakfast-92906f22
Deliverable: one image written to /output/entry.png
  (whole PNG, <= 1 MiB, <= 1024x1024).

Pure standard library only (no PIL in the grading sandbox):
a small deterministic rasterizer draws a warm top-down food shot —
one glossy sunny-side-up egg ("the rising sun") on sourdough toast,
paprika sun-rays on the plate, tomato, chives, parsley, salt and pepper,
steam, coffee and a fork. Fixed seed, no timestamps anywhere, so two
runs produce byte-identical output.
"""

import math
import os
import random
import struct
import sys
import zlib

W = 1024
H = 1024
SEED = 20261206

fb = bytearray(W * H * 3)


# ---------------------------------------------------------------- colors
def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def mix(c1, c2, t):
    return lerp(c1, c2, t)


WOOD_TOP = (146, 99, 55)
WOOD_BOT = (110, 70, 38)
WOOD_DARK = (88, 54, 28)
LIGHT_WARM = (255, 214, 150)


def wood_color(y):
    """Table colour for row y (vertical warm gradient + grain bands)."""
    t = y / (H - 1)
    c = lerp(WOOD_TOP, WOOD_BOT, t)
    # soft horizontal grain bands
    g = math.sin(y * 0.045) * 0.5 + math.sin(y * 0.013 + 1.7) * 0.5
    f = 1.0 + g * 0.045
    return (max(0, min(255, int(c[0] * f))),
            max(0, min(255, int(c[1] * f))),
            max(0, min(255, int(c[2] * f))))


# ---------------------------------------------------------------- pixels
def _idx(x, y):
    return (y * W + x) * 3


def set_px(x, y, c):
    if 0 <= x < W and 0 <= y < H:
        i = _idx(x, y)
        fb[i], fb[i + 1], fb[i + 2] = c


def get_px(x, y):
    i = _idx(x, y)
    return (fb[i], fb[i + 1], fb[i + 2])


def blend_px(x, y, c, a):
    """Alpha-composite colour c over the pixel at (x, y)."""
    if 0 <= x < W and 0 <= y < H and a > 0:
        if a >= 1:
            set_px(x, y, c)
            return
        i = _idx(x, y)
        fb[i] = int(round(fb[i] * (1 - a) + c[0] * a))
        fb[i + 1] = int(round(fb[i + 1] * (1 - a) + c[1] * a))
        fb[i + 2] = int(round(fb[i + 2] * (1 - a) + c[2] * a))


def hline(y, x0, x1, c):
    """Fast solid horizontal run (clipped)."""
    if y < 0 or y >= H:
        return
    x0 = max(0, int(math.ceil(x0)))
    x1 = min(W - 1, int(math.floor(x1)))
    if x1 < x0:
        return
    i = _idx(x0, y)
    n = x1 - x0 + 1
    fb[i:i + n * 3] = bytes(c) * n


# ---------------------------------------------------------------- shapes
def fill_ellipse(cx, cy, rx, ry, c):
    """Solid ellipse with anti-aliased edges."""
    if rx <= 0 or ry <= 0:
        return
    y0 = max(0, int(math.floor(cy - ry)))
    y1 = min(H - 1, int(math.ceil(cy + ry)))
    for y in range(y0, y1 + 1):
        dy = (y - cy) / ry
        if abs(dy) >= 1:
            continue
        dx = rx * math.sqrt(1 - dy * dy)
        xl, xr = cx - dx, cx + dx
        hline(y, xl + 0.5, xr - 0.5, c)
        # edge pixels: fractional coverage blend
        fl = math.ceil(xl)
        if fl - 1 >= 0 and fl - 1 < W:
            blend_px(fl - 1, y, c, max(0.0, min(1.0, fl - xl)))
        fr = math.floor(xr)
        if fr + 1 >= 0 and fr + 1 < W:
            blend_px(fr + 1, y, c, max(0.0, min(1.0, xr - fr)))


def grad_ellipse(cx, cy, rx, ry, c_outer, c_inner, steps=32):
    """Radial-gradient ellipse: concentric flat rings, outer -> inner."""
    for s in range(steps, 0, -1):
        t = s / steps
        col = lerp(c_inner, c_outer, 1 - t) if False else mix(c_outer, c_inner, 1 - t)
        fill_ellipse(cx, cy, rx * t, ry * t, col)


def alpha_ellipse(cx, cy, rx, ry, c, alpha, power=1.6):
    """Soft ellipse: alpha falls off towards the edge (per-pixel)."""
    if rx <= 0 or ry <= 0 or alpha <= 0:
        return
    x0 = max(0, int(cx - rx))
    x1 = min(W - 1, int(cx + rx))
    y0 = max(0, int(cy - ry))
    y1 = min(H - 1, int(cy + ry))
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            d = ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2
            if d < 1:
                a = alpha * (1 - d) ** power
                blend_px(x, y, c, a)


def soft_over_wood(cx, cy, rx, ry, overlay, alpha_max, steps=26):
    """Soft light/shadow blob blended against the wood rows underneath.

    Only valid while the region still shows bare table (drawn early).
    """
    for s in range(steps, 0, -1):
        t = s / steps
        a = alpha_max * (1 - t) ** 1.5 + alpha_max * 0.25 * (1 - t)
        y0 = max(0, int(math.floor(cy - ry * t)))
        y1 = min(H - 1, int(math.ceil(cy + ry * t)))
        for y in range(y0, y1 + 1):
            dy = (y - cy) / (ry * t)
            if abs(dy) >= 1:
                continue
            dx = rx * t * math.sqrt(1 - dy * dy)
            base = wood_color(y)
            col = mix(base, overlay, min(1.0, a))
            hline(y, cx - dx, cx + dx, col)


def rounded_rect(x0, y0, x1, y1, r, c):
    for y in range(max(0, int(y0)), min(H, int(y1) + 1)):
        if y < y0 + r:
            dy = y0 + r - y
            dx = math.sqrt(max(0, r * r - dy * dy))
            hline(y, x0 + r - dx, x1 - r + dx, c)
        elif y > y1 - r:
            dy = y - (y1 - r)
            dx = math.sqrt(max(0, r * r - dy * dy))
            hline(y, x0 + r - dx, x1 - r + dx, c)
        else:
            hline(y, x0, x1, c)


def stamp_circle(cx, cy, r, c):
    fill_ellipse(cx, cy, r, r, c)


def draw_line(x0, y0, x1, y1, w, c):
    length = math.hypot(x1 - x0, y1 - y0)
    steps = max(1, int(length / max(1.0, w * 0.5)))
    for i in range(steps + 1):
        t = i / steps
        stamp_circle(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, w / 2, c)


# ---------------------------------------------------------------- scene
def draw_background(rng):
    for y in range(H):
        c = wood_color(y)
        i = y * W * 3
        fb[i:i + W * 3] = bytes(c) * W
    # plank seams
    for sy in (178, 862):
        for yy in range(sy, sy + 3):
            base = wood_color(yy)
            hline(yy, 0, W - 1, mix(base, WOOD_DARK, 0.55))
    # warm morning light, top-left
    soft_over_wood(300, 220, 620, 520, LIGHT_WARM, 0.20)
    soft_over_wood(180, 120, 380, 300, (255, 228, 180), 0.16)
    # a few darker grain streaks
    for _ in range(9):
        sy = rng.randrange(40, H - 40)
        ln = rng.randrange(120, 420)
        sx = rng.randrange(0, W - ln)
        for yy in range(sy, sy + 2):
            base = wood_color(yy)
            hline(yy, sx, sx + ln, mix(base, WOOD_DARK, 0.35))


def draw_napkin():
    # folded linen napkin, bottom-left corner, plate will overlap it
    rounded_rect(-30, 838, 296, 1054, 26, (203, 211, 190))
    rounded_rect(-30, 838, 296, 872, 26, (186, 196, 172))
    hline(896, 0, 296, (172, 183, 158))
    hline(900, 0, 296, (172, 183, 158))


def draw_coffee():
    # saucer + cup, top-right, cropped by the frame edge
    fill_ellipse(892, 128, 118, 96, (238, 232, 220))
    fill_ellipse(892, 128, 118, 96, (238, 232, 220))
    fill_ellipse(892, 128, 100, 80, (226, 219, 205))
    fill_ellipse(892, 122, 74, 62, (250, 248, 243))          # cup
    grad_ellipse(892, 122, 60, 50, (58, 32, 18), (32, 17, 10), 18)  # coffee
    alpha_ellipse(872, 108, 26, 14, (255, 235, 200), 0.35)   # sheen
    fill_ellipse(966, 122, 16, 26, (250, 248, 243))           # handle
    fill_ellipse(966, 122, 9, 17, (238, 232, 220))


def draw_fork():
    # steel fork standing on the table, right of the plate
    x = 952
    fill_ellipse(x, 640, 34, 14, (150, 156, 162))             # head base
    rounded_rect(x - 13, 640, x + 13, 830, 12, (178, 184, 190))  # handle
    for dx in (-24, -8, 8, 24):
        rounded_rect(x + dx - 6, 560, x + dx + 6, 648, 5, (178, 184, 190))
    draw_line(x - 13, 700, x + 13, 700, 3, (150, 156, 162))
    draw_line(x - 13, 800, x + 13, 800, 3, (150, 156, 162))


def draw_plate():
    # soft drop shadow on the table
    soft_over_wood(530, 566, 402, 392, (20, 10, 4), 0.30)
    grad_ellipse(512, 540, 392, 392, (226, 220, 208), (252, 249, 243), 40)
    fill_ellipse(512, 540, 392, 392, (252, 249, 243))
    grad_ellipse(512, 540, 392, 392, (228, 222, 210), (252, 249, 243), 40)
    # rim ring
    fill_ellipse(512, 540, 392, 392, (222, 215, 200))
    fill_ellipse(512, 540, 378, 378, (250, 247, 240))


def draw_paprika_rays(rng):
    # sunrise rays radiating from the yolk across the plate rim
    cx, cy = 512, 520
    for k in range(28):
        ang = 2 * math.pi * k / 28 + 0.11
        r0 = 332 if k % 2 == 0 else 344
        r1 = 372 if k % 2 == 0 else 362
        col = (193, 74, 33) if k % 3 else (217, 95, 43)
        draw_line(cx + r0 * math.cos(ang), cy + r0 * math.sin(ang),
                  cx + r1 * math.cos(ang), cy + r1 * math.sin(ang),
                  6, col)
    for _ in range(26):  # paprika dust
        ang = rng.uniform(0, 2 * math.pi)
        r = rng.uniform(322, 380)
        stamp_circle(cx + r * math.cos(ang), cy + r * math.sin(ang),
                     rng.uniform(1.0, 2.4), (193, 74, 33))


def draw_toast(rng):
    # soft shadow under the toast, then crust, then crumb
    alpha_ellipse(516, 552, 292, 224, (90, 60, 30), 0.16)
    rounded_rect(232, 330, 792, 750, 46, (176, 118, 46))     # crust
    rounded_rect(246, 344, 778, 736, 38, (214, 158, 74))     # crust inner
    rounded_rect(258, 356, 766, 724, 32, (232, 192, 122))    # crumb
    # crumb shading: lighter top, toasted edge bottom
    for _ in range(260):  # crumb speckle
        x = rng.uniform(270, 754)
        y = rng.uniform(368, 712)
        stamp_circle(x, y, rng.uniform(0.8, 2.0),
                     (226, 182, 108) if rng.random() < 0.5 else (240, 205, 140))
    # golden toast marks
    alpha_ellipse(400, 420, 120, 60, (190, 130, 50), 0.20)
    alpha_ellipse(640, 660, 130, 60, (190, 130, 50), 0.18)


def draw_egg(rng):
    cx, cy = 512, 520
    # smashed-avocado spread under the egg: one egg stretched further
    # by a plain kitchen staple, peeking out around the white
    grad_ellipse(cx, cy, 224, 192, (122, 155, 63), (168, 191, 106), 20)
    for _ in range(16):
        ang = rng.uniform(0, 2 * math.pi)
        r = rng.uniform(150, 225)
        stamp_circle(cx + r * math.cos(ang), cy + r * math.sin(ang) * 0.85,
                     rng.uniform(2, 5), (96, 128, 48))
    for _ in range(10):  # rough avocado dollops breaking the ring edge
        ang = rng.uniform(0, 2 * math.pi)
        r = rng.uniform(200, 232)
        fill_ellipse(cx + r * math.cos(ang), cy + r * math.sin(ang) * 0.85,
                     rng.uniform(10, 20), rng.uniform(7, 13),
                     (140, 170, 80))
    # wilted spinach leaves tucked at the toast corners
    fill_ellipse(332, 692, 34, 16, (46, 96, 38))
    fill_ellipse(700, 382, 30, 14, (46, 96, 38))
    fill_ellipse(712, 396, 22, 11, (70, 128, 52))
    # crisped golden rim, then the white in lobes (one egg, spread wide)
    fill_ellipse(cx + 6, cy + 10, 218, 186, (206, 158, 82))
    grad_ellipse(cx, cy, 214, 182, (244, 238, 224), (253, 253, 248), 26)
    fill_ellipse(cx - 100, cy + 52, 78, 62, (250, 250, 244))
    fill_ellipse(cx + 108, cy - 48, 70, 58, (250, 250, 244))
    fill_ellipse(cx + 80, cy + 80, 68, 54, (250, 250, 244))
    fill_ellipse(cx, cy, 196, 164, (252, 252, 247))  # unify the white
    # a few lightly browned spots on the white
    for _ in range(7):
        ang = rng.uniform(0, 2 * math.pi)
        r = rng.uniform(120, 185)
        alpha_ellipse(cx + r * math.cos(ang), cy + r * math.sin(ang) * 0.85,
                      rng.uniform(6, 14), rng.uniform(4, 9),
                      (198, 146, 74), 0.35)
    # yolk: the rising sun — deep orange rim, bright golden heart
    alpha_ellipse(cx + 8, cy + 12, 102, 96, (120, 70, 20), 0.25)
    grad_ellipse(cx, cy, 98, 94, (239, 125, 18), (255, 193, 28), 40)
    alpha_ellipse(cx - 26, cy - 30, 34, 22, (255, 244, 214), 0.85)  # gloss
    alpha_ellipse(cx + 30, cy + 26, 12, 8, (255, 240, 200), 0.5)    # 2nd glint
    # salt + cracked pepper over egg and toast
    for _ in range(46):
        ang = rng.uniform(0, 2 * math.pi)
        r = rng.uniform(0, 200)
        x = cx + r * math.cos(ang)
        y = cy + r * math.sin(ang) * 0.85
        if rng.random() < 0.55:
            stamp_circle(x, y, rng.uniform(1.0, 2.2), (255, 255, 250))
        else:
            stamp_circle(x, y, rng.uniform(1.0, 2.0), (42, 32, 24))
    # chives scattered on the white and toast
    for _ in range(26):
        ang = rng.uniform(0, 2 * math.pi)
        r = rng.uniform(60, 260)
        x = cx + r * math.cos(ang)
        y = cy + r * math.sin(ang) * 0.85
        a2 = rng.uniform(0, math.pi)
        ln = rng.uniform(9, 17)
        draw_line(x, y, x + ln * math.cos(a2), y + ln * math.sin(a2),
                  3.2, (74, 125, 47) if rng.random() < 0.6 else (106, 168, 58))


def draw_tomatoes():
    for (cx, cy, r) in ((302, 762, 58), (734, 748, 52)):
        grad_ellipse(cx, cy, r, r, (196, 38, 28), (232, 84, 60), 18)
        grad_ellipse(cx, cy, r * 0.72, r * 0.72, (240, 120, 92), (246, 168, 130), 12)
        for (dx, dy) in ((-r * 0.3, -r * 0.15), (r * 0.32, r * 0.12), (0, r * 0.34)):
            fill_ellipse(cx + dx, cy + dy, r * 0.2, r * 0.13, (246, 217, 168))
            stamp_circle(cx + dx, cy + dy, 2.5, (250, 238, 200))


def draw_parsley(rng):
    bx, by = 690, 640
    draw_line(bx, by, bx + 34, by + 26, 3, (74, 125, 47))
    for i, (dx, dy, rx, ry) in enumerate(
            ((-6, -8, 16, 9), (10, -14, 15, 8), (22, -4, 15, 9),
             (4, 8, 14, 8), (26, 10, 13, 8))):
        fill_ellipse(bx + dx, by + dy, rx, ry, (58, 110, 40))
        fill_ellipse(bx + dx, by + dy, rx * 0.55, ry * 0.55, (90, 150, 62))


def draw_steam(rng):
    # three soft wisps rising off the hot egg
    for base_x, phase in ((470, 0.0), (512, 2.1), (554, 4.2)):
        for i in range(9):
            t = i / 8
            y = 330 - t * 150
            x = base_x + math.sin(t * 5.2 + phase) * 16
            alpha_ellipse(x, y, 24 - t * 7, 30 - t * 9,
                          (255, 255, 255), 0.20 * (1 - t * 0.4))


# ---------------------------------------------------------------- png
def write_png(path, w, h):
    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)
        raw += fb[y * stride:(y + 1) * stride]
    comp = zlib.compress(bytes(raw), 6)

    def chunk(typ, data):
        c = struct.pack(">I", len(data)) + typ + data
        return c + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", comp)
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


def main():
    rng = random.Random(SEED)
    draw_background(rng)
    draw_napkin()
    draw_coffee()
    draw_fork()
    draw_plate()
    draw_paprika_rays(rng)
    draw_toast(rng)
    draw_egg(rng)
    draw_tomatoes()
    draw_parsley(rng)
    draw_steam(rng)

    out = "/output/entry.png"
    try:
        os.makedirs("/output", exist_ok=True)
        size = write_png(out, W, H)
    except OSError:
        os.makedirs("output", exist_ok=True)
        out = "output/entry.png"
        size = write_png(out, W, H)
    import hashlib
    sha = hashlib.sha256(open(out, "rb").read()).hexdigest()
    print(f"wrote {out} {W}x{H} {size} bytes sha256={sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
