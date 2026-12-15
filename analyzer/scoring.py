"""Weighted scorecard (section 9 of the framework).

Each category is scored 0-10 from the factors that have data; missing factors are
skipped (and reported as coverage) rather than counted as zero.
"""
from __future__ import annotations

from dataclasses import dataclass, field

WEIGHTS = {
    "Financial performance": 0.25,
    "Valuation": 0.20,
    "Business quality & moat": 0.15,
    "Management & governance": 0.15,
    "Future growth": 0.10,
    "Debt & cash-flow quality": 0.10,
    "Technicals & trend": 0.05,
}


def lin(x, bad, good):
    """Map x linearly to 0..10 (works for 'lower is better' when good < bad)."""
    if x is None:
        return None
    if good == bad:
        return 5.0
    t = (x - bad) / (good - bad)
    return round(max(0.0, min(1.0, t)) * 10, 2)


@dataclass
class Governance:
    """Manual inputs — not available from free market data (factors 25-33)."""
    pledge_pct: float = 0.0
    auditor_concern: bool = False
    related_party_concern: bool = False
    promoter_trend: str = "Stable"         # Increasing / Stable / Decreasing
    management_rating: int = 6             # 0-10, your judgement of track record & capital allocation
    moat_rating: int | None = None         # 0-10 optional override for competitive advantage


@dataclass
class CategoryResult:
    score: float | None
    factors: list = field(default_factory=list)   # (name, value_str, score or None)

    @property
    def coverage(self):
        if not self.factors:
            return 0.0
        return sum(1 for f in self.factors if f[2] is not None) / len(self.factors)


def _avg(factors):
    s = [f[2] for f in factors if f[2] is not None]
    return round(sum(s) / len(s), 2) if s else None


def pct(x, d=1):
    return "n/a" if x is None else f"{x*100:.{d}f}%"


def num(x, d=2, suffix=""):
    return "n/a" if x is None else f"{x:,.{d}f}{suffix}"


