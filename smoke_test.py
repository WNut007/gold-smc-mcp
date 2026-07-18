"""smoke_test.py — verify render_setup_card: R:R math, guards, ATR check, high-RR flag, invalidation.
Run:  py smoke_test.py   (put next to smc_core.py / mcp_server.py)"""
from mcp_server import Analysis, render_setup_card

def check(name, output, must_contain, must_NOT_contain=()):
    miss = [s for s in must_contain if s not in output]
    bad  = [s for s in must_NOT_contain if s in output]
    ok = not miss and not bad
    print(f"\n{'='*60}\n[{'PASS' if ok else 'FAIL'}] {name}\n{'='*60}")
    print(output)
    if miss: print(f"\n!!! MISSING: {miss}")
    if bad:  print(f"\n!!! SHOULD NOT CONTAIN: {bad}")
    return ok

conf = [{"signal":"HTF trend 4H","reading":"Downtrend LH/LL","dir":"down"},
        {"signal":"Supply 4040","reading":"OB บน 1H ตรง entry","dir":"down"},
        {"signal":"Fib 0.618","reading":"4040 = 0.618 ของขาลง","dir":"down"}]
inval = [{"condition":"ทะลุ 4024 (day high)","action":"thesis จบ → ห้าม short"},
         {"condition":"Stoch RSI กลับขึ้น >80","action":"momentum กลับ → ระวัง"}]
results = []

# CASE 1 — tight SL (6) WITH atr=12 → must fire BOTH warnings (ATR-tight + high-RR)
c1 = {"symbol":"XAUUSD","price":4017,"htf_trend":"down","narrative":"1H ยังลง sell the rally.",
      "current_price_verdict":"รอโซน supply","confluence":conf,
      "primary":{"side":"sell","label":"Sell 4040 (SL แคบ)","is_counter_trend":False,
                 "entry":4040,"stop":4046,"atr":16,"wait_for":"rejection 15M",
                 "targets":[{"label":"Demand","price":4020},{"label":"Swing low","price":3970}],
                 "rationale":"ตามเทรนด์"},
      "alternate":None,"invalidation":inval,"verdict":"sell 4040 เมื่อเห็น rejection"}
results.append(check("CASE 1 tight SL (must warn ATR + high-RR + invalidation + สรุป)",
    render_setup_card(Analysis(**c1)),
    ["SL แคบผิดปกติ","RR สูงผิดปกติ","ถ้าไม่ลง (Bull case","🎯 สรุป","11.67:1"]))

# CASE 2 — realistic SL (10) same atr=12 → must NOT warn (risk 10 > 0.5*12=6), RR sane
c2 = dict(c1)
c2["primary"] = {"side":"sell","label":"Sell 4040 (SL สมจริง 4050)","is_counter_trend":False,
                 "entry":4040,"stop":4050,"atr":12,"wait_for":"rejection 15M",
                 "targets":[{"label":"Demand","price":4020},{"label":"Swing low","price":3970}],
                 "rationale":"ตามเทรนด์"}
# risk 10: TP1 4020 -> 2.0 ; TP2 3970 -> 7.0  (both under high_rr=8, no warn)
results.append(check("CASE 2 realistic SL (must NOT warn)",
    render_setup_card(Analysis(**c2)),
    ["2.0:1","7.0:1"], must_NOT_contain=["SL แคบผิดปกติ","RR สูงผิดปกติ"]))

# CASE 3 — min_rr=2.0 floor → RR 1.7 must be marginal (matches user's example)
c3 = dict(c1)
c3["primary"] = {"side":"sell","label":"Sell 4017","is_counter_trend":False,
                 "entry":4017,"stop":4026,"atr":None,"wait_for":"-",
                 "targets":[{"label":"Bull FVG","price":4002},{"label":"แนวรับ","price":3978}],
                 "rationale":"setup quality สูง"}
c3["invalidation"]=inval
# risk 9: TP1 4002 -> 1.67 (<2.0 marginal) ; TP2 3978 -> 4.33
results.append(check("CASE 3 min_rr=2.0 floor → 1.67 marginal",
    render_setup_card(Analysis(**c3), min_rr=2.0),
    ["1.67:1","⚠️ marginal","4.33:1"], must_NOT_contain=["SL แคบผิดปกติ"]))

print(f"\n{'#'*60}\nRESULT: {sum(results)}/{len(results)} passed — "
      f"{'ALL GOOD ✅' if all(results) else 'CHECK FAILURES ❌'}\n{'#'*60}")
