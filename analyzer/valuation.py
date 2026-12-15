"""Intrinsic value estimates (factor 22) — three simple, transparent methods.

    1. Earnings method : EPS (TTM) x fair P/E
    2. DCF             : 2-stage free-cash-flow model (non-financial companies)
    3. Book method     : BVPS x justified P/B = (ROE - g) / (r - g)  (banks / NBFCs / insurers)

All assumptions are exposed as parameters so the app can show sliders.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ValuationParams:
    discount_rate: float = 0.12      # cost of equity for Indian large caps
    terminal_growth: float = 0.05    # long-run nominal growth
    high_growth_years: int = 5
    max_growth: float = 0.20         # cap on stage-1 growth
    min_growth: float = 0.04
    margin_of_safety: float = 0.20


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def growth_assumption(m: dict, p: ValuationParams) -> float:
    cands = [g for g in (m.get("eps_cagr"), m.get("pat_cagr"), m.get("revenue_cagr")) if g is not None]
    if not cands:
        return p.min_growth
    # conservative: the median of available growth rates, haircut 20%
    cands.sort()
    g = cands[len(cands) // 2] * 0.8
    return _clamp(g, p.min_growth, p.max_growth)


def fair_pe(m: dict, g: float, peer_pe: float | None = None) -> float:
    """Blend of historical P/E, peer P/E and a growth-justified P/E, capped."""
    growth_pe = _clamp(1.5 * g * 100, 10, 45)       # PEG of 1.5 on haircut growth
    parts = [growth_pe]
    if m.get("hist_pe_median"):
        parts.append(_clamp(m["hist_pe_median"], 5, 80))
    if peer_pe:
        parts.append(_clamp(peer_pe, 5, 80))
    return sum(parts) / len(parts)


def dcf_value(m: dict, g: float, p: ValuationParams) -> float | None:
    fcf = m.get("fcf_series")
    shares = m.get("shares")
    if fcf is None or len(fcf) == 0 or not shares:
        return None
    base = float(fcf.iloc[-3:].mean())
    if base <= 0:
        return None
    r, tg = p.discount_rate, p.terminal_growth
    if r <= tg:
        return None
    pv, cash = 0.0, base
    for yr in range(1, p.high_growth_years + 1):
        # fade linearly from g to terminal growth
        gy = g - (g - tg) * (yr - 1) / max(p.high_growth_years - 1, 1)
        cash *= 1 + gy
        pv += cash / (1 + r) ** yr
    terminal = cash * (1 + tg) / (r - tg)
    pv += terminal / (1 + r) ** p.high_growth_years
    equity = pv - (m.get("net_debt") or 0)
    return equity / shares if equity > 0 else None


def book_value_method(m: dict, p: ValuationParams) -> float | None:
    bvps, roe = m.get("bvps"), m.get("roe")
    if not bvps or roe is None:
        return None
    g = min(0.08, p.discount_rate - 0.02)
    justified_pb = _clamp((roe - g) / (p.discount_rate - g), 0.5, 6.0)
    return bvps * justified_pb


def intrinsic_value(m: dict, p: ValuationParams, peer_pe: float | None = None) -> dict:
    g = growth_assumption(m, p)
    out = {"growth_used": g, "methods": {}}
    eps = m.get("eps_ttm")
    if eps and eps > 0:
        fpe = fair_pe(m, g, peer_pe)
        out["fair_pe"] = fpe
        out["methods"]["Earnings (EPS x fair P/E)"] = eps * fpe
    if m.get("is_financial"):
        bv = book_value_method(m, p)
        if bv:
            out["methods"]["Book value (justified P/B)"] = bv
    else:
        dcf = dcf_value(m, g, p)
        if dcf:
            out["methods"]["DCF (free cash flow)"] = dcf
    vals = list(out["methods"].values())
    out["fair_value"] = sum(vals) / len(vals) if vals else None
    out["buy_below"] = out["fair_value"] * (1 - p.margin_of_safety) if out["fair_value"] else None
    return out
