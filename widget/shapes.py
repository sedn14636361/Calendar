"""縁のなめらかな丸・角丸長方形を、画像として作る小さな道具。

tkinter の Canvas は図形の縁をなめらかにしない（ギザギザになる）ので、
丸い印・チェックの印・ボタンの角丸長方形は、ここで画素を計算して PNG の画像にしてから置く。
追加のライブラリは使わない（標準の zlib と base64 だけ）。

形は「縁からの距離」（内側が負）で表し、縁の 1 画素ぶんをなめらかに混ぜてギザギザを消す。
"""
import base64
import math
import struct
import zlib

import tkinter as tk


# ---------- 色 ----------

def rgb(h):
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def hexc(c):
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(round(v)))) for v in c)


def lerp(a, b, t):
    """2 つの色（#RRGGBB）の間の色。t=0 で a、t=1 で b"""
    ca, cb = rgb(a), rgb(b)
    return hexc(tuple(x + (y - x) * t for x, y in zip(ca, cb)))


# ---------- 距離 ----------

def sd_round_rect(px, py, x0, y0, x1, y1, r):
    """角丸の長方形の縁からの距離（内側が負）"""
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    hw, hh = (x1 - x0) / 2.0, (y1 - y0) / 2.0
    r = min(r, hw, hh)
    qx = abs(px - cx) - hw + r
    qy = abs(py - cy) - hh + r
    ox, oy = max(qx, 0.0), max(qy, 0.0)
    return math.sqrt(ox * ox + oy * oy) + min(max(qx, qy), 0.0) - r


def sd_segment(px, py, ax, ay, bx, by):
    """線分からの距離（太さなし）"""
    vx, vy = bx - ax, by - ay
    wx, wy = px - ax, py - ay
    t = max(0.0, min(1.0, (wx * vx + wy * vy) / (vx * vx + vy * vy or 1.0)))
    dx, dy = wx - vx * t, wy - vy * t
    return math.sqrt(dx * dx + dy * dy)


# ---------- 画像 ----------

class Raster:
    """RGB の画素の並び。描いてから photo() で tkinter の画像にする"""

    def __init__(self, w, h, bg):
        self.w, self.h = max(1, int(w)), max(1, int(h))
        self.buf = bytearray(bytes(rgb(bg)) * (self.w * self.h))

    def fill(self, sd, color):
        """距離の関数 sd(x, y) の内側を color で塗る（縁はなめらかに）"""
        c = rgb(color)
        b = self.buf
        i = 0
        for y in range(self.h):
            py = y + 0.5
            for x in range(self.w):
                d = sd(x + 0.5, py)
                if d < 0.5:
                    a = 1.0 if d <= -0.5 else 0.5 - d
                    for k in range(3):
                        b[i + k] = int(b[i + k] + (c[k] - b[i + k]) * a + 0.5)
                i += 3

    def png(self):
        w, h, b = self.w, self.h, self.buf
        stride = w * 3
        raw = b"".join(b"\x00" + bytes(b[y * stride:(y + 1) * stride]) for y in range(h))

        def chunk(tag, data):
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))

    def photo(self, master):
        return tk.PhotoImage(master=master, data=base64.b64encode(self.png()).decode("ascii"), format="png")


def circle(master, size, bg, fill=None, ring=None, ring_w=1.0, check=None, check_w=1.6, scale=1.0):
    """丸い印（塗り・輪・チェック付き）。size は画素の一辺"""
    r = Raster(size, size, bg)
    c = size / 2.0
    rad = (size / 2.0 - 0.75) * scale
    if fill:
        r.fill(lambda x, y: math.hypot(x - c, y - c) - rad, fill)
    if ring:
        rr = rad - ring_w / 2.0
        r.fill(lambda x, y: abs(math.hypot(x - c, y - c) - rr) - ring_w / 2.0, ring)
    if check:
        k = size / 18.0
        p = [(5 * k, 9.5 * k), (8 * k, 12.5 * k), (13.5 * k, 6 * k)]
        half = check_w / 2.0
        r.fill(lambda x, y: min(sd_segment(x, y, *p[0], *p[1]), sd_segment(x, y, *p[1], *p[2])) - half, check)
    return r.photo(master)


def moon(master, size, bg, age, synodic=29.530588853, lit="#FFFFFF", dark="#4A4A4A", ring="#9A9A9A", south=False):
    """月の満ち欠けの絵（白黒だけ）。影の部分は濃い灰色、明るい部分は白で、外周に細い灰色の縁。
       北半球では、満ちていくときは右側から明るくなる（南半球は左右が逆）"""
    import math
    r = Raster(size, size, bg)
    c = size / 2.0
    rad = c - 0.5
    inner = rad - max(1.0, size / 30.0)             # 縁の内側
    r.fill(lambda x, y: math.hypot(x - c, y - c) - rad, ring)
    r.fill(lambda x, y: math.hypot(x - c, y - c) - inner, dark)
    k = math.cos(2 * math.pi * age / synodic)       # 新月 1 → 半月 0 → 満月 -1
    waxing = age < synodic / 2
    if south:
        waxing = not waxing

    def sd(x, y):
        dx, dy = x - c, y - c
        disk = math.hypot(dx, dy) - inner
        edge = k * math.sqrt(max(0.0, inner * inner - dy * dy))   # 明暗の境目（だ円）の x
        side = (edge - dx) if waxing else (dx + edge)
        return max(disk, side)
    if k < 0.999:
        r.fill(sd, lit)
    return r.photo(master)

def rrect(master, w, h, radius, bg, fill=None, border=None, border_w=1.0):
    """角丸長方形（塗り・枠）"""
    r = Raster(w, h, bg)
    m = 0.5                                     # 縁を画素の内側に収める
    if fill:
        r.fill(lambda x, y: sd_round_rect(x, y, m, m, w - m, h - m, radius), fill)
    if border:
        r.fill(lambda x, y: abs(sd_round_rect(x, y, m, m, w - m, h - m, radius) + border_w / 2.0) - border_w / 2.0,
               border)
    return r.photo(master)


def plus(master, size, bg, color, arm, width=1.6):
    """「+」の印。縦と横の線は、画像のちょうど真ん中で交わる（端は丸い）"""
    r = Raster(size, size, bg)
    c = size / 2.0
    half = width / 2.0
    r.fill(lambda x, y: min(sd_segment(x, y, c - arm, c, c + arm, c),
                            sd_segment(x, y, c, c - arm, c, c + arm)) - half, color)
    return r.photo(master)
