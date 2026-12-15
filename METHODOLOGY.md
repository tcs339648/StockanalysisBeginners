## How the app decides

### 1. Weighted scorecard (0–100)

| Category | Weight | Factors used (framework #) |
|---|---|---|
| Financial performance | 25% | Revenue, PAT, EPS CAGR (1–3), ROE (4), ROCE (5), operating-margin trend (8), net margin (9) |
| Valuation | 20% | P/E vs own history (15, 21), P/E vs sector peers (23), PEG (17), EV/EBITDA or P/B for financials (16, 18), price vs intrinsic value (22), dividend yield (20) |
| Business quality & moat | 15% | Growth consistency, margin stability (pricing power, 44), return-on-capital level (35), scale, optional manual moat rating |
| Management & governance | 15% | Promoter holding & trend (24, 60), pledging (25), auditor (29), related-party transactions (28), share dilution (31), management rating (26, 30) |
| Future growth | 10% | Latest-quarter revenue and earnings growth, analyst target and consensus, forward-P/E-implied growth (45) |
| Debt & cash-flow quality | 10% | Debt/equity (6), interest coverage (7), FCF consistency (10), OCF vs PAT (11), receivable days (12), payout (13) |
| Technicals & trend | 5% | 50/200-DMA (46–47), RSI (48), MACD (49), relative strength vs Nifty (54) |

Each factor is scaled linearly to 0–10 between a "weak" and a "strong" threshold based on your framework
(e.g. ROE 5% → 0, 20% → 10; D/E 1.5 → 0, 0.1 → 10). Factors with no data are **skipped, not scored as zero**.
The app shows the data coverage next to the score.

**Banks, NBFCs and insurers** skip D/E, interest coverage, FCF and EV/EBITDA, and use P/B, ROA and a
book-value method instead.

| Score | Meaning |
|---|---|
| 85–100 | Strong candidate for further evaluation |
| 70–84 | Attractive candidate, subject to valuation and risks |
| 55–69 | Requires deeper investigation |
| < 55 | Significant concerns |

### 2. Fair value
Average of the methods that apply:
* **Earnings**: TTM EPS × fair P/E. The fair P/E averages the stock's own historical P/E, the sector-median P/E
  (after a screener run) and a growth-justified P/E (1.5 × growth).
* **DCF** (non-financials): last-3-year average FCF, growth fading to terminal growth over 5 years,
  discounted at the cost of equity, minus net debt.
* **Book value** (financials): BVPS × (ROE − g) / (r − g).

Growth assumed = median of revenue, PAT and EPS CAGR, cut by 20% and capped at 4–20%.

### 3. Buy / wait decision
| Condition | Verdict |
|---|---|
| Score < 55, or pledge > 25%, auditor concern, or interest coverage < 1.5 | **AVOID** |
| Price ≤ entry price, uptrend intact | **BUY NOW** (no need to wait for a dip) |
| Price ≤ entry price, below 200-DMA with bearish MACD | **BUY IN TRANCHES** |
| Entry price < price ≤ fair value | **ACCUMULATE** (or **ACCUMULATE ON DIPS** if RSI > 70) |
| Price > fair value | **WAIT FOR DIP**, with the target price and % fall needed |

Entry price = fair value × (1 − margin of safety). For high-quality stocks (score ≥ 80, no red flags) the entry
price is fair value itself, because such businesses rarely trade at a deep discount.

### Limits
* Free Yahoo data has about 4 years of annual statements, so "5/10-year" growth uses the longest window available.
* Quarterly shareholding changes (FII/DII/MF), pledging, order book, contingent liabilities and auditor remarks
  are not in free data. Enter governance items manually on the stock page.
* Scores are a decision aid, not a validated predictor of returns. This is not investment advice.
