"""
smc_core — pure, dependency-free logic shared by the Open WebUI pipe and the
MCP server. Given an `analysis` dict it computes every R:R deterministically,
sanity-checks the stop distance, and renders the Thai analyst card. stdlib only.
"""
from __future__ import annotations

from candle import candle_section


def compute_rr(side: str, entry: float, stop: float, tp: float) -> float | None:
    """Reward:Risk for one target. None if the target is on the wrong side."""
    risk = abs(entry - stop)
    if risk == 0:
        return None
    if side == "sell":
        if tp >= entry:
            return None
        reward = entry - tp
    else:  # buy
        if tp <= entry:
            return None
        reward = tp - entry
    return round(reward / risk, 2)


CONVICTION_TABLE = [
    (0.85, "high conviction"),
    (0.65, "moderate conviction"),
    (0.00, "low conviction"),
]


def score_confluence(confluence: list[dict], side: str) -> tuple[int, int, str]:
    want = "down" if side == "sell" else "up"
    total = len([c for c in confluence if c.get("dir") in ("up", "down")])
    agree = len([c for c in confluence if c.get("dir") == want])
    ratio = (agree / total) if total else 0.0
    tier = next(name for thr, name in CONVICTION_TABLE if ratio >= thr)
    return agree, total, tier


def _arrow(d: str) -> str:
    return {"down": "↓", "up": "↑"}.get(d, "→")


def _setup_warnings(s: dict, min_rr: float, high_rr: float, min_atr_mult: float) -> list[str]:
    """Sanity checks that a naive R:R number can't catch."""
    warns: list[str] = []
    side = s["side"]
    entry, stop = float(s["entry"]), float(s["stop"])
    risk = abs(entry - stop)

    # (1) SL too tight vs ATR → the pretty R:R is an illusion
    atr = s.get("atr")
    if atr:
        atr = float(atr)
        if atr > 0 and risk < min_atr_mult * atr:
            warns.append(
                f"⚠️ **SL แคบผิดปกติ:** risk {risk:g} จุด < {min_atr_mult:g}× ATR ({atr:g}) "
                f"— เสี่ยงโดน noise/spread กินก่อนถึง trigger; RR ที่ได้อาจสวยเกินจริง")

    # (2) any target with RR way too good → usually a too-tight stop, not a great setup
    rrs = [rr for t in s.get("targets", [])
           if (rr := compute_rr(side, entry, stop, float(t["price"]))) is not None]
    if rrs and max(rrs) > high_rr:
        warns.append(
            f"⚠️ **RR สูงผิดปกติ ({max(rrs):g}:1):** RR สูงลิ่วมักมาจาก SL แคบเกินจริง "
            f"ไม่ใช่ setup เทพ — เช็ก SL อีกรอบว่ากว้างพอรับ noise ของทองไหม")
    return warns


def _render_setup(tag: str, s: dict, min_rr: float, high_rr: float, min_atr_mult: float) -> str:
    side = s["side"]
    entry, stop = float(s["entry"]), float(s["stop"])
    emoji = "🔴" if side == "sell" else "🟢"
    word = "SELL" if side == "sell" else "BUY"
    ct = " ⚠️ counter-trend scalp" if s.get("is_counter_trend") else ""
    out = [
        f"### {emoji} {tag}: {s.get('label', word)}{ct}", "",
        "| รายการ | ระดับ |", "|---|---|",
        f"| เข้า {word} | **{entry:g}** |", f"| Stop Loss | **{stop:g}** |",
    ]
    targets = s.get("targets", [])
    for i, t in enumerate(targets, 1):
        out.append(f"| TP{i} | **{float(t['price']):g}** ({t.get('label','')}) |")
    if s.get("wait_for"):
        out += ["", f"⏳ **รอ trigger:** {s['wait_for']}"]
    out += ["", "| เป้า | ระยะทาง | R:R |", "|---|---|---|"]
    for i, t in enumerate(targets, 1):
        tp = float(t["price"])
        rr = compute_rr(side, entry, stop, tp)
        dist = round(abs(tp - entry), 2)
        if rr is None:
            rr_cell = "❌ ทิศผิด"
        else:
            flag = "⚠️ marginal" if rr < min_rr else "✅"
            rr_cell = f"**{rr}:1** {flag}"
        out.append(f"| TP{i} {tp:g} | {dist:g} | {rr_cell} |")
    out.append(f"\n*Risk = {round(abs(entry - stop), 2):g} จุด*")
    for w in _setup_warnings(s, min_rr, high_rr, min_atr_mult):
        out.append(f"\n{w}")
    if s.get("rationale"):
        out += ["", f"> {s['rationale']}"]
    return "\n".join(out)


