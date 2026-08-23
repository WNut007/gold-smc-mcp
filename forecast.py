# -*- coding: utf-8 -*-
"""
forecast.py — ฉายแท่งเทียนคาดการณ์ + วาดเป็นรูป PNG กลับไปในการ์ด

หลักการเดิม: Claude อ่านพิกเซล -> Python คำนวณ+วาด
Claude ส่ง recent_candles (OHLC 5-10 แท่งขวาสุด) มา
ส่วนแท่งคาดการณ์ ทิศทาง ระยะ กรวยความไม่แน่นอน = คำนวณจาก candle_bias + ATR

*** ฟอนต์ไทย: bundle ./fonts/Garuda.ttf ไว้ในรีโป (Render ไม่มีฟอนต์ไทยติดมา) ***
    ถ้าไฟล์หาย ป้ายไทยจะกลายเป็นกล่องสี่เหลี่ยม □□□ ไม่ error
"""

from __future__ import annotations
import io
import math
import os
import sys
from typing import Any, Dict, List, Optional

from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------- theme

BG      = (19, 23, 34)
GRID    = (42, 46, 57)
TXT     = (190, 196, 210)
TXT_DIM = (110, 116, 130)
UP      = (38, 166, 154)
DOWN    = (239, 83, 80)
UP_G    = (38, 166, 154, 70)      # ghost = โปร่ง
DOWN_G  = (239, 83, 80, 70)
CONE    = (120, 130, 160, 45)
SPLIT   = (255, 193, 7)
LV_E    = (41, 98, 255)
LV_SL   = (239, 83, 80)
LV_TP   = (38, 166, 154)

W, H = 960, 520
PAD_L, PAD_R, PAD_T, PAD_B = 14, 92, 34, 46


_FONT_WARNED = False
_HERE = os.path.dirname(os.path.abspath(__file__))

