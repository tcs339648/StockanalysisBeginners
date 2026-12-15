"""Data fetching from Yahoo Finance (via yfinance) for NSE-listed stocks.

Everything returned here is plain pandas / dicts so it can be cached by Streamlit.
Free Yahoo data gives ~4 years of annual statements, so "5/10-year" checks from the
framework are approximated with the longest window available.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import pandas as pd


def to_yahoo(symbol: str) -> str:
    s = symbol.strip().upper()
    if s.startswith("^") or s.endswith(".NS") or s.endswith(".BO"):
        return s
    return f"{s}.NS"


@dataclass
class Snapshot:
    symbol: str
    info: dict = field(default_factory=dict)
    history: pd.DataFrame = field(default_factory=pd.DataFrame)      # daily OHLCV, ~5y
    income: pd.DataFrame = field(default_factory=pd.DataFrame)       # annual, rows = items, cols = dates
    balance: pd.DataFrame = field(default_factory=pd.DataFrame)
    cashflow: pd.DataFrame = field(default_factory=pd.DataFrame)
    benchmark: pd.Series = field(default_factory=pd.Series)         # Nifty 50 close
    splits: pd.Series = field(default_factory=pd.Series)            # splits & bonus issues (ratio)
    error: str | None = None


def _retry(fn, tries: int = 3, wait: float = 1.5):
    last = None
    for i in range(tries):
        try:
            return fn()
        except Exception as e:  # yfinance raises many types incl. rate limits
            last = e
            time.sleep(wait * (i + 1))
    raise last


def fetch_benchmark(period: str = "5y") -> pd.Series:
    import yfinance as yf
    try:
        h = _retry(lambda: yf.Ticker("^NSEI").history(period=period, auto_adjust=True))
        return h["Close"].tz_localize(None) if not h.empty else pd.Series(dtype=float)
    except Exception:
        return pd.Series(dtype=float)


def fetch_snapshot(symbol: str, benchmark: pd.Series | None = None) -> Snapshot:
    import yfinance as yf

    ysym = to_yahoo(symbol)
    snap = Snapshot(symbol=ysym)
    try:
        t = yf.Ticker(ysym)
        hist = _retry(lambda: t.history(period="5y", auto_adjust=False))
        if hist is None or hist.empty:
            snap.error = f"No price data for {ysym}. Check the NSE symbol."
            return snap
        hist.index = hist.index.tz_localize(None)
        snap.history = hist
        try:
            snap.info = _retry(lambda: t.info) or {}
        except Exception:
            snap.info = {}
        for attr, name in (("income_stmt", "income"), ("balance_sheet", "balance"), ("cashflow", "cashflow")):
            try:
                df = _retry(lambda a=attr: getattr(t, a))
                if df is not None and not df.empty:
                    df = df.loc[:, sorted(df.columns)]  # oldest -> newest
                    setattr(snap, name, df)
            except Exception:
                pass
        try:
            sp = t.splits
            if sp is not None and len(sp):
                sp.index = sp.index.tz_localize(None)
                snap.splits = sp[sp > 0]
        except Exception:
            pass
        snap.benchmark = benchmark if benchmark is not None else pd.Series(dtype=float)
    except Exception as e:
        snap.error = f"{ysym}: {e}"
    return snap


def load_universe(path: str) -> pd.DataFrame:
    return pd.read_csv(path)
