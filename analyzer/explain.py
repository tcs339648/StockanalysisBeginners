"""Beginner-friendly layer: plain-English summary, glossary, investment plan,
red-flag explanations and comparison with a Nifty 50 index fund."""
from __future__ import annotations

import math

import pandas as pd

# ------------------------------------------------------------------ glossary
GLOSSARY = {
    "Current price": "What one share costs on NSE right now (Yahoo data can lag a few minutes).",
    "Fair value": "Our estimate of what one share is really worth, based on the company's profits, cash and history. "
                  "It is an estimate, not a promise.",
    "Buy price": "The price at which the share is cheap enough to give you a cushion (margin of safety) "
                 "in case our estimate is too optimistic.",
    "Margin of safety": "A discount you insist on below fair value. A 20% margin means you only buy at 80% of fair value.",
    "Dip needed": "How far the price has to fall before it reaches the buy price.",
    "Score": "A 0-100 rating of the business and price across 7 areas: profits, valuation, business strength, "
             "management, growth, debt and price trend. 70+ is good, below 55 is weak.",
    "P/E": "Price ÷ earnings per share. P/E 25 means you pay ₹25 for every ₹1 the company earns in a year. "
           "Lower is cheaper, but fast-growing companies usually deserve a higher P/E.",
    "EPS": "Earnings per share: the company's yearly profit divided by the number of shares.",
    "ROE": "Return on equity: profit earned on the shareholders' money. 15%+ is good; it shows how well the "
           "company uses your capital.",
    "ROCE": "Return on capital employed: profit earned on all money in the business (shareholders' + borrowed). "
            "15-20%+ is good.",
    "ROA": "Return on assets: for banks, profit as a share of everything they have lent and own. 1.5%+ is strong.",
    "P/B": "Price ÷ book value (what the company owns minus what it owes). Mainly used for banks.",
    "Debt to equity": "Borrowed money compared with shareholders' money. Below 0.5 is comfortable; above 2 is risky.",
    "Interest coverage": "How many times profit covers interest payments. Above 3 is healthy; below 1.5 is a warning.",
    "Free cash flow": "Cash left after running and expanding the business. It can pay dividends or reduce debt.",
    "DCF": "Discounted cash flow: values a company by adding up the cash it should produce in future, "
           "converted into today's money.",
    "CAGR": "Compound annual growth rate: the average yearly growth over several years.",
    "Price implies growth": "The yearly profit growth the company must deliver for 10 years to justify today's price. "
                            "Compare it with what it has actually delivered.",
    "Moving average (DMA)": "The average price over the last 50 or 200 days. A price above its 200-day average "
                            "usually means the trend is up.",
    "RSI": "Relative strength index (0-100). Above 70 means the price rose fast and may cool off; "
           "below 30 means it fell fast.",
    "Promoter pledge": "Promoters have borrowed against their shares. If the price falls, lenders may sell them, "
                       "which can push the price down further.",
    "Index fund": "A low-cost fund that simply buys all 50 Nifty stocks. A good benchmark: if a stock can't beat it, "
                  "the index fund is the simpler choice.",
}

# ------------------------------------------------------------------ verdicts
FRIENDLY = {
    "BUY NOW": ("green", "Good time to buy"),
    "BUY IN TRANCHES": ("green", "Good price, buy in 3 parts"),
    "ACCUMULATE": ("green", "Fair price, buy slowly"),
    "ACCUMULATE ON DIPS": ("amber", "Buy only on small dips"),
    "WAIT FOR DIP": ("amber", "Wait for a lower price"),
    "NO VALUATION": ("amber", "Can't value it; be careful"),
    "INSUFFICIENT DATA": ("amber", "Not enough data"),
    "AVOID": ("red", "Stay away for now"),
}
LIGHT = {"green": ("#0aac23", "🟢"), "amber": ("#f2a600", "🟡"), "red": ("#dc3c3d", "🔴")}


def friendly(verdict: str) -> tuple[str, str]:
    return FRIENDLY.get(verdict, ("amber", verdict.title()))


def _inr(x):
    return "—" if x is None else f"₹{x:,.0f}"


