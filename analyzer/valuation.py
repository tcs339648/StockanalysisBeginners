"""Intrinsic value estimates (factor 22): simple, transparent methods.

    1. Earnings method : EPS (TTM) x fair P/E
    2. DCF             : 2-stage free-cash-flow model (non-financial companies)
    3. Book method     : BVPS x justified P/B = (ROE - g) / (r - g), g = ROE x retention  (banks / NBFCs / insurers)

Plus a reverse check: the EPS growth the current price implies (implied_growth).
All assumptions are parameters so the app can show sliders.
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
    market_pe: float = 21.0          # floor P/E for quality franchises (~ long-run Nifty P/E)
    implied_years: int = 10          # horizon for the "price implies X% growth" check
    exit_pe: float = 20.0            # P/E assumed at the end of that horizon


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def growth_assumption(m: dict, p: ValuationParams) -> float:
    cands = [g for g in (m.get("eps_cagr"), m.get("pat_cagr"), m.get("revenue_cagr")) if g is not None]
    if not cands:
        return p.min_growth
    cands.sort()
    g = cands[len(cands) // 2] * 0.8          # median, 20% haircut
    return _clamp(g, p.min_growth, p.max_growth)


def fair_pe(m: dict, g: float, p: ValuationParams, peer_pe: float | None = None) -> float:
    """Blend of a growth-justified P/E, own historical P/E and peer P/E.

    Quality franchises (ROE >= 15%, low debt, cash-backed profits) never get a fair
    P/E below the long-run market P/E, since the market rarely prices them lower.
    """
    floor = p.market_pe if m.get("quality") else 10.0
    parts = [_clamp(1.5 * g * 100, floor, 50)]
    if m.get("hist_pe_median"):
        parts.append(_clamp(m["hist_pe_median"], 5, 80))
    if peer_pe:
        parts.append(_clamp(peer_pe, 5, 80))
    return max(sum(parts) / len(parts), floor)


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
        gy = g - (g - tg) * (yr - 1) / max(p.high_growth_years - 1, 1)
        cash *= 1 + gy
        pv += cash / (1 + r) ** yr
    pv += cash * (1 + tg) / (r - tg) / (1 + r) ** p.high_growth_years
    equity = pv - (m.get("net_debt") or 0)
    return equity / shares if equity > 0 else None


def book_value_method(m: dict, p: ValuationParams) -> float | None:
    bvps, roe = m.get("bvps"), m.get("roe")
    if not bvps or roe is None:
        return None
    # sustainable growth = ROE x retention (share of profit kept), kept below the discount rate
    payout = m.get("payout_ratio")
    retention = 1 - (_clamp(payout, 0.0, 0.9) if payout is not None else 0.3)
    g = _clamp(roe * retention, 0.05, p.discount_rate - 0.015)
    return bvps * _clamp((roe - g) / (p.discount_rate - g), 0.5, 6.0)


def implied_growth(m: dict, p: ValuationParams) -> float | None:
    """EPS growth per year needed for 10 years so that, at an exit P/E of 20,
    today's price earns the discount rate:  price = EPS*(1+g)^N * exitPE / (1+r)^N."""
    eps, price = m.get("eps_ttm"), m.get("price")
    if not eps or eps <= 0 or not price:
        return None
    n = p.implied_years
    return (price * (1 + p.discount_rate) ** n / (eps * p.exit_pe)) ** (1 / n) - 1


def intrinsic_value(m: dict, p: ValuationParams, peer_pe: float | None = None) -> dict:
    g = growth_assumption(m, p)
    out = {"growth_used": g, "methods": {}, "warning": None, "weights": {}}
    eps = m.get("eps_ttm")
    earn = None
    if eps and eps > 0:
        out["fair_pe"] = fair_pe(m, g, p, peer_pe)
        earn = eps * out["fair_pe"]
        out["methods"]["Earnings (EPS x fair P/E)"] = earn
    other_name, other = None, None
    if m.get("is_financial"):
        other_name, other = "Book value (justified P/B)", book_value_method(m, p)
    else:
        other_name, other = "DCF (free cash flow)", dcf_value(m, g, p)
    if other:
        out["methods"][other_name] = other

    if earn and other:
        hi, lo = max(earn, other), min(earn, other)
        w_earn = 0.5
        if hi / lo > 2:
            # methods disagree: trust the earnings method more for quality franchises
            w_earn = 0.7 if m.get("quality") else 0.5
            out["warning"] = (f"The two methods disagree by {hi/lo:.1f}x, so this fair value is uncertain. "
                              "Lean on the 'price implies' growth check below.")
        out["fair_value"] = earn * w_earn + other * (1 - w_earn)
        out["weights"] = {"Earnings (EPS x fair P/E)": w_earn, other_name: 1 - w_earn}
    elif earn or other:
        out["fair_value"] = earn or other
        out["weights"] = {k: 1.0 for k in out["methods"]}
    else:
        out["fair_value"] = None
    out["buy_below"] = out["fair_value"] * (1 - p.margin_of_safety) if out["fair_value"] else None
    out["implied_growth"] = implied_growth(m, p)
    return out
