# -*- coding: utf-8 -*-
"""
candle.py — Candle pattern reading -> deterministic BUY/SELL %
สำหรับ gold-smc MCP server

หลักการ: Claude อ่านพิกเซล (pattern / location / body / confirmed)
         Python คำนวณ % (ตารางน้ำหนักตายตัว ผลลัพธ์ reproducible)

drop ไฟล์นี้ไว้ข้าง mcp_server.py แล้ว `from candle import ...`
"""

from __future__ import annotations
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------- tables

PATTERN_SCORE: Dict[str, int] = {
    "bullish_engulfing": +25, "bearish_engulfing": -25,
    "morning_star": +25,      "evening_star": -25,
    "hammer": +20,            "shooting_star": -20,
    "three_white_soldiers": +20, "three_black_crows": -20,
    "marubozu_bull": +18,     "marubozu_bear": -18,
    "piercing_line": +15,     "dark_cloud_cover": -15,
    "tweezer_bottom": +12,    "tweezer_top": -12,
    "doji": 0, "inside_bar": 0, "none": 0,
}

PATTERN_TH: Dict[str, str] = {
    "bullish_engulfing": "Bullish Engulfing (กลืนขาขึ้น)",
    "bearish_engulfing": "Bearish Engulfing (กลืนขาลง)",
    "morning_star": "Morning Star (ดาวรุ่ง)",
    "evening_star": "Evening Star (ดาวค่ำ)",
    "hammer": "Hammer (ค้อน)",
    "shooting_star": "Shooting Star (ดาวตก)",
    "three_white_soldiers": "Three White Soldiers (ทหารขาว 3 นาย)",
    "three_black_crows": "Three Black Crows (อีกาดำ 3 ตัว)",
    "marubozu_bull": "Bullish Marubozu (body เต็มขาขึ้น)",
    "marubozu_bear": "Bearish Marubozu (body เต็มขาลง)",
    "piercing_line": "Piercing Line (แทงทะลุขึ้น)",
    "dark_cloud_cover": "Dark Cloud Cover (เมฆดำคลุม)",
    "tweezer_bottom": "Tweezer Bottom (ก้นคีม)",
    "tweezer_top": "Tweezer Top (ยอดคีม)",
    "doji": "Doji (ลังเล)",
    "inside_bar": "Inside Bar (บีบตัว)",
    "none": "ไม่เข้าเกณฑ์ pattern ใด",
}

# กลางทาง = ทอนแรงทิ้ง 60% -> บังคับกฎ "ไม่ไล่ราคา" ให้เป็นตัวเลข
LOCATION_MULT: Dict[str, float] = {
    "at_demand": 1.0, "at_supply": 1.0, "at_ob": 1.0,
    "at_fvg": 0.9, "mid_move": 0.4,
}

LOCATION_TH: Dict[str, str] = {
    "at_demand": "ที่โซน Demand", "at_supply": "ที่โซน Supply",
    "at_ob": "ที่ Order Block", "at_fvg": "ที่ FVG",
    "mid_move": "กลางทาง (ไม่ใช่โซน)",
}

# ---------------------------------------------------------------- normalize


