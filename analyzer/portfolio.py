"""Portfolio review: read a broker holdings file, give Hold / Add / Trim / Review signals,
and suggest new buys that fit the portfolio (diversification-aware)."""
from __future__ import annotations

import difflib
import io
import re

import pandas as pd

# Indian listed-equity capital gains (Budget 2026-27 left these unchanged; surcharge & 4% cess extra)
STCG_RATE = 0.20          # held 12 months or less
LTCG_RATE = 0.125         # held more than 12 months
LTCG_EXEMPTION = 125_000  # per person per financial year, across all equity LTCG

SYM_KEYS = ["symbol", "trading symbol", "tradingsymbol", "instrument", "scrip", "scrip name", "stock symbol",
            "ticker", "scrip code", "nse symbol"]
NAME_KEYS = ["stock name", "company name", "company", "security name", "name", "stock", "security"]
QTY_KEYS = ["quantity available", "net qty", "net quantity", "quantity", "qty", "holding qty", "holdings",
            "no. of shares", "shares", "units", "free qty"]
AVG_KEYS = ["average price", "avg price", "average buy price", "avg. price", "avg cost", "average cost", "buy avg",
            "avg. cost", "avg buy price", "buy price", "cost price", "purchase price", "avg rate", "average rate"]


def _norm(s) -> str:
    return re.sub(r"\s+", " ", str(s).strip().lower().replace("\n", " ")).replace("₹", "").strip(" .:")


def _find(cols: list[str], keys: list[str]) -> int | None:
    for k in keys:                       # exact match first
        for i, c in enumerate(cols):
            if c == k:
                return i
    for k in keys:                       # then "contains"
        for i, c in enumerate(cols):
            if k in c:
                return i
    return None


def _to_num(x):
    try:
        return float(str(x).replace(",", "").replace("₹", "").strip())
    except (TypeError, ValueError):
        return None


def _clean_symbol(s) -> str | None:
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return None
    s = str(s).strip().upper()
    s = re.sub(r"(\.NS|\.BO|-EQ|-BE| EQ| BE)$", "", s).strip()
    return s or None


def _read_tables(data: bytes, filename: str) -> list[pd.DataFrame]:
    name = filename.lower()
    if name.endswith((".xlsx", ".xlsm", ".xls")):
        sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, header=None, dtype=str)
        return list(sheets.values())
    text = data.decode("utf-8-sig", errors="replace")
    sep = "\t" if text.count("\t") > text.count(",") else ","
    return [pd.read_csv(io.StringIO(text), header=None, dtype=str, sep=sep, engine="python",
                        on_bad_lines="skip", skip_blank_lines=False)]


def match_name(name: str, universe: pd.DataFrame) -> str | None:
    """Map a company name (Groww-style files) to an NSE symbol from the app's stock lists."""
    def simp(x):
        x = re.sub(r"\b(ltd|limited|ltd\.|inc|corp|corporation|co|company|the|india)\b", "", str(x).lower())
        return re.sub(r"[^a-z0-9& ]", "", x).strip()
    names = {simp(n): s for n, s in zip(universe["name"], universe["symbol"])}
    hit = difflib.get_close_matches(simp(name), list(names), n=1, cutoff=0.6)
    return names[hit[0]] if hit else None


