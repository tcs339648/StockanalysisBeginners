"""Offline test: builds a synthetic yfinance-like snapshot and runs the full pipeline.
Run:  python -m pytest -q   (or python tests/test_offline.py)"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import numpy as np, pandas as pd
from analyzer.data import Snapshot
from analyzer.pipeline import analyze
from analyzer.scoring import Governance


def fake_snapshot(price_drift=0.0004, financial=False, pledge=0):
    idx = pd.bdate_range(end="2026-12-14", periods=1250)
    rng = np.random.default_rng(1)
    close = 1000 * np.exp(np.cumsum(rng.normal(price_drift, 0.012, len(idx))))
    hist = pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close,
                         "Volume": rng.integers(1e5, 1e6, len(idx))}, index=idx)
    years = pd.to_datetime(["2023-03-31", "2024-03-31", "2025-03-31", "2026-03-31"])
    rev = pd.Series([1000, 1150, 1300, 1480], index=years) * 1e7
    ni = rev * 0.15
    inc = pd.DataFrame({"Total Revenue": rev, "Net Income": ni, "Diluted EPS": ni / 1e8,
                        "Operating Income": rev * 0.22, "EBIT": rev * 0.22, "Interest Expense": rev * 0.01}).T
    bal = pd.DataFrame({"Stockholders Equity": ni * 6, "Total Assets": ni * 10, "Current Liabilities": ni * 2,
                        "Total Debt": ni * 1.5, "Cash And Cash Equivalents": ni, "Accounts Receivable": rev * 0.15,
                        "Ordinary Shares Number": pd.Series([1e8] * 4, index=years)}).T
    cf = pd.DataFrame({"Free Cash Flow": ni * 0.9, "Operating Cash Flow": ni * 1.2}).T
    info = {"currentPrice": float(close[-1]), "longName": "Test Co", "sector": "Financial Services" if financial else "Technology",
            "sharesOutstanding": 1e8, "marketCap": float(close[-1]) * 1e8, "trailingEps": float(ni.iloc[-1] / 1e8),
            "heldPercentInsiders": 0.55, "revenueGrowth": 0.12, "earningsGrowth": 0.14, "targetMeanPrice": float(close[-1]) * 1.1,
            "recommendationMean": 2.1, "payoutRatio": 0.4, "dividendRate": 20, "bookValue": float(ni.iloc[-1] * 6 / 1e8),
            "enterpriseToEbitda": 18, "forwardPE": 20, "returnOnAssets": 0.015}
    bm = pd.Series(20000 * np.exp(np.cumsum(rng.normal(0.0003, 0.009, len(idx)))), index=idx)
    return Snapshot(symbol="TEST.NS", info=info, history=hist, income=inc, balance=bal, cashflow=cf, benchmark=bm)


def test_pipeline_runs():
    for kw in ({}, {"financial": True}, {"price_drift": -0.0008}, {"price_drift": 0.0015}):
        r = analyze(fake_snapshot(**kw))
        assert r["score"]["total"] is not None
        assert r["rec"]["verdict"]
        print(kw, "->", r["score"]["total"], r["rec"]["verdict"], "price", round(r["metrics"]["price"]),
              "fair", round(r["valuation"]["fair_value"] or 0), r["valuation"]["methods"].keys())


def test_red_flag_avoid():
    r = analyze(fake_snapshot(), gov=Governance(pledge_pct=40))
    assert r["rec"]["verdict"] == "AVOID"


if __name__ == "__main__":
    test_pipeline_runs(); test_red_flag_avoid(); print("OK")
