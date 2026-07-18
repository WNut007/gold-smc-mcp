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
from mcp.server.fastmcp import FastMCP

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


class Analysis(BaseModel):
    symbol: str
    price: float
    htf_trend: Literal["up", "down", "range"]
    narrative: str = Field(description="บทวิเคราะห์ความเรียง 3-6 ประโยค (Thai)")
    current_price_verdict: str = Field(description="เข้าตอนนี้คุ้มไหม 1 บรรทัด (Thai)")
    confluence: list[ConfluenceRow]
    primary: Optional[Setup] = Field(default=None, description="แผนหลัก; None ถ้าไม่มี setup")
    alternate: Optional[Setup] = Field(default=None, description="แผนตรงข้าม/scalp; None ได้")
    invalidation: Optional[list[InvalidationRow]] = Field(default=None,
        description="ตาราง 'ถ้าผิดทางทำไง' — เงื่อนไขที่ล้มแผนหลัก + การกระทำ (แนะนำให้ใส่)")
    verdict: str = Field(description="สรุป: เอาฝั่งไหน + รออะไร + ถ้า SL โดนแปลว่าอะไร (Thai)")


mcp = FastMCP(
    "gold-smc",
    host="0.0.0.0",
    port=int(os.environ.get("PORT", "8000")),
)


@mcp.tool()
def render_setup_card(analysis: Analysis, min_rr: float = 1.5, high_rr: float = 8.0) -> str:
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
    return render_card(analysis.model_dump(), min_rr=min_rr, high_rr=high_rr)


# lightweight endpoint for uptime/keep-alive pings (cron-job.org, etc.)
from starlette.requests import Request
from starlette.responses import PlainTextResponse


@mcp.custom_route("/health", methods=["GET"])
async def health(_request: Request) -> PlainTextResponse:
    return PlainTextResponse("ok")


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
