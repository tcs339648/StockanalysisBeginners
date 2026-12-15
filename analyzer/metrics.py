"""Turn a raw Snapshot into the framework's metrics (factors 1-61)."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .data import Snapshot

FINANCIAL_SECTORS = {"Financial Services"}


def _row(df: pd.DataFrame, *names: str) -> pd.Series | None:
    if df is None or df.empty:
        return None
    for n in names:
        if n in df.index:
            s = pd.to_numeric(df.loc[n], errors="coerce").dropna()
            if not s.empty:
                return s
    return None


def _last(s: pd.Series | None):
    return None if s is None or s.empty else float(s.iloc[-1])


def _num(x):
    try:
        x = float(x)
        return None if math.isnan(x) or math.isinf(x) else x
    except (TypeError, ValueError):
        return None


def cagr(s: pd.Series | None) -> float | None:
    """CAGR across the series' full window (oldest -> newest)."""
    if s is None or len(s) < 2:
        return None
    first, last = float(s.iloc[0]), float(s.iloc[-1])
    years = max((s.index[-1] - s.index[0]).days / 365.25, 1e-9)
    if first <= 0 or last <= 0:
        return None
    return (last / first) ** (1 / years) - 1


def growth_consistency(s: pd.Series | None) -> float | None:
    """Share of year-on-year periods that grew."""
    if s is None or len(s) < 2:
        return None
    d = s.diff().dropna()
    return float((d > 0).mean())


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    delta = close.diff()
    up = delta.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    down = (-delta.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / down.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def macd(close: pd.Series):
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    line = ema12 - ema26
    signal = line.ewm(span=9, adjust=False).mean()
    return line, signal


def historical_pe(history: pd.DataFrame, eps: pd.Series | None) -> list[float]:
    """Price at each fiscal year-end divided by that year's EPS."""
    if eps is None or history.empty:
        return []
    out = []
    close = history["Close"]
    for dt, e in eps.items():
        if e is None or e <= 0:
            continue
        # price ~3 months after year end (when results are known), else nearest
        target = pd.Timestamp(dt) + pd.Timedelta(days=90)
        px = close[close.index <= target]
        if px.empty:
            continue
        out.append(float(px.iloc[-1]) / float(e))
    return out


def split_factor(dates, splits: pd.Series | None) -> pd.Series:
    """Cumulative split/bonus ratio after each date (Yahoo adjusts prices, not statement EPS).
    A 1:1 bonus shows up as a 2.0 split: EPS before it must be halved to compare with prices."""
    f = pd.Series(1.0, index=dates)
    if splits is None or len(splits) == 0:
        return f
    for dt in dates:
        later = splits[splits.index > pd.Timestamp(dt)]
        if len(later):
            f[dt] = float(later.prod())
    return f


def compute_metrics(snap: Snapshot) -> dict:
    info, hist = snap.info, snap.history
    inc, bal, cf = snap.income, snap.balance, snap.cashflow
    m: dict = {"symbol": snap.symbol}

    close = hist["Close"]
    price = _num(info.get("currentPrice")) or _num(info.get("regularMarketPrice")) or float(close.iloc[-1])
    m["price"] = price
    m["name"] = info.get("longName") or info.get("shortName") or snap.symbol
    m["sector"] = info.get("sector") or "Unknown"
    m["industry"] = info.get("industry") or ""
    m["is_financial"] = m["sector"] in FINANCIAL_SECTORS
    m["market_cap"] = _num(info.get("marketCap"))
    shares = _num(info.get("sharesOutstanding"))
    m["shares"] = shares

    # ---- 1. Financial performance -----------------------------------------
    revenue = _row(inc, "Total Revenue", "Operating Revenue")
    net_income = _row(inc, "Net Income Common Stockholders", "Net Income")
    eps = _row(inc, "Diluted EPS", "Basic EPS")
    op_income = _row(inc, "Operating Income", "EBIT")
    ebit = _row(inc, "EBIT", "Operating Income")
    interest = _row(inc, "Interest Expense", "Interest Expense Non Operating")

    # Yahoo often omits annual EPS for Indian stocks: derive it from net profit / share count
    if (eps is None or len(eps) < 2) and net_income is not None:
        sh_series = _row(bal, "Ordinary Shares Number", "Share Issued")
        if sh_series is not None:
            common = net_income.index.intersection(sh_series.index)
            if len(common) >= 2:
                eps = (net_income[common] / sh_series[common]).dropna()
        if (eps is None or len(eps) < 2) and shares:
            eps = net_income / shares
        m["eps_derived"] = True
    else:
        m["eps_derived"] = False

    splits = getattr(snap, "splits", None)
    if eps is not None and len(eps):
        eps = eps / split_factor(eps.index, splits)   # put old EPS on today's share basis

    m["revenue_cagr"] = cagr(revenue)
    m["pat_cagr"] = cagr(net_income)
    m["eps_cagr"] = cagr(eps)
    m["revenue_consistency"] = growth_consistency(revenue)
    m["pat_consistency"] = growth_consistency(net_income)
    m["years_of_data"] = 0 if revenue is None else len(revenue)

    equity = _row(bal, "Stockholders Equity", "Common Stock Equity", "Total Equity Gross Minority Interest")
    total_assets = _row(bal, "Total Assets")
    cur_liab = _row(bal, "Current Liabilities")
    total_debt = _row(bal, "Total Debt")
    cash = _row(bal, "Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments")

    roe = None
    if net_income is not None and equity is not None:
        common = net_income.index.intersection(equity.index)
        if len(common):
            roe = float(net_income[common].iloc[-1] / equity[common].iloc[-1])
    m["roe"] = roe if roe is not None else _num(info.get("returnOnEquity"))
    m["roa"] = _num(info.get("returnOnAssets"))

    roce = None
    if ebit is not None and total_assets is not None and cur_liab is not None:
        cap_emp = (total_assets - cur_liab).dropna()
        common = ebit.index.intersection(cap_emp.index)
        if len(common) and cap_emp[common].iloc[-1] > 0:
            roce_series = ebit[common] / cap_emp[common]
            roce = float(roce_series.iloc[-1])
            m["roce_std"] = float(roce_series.std()) if len(roce_series) > 1 else None
    m["roce"] = roce

    if revenue is not None and op_income is not None:
        common = revenue.index.intersection(op_income.index)
        opm = (op_income[common] / revenue[common]).dropna()
        m["op_margin"] = float(opm.iloc[-1]) if len(opm) else None
        m["op_margin_avg"] = float(opm.mean()) if len(opm) else None
        m["op_margin_std"] = float(opm.std()) if len(opm) > 1 else None
    else:
        m["op_margin"] = _num(info.get("operatingMargins"))
        m["op_margin_avg"] = m["op_margin_std"] = None
    if revenue is not None and net_income is not None:
        common = revenue.index.intersection(net_income.index)
        m["net_margin"] = float(net_income[common].iloc[-1] / revenue[common].iloc[-1]) if len(common) else None
    else:
        m["net_margin"] = _num(info.get("profitMargins"))

    # ---- Debt & cash flow (6, 7, 10, 11, 12) --------------------------------
    eq_last, debt_last = _last(equity), _last(total_debt)
    m["debt_to_equity"] = (debt_last / eq_last) if (eq_last and eq_last > 0 and debt_last is not None) else (
        (_num(info.get("debtToEquity")) or 0) / 100 if info.get("debtToEquity") is not None else None)
    ebit_last, int_last = _last(ebit), _last(interest)
    m["interest_coverage"] = (ebit_last / abs(int_last)) if (ebit_last is not None and int_last) else None
    m["net_debt"] = (debt_last or 0) - (_last(cash) or 0) if (debt_last is not None or cash is not None) else None

    fcf = _row(cf, "Free Cash Flow")
    ocf = _row(cf, "Operating Cash Flow", "Cash Flow From Continuing Operating Activities")
    m["fcf_series"] = fcf
    m["fcf_positive_ratio"] = float((fcf > 0).mean()) if fcf is not None else None
    m["fcf_last"] = _last(fcf)
    if ocf is not None and net_income is not None:
        common = ocf.index.intersection(net_income.index)
        ni = net_income[common].sum()
        m["ocf_to_pat"] = float(ocf[common].sum() / ni) if ni > 0 else None
    else:
        m["ocf_to_pat"] = None

    receivables = _row(bal, "Accounts Receivable", "Receivables")
    if receivables is not None and revenue is not None:
        common = receivables.index.intersection(revenue.index)
        days = (receivables[common] / revenue[common] * 365).dropna()
        m["receivable_days"] = float(days.iloc[-1]) if len(days) else None
        m["receivable_days_change"] = float(days.iloc[-1] - days.iloc[0]) if len(days) > 1 else None
    else:
        m["receivable_days"] = m["receivable_days_change"] = None

    m["payout_ratio"] = _num(info.get("payoutRatio"))

    shares_series = _row(bal, "Ordinary Shares Number", "Share Issued")
    if shares_series is not None and len(shares_series):
        shares_series = shares_series * split_factor(shares_series.index, splits)   # bonus isn't dilution
    m["share_dilution"] = cagr(shares_series) if shares_series is not None and len(shares_series) > 1 else None

    # ---- 2. Valuation -------------------------------------------------------
    eps_ttm = _num(info.get("trailingEps")) or _last(eps)
    m["eps_ttm"] = eps_ttm
    m["pe"] = _num(info.get("trailingPE")) or (price / eps_ttm if eps_ttm and eps_ttm > 0 else None)
    m["forward_pe"] = _num(info.get("forwardPE"))
    bvps = _num(info.get("bookValue")) or ((eq_last / shares) if (eq_last and shares) else None)
    m["bvps"] = bvps
    m["pb"] = _num(info.get("priceToBook")) or (price / bvps if bvps and bvps > 0 else None)
    m["ev_ebitda"] = _num(info.get("enterpriseToEbitda"))
    m["ps"] = _num(info.get("priceToSalesTrailing12Months"))
    div_rate = _num(info.get("dividendRate")) or _num(info.get("trailingAnnualDividendRate"))
    m["dividend_yield"] = (div_rate / price) if div_rate and price else None
    growth_for_peg = m["eps_cagr"] if m["eps_cagr"] is not None else m["pat_cagr"]
    m["peg"] = (m["pe"] / (growth_for_peg * 100)) if (m["pe"] and growth_for_peg and growth_for_peg > 0) else None
    hpe = historical_pe(hist, eps)
    m["hist_pe_median"] = float(np.median(hpe)) if hpe else None
    m["pe_vs_hist"] = (m["pe"] / m["hist_pe_median"] - 1) if (m["pe"] and m["hist_pe_median"]) else None

    # ---- 5. Future growth signals -------------------------------------------
    m["recent_revenue_growth"] = _num(info.get("revenueGrowth"))
    m["recent_earnings_growth"] = _num(info.get("earningsGrowth"))
    tgt = _num(info.get("targetMeanPrice"))
    m["analyst_target"] = tgt
    m["analyst_upside"] = (tgt / price - 1) if tgt else None
    m["analyst_count"] = _num(info.get("numberOfAnalystOpinions"))
    m["recommendation_mean"] = _num(info.get("recommendationMean"))  # 1 strong buy .. 5 sell

    # ---- 6. Shareholding -----------------------------------------------------
    m["insider_pct"] = _num(info.get("heldPercentInsiders"))      # proxy for promoter holding
    m["institution_pct"] = _num(info.get("heldPercentInstitutions"))

    # ---- 5. Technicals (46-55) ----------------------------------------------
    m["dma50"] = float(close.rolling(50).mean().iloc[-1]) if len(close) >= 50 else None
    m["dma200"] = float(close.rolling(200).mean().iloc[-1]) if len(close) >= 200 else None
    m["rsi"] = float(rsi(close).iloc[-1]) if len(close) > 20 else None
    line, sig = macd(close)
    m["macd_hist"] = float((line - sig).iloc[-1])
    last_year = close[close.index >= close.index[-1] - pd.Timedelta(days=365)]
    m["high52"], m["low52"] = float(last_year.max()), float(last_year.min())
    m["pos_in_52w"] = (price - m["low52"]) / (m["high52"] - m["low52"]) if m["high52"] > m["low52"] else None
    recent = close.iloc[-60:]
    m["support"] = float(hist["Low"].iloc[-60:].min())
    m["resistance"] = float(hist["High"].iloc[-60:].max())
    # nearest support below price: lowest of 20d low, 50/200 DMA that is below price
    candidates = [v for v in (float(hist["Low"].iloc[-20:].min()), m["dma50"], m["dma200"], m["support"]) if v and v < price]
    m["nearest_support"] = max(candidates) if candidates else m["support"]
    vol = hist["Volume"]
    m["volume_ratio"] = float(vol.iloc[-20:].mean() / vol.iloc[-100:].mean()) if vol.iloc[-100:].mean() > 0 else None
    rets = close.pct_change().dropna()
    m["volatility"] = float(rets.iloc[-252:].std() * np.sqrt(252)) if len(rets) > 50 else None
    m["return_6m"] = float(close.iloc[-1] / close.iloc[-126] - 1) if len(close) > 126 else None
    bm = snap.benchmark
    if bm is not None and len(bm) > 126:
        m["nifty_6m"] = float(bm.iloc[-1] / bm.iloc[-126] - 1)
        m["relative_strength"] = (m["return_6m"] - m["nifty_6m"]) if m["return_6m"] is not None else None
    else:
        m["nifty_6m"] = m["relative_strength"] = None
    m["beta"] = _num(info.get("beta"))
    # "quality" franchise: high ROE, modest debt, profits backed by cash
    if m["is_financial"]:   # banks: ROE >= 14% or ROA >= 1.5%
        roe_ok = (m.get("roe") is not None and m["roe"] >= 0.14) or (m.get("roa") is not None and m["roa"] >= 0.015)
    else:
        roe_ok = m.get("roe") is not None and m["roe"] >= 0.15
    debt_ok = m["is_financial"] or m.get("debt_to_equity") is None or m["debt_to_equity"] < 1.0
    cash_ok = m["is_financial"] or m.get("ocf_to_pat") is None or m["ocf_to_pat"] >= 0.7
    m["quality"] = bool(roe_ok and debt_ok and cash_ok)
    _ = recent
    return m
