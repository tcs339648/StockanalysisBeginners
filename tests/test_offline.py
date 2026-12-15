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



def asianpaints_like():
    """Flat profits, Yahoo EPS row missing, history of ~55-60x P/E, high ROE."""
    s = fake_snapshot()
    years = s.income.columns
    ni = pd.Series([4100, 5460, 3700, 4000], index=years) * 1e7
    rev = pd.Series([34500, 35400, 33900, 34800], index=years) * 1e7
    s.income = pd.DataFrame({"Total Revenue": rev, "Net Income": ni, "Operating Income": rev * 0.18,
                             "EBIT": rev * 0.18, "Interest Expense": rev * 0.006}).T     # no EPS row
    sh = pd.Series([95.9e7] * 4, index=years)
    s.balance = pd.DataFrame({"Stockholders Equity": pd.Series([16000, 18500, 19000, 20000], index=years) * 1e7,
                              "Total Assets": pd.Series([28000, 31000, 32000, 33000], index=years) * 1e7,
                              "Current Liabilities": pd.Series([8000, 8500, 8800, 9000], index=years) * 1e7,
                              "Total Debt": pd.Series([1500] * 4, index=years) * 1e7,
                              "Cash And Cash Equivalents": pd.Series([3000] * 4, index=years) * 1e7,
                              "Ordinary Shares Number": sh}).T
    s.cashflow = pd.DataFrame({"Free Cash Flow": pd.Series([2500, 4000, 3500, 3600], index=years) * 1e7,
                               "Operating Cash Flow": ni * 1.1}).T
    # price path giving ~55-60x P/E at each year end, now 2611
    idx = s.history.index
    eps_hist = (ni / sh).reindex(idx, method="ffill").bfill()
    px = (eps_hist * 58).to_numpy().copy()
    px[-1] = 2611.2
    s.history = s.history.assign(Close=px, High=px * 1.01, Low=px * 0.99)
    s.info.update({"currentPrice": 2611.2, "trailingEps": 41.7, "sharesOutstanding": 95.9e7, "sector": "Basic Materials",
                   "bookValue": 208, "marketCap": 2611.2 * 95.9e7, "targetMeanPrice": 2500, "forwardPE": 55})
    return s


def test_asianpaints_like():
    r = analyze(asianpaints_like())
    v, m = r["valuation"], r["metrics"]
    print("AP-like: hist PE", round(m["hist_pe_median"] or 0, 1), "quality", m["quality"], "fair PE", round(v["fair_pe"], 1),
          {k: round(x) for k, x in v["methods"].items()}, "fair", round(v["fair_value"]), "implied g",
          round(v["implied_growth"] * 100, 1), r["rec"]["verdict"])
    print("  ", r["rec"]["headline"]); [print("   -", x) for x in r["rec"]["reasons"]]
    assert m["hist_pe_median"] and v["fair_value"] > 1000


if __name__ == "__main__":
    test_pipeline_runs(); test_red_flag_avoid(); test_asianpaints_like(); print("OK")