def normalize_candle_read(cr: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """บังคับให้ค่าที่ Claude ส่งมาอยู่ในลิสต์ที่อนุญาต — ค่าแปลกปลอม = ทิ้ง ไม่เดา"""
    if not cr:
        return None
    pattern = str(cr.get("pattern") or "none").strip().lower()
    if pattern not in PATTERN_SCORE:
        pattern = "none"
    location = str(cr.get("location") or "mid_move").strip().lower()
    if location not in LOCATION_MULT:
        location = "mid_move"
    try:
        body = float(cr.get("body_strength") if cr.get("body_strength") is not None else 0.0)
    except (TypeError, ValueError):
        body = 0.0
    body = max(0.0, min(1.0, body))
    return {
        "pattern": pattern,
        "location": location,
        "body_strength": round(body, 2),
        "confirmed": bool(cr.get("confirmed", False)),
        "htf_align": cr.get("htf_align"),
        "sweep": cr.get("sweep"),
        "in_kill_zone": cr.get("in_kill_zone"),
    }


# ---------------------------------------------------------------- context

NEUTRAL_PATTERNS = ("doji", "inside_bar", "none")

_KZ_OUT = ("นอก", "ตลาดปิด", "ปิดตลาด", "สุดสัปดาห์", "weekend", "closed", "นอกเวลา")
_KZ_IN = ("kill zone", "killzone", "london", "ลอนดอน", "new york", "นิวยอร์ก",
          "overlap", "โอเวอร์แลป", "ny session")


def pattern_sign(pattern: str) -> int:
    """+1 bullish / -1 bearish / 0 = ไม่มีสัญญาณแท่งเทียน (doji, inside_bar, none)"""
    base = PATTERN_SCORE.get(pattern, 0)
    return 1 if base > 0 else (-1 if base < 0 else 0)


def _htf_align(analysis: Dict[str, Any], sign: int) -> Optional[str]:
    """
    with/against จาก htf_trend ซึ่งเป็นฟิลด์บังคับของ Analysis อยู่แล้ว
    -> ไม่ต้องพึ่งการ match คำไทยใน reading (เปราะมาก พลาดเงียบ ๆ)
    fallback: dir ของแถว confluence ที่ชื่อมี 'htf'
    """
    if sign == 0:
        return None
    trend = str(analysis.get("htf_trend") or "").strip().lower()
    if trend not in ("up", "down"):
        for row in (analysis.get("confluence") or []):
            if "htf" not in str(row.get("signal", "")).lower():
                continue
            d = str(row.get("dir", "")).strip().lower()
            if d in ("up", "down"):
                trend = d
                break
            read = str(row.get("reading", ""))
            if "สวน" in read:
                return "against"
            if "ตาม" in read:
                return "with"
    if trend == "up":
        return "with" if sign > 0 else "against"
    if trend == "down":
        return "with" if sign < 0 else "against"
    return None


def _sweep_from_confluence(analysis: Dict[str, Any]) -> Optional[str]:
    for row in (analysis.get("confluence") or []):
        sig = str(row.get("signal", "")).lower()
        if "sweep" not in sig and "liquid" not in sig:
            continue
        read = str(row.get("reading", ""))
        low = read.lower()
        # เช็คเชิงลบก่อนเสมอ — "ไม่เห็น sweep" มีคำว่า "เห็น sweep" ซ่อนอยู่ข้างใน
        if any(k in read for k in ("ยังไม่", "ไม่เห็น", "ไม่มี")) or "not yet" in low:
            return "waiting" if ("รอ" in read or "ยังไม่" in read) else "none"
        if any(k in read for k in ("เห็น", "เกิด", "กวาด")) or any(k in low for k in ("seen", "swept")):
            return "seen"
        if "รอ" in read or "waiting" in low:
            return "waiting"
    return None


def _kill_zone_from_confluence(analysis: Dict[str, Any]) -> Optional[bool]:
    for row in (analysis.get("confluence") or []):
        sig = str(row.get("signal", "")).lower()
        if "session" not in sig and "kill" not in sig and "เวลา" not in sig:
            continue
        read = str(row.get("reading", ""))
        low = read.lower()
        if any(k in low for k in _KZ_OUT):
            return False
        if any(k in low for k in _KZ_IN):
            return True
    return None


def resolve_context(analysis: Dict[str, Any],
                    cr: Dict[str, Any]) -> Tuple[str, str, bool, List[str]]:
    """
    หา htf_align / sweep / in_kill_zone
    ลำดับ: ค่าที่ส่งมาตรง ๆ -> โครงสร้าง (htf_trend / dir) -> คำในแถว confluence -> default
    default ต้อง "ทำให้แย่ลง" เสมอ (silent failure ห้ามทำให้ % ดูดีขึ้น)
    """
    notes: List[str] = []
    sign = pattern_sign(cr["pattern"])

    htf = cr.get("htf_align")
    if htf not in ("with", "against", "unconfirmed"):
        htf = _htf_align(analysis, sign)

    sweep = cr.get("sweep")
    if sweep not in ("seen", "waiting", "none"):
        sweep = _sweep_from_confluence(analysis)

    kz = cr.get("in_kill_zone")
    if kz is None:
        kz = _kill_zone_from_confluence(analysis)

    if sign == 0:
        notes.append("pattern เป็นกลาง → ไม่นับ HTF/sweep/session เป็น edge")
    if htf not in ("with", "against", "unconfirmed"):
        htf = "unconfirmed"
        if sign != 0:
            notes.append("HTF ไม่ระบุ → นับเป็น 'ยังไม่ยืนยัน'")
    if sweep not in ("seen", "waiting", "none"):
        sweep = "none"
        if sign != 0:
            notes.append("Sweep ไม่ระบุ → นับเป็น 'ไม่เห็น'")
    if kz is None:
        kz = False
        if sign != 0:
            notes.append("Session ไม่ระบุ → นับเป็น 'นอก kill zone'")
    return htf, sweep, bool(kz), notes


# ---------------------------------------------------------------- scoring


def candle_bias(cr: Dict[str, Any], htf_align: str, sweep: str,
                in_kill_zone: bool) -> Dict[str, Any]:
    """
    ลำดับการคิด (สำคัญ — อย่าสลับ):
      1. base จาก pattern
      2. คูณ location  (mid_move ทอน 60%)
      3. บวก/ลบ context ตาม sign ของ pattern
      4. แท่งยังไม่ปิด -> ทอน 40%
      5. clamp -100..100 -> map เป็น % -> cap ฝั่งสวน HTF
    """
    p = cr["pattern"]
    base = PATTERN_SCORE[p]
    score = base * LOCATION_MULT[cr["location"]]
    # pattern เป็นกลาง (doji / inside_bar / none) = ไม่มีสัญญาณ
    # -> sign = 0 ทำให้ context ทุกตัวคูณศูนย์ ไม่ปั้น edge ขึ้นมาเอง
    sign = 1 if base > 0 else (-1 if base < 0 else 0)

    if htf_align == "with":
        score += 25 * sign
    elif htf_align == "against":
        score -= 15 * sign
    if sweep == "seen":
        score += 15 * sign
    score += 10 * sign * cr["body_strength"]
    if in_kill_zone:
        score += 5 * sign
    if not cr["confirmed"]:
        score *= 0.6

    score = max(-100.0, min(100.0, score))
    buy = round(max(5, min(95, 50 + score / 2)))
    if htf_align == "against":                    # สวนเทรนด์ห้ามมั่นใจเกินจริง
        buy = min(buy, 70) if buy > 50 else max(buy, 30)

    dom = max(buy, 100 - buy)
    if dom >= 75:
        band, action = "strong", "เข้าได้เต็มไม้"
    elif dom >= 60:
        band, action = "moderate", "เข้าได้ แต่ลดขนาดไม้"
    else:
        band, action = "no_edge", "ไม่มี edge — รอ"

    return {
        "buy_pct": buy,
        "sell_pct": 100 - buy,
        "raw_score": round(score, 1),
        "band": band,
        "action_th": action,
        "side": "BUY" if buy > 50 else ("SELL" if buy < 50 else "NEUTRAL"),
    }


# ---------------------------------------------------------------- render


def _bar(buy_pct: int, width: int = 20) -> str:
    filled = round(width * buy_pct / 100)
    return "🟩" * filled + "🟥" * (width - filled)


def render_candle_block(cr: Dict[str, Any], bias: Dict[str, Any],
                        notes: List[str]) -> str:
    """markdown chunk — เอาไปวางต่อจากตาราง confluence ในการ์ด"""
    conf_txt = "ปิดแท่งแล้ว ✅" if cr["confirmed"] else "แท่งยังไม่ปิด ⏳ (ทอนน้ำหนัก 40%)"
    lines = [
        "### 🕯️ อ่านแท่งเทียน",
        "",
        "| หัวข้อ | ค่าที่อ่านได้ |",
        "|---|---|",
        f"| Pattern | **{PATTERN_TH[cr['pattern']]}** |",
        f"| ตำแหน่ง | {LOCATION_TH[cr['location']]} (×{LOCATION_MULT[cr['location']]}) |",
        f"| Body strength | {cr['body_strength']:.2f} |",
        f"| สถานะแท่ง | {conf_txt} |",
        "",
        f"**BUY {bias['buy_pct']}%  /  SELL {bias['sell_pct']}%**  ·  score `{bias['raw_score']:+}`",
        "",
        _bar(bias["buy_pct"]),
        "",
        f"➡️ **{bias['action_th']}**",
    ]
    if notes:
        lines += ["", "_" + " · ".join(notes) + "_"]
    lines += [
        "",
        "<sub>75–95% เข้าเต็มไม้ · 60–74% ลดขนาด · <60% ไม่มี edge</sub>",
    ]
    return "\n".join(lines)


def candle_section(analysis: Dict[str, Any]) -> str:
    """entry point เดียวที่ mcp_server.py ต้องเรียก — ไม่มี candle_read = คืน '' """
    cr = normalize_candle_read(analysis.get("candle_read"))
    if cr is None:
        return ""
    htf, sweep, kz, notes = resolve_context(analysis, cr)
    bias = candle_bias(cr, htf, sweep, kz)
    return render_candle_block(cr, bias, notes)


# ---------------------------------------------------------------- self-test

if __name__ == "__main__":
    # เคสรูปที่คุยกัน: three_black_crows กลางทาง ไม่มี HTF ไม่มี sweep body 0.85
    cr = normalize_candle_read({
        "pattern": "three_black_crows", "location": "mid_move",
        "body_strength": 0.85, "confirmed": True,
    })
    b = candle_bias(cr, "unconfirmed", "none", False)
    assert (b["buy_pct"], b["sell_pct"]) == (42, 58), b
    assert b["band"] == "no_edge"
    print("case1 mid_move   ->", b)

    # เคสเดียวกันแต่ยืนที่ demand + ตาม HTF + เห็น sweep
    cr2 = normalize_candle_read({
        "pattern": "bullish_engulfing", "location": "at_demand",
        "body_strength": 0.8, "confirmed": True,
    })
    b2 = candle_bias(cr2, "with", "seen", True)
    print("case2 A+ setup   ->", b2)
    assert b2["band"] == "strong"

    # สวน HTF ต้องโดน cap
    b3 = candle_bias(cr2, "against", "seen", True)
    print("case3 counter    ->", b3)
    assert b3["buy_pct"] <= 70

    # pattern เถื่อน -> none
    assert normalize_candle_read({"pattern": "super_rocket"})["pattern"] == "none"
    print("\nall tests passed ✅")