def parse_holdings(data: bytes, filename: str, universe: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Return (holdings, notes). holdings columns: Symbol, Name, Qty, Avg price."""
    notes = []
    for raw in _read_tables(data, filename):
        raw = raw.dropna(how="all").reset_index(drop=True)
        for r in range(min(len(raw), 40)):
            cols = [_norm(c) for c in raw.iloc[r].tolist()]
            qi = _find(cols, QTY_KEYS)
            si, ni = _find(cols, SYM_KEYS), _find(cols, NAME_KEYS)
            if qi is None or (si is None and ni is None):
                continue
            ai = _find(cols, AVG_KEYS)
            body = raw.iloc[r + 1:]
            rows = []
            for _, row in body.iterrows():
                vals = row.tolist()
                qty = _to_num(vals[qi])
                if not qty or qty <= 0:
                    continue
                sym = _clean_symbol(vals[si]) if si is not None else None
                nm = str(vals[ni]).strip() if ni is not None and pd.notna(vals[ni]) else ""
                if sym and not re.fullmatch(r"[A-Z0-9&\-]{1,20}", sym):
                    sym = None
                if not sym and nm:
                    sym = match_name(nm, universe)
                    if not sym:
                        notes.append(f"Couldn't find an NSE symbol for '{nm}'. Type it in the table.")
                rows.append({"Symbol": sym or "", "Name": nm,
                             "Qty": qty, "Avg price": _to_num(vals[ai]) if ai is not None else None})
            if not rows:
                continue
            df = pd.DataFrame(rows)
            if ai is None:
                notes.append("No average-price column found. Enter your buy prices to see profit and tax.")
            # merge duplicate lines (same stock in several lots)
            df["_cost"] = df["Qty"] * df["Avg price"].fillna(0)
            df["_key"] = df["Symbol"].where(df["Symbol"] != "", "?" + df["Name"])
            g = df.groupby("_key", as_index=False, sort=False).agg(
                {"Symbol": "first", "Name": "first", "Qty": "sum", "_cost": "sum"})
            g["Avg price"] = (g["_cost"] / g["Qty"]).where(g["_cost"] > 0)
            return g.drop(columns=["_cost", "_key"]), notes
    return pd.DataFrame(columns=["Symbol", "Name", "Qty", "Avg price"]), [
        "Couldn't find a holdings table. The file needs columns for the stock (symbol or name) and the quantity."]


# ------------------------------------------------------------------ signals
def holding_signal(price: float, rec: dict, weight: float, uncertain: bool) -> tuple[str, str]:
    v = rec.get("verdict", "")
    fv, entry = rec.get("fair_value"), rec.get("entry_price")
    flags = rec.get("flags", [])
    if v == "AVOID":
        why = flags[0] if flags else "Overall score is below 55 under the framework."
        return "Review for exit", why
    if weight > 0.15:
        return "Trim", f"It's {weight*100:.0f}% of your portfolio. Many investors keep one stock under 10-15%."
    if fv and price > fv * (1.6 if uncertain else 1.4):
        return "Trim", f"Trading {(price/fv-1)*100:.0f}% above our fair value of ₹{fv:,.0f}. Consider booking some profit."
    if entry and price <= entry and not flags and weight < 0.10:
        return "Add more", f"At or below the good buy price of ₹{entry:,.0f}, with no warning signs."
    if v == "NO VALUATION":
        return "Hold, review", "We can't estimate a fair value (profits or cash flow negative). Check recent results."
    if fv and price <= fv:
        return "Hold", f"Below fair value (₹{fv:,.0f}). Fine to keep; add only nearer ₹{entry:,.0f}." if entry else "Below fair value."
    if fv:
        return "Hold", f"Somewhat above fair value (₹{fv:,.0f}). Keep, but don't add at this price."
    return "Hold", "Not enough data for a stronger signal."


def tax_if_sold(price: float, avg: float | None, qty: float, held_over_1y: bool) -> tuple[float | None, str]:
    if not avg or avg <= 0:
        return None, "Enter buy price"
    gain = (price - avg) * qty
    if gain <= 0:
        return 0.0, "Loss: can offset other gains"
    if held_over_1y:
        return gain * LTCG_RATE, f"LTCG 12.5% (first ₹1.25 lakh of yearly LTCG is tax-free)"
    return gain * STCG_RATE, "STCG 20% (held 12 months or less)"


# ------------------------------------------------------------------ what to buy next
def suggest_buys(screen: pd.DataFrame, sector_w: dict, held: set[str], amount: float, n: int = 6,
                 per_sector: int = 2) -> pd.DataFrame:
    """Rank screener stocks below fair value, favouring sectors the portfolio lacks."""
    if screen is None or screen.empty:
        return pd.DataFrame()
    c = screen[(screen["Below fair value"]) & (screen["Red flags"] == 0) & (screen["Score"].fillna(0) >= 60)
               & (~screen["Fair value uncertain"]) & (~screen["Symbol"].isin(held))].copy()
    if c.empty:
        return c

    def fit(sec):
        w = sector_w.get(sec, 0.0)
        if w == 0:
            return 15, "New sector for you, so it adds diversification"
        if w < 0.10:
            return 7, f"You have only {w*100:.0f}% in {sec}"
        if w > 0.30:
            return -25, f"You already have {w*100:.0f}% in {sec}: adding more raises concentration"
        return 0, f"You have {w*100:.0f}% in {sec}"

    fits = c["Sector"].map(fit)
    c["Fit bonus"] = [f[0] for f in fits]
    c["Why it fits"] = [f[1] for f in fits]
    c["Rank score"] = (c["Upside %"].fillna(0).clip(upper=60) + c["Fit bonus"]
                       + (c["Score"].fillna(60) - 60) / 2 + c["Quality"].astype(int) * 5)
    c = c.sort_values("Rank score", ascending=False)
    c = c.groupby("Sector", group_keys=False).head(per_sector)
    light = c[c["Fit bonus"] > -25]
    if len(light) >= n:            # skip already-heavy sectors when there are enough alternatives
        c = light
    c = c.sort_values("Rank score", ascending=False).head(n)
    if amount and len(c):
        each = amount / len(c)
        c["Suggested amount"] = each
        c["Shares"] = (each // c["Price"]).astype(int)
    return c


def template_csv() -> bytes:
    return ("Symbol,Quantity,Average Price\nTCS,10,3500\nHDFCBANK,25,850\nASIANPAINT,5,2900\n").encode()