def plain_summary(m: dict, val: dict, score: dict, rec: dict) -> str:
    """Two or three sentences a first-time investor can act on."""
    total = score.get("total")
    v = rec.get("verdict", "")
    if total is None:
        return "There isn't enough financial data to judge this stock. Try another one, or check it on Screener.in."
    biz = ("a strong business" if total >= 75 else "a decent business" if total >= 60
           else "a business with some weak spots" if total >= 55 else "a business with serious concerns")
    parts = [f"{m.get('name', 'This company')} looks like {biz} (score {total:.0f}/100)."]
    fv, price = rec.get("fair_value"), m.get("price")
    if fv and price:
        diff = price / fv - 1
        if diff <= -0.2:
            parts.append(f"At {_inr(price)} the share looks cheap: about {abs(diff)*100:.0f}% below our estimate of {_inr(fv)}.")
        elif diff <= 0:
            parts.append(f"At {_inr(price)} the share is fairly priced: a little below our estimate of {_inr(fv)}.")
        elif diff <= 0.25:
            parts.append(f"At {_inr(price)} the share is a bit expensive: about {diff*100:.0f}% above our estimate of {_inr(fv)}.")
        else:
            parts.append(f"At {_inr(price)} the share is expensive: about {diff*100:.0f}% above our estimate of {_inr(fv)}.")
    ig = val.get("implied_growth")
    hist = sorted(g for g in (m.get("eps_cagr"), m.get("pat_cagr"), m.get("revenue_cagr")) if g is not None)
    if ig is not None and hist:
        h = hist[len(hist) // 2]
        if ig > h + 0.05:
            parts.append(f"The price assumes profits grow about {ig*100:.0f}% a year, much faster than the "
                         f"{max(h, 0)*100:.0f}% it has managed recently. That is a risk if growth doesn't pick up.")
        elif ig < h - 0.03:
            parts.append(f"The price only assumes about {max(ig, 0)*100:.0f}% yearly profit growth, below the "
                         f"{h*100:.0f}% it has delivered, which is reassuring.")
    action = {
        "BUY NOW": "If it suits your plan, you can buy at today's price.",
        "BUY IN TRANCHES": "The price is attractive but still falling, so split your money into 3 parts and buy over a few weeks.",
        "ACCUMULATE": f"Buy in small amounts over time rather than all at once. The ideal price is {_inr(rec.get('entry_price'))} or lower.",
        "ACCUMULATE ON DIPS": "It has risen quickly in recent weeks, so wait for a small fall before buying.",
        "WAIT FOR DIP": f"Patience pays here: consider waiting until it is near {_inr(rec.get('entry_price'))}.",
        "AVOID": "There are warning signs, so it is safer to look at other stocks.",
        "NO VALUATION": "We can't estimate its value because profits or cash flow are negative. Beginners should usually skip such stocks.",
    }.get(v)
    if action:
        parts.append(action)
    if val.get("warning"):
        parts.append("Our fair-value estimate is less certain than usual for this company.")
    return " ".join(parts)


# ------------------------------------------------------------------ red flags in plain words
def explain_flag(flag: str) -> str:
    f = flag.lower()
    if "pledge" in f:
        return (flag + " Promoters borrowed against their shares. If the price falls, lenders can sell them, "
                "which can push the price down even further.")
    if "auditor" in f:
        return flag + " The auditor checks the accounts. Concerns from them mean the reported numbers may not be reliable."
    if "related-party" in f:
        return flag + " Deals between the company and its promoters' other businesses can move money away from shareholders."
    if "leverage" in f:
        return flag + " The company has borrowed a lot. In a slowdown, interest payments can squeeze profits hard."
    if "interest coverage" in f:
        return flag + " Profits barely cover interest. A bad year could make it hard to pay lenders."
    if "cash flow" in f:
        return flag + " Profits on paper aren't turning into cash. This can be an early sign of trouble."
    if "historical p/e" in f or "excessive valuation" in f:
        return flag + " Buying far above its usual valuation means a long wait for gains if growth disappoints."
    return flag


def size_liquidity_warnings(m: dict, history: pd.DataFrame) -> list[str]:
    out = []
    mc = m.get("market_cap")
    if mc is not None and mc < 2e11:   # < ₹20,000 Cr
        out.append(f"Smaller company (market value about ₹{mc/1e7:,.0f} crore). Prices of smaller companies can "
                   "swing 30-50% in a year. Keep the amount small.")
    try:
        traded = float((history["Close"] * history["Volume"]).iloc[-20:].mean())
        if traded < 5e7:   # < ₹5 Cr a day
            out.append(f"Thinly traded (about ₹{traded/1e7:.1f} crore of shares change hands a day). "
                       "It may be hard to sell quickly at a fair price.")
    except Exception:
        pass
    vol = m.get("volatility")
    if vol is not None and vol > 0.45:
        out.append(f"Very volatile: the price typically moves about {vol*100:.0f}% in a year. Only invest money you can leave alone.")
    return out


# ------------------------------------------------------------------ investment plan
def investment_plan(rec: dict, price: float, amount: float) -> dict:
    """Turn the verdict into rupees and share counts."""
    v = rec.get("verdict", "")
    entry = rec.get("entry_price")
    if amount <= 0 or not price:
        return {"steps": [], "note": "Enter an amount to see a plan."}
    if v == "AVOID":
        return {"steps": [], "note": "We suggest not investing in this stock right now."}
    if v in ("NO VALUATION", "INSUFFICIENT DATA"):
        return {"steps": [], "note": "We can't suggest a plan without a fair-value estimate."}
    if v == "BUY NOW":
        levels = [(price, 1.0, "Now")]
    elif v in ("BUY IN TRANCHES", "ACCUMULATE"):
        t = rec.get("tranches") or [price, price * 0.95, price * 0.9]
        levels = [(lvl, 1 / len(t), "Now" if i == 0 else "If it falls to") for i, lvl in enumerate(t)]
    elif v == "ACCUMULATE ON DIPS":
        t = (rec.get("tranches") or [price])[1:] or [price * 0.95]
        levels = [(lvl, 1 / len(t), "If it falls to") for lvl in t]
    else:   # WAIT FOR DIP
        levels = [(entry or price, 1.0, "Wait until it falls to")]
    steps, spent = [], 0.0
    for lvl, w, lab in levels:
        sh = math.floor(amount * w / lvl)
        cost = sh * lvl
        spent += cost
        steps.append({"when": lab, "price": lvl, "shares": sh, "cost": cost})
    note = ""
    if all(s["shares"] == 0 for s in steps):
        note = f"₹{amount:,.0f} is less than one share at these prices. Consider a mutual fund or a cheaper stock."
    elif any(s["shares"] == 0 for s in steps):
        note = "The amount is too small to split into parts. Buy fewer, larger parts instead."
    return {"steps": steps, "spent": spent, "left": amount - spent, "note": note}


# ------------------------------------------------------------------ vs index fund
def returns_vs_index(history: pd.DataFrame, bench: pd.Series) -> list[dict]:
    """Yearly return of the stock (with dividends where Yahoo provides 'Adj Close') vs Nifty 50 price index."""
    if history is None or history.empty:
        return []
    px = history["Adj Close"] if "Adj Close" in history.columns else history["Close"]
    px = px.dropna()
    out = []
    for yrs in (1, 3, 5):
        start = px.index[-1] - pd.DateOffset(years=yrs)
        if px.index[0] > start + pd.Timedelta(days=20):
            continue
        s0 = px[px.index >= start].iloc[0]
        r_s = (px.iloc[-1] / s0) ** (1 / yrs) - 1
        r_b = None
        if bench is not None and len(bench) and bench.index[0] <= start + pd.Timedelta(days=20):
            b0 = bench[bench.index >= start].iloc[0]
            r_b = (bench.iloc[-1] / b0) ** (1 / yrs) - 1
        out.append({"years": yrs, "stock": r_s, "nifty": r_b})
    return out


READINESS = [
    "I have an emergency fund of at least 6 months' expenses kept aside",
    "I won't need this money for at least 3 years",
    "I'm not borrowing money to buy shares",
    "This stock will be less than 10% of all my investments",
    "I'm OK if the price falls 30% for a while",
]
