"""
Gold SMC — remote MCP server (custom connector for Claude).

ONE tool: `render_setup_card`. Claude (in Chrome) reads the TradingView chart,
does the SMC analysis + narrative itself, then calls this tool with the structured
analysis. The tool computes every R:R in code and returns the finished Thai card —
so the math and format are guaranteed, not the model's arithmetic.

Run:
    pip install "mcp[cli]"
    python mcp_server.py            # serves http://0.0.0.0:8000/mcp
Expose it on the public internet (Cloudflare Tunnel / Render / Fly), then add the
public https://.../mcp URL in Claude → Settings → Connectors → Add custom connector.

The tool is a pure renderer — it holds no secrets and takes no user data beyond
the analysis you send it. For personal use, running it open behind an unguessable
tunnel URL is fine; add OAuth/a proxy in front if you want real auth.

Env:
    PORT   (default 8000)
"""
from __future__ import annotations
import os
from typing import Literal, Optional
from pydantic import BaseModel, Field
from mcp.server.fastmcp import FastMCP, Image

from smc_core import render_card


# ── schema Claude must fill (drives the tool's JSON schema + validation) ──
class Target(BaseModel):
    label: str = Field(description="เช่น 'Bull FVG', 'Demand'")
    price: float


class ConfluenceRow(BaseModel):
    signal: str
    reading: str = Field(description="Thai one-liner")
    dir: Literal["up", "down", "neutral"] = Field(description="down=bearish, up=bullish")


class Setup(BaseModel):
    side: Literal["buy", "sell"]
    label: str = Field(description="เช่น 'Sell the rally (ตามเทรนด์ 1H)'")
    is_counter_trend: bool = False
    entry: float
    stop: float
    atr: Optional[float] = Field(default=None,
        description="ATR ของ entry TF (ถ้าอ่านได้) — ใช้เตือนเมื่อ SL แคบผิดปกติเทียบ ATR")
    wait_for: str = Field(description="trigger ที่ต้องรอ ก่อนเข้า (Thai)")
    targets: list[Target]
    rationale: str = Field(description="เหตุผล 1 บรรทัด (Thai)")


class InvalidationRow(BaseModel):
    condition: str = Field(description="เงื่อนไขที่ทำให้แผนหลักเป็นโมฆะ (Thai)")
    action: str = Field(description="สิ่งที่ต้องทำเมื่อเงื่อนไขนั้นเกิด (Thai)")


PATTERNS = Literal[
    "bullish_engulfing", "bearish_engulfing", "hammer", "shooting_star",
    "morning_star", "evening_star", "three_white_soldiers", "three_black_crows",
    "piercing_line", "dark_cloud_cover", "tweezer_bottom", "tweezer_top",
    "marubozu_bull", "marubozu_bear", "doji", "inside_bar", "none",
]


class CandleRead(BaseModel):
    """แท่ง 3-5 แท่งขวาสุด — ส่งเป็น 'ข้อเท็จจริงที่อ่านได้' เท่านั้น ห้ามสรุปเป็น % เอง"""
    pattern: PATTERNS = Field(description=
        "engulfing = body คลุม body แท่งก่อนหน้าทั้งแท่ง | pin bar = ไส้ >= 50% ของ range "
        "| ไม่เข้าเกณฑ์ชัด = 'none' ห้ามยัดชื่อ pattern ให้ดูดี")
    location: Literal["at_demand", "at_supply", "at_ob", "at_fvg", "mid_move"] = Field(
        description="แท่งสัญญาณยืนตรงไหน — mid_move จะโดนทอนน้ำหนัก 60% (กฎห้ามไล่ราคา)")
    body_strength: float = Field(ge=0.0, le=1.0, description="body ÷ range ของแท่งสัญญาณ")
    confirmed: bool = Field(description="แท่งปิดแล้ว=true / กำลังวิ่งอยู่=false (ทอน 40%)")
    htf_align: Optional[Literal["with", "against", "unconfirmed"]] = Field(default=None,
        description="ไม่ส่งก็ได้ — ระบบอ่านจากแถว confluence 'HTF alignment' ให้เอง")
    sweep: Optional[Literal["seen", "waiting", "none"]] = Field(default=None,
        description="ไม่ส่งก็ได้ — ระบบอ่านจากแถว confluence 'Liquidity sweep' ให้เอง")
    in_kill_zone: Optional[bool] = Field(default=None,
        description="ไม่ส่งก็ได้ — ระบบอ่านจากแถว confluence 'Session' ให้เอง")


class Candle(BaseModel):
    o: float
    h: float
    l: float
    c: float


