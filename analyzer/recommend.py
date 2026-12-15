"""Turn score + valuation + technicals into a clear action:

    BUY NOW / BUY IN TRANCHES / ACCUMULATE / WAIT FOR DIP / AVOID

and answer the question "do I need to wait for a dip, and to what price?"
"""
from __future__ import annotations

from .scoring import Governance


def red_flags(m: dict, gov: Governance, val: dict) -> list[str]:
    flags = []
    if gov.pledge_pct > 25:
        flags.append(f"Promoter pledge is high ({gov.pledge_pct:.0f}%).")
    if gov.auditor_concern:
        flags.append("Auditor qualification / resignation / accounting concern flagged.")
    if gov.related_party_concern:
        flags.append("Related-party transaction concern flagged.")
    if not m.get("is_financial"):
        de, ic = m.get("debt_to_equity"), m.get("interest_coverage")
        if de is not None and de > 2:
            flags.append(f"High leverage: debt-to-equity {de:.2f}.")
        if ic is not None and ic < 1.5:
            flags.append(f"Weak interest coverage ({ic:.1f}x).")
        if m.get("ocf_to_pat") is not None and m["ocf_to_pat"] < 0.4:
            flags.append("Operating cash flow does not support reported profits.")
    if m.get("pe_vs_hist") is not None and m["pe_vs_hist"] > 0.6:
        flags.append(f"Trading {m['pe_vs_hist']*100:.0f}% above its own historical P/E (excessive valuation).")
    return flags


def growth_check(m: dict, val: dict) -> list[str]:
    ig = val.get("implied_growth")
    if ig is None:
        return []
    hist = [g for g in (m.get("eps_cagr"), m.get("pat_cagr"), m.get("revenue_cagr")) if g is not None]
    h = sorted(hist)[len(hist) // 2] if hist else None
    line = f"Today's price implies about {ig*100:.0f}% EPS growth a year for 10 years"
    if h is None:
        return [line + "."]
    line += f"; the company has delivered about {h*100:.0f}% a year recently."
    if ig > h + 0.05:
        line += " The market is pricing in much faster growth than history."
    elif ig < h - 0.03:
        line += " That is a modest expectation for this company."
    return [line]


def recommend(m: dict, val: dict, score: dict, gov: Governance) -> dict:
    price = m["price"]
    total = score.get("total")
    fv, buy_below = val.get("fair_value"), val.get("buy_below")
    flags = red_flags(m, gov, val)
    severe = [f for f in flags if "pledge" in f or "Auditor" in f or "Weak interest" in f]
    reasons: list[str] = []

    downtrend = bool(m.get("dma200") and price < m["dma200"] and m.get("macd_hist", 0) < 0)
    overbought = bool((m.get("rsi") or 50) > 70 or (m.get("dma50") and price > m["dma50"] * 1.10))
    support = m.get("nearest_support")

    # quality premium: great businesses rarely trade at a 20% discount; accept fair value as entry
    quality = total is not None and total >= 80 and not flags
    entry = None
    if fv:
        entry = fv if quality else buy_below

    out = {"flags": flags, "fair_value": fv, "buy_below": buy_below, "entry_price": entry,
           "upside": (fv / price - 1) if fv else None, "quality_premium": quality,
           "downtrend": downtrend, "overbought": overbought, "support": support}

    if total is None:
        out.update(verdict="INSUFFICIENT DATA", status="warning",
                   headline="Not enough financial data to evaluate this stock.")
        out["reasons"] = ["Yahoo Finance returned too little data. Check the symbol or try later."]
        out["dip_needed"] = None
        return out

    if severe or total < 55:
        out.update(verdict="AVOID", status="critical",
                   headline=f"Score {total:.0f}/100 — significant concerns under this framework.")
        reasons += flags or ["Overall score is below 55."]
        out["reasons"], out["dip_needed"] = reasons, None
        return out

    if fv is None:
        out.update(verdict="NO VALUATION", status="warning",
                   headline="Fundamentals scored, but intrinsic value could not be estimated (negative EPS / FCF).")
        out["reasons"] = flags + ["Use peer P/E and P/B comparisons manually before buying."]
        out["dip_needed"] = None
        return out

    dip_needed = max(0.0, 1 - entry / price)
    out["dip_needed"] = dip_needed

    if price <= entry:
        if downtrend:
            out.update(verdict="BUY IN TRANCHES", status="good",
                       headline=f"Below the entry price of ₹{entry:,.0f}, but the price is still falling. Buy in 3 parts.")
            reasons.append("Valuation gives a margin of safety, but price is below the 200-DMA with bearish MACD.")
            reasons.append("Staggering protects you if the decline continues.")
        else:
            out.update(verdict="BUY NOW", status="good",
                       headline=f"Trading at ₹{price:,.0f}, at or below the entry price of ₹{entry:,.0f}. No need to wait for a dip.")
            reasons.append("The price already has the margin of safety you asked for, and the trend is not breaking down.")
    elif price <= fv:
        if overbought:
            out.update(verdict="ACCUMULATE ON DIPS", status="warning",
                       headline=f"Fairly valued, but short-term overheated. Prefer buying near ₹{max(entry, support or 0):,.0f}.")
            reasons.append("Price is below fair value but RSI is above 70 or the price is stretched above its 50-DMA.")
        else:
            out.update(verdict="ACCUMULATE", status="good",
                       headline=f"Below fair value (₹{fv:,.0f}), not yet in the deep-value zone. Buy gradually.")
            reasons.append(f"Full margin of safety only below ₹{entry:,.0f} ({dip_needed*100:.0f}% lower). "
                           "Waiting for that price can mean missing the move, so split purchases.")
    else:
        out.update(verdict="WAIT FOR DIP", status="serious",
                   headline=f"Above estimated fair value (₹{fv:,.0f}). Wait for about ₹{entry:,.0f} ({dip_needed*100:.0f}% lower).")
        reasons.append("The current price already discounts more growth than the business has delivered.")
        if support and support > entry:
            reasons.append(f"Nearest technical support is ₹{support:,.0f}. A small first tranche there is reasonable only for high-quality names.")

    if quality:
        reasons.append("Score ≥ 80 with no red flags, so fair value (no extra margin of safety) is used as the entry price.")
    reasons += growth_check(m, val)
    if val.get("warning"):
        reasons.append("⚠ " + val["warning"])
    reasons += [f"⚠ {f}" for f in flags]
    out["reasons"] = reasons

    # staggered plan
    if out["verdict"] in ("BUY IN TRANCHES", "ACCUMULATE", "ACCUMULATE ON DIPS"):
        below = sorted({round(v) for v in (support, m.get("dma50"), m.get("dma200"), entry, m.get("low52"))
                        if v and v < price * 0.98}, reverse=True)
        levels = [round(price)] + below[:2]
        while len(levels) < 3:
            levels.append(round(levels[-1] * 0.95))
        out["tranches"] = levels
    return out