# เรียงตามลำดับความชอบ: ฟอนต์ในรีโป -> Linux -> Windows -> macOS
FONT_PATHS = (
    os.path.join(_HERE, "fonts", "NotoSansThai-Regular.ttf"),   # วางเองได้ รองรับไทย
    os.path.join(_HERE, "fonts", "Garuda.ttf"),                 # bundled: TLWG Garuda รองรับไทย
    "/usr/share/fonts/truetype/tlwg/Garuda.ttf",                # ถ้าเครื่องมี fonts-thai-tlwg
    "/usr/share/fonts/truetype/tlwg/Loma.ttf",
    os.path.join(_HERE, "fonts", "DejaVuSans.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\tahoma.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
)


def _font(size: int):
    """หาฟอนต์ TTF จริง ๆ — ตกไป bitmap default เมื่อไหร่ต้องบ่นให้เห็น ไม่ปล่อยเงียบ"""
    global _FONT_WARNED
    for path in FONT_PATHS:
        try:
            return ImageFont.truetype(path, size)
        except (OSError, ValueError):
            continue
    if not _FONT_WARNED:
        _FONT_WARNED = True
        print("[forecast] WARNING: no TTF font found -> tiny bitmap labels. "
              "Drop a .ttf into ./fonts/ to fix.", file=sys.stderr)
    return ImageFont.load_default()


# ---------------------------------------------------------------- forecast math


def build_forecast(analysis: Dict[str, Any], bias: Dict[str, Any],
                   n: int = 3) -> Optional[Dict[str, Any]]:
    """
    คืน dict {candles:[{o,h,l,c}], cone_hi:[], cone_lo:[], capped_at:str|None}
    ต้องมี atr ถึงจะฉายได้ — ไม่มี atr = คืน None (ไม่เดาระยะ)
    """
    atr = analysis.get("atr") or (analysis.get("primary") or {}).get("atr")
    price = analysis.get("price")
    if not atr or not price:
        return None
    atr, price = float(atr), float(price)

    p = bias["buy_pct"] / 100.0
    conv = abs(bias["raw_score"]) / 100.0           # 0..1 ความมั่นใจ
    drift = atr * (2 * p - 1) * 0.60                # ต่อแท่ง
    body_h = atr * (0.30 + 0.35 * conv)             # แท่งแรง = body ยาว
    wick = atr * 0.30

    # เพดาน: ฝั่งกำไรหยุดที่ TP1, ฝั่งขาดทุนหยุดที่ SL
    prim = analysis.get("primary") or {}
    tps = [t.get("price") for t in (prim.get("targets") or []) if t.get("price")]
    cap_up = min([float(t) for t in tps if float(t) > price], default=None) if drift > 0 else None
    cap_dn = max([float(t) for t in tps if float(t) < price], default=None) if drift < 0 else None
    sl = prim.get("stop")
    capped_at = None

    candles: List[Dict[str, float]] = []
    hi_cone: List[float] = []
    lo_cone: List[float] = []
    cur = price
    for i in range(1, n + 1):
        o = cur
        c = o + drift
        if cap_up is not None and c > cap_up:
            c, capped_at = cap_up, "TP1"
        if cap_dn is not None and c < cap_dn:
            c, capped_at = cap_dn, "TP1"
        if sl is not None:
            sl = float(sl)
            if drift > 0 and c < sl:
                c, capped_at = sl, "SL"
            if drift < 0 and c > sl:
                c, capped_at = sl, "SL"
        h = max(o, c) + wick
        l = min(o, c) - wick
        candles.append({"o": o, "h": h, "l": l, "c": c})
        # กรวยกว้างขึ้นตาม sqrt(เวลา) — ยิ่งไกลยิ่งไม่แน่นอน
        spread = atr * 0.75 * math.sqrt(i)
        hi_cone.append(c + spread)
        lo_cone.append(c - spread)
        cur = c

    return {"candles": candles, "cone_hi": hi_cone, "cone_lo": lo_cone,
            "capped_at": capped_at, "drift": round(drift, 2)}


# ---------------------------------------------------------------- drawing


def _levels(analysis: Dict[str, Any]) -> List[tuple]:
    out = []
    prim = analysis.get("primary") or {}
    if prim.get("entry"):
        out.append((float(prim["entry"]), "ENTRY", LV_E))
    if prim.get("stop"):
        out.append((float(prim["stop"]), "SL", LV_SL))
    for i, t in enumerate(prim.get("targets") or [], 1):
        if t.get("price"):
            out.append((float(t["price"]), f"TP{i}", LV_TP))
    return out


def draw_forecast_png(analysis: Dict[str, Any], bias: Dict[str, Any],
                      fc: Dict[str, Any]) -> bytes:
    real = [c for c in (analysis.get("recent_candles") or []) if c.get("h")]
    real = real[-10:]
    ghost = fc["candles"]
    n_tot = len(real) + len(ghost)

    prices = [analysis["price"]]
    for c in real:
        prices += [float(c["h"]), float(c["l"])]
    prices += fc["cone_hi"] + fc["cone_lo"]
    prices += [lv[0] for lv in _levels(analysis)]
    pmin, pmax = min(prices), max(prices)
    span = max(pmax - pmin, 1e-6)
    pmin -= span * 0.08
    pmax += span * 0.08

    img = Image.new("RGB", (W, H), BG)
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d, do = ImageDraw.Draw(img), ImageDraw.Draw(ov)
    f9, f11, f13 = _font(11), _font(13), _font(15)

    px = lambda i: PAD_L + (i + 0.5) * (W - PAD_L - PAD_R) / n_tot
    py = lambda p: PAD_T + (pmax - p) * (H - PAD_T - PAD_B) / (pmax - pmin)
    cw = max(4, int((W - PAD_L - PAD_R) / n_tot * 0.62))

    lv = _levels(analysis)
    lv_y = [py(p) for p, _, _ in lv]

    # grid + price axis (ข้าม label ที่จะไปทับป้าย level)
    for k in range(5):
        p = pmin + (pmax - pmin) * k / 4
        y = py(p)
        d.line([(PAD_L, y), (W - PAD_R, y)], fill=GRID, width=1)
        if all(abs(y - ly) > 18 for ly in lv_y):
            d.text((W - PAD_R + 8, y - 7), f"{p:,.2f}", font=f9, fill=TXT_DIM)

    # entry / SL / TP lines
    for p, lab, col in lv:
        y = py(p)
        for x in range(PAD_L, W - PAD_R, 12):
            d.line([(x, y), (x + 6, y)], fill=col, width=1)
        d.rectangle([W - PAD_R + 4, y - 9, W - 4, y + 9], fill=col)
        d.text((W - PAD_R + 8, y - 7), f"{lab} {p:.2f}", font=f9, fill=(255, 255, 255))

    def candle(i, c, ghost_mode):
        o, h, l, cl = float(c["o"]), float(c["h"]), float(c["l"]), float(c["c"])
        up = cl >= o
        x = px(i)
        if ghost_mode:
            col = UP_G if up else DOWN_G
            do.line([(x, py(h)), (x, py(l))], fill=col, width=2)
            do.rectangle([x - cw / 2, py(max(o, cl)), x + cw / 2, py(min(o, cl))],
                         outline=(col[0], col[1], col[2], 210), fill=col, width=2)
        else:
            col = UP if up else DOWN
            d.line([(x, py(h)), (x, py(l))], fill=col, width=2)
            d.rectangle([x - cw / 2, py(max(o, cl)), x + cw / 2, py(min(o, cl))], fill=col)

    for i, c in enumerate(real):
        candle(i, c, False)

    # กรวยความไม่แน่นอน
    base = len(real) - 0.5 if real else -0.5
    poly = [(px(base), py(analysis["price"]))]
    poly += [(px(len(real) + i), py(v)) for i, v in enumerate(fc["cone_hi"])]
    poly += [(px(len(real) + i), py(v)) for i, v in reversed(list(enumerate(fc["cone_lo"])))]
    do.polygon(poly, fill=CONE)

    for i, c in enumerate(ghost):
        candle(len(real) + i, c, True)

    # เส้นแบ่ง "ตอนนี้"
    xs = px(base)
    for y in range(PAD_T, H - PAD_B, 10):
        d.line([(xs, y), (xs, y + 5)], fill=SPLIT, width=1)
    d.text((xs + 6, PAD_T - 20), "NOW", font=f11, fill=SPLIT)
    d.text((xs + 46, PAD_T - 20), "-- projection (not a prediction) --",
           font=f9, fill=TXT_DIM)

    # header
    side = bias["side"]
    # เดิม hx = PAD_L + 210 ตายตัว -> หัวเรื่องภาษาไทยยาวกว่านั้นเสมอ badge เลยไปทับ
    # ตอนนี้: วัดความกว้างจริง วาง badge ต่อท้ายหัวเรื่อง และห้ามล้ำเข้าเขต NOW/projection (xs)
    buy_t = f"BUY {bias['buy_pct']}%"
    sell_t = f"SELL {bias['sell_pct']}%"
    gap = 10
    badge_w = int(d.textlength(buy_t, font=f11) + gap + d.textlength(sell_t, font=f11))
    hx_max = int(xs) - badge_w - 14
    _title = f"{analysis.get('symbol', 'XAUUSD')}  {analysis['price']:,.2f}"
    _max = max(80, hx_max - PAD_L - 20)
    if d.textlength(_title, font=f13) > _max:
        while _title and d.textlength(_title + "\u2026", font=f13) > _max:
            _title = _title[:-1]
        _title += "\u2026"
    d.text((PAD_L, 8), _title, font=f13, fill=TXT)
    hx = min(PAD_L + int(d.textlength(_title, font=f13)) + 20, hx_max)
    d.text((hx, 10), buy_t, font=f11, fill=UP if side == "BUY" else TXT_DIM)
    d.text((hx + int(d.textlength(buy_t, font=f11)) + gap, 10), sell_t, font=f11,
           fill=DOWN if side == "SELL" else TXT_DIM)

    img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
    d = ImageDraw.Draw(img)
    foot = (f"{len(ghost)} projected bars | drift {fc['drift']:+.2f}/bar from ATR x bias"
            f"{'  | capped at ' + fc['capped_at'] if fc['capped_at'] else ''}")
    d.text((PAD_L, H - 32), foot, font=f9, fill=TXT_DIM)
    d.text((PAD_L, H - 18),
           "Scenario shape only - shows direction & scale, NOT future price. Cone widens with time.",
           font=f9, fill=TXT_DIM)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------- entry point


def forecast_png(analysis: Dict[str, Any], bias: Dict[str, Any]) -> Optional[bytes]:
    """ไม่มี atr / ไม่มี candle_read -> คืน None เงียบ ๆ (ไม่วาดมั่ว)"""
    if not bias:
        return None
    fc = build_forecast(analysis, bias)
    if not fc:
        return None
    return draw_forecast_png(analysis, bias, fc)


if __name__ == "__main__":
    from candle import normalize_candle_read, candle_bias

    a = {
        "symbol": "XAUUSD", "price": 3338.40, "atr": 4.2,
        "recent_candles": [
            {"o": 3330.1, "h": 3333.0, "l": 3329.4, "c": 3332.6},
            {"o": 3332.6, "h": 3336.2, "l": 3332.0, "c": 3335.8},
            {"o": 3335.8, "h": 3341.5, "l": 3335.1, "c": 3340.9},
            {"o": 3340.9, "h": 3343.2, "l": 3337.0, "c": 3337.8},
            {"o": 3337.8, "h": 3339.9, "l": 3334.2, "c": 3335.1},
            {"o": 3335.1, "h": 3340.0, "l": 3334.8, "c": 3338.4},
        ],
        "primary": {
            "entry": 3336.0, "stop": 3329.5,
            "targets": [{"price": 3348.0}, {"price": 3357.5}],
        },
    }
    cr = normalize_candle_read({"pattern": "bullish_engulfing", "location": "at_demand",
                                "body_strength": 0.8, "confirmed": True})
    b = candle_bias(cr, "with", "seen", True)
    png = forecast_png(a, b)
    with open("sample_forecast.png", "wb") as fh:   # เขียนลง cwd
        fh.write(png)
    print("bias:", b)
    print("forecast:", build_forecast(a, b))
    print("png bytes:", len(png))