class Analysis(BaseModel):
    symbol: str
    price: Optional[float] = Field(default=None,
        description="ราคาปัจจุบัน — None ได้เฉพาะ mode='pattern_only'")
    htf_trend: Literal["up", "down", "range"]
    narrative: str = Field(description="บทวิเคราะห์ความเรียง 3-6 ประโยค (Thai)")
    current_price_verdict: str = Field(description="เข้าตอนนี้คุ้มไหม 1 บรรทัด (Thai)")
    confluence: list[ConfluenceRow]
    primary: Optional[Setup] = Field(default=None, description="แผนหลัก; None ถ้าไม่มี setup")
    alternate: Optional[Setup] = Field(default=None, description="แผนตรงข้าม/scalp; None ได้")
    invalidation: Optional[list[InvalidationRow]] = Field(default=None,
        description="ตาราง 'ถ้าผิดทางทำไง' — เงื่อนไขที่ล้มแผนหลัก + การกระทำ (แนะนำให้ใส่)")
    verdict: str = Field(description="สรุป: เอาฝั่งไหน + รออะไร + ถ้า SL โดนแปลว่าอะไร (Thai)")
    mode: Literal["full", "pattern_only"] = Field(default="full",
        description="pattern_only = รูป crop เฉพาะแท่งเทียน ไม่มีแกนราคา -> ตอบแค่ pattern + bias%")
    atr: Optional[float] = Field(default=None,
        description="ATR ของ entry TF — ***ต้องมีถึงจะวาดรูป forecast ได้*** ไม่มี = ไม่วาด")
    candle_read: Optional[CandleRead] = Field(default=None,
        description="ผลอ่านแท่งเทียน -> ระบบคำนวณ BUY/SELL % ให้เอง ห้ามเขียน % เอง")
    recent_candles: Optional[list[Candle]] = Field(default=None,
        description="OHLC 5-10 แท่งขวาสุด (ประมาณจากแกนราคาได้ ไม่ต้องเป๊ะ) ใช้วาดรูป forecast")


mcp = FastMCP(
    "gold-smc",
    host="0.0.0.0",
    port=int(os.environ.get("PORT", "8000")),
)


def _forecast_image(a: dict):
    """คืน (png_bytes|None, error_note|None) — วาดไม่ได้ต้องไม่ล้มการ์ด แต่ต้องบ่นให้เห็น"""
    if not a.get("candle_read"):
        return None, None
    try:
        from candle import normalize_candle_read, resolve_context, candle_bias
        from forecast import forecast_png
        cr = normalize_candle_read(a["candle_read"])
        htf, sweep, kz, _ = resolve_context(a, cr)
        png = forecast_png(a, candle_bias(cr, htf, sweep, kz))
        if png is None:
            return None, "⚠️ ไม่ได้วาดรูป forecast: ไม่มีค่า `atr` หรือ `price`"
        return png, None
    except Exception as e:
        return None, f"⚠️ วาดรูป forecast ไม่สำเร็จ: `{type(e).__name__}: {e}`"


@mcp.tool()
def render_setup_card(analysis: Analysis, min_rr: float = 1.5, high_rr: float = 8.0):
    """
    Turn an SMC chart analysis into the finished Thai setup card.

    Call this AFTER you have read the live TradingView chart and worked out the
    setup yourself. Provide the full `analysis` (narrative, confluence, primary
    and optional alternate scenarios with entry/stop/targets, an `invalidation`
    table of what kills the thesis + what to do, and a `verdict` summary). For
    each setup, include `atr` (the entry timeframe's ATR) when you can read it —
    the card will warn if the stop is unrealistically tight relative to ATR.
    Do NOT compute R:R yourself — this tool does it.

    All text fields must be Thai. `min_rr` flags targets below it as marginal
    (use 2.0 for a stricter 2:1 floor). `high_rr` flags suspiciously good R:R
    (default >8:1) that usually means a too-tight stop.

    Returns Markdown ready to show the user.
    """
    a = analysis.model_dump()
    card = render_card(a, min_rr=min_rr, high_rr=high_rr)
    png, note = _forecast_image(a)
    if note:
        card += f"\n\n{note}"
    if png is None:
        return card
    return [card, Image(data=png, format="png")]


# lightweight endpoint for uptime/keep-alive pings (cron-job.org, etc.)
from starlette.requests import Request
from starlette.responses import PlainTextResponse


@mcp.custom_route("/health", methods=["GET"])
async def health(_request: Request) -> PlainTextResponse:
    return PlainTextResponse("ok")


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