def score_stock(m: dict, val: dict, gov: Governance, peer_pe: float | None = None) -> dict:
    fin = m.get("is_financial")
    cats: dict[str, CategoryResult] = {}

    # 1. Financial performance (factors 1-5, 8, 9)
    f = [
        ("Revenue CAGR", pct(m.get("revenue_cagr")), lin(m.get("revenue_cagr"), 0.0, 0.15)),
        ("Net profit CAGR", pct(m.get("pat_cagr")), lin(m.get("pat_cagr"), 0.0, 0.18)),
        ("EPS CAGR", pct(m.get("eps_cagr")), lin(m.get("eps_cagr"), 0.0, 0.18)),
        ("ROE", pct(m.get("roe")), lin(m.get("roe"), 0.05, 0.20)),
    ]
    if fin:
        f.append(("ROA", pct(m.get("roa")), lin(m.get("roa"), 0.005, 0.02)))
    else:
        f.append(("ROCE", pct(m.get("roce")), lin(m.get("roce"), 0.08, 0.22)))
        trend = None
        if m.get("op_margin") is not None and m.get("op_margin_avg") is not None:
            trend = m["op_margin"] - m["op_margin_avg"]
        f.append(("Operating margin vs own average", pct(trend), lin(trend, -0.03, 0.02)))
    f.append(("Net profit margin", pct(m.get("net_margin")), lin(m.get("net_margin"), 0.02, 0.18)))
    cats["Financial performance"] = CategoryResult(_avg(f), f)

    # 2. Valuation (15-22)
    f = []
    f.append(("P/E vs own history", pct(m.get("pe_vs_hist")), lin(m.get("pe_vs_hist"), 0.40, -0.20)))
    if peer_pe and m.get("pe"):
        rel = m["pe"] / peer_pe - 1
        f.append(("P/E vs sector peers", pct(rel), lin(rel, 0.50, -0.25)))
    f.append(("PEG ratio", num(m.get("peg")), lin(m.get("peg"), 2.5, 0.8)))
    if fin:
        f.append(("P/B", num(m.get("pb"), 2, "x"), lin(m.get("pb"), 5.0, 1.0)))
    else:
        f.append(("EV/EBITDA", num(m.get("ev_ebitda"), 1, "x"), lin(m.get("ev_ebitda"), 30, 8)))
    fv = val.get("fair_value")
    up = (fv / m["price"] - 1) if fv else None
    f.append(("Price vs intrinsic value (upside)", pct(up), lin(up, -0.30, 0.30)))
    f.append(("Dividend yield", pct(m.get("dividend_yield"), 2), lin(m.get("dividend_yield"), 0.0, 0.03)))
    cats["Valuation"] = CategoryResult(_avg(f), f)

    # 3. Business quality (34-45 proxies)
    f = [
        ("Revenue growth consistency", pct(m.get("revenue_consistency"), 0), lin(m.get("revenue_consistency"), 0.25, 1.0)),
        ("Profit growth consistency", pct(m.get("pat_consistency"), 0), lin(m.get("pat_consistency"), 0.25, 1.0)),
    ]
    if not fin:
        f.append(("Margin stability (pricing power)", pct(m.get("op_margin_std")), lin(m.get("op_margin_std"), 0.06, 0.01)))
        f.append(("Return on capital level (moat)", pct(m.get("roce")), lin(m.get("roce"), 0.10, 0.30)))
    mc = m.get("market_cap")
    f.append(("Scale (market cap)", "n/a" if mc is None else f"₹{mc/1e7:,.0f} Cr", lin(mc, 5e10, 2e12)))
    if gov.moat_rating is not None:
        f.append(("Your moat rating", f"{gov.moat_rating}/10", float(gov.moat_rating)))
    cats["Business quality & moat"] = CategoryResult(_avg(f), f)

    # 4. Management & governance (24-33)
    trend_score = {"Increasing": 10.0, "Stable": 7.0, "Decreasing": 3.0}.get(gov.promoter_trend, 7.0)
    f = [
        ("Promoter/insider holding", pct(m.get("insider_pct")), lin(m.get("insider_pct"), 0.10, 0.50)),
        ("Promoter holding trend", gov.promoter_trend, trend_score),
        ("Promoter pledge", f"{gov.pledge_pct:.0f}%", lin(gov.pledge_pct, 30, 0)),
        ("Auditor observations", "Concern" if gov.auditor_concern else "Clean", 0.0 if gov.auditor_concern else 10.0),
        ("Related-party transactions", "Concern" if gov.related_party_concern else "No concern", 2.0 if gov.related_party_concern else 10.0),
        ("Share dilution (per yr)", pct(m.get("share_dilution")), lin(m.get("share_dilution"), 0.05, 0.0)),
        ("Management track record (your rating)", f"{gov.management_rating}/10", float(gov.management_rating)),
    ]
    cats["Management & governance"] = CategoryResult(_avg(f), f)

    # 5. Future growth
    rm = m.get("recommendation_mean")
    f = [
        ("Latest quarter revenue growth (YoY)", pct(m.get("recent_revenue_growth")), lin(m.get("recent_revenue_growth"), 0.0, 0.15)),
        ("Latest quarter earnings growth (YoY)", pct(m.get("recent_earnings_growth")), lin(m.get("recent_earnings_growth"), -0.05, 0.20)),
        ("Analyst target upside", pct(m.get("analyst_upside")), lin(m.get("analyst_upside"), -0.05, 0.25)),
        ("Analyst consensus (1=Strong buy, 5=Sell)", num(rm, 1), lin(rm, 3.5, 1.5)),
    ]
    if m.get("forward_pe") and m.get("pe"):
        exp_g = m["pe"] / m["forward_pe"] - 1
        f.append(("Earnings growth implied by forward P/E", pct(exp_g), lin(exp_g, 0.0, 0.20)))
    cats["Future growth"] = CategoryResult(_avg(f), f)

    # 6. Debt & cash flow (6, 7, 10-12)
    f = []
    if not fin:
        f += [
            ("Debt-to-equity", num(m.get("debt_to_equity"), 2), lin(m.get("debt_to_equity"), 1.5, 0.1)),
            ("Interest coverage", num(m.get("interest_coverage"), 1, "x"), lin(m.get("interest_coverage"), 1.5, 8)),
            ("Years with positive FCF", pct(m.get("fcf_positive_ratio"), 0), lin(m.get("fcf_positive_ratio"), 0.25, 1.0)),
            ("Operating cash flow / net profit", num(m.get("ocf_to_pat"), 2, "x"), lin(m.get("ocf_to_pat"), 0.5, 1.0)),
            ("Receivable days change", num(m.get("receivable_days_change"), 0, " days"), lin(m.get("receivable_days_change"), 20, -5)),
        ]
    else:
        f += [("ROA (asset quality proxy)", pct(m.get("roa")), lin(m.get("roa"), 0.005, 0.02))]
    pr = m.get("payout_ratio")
    payout_score = None if pr is None else (10.0 if 0.1 <= pr <= 0.6 else 6.0 if pr < 0.1 else lin(pr, 1.0, 0.6))
    f.append(("Dividend payout ratio", pct(pr, 0), payout_score))
    cats["Debt & cash-flow quality"] = CategoryResult(_avg(f), f)

    # 7. Technicals (46-55)
    p = m["price"]
    above200 = None if not m.get("dma200") else (p / m["dma200"] - 1)
    r = m.get("rsi")
    rsi_score = None if r is None else (10.0 if 40 <= r <= 60 else 7.0 if 30 <= r < 40 or 60 < r <= 70 else 4.0)
    f = [
        ("Price vs 200-DMA", pct(above200), lin(above200, -0.15, 0.10)),
        ("Price vs 50-DMA", pct(None if not m.get("dma50") else p / m["dma50"] - 1),
         lin(None if not m.get("dma50") else p / m["dma50"] - 1, -0.10, 0.05)),
        ("RSI (14)", num(r, 0), rsi_score),
        ("MACD histogram", "Bullish" if m.get("macd_hist", 0) > 0 else "Bearish", 8.0 if m.get("macd_hist", 0) > 0 else 3.0),
        ("Relative strength vs Nifty (6m)", pct(m.get("relative_strength")), lin(m.get("relative_strength"), -0.15, 0.15)),
    ]
    cats["Technicals & trend"] = CategoryResult(_avg(f), f)

    # weighted total, re-normalising weights over categories that have a score
    tot_w = sum(WEIGHTS[c] for c, r in cats.items() if r.score is not None)
    total = sum(r.score * WEIGHTS[c] for c, r in cats.items() if r.score is not None)
    final = round(total / tot_w * 10, 1) if tot_w else None
    coverage = sum(r.coverage * WEIGHTS[c] for c, r in cats.items())
    return {"categories": cats, "total": final, "coverage": coverage}


def score_band(total: float | None) -> str:
    if total is None:
        return "Insufficient data"
    if total >= 85:
        return "Strong candidate for further evaluation"
    if total >= 70:
        return "Attractive candidate, subject to valuation and risks"
    if total >= 55:
        return "Requires deeper investigation"
    return "Significant concerns under this framework"
