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
* **Earnings method**: TTM EPS × fair P/E. The fair P/E averages:
  * a growth-justified P/E (1.5 × growth),
  * the stock's own historical P/E (price ~3 months after each year end ÷ that year's EPS),
  * the sector-median P/E (after a screener run).

  **Quality businesses** (ROE ≥ 15%, debt/equity < 1, operating cash flow ≥ 70% of profit; for banks and NBFCs ROE ≥ 14% or ROA ≥ 1.5%) never get a fair
  P/E below **21×**, roughly the long-run Nifty P/E. Other companies have a floor of 10×.
* **DCF** (non-financials): last-3-year average FCF, growth fading to terminal growth over 5 years, discounted at the
  cost of equity, minus net debt.
* **Book value** (financials): BVPS × (ROE − g) / (r − g), where g = ROE × share of profit retained (sustainable growth), kept between 5% and r − 1.5%.

The two methods are averaged 50/50. If they disagree by more than 2×, quality businesses weight the earnings
method 70/30 and the app flags the fair value as **uncertain**.

Growth assumed = median of revenue, PAT and EPS CAGR, cut by 20% and capped at 4–20%. When Yahoo has no annual
EPS (common for Indian stocks), EPS history is worked out as net profit ÷ shares. Old EPS and share counts are adjusted for splits and bonus issues, because Yahoo adjusts past prices but not past EPS.

**Price implies growth**: the EPS growth per year, for 10 years, that today's price needs in order to earn your
discount rate if the stock ends at a 20× P/E. Compare it with the growth the company has delivered. When the
implied figure is far higher, the market is paying for growth that hasn't happened yet.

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

### 4. Portfolio review (My portfolio tab)
| Signal | When |
|---|---|
| 🔴 **Review for exit** | Framework verdict is AVOID: red flags (pledge > 25%, auditor concern, interest cover < 1.5) or score < 55 |
| 🟠 **Trim** | The stock is over 15% of your portfolio, or the price is 40%+ above fair value (60%+ when the fair value is uncertain) |
| 🟢 **Add more** | Price at or below the buy price, no warning signs, and under 10% of the portfolio |
| 🟡 **Hold, review** | No fair value can be estimated (negative profits or cash flow) |
| 🔵 **Hold** | Everything else |

**Tax estimate if sold today:** gains on listed shares held 12 months or less are taxed at 20% (STCG); held longer,
12.5% (LTCG) with the first ₹1.25 lakh of long-term gains per person per year tax-free. Surcharge and 4% cess are extra.
Rates as per Budget 2026-27; check the latest rules before selling.

**Buy ideas for your portfolio:** stocks below fair value with no warning signs, score 60+, a reliable fair value, and
not already held. Ranking = upside (capped at 60%) + sector fit (+15 for a sector you don't own, +7 if under 10%,
−25 if over 30%) + score bonus + 5 for quality businesses. At most 2 per sector; sectors over 30% are skipped when there
are enough alternatives. Money is split equally as a starting point.
