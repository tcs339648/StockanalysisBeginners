# 📈 Stock Advisor (NSE)

A Streamlit app that scores Indian stocks with a 71-factor framework. It tells you:

* **Buy now, accumulate, wait for a dip, or avoid**, with the exact entry price and how far the price must fall
* **Estimated fair value** from earnings, DCF and book-value methods
* **A weighted 0–100 scorecard**: financials, valuation, moat, governance, growth, debt/cash flow, technicals
* **A value screener** that lists Nifty 50 (or your own list) stocks trading at a good valuation today
* **My portfolio**: upload your broker's holdings file for Hold / Add / Trim / Exit signals, tax estimates,
  sector mix, and buy ideas that fit what you already own

Data: Yahoo Finance via `yfinance`. It is free, needs no API key, and prices can lag NSE by a few minutes.

## Run locally
```bash
pip install -r requirements.txt
streamlit run app.py
```

## Deploy (GitHub → Streamlit Community Cloud)
1. Create a new GitHub repo (e.g. `stock-advisor`) and push this folder:
   ```bash
   git init && git add . && git commit -m "Stock advisor"
   git branch -M main
   git remote add origin https://github.com/<your-username>/stock-advisor.git
   git push -u origin main
   ```
2. Go to **share.streamlit.io**, sign in with GitHub, and click **Create app → Deploy a public app from GitHub**.
3. Pick the repo, branch `main`, main file `app.py`, and click **Deploy**. You get a URL like
   `https://<name>.streamlit.app`.
4. Every `git push` redeploys the app automatically.

> If your company network blocks share.streamlit.io or Yahoo Finance, deploy and use it from a personal network.

## Project layout
```
app.py                 Streamlit UI (3 tabs)
analyzer/data.py       Yahoo Finance fetch (price, statements, info, Nifty benchmark)
analyzer/metrics.py    Factor calculations (CAGR, ROE, ROCE, FCF, RSI, MACD, DMAs …)
analyzer/valuation.py  Intrinsic value (earnings, DCF, book value)
analyzer/scoring.py    Weighted scorecard + governance inputs
analyzer/recommend.py  Buy / wait / avoid logic and tranche plan
analyzer/explain.py    Plain-English summary, glossary, investment plan
analyzer/portfolio.py  Holdings file reader, portfolio signals, buy ideas
data/nifty50.csv       Screener universe (edit to add your own lists)
tests/test_offline.py  Offline test with synthetic data
METHODOLOGY.md         Shown inside the app
```

## Customising
* **Thresholds / weights**: `analyzer/scoring.py` (`WEIGHTS` and the `lin(value, weak, strong)` calls).
* **Universe**: add CSV files under `data/` (columns `symbol,name,sector`). The Nifty 50 list reflects the
  30 Sep 2026 rebalance (BSE in, Wipro out). Update it after each semi-annual NSE review.
* **Yahoo rate limits** on Streamlit Cloud: lower "Parallel requests" in the screener. Results are cached for 30 minutes.

⚠️ For screening and education only. Not investment advice.