def _render_invalidation(inv: list[dict], primary_side: str) -> str:
    if primary_side == "sell":
        head = "### 🟢 ถ้าไม่ลง (Bull case / invalidation)"
    else:
        head = "### 🔴 ถ้าไม่ขึ้น (Bear case / invalidation)"
    out = [head, "", "| เงื่อนไข | การกระทำ |", "|---|---|"]
    for r in inv:
        out.append(f"| {r.get('condition','')} | {r.get('action','')} |")
    return "\n".join(out)


def render_card(a: dict, min_rr: float = 1.5, high_rr: float = 8.0,
                min_atr_mult: float = 0.5) -> str:
    """Render the analysis dict into the Thai analyst card (Markdown)."""
    sym, price = a.get("symbol", "?"), a.get("price")
    trend = {"up": "ขาขึ้น ↑", "down": "ขาลง ↓", "range": "sideway ↔"}.get(
        a.get("htf_trend"), a.get("htf_trend", "?"))

    # ── pattern-only: รูปไม่มีแกนราคา ตั้ง level ไม่ได้ ตอบแค่ pattern + bias% ──
    if a.get("mode") == "pattern_only":
        po = [f"## 🕯️ {sym} — อ่าน pattern อย่างเดียว"]
        if a.get("narrative"):
            po.append("\n" + a["narrative"])
        cs = candle_section(a)
        if cs:
            po += ["", cs]
        po += ["", "⚠️ รูปไม่มีแกนราคา/timeframe → ตั้ง entry–SL–TP ไม่ได้ "
                   "ส่งรูปที่มีแกนราคามาด้วยถ้าอยากได้ level",
               "", "---",
               "*วิเคราะห์จากกราฟล้วน ๆ ไม่ใช่คำแนะนำการลงทุน — คุม risk/SL ตามระบบตัวเอง*"]
        return "\n".join(po)

    price_txt = f"{float(price):g}" if price is not None else "—"
    parts = [f"## 📊 {sym} @ {price_txt}  ·  เทรนด์ TF ใหญ่: {trend}"]
    if a.get("narrative"):
        parts.append("\n" + a["narrative"])
    if a.get("current_price_verdict"):
        parts.append(f"\n**ราคาปัจจุบัน:** {a['current_price_verdict']}")

    if not a.get("primary"):
        rows = "\n".join(
            f"| {c['signal']} | {c['reading']} | {_arrow(c.get('dir','neutral'))} |"
            for c in a.get("confluence", []))
        parts += ["", "| Signal | Reading | → |", "|---|---|:-:|", rows]
        cs = candle_section(a)
        if cs:
            parts += ["", cs]
        parts += ["", "---",
                  "*วิเคราะห์จากกราฟล้วน ๆ ไม่ใช่คำแนะนำการลงทุน — คุม risk/SL ตามระบบตัวเอง*"]
        return "\n".join(parts)

    p = a["primary"]
    agree, total, tier = score_confluence(a.get("confluence", []), p["side"])
    bias_word = "bearish" if p["side"] == "sell" else "bullish"
    side_word = "SELL" if p["side"] == "sell" else "BUY"
    parts += ["", f"### 🔍 Confluence ({agree}/{total} {bias_word} — {tier} {side_word})", "",
              "| Signal | Reading | → |", "|---|---|:-:|"]
    for c in a.get("confluence", []):
        parts.append(f"| **{c['signal']}** | {c['reading']} | {_arrow(c.get('dir','neutral'))} |")

    cs = candle_section(a)
    if cs:
        parts += ["", cs]

    parts += ["", _render_setup("PRIMARY", p, min_rr, high_rr, min_atr_mult)]
    if a.get("alternate"):
        parts += ["", _render_setup("ALTERNATE", a["alternate"], min_rr, high_rr, min_atr_mult)]
    if a.get("invalidation"):
        parts += ["", _render_invalidation(a["invalidation"], p["side"])]
    if a.get("verdict"):
        parts += ["", f"### 🎯 สรุป\n{a['verdict']}"]
    parts += ["", "---", "*วิเคราะห์จากกราฟล้วน ๆ ไม่ใช่คำแนะนำการลงทุน — คุม risk/SL ตามระบบตัวเอง*"]
    return "\n".join(parts)
