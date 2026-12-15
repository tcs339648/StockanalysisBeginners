"""Stock Advisor — NSE stock evaluation against a 71-factor framework.

Run locally:   streamlit run app.py
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from analyzer.data import fetch_benchmark, fetch_snapshot, load_universe, to_yahoo
from analyzer.explain import (GLOSSARY, LIGHT, READINESS, explain_flag, friendly, investment_plan,
                              plain_summary, returns_vs_index, size_liquidity_warnings)
from analyzer.pipeline import analyze
from analyzer.portfolio import holding_signal, parse_holdings, suggest_buys, tax_if_sold, template_csv
from analyzer.scoring import WEIGHTS, Governance, score_band
from analyzer.valuation import ValuationParams

st.set_page_config(page_title="Stock Advisor — NSE", page_icon="📈", layout="wide")

ROOT = Path(__file__).parent
UNIVERSE = load_universe(str(ROOT / "data" / "nifty50.csv"))
MIDCAPS = load_universe(str(ROOT / "data" / "large_midcaps.csv"))
ALL_STOCKS = pd.concat([UNIVERSE, MIDCAPS]).drop_duplicates("symbol").sort_values("name")
IST = ZoneInfo("Asia/Kolkata")
G = GLOSSARY

# Palette (validated categorical slots + reserved status colours)
C_PRICE, C_DMA50, C_DMA200 = "#257de0", "#f47230", "#00b894"
C_MUTED, C_TEXT = "#666666", "#191919"
STATUS = {"good": ("#0aac23", "✅"), "warning": ("#fbb315", "⏳"), "serious": ("#f18a59", "⚠️"), "critical": ("#dc3c3d", "⛔")}


# ---------------------------------------------------------------- data (cached)
@st.cache_data(ttl=6 * 3600, show_spinner=False)
def get_benchmark():
    return fetch_benchmark()


@st.cache_data(ttl=30 * 60, show_spinner=False)
def get_snapshot(symbol: str):
    return fetch_snapshot(symbol, get_benchmark())


def inr(x, d=0):
    return "—" if x is None else f"₹{x:,.{d}f}"


def pct(x, d=1):
    return "—" if x is None else f"{x*100:.{d}f}%"


# ---------------------------------------------------------------- sidebar
st.sidebar.title("📈 Stock Advisor")
st.sidebar.caption("NSE stocks · data from Yahoo Finance (can lag the exchange by a few minutes)")
mode = st.sidebar.radio("View", ["Beginner", "Expert"], horizontal=True,
                        help="Beginner shows the answer in plain words. Expert adds the full scorecard and valuation maths.")
beginner = mode == "Beginner"

risk = st.sidebar.selectbox("How careful do you want to be?",
                            ["Careful", "Balanced", "Adventurous"], index=1,
                            help="Sets the margin of safety: how far below fair value a stock must be before we call it a buy.")
mos_default = {"Careful": 0.30, "Balanced": 0.20, "Adventurous": 0.10}[risk]
st.sidebar.caption({"Careful": "Buy only at a 30% discount to fair value. Fewer buy signals, more cushion.",
                    "Balanced": "Buy at a 20% discount to fair value.",
                    "Adventurous": "Buy at a 10% discount. More buy signals, less cushion."}[risk])

disc, tg, mos = 0.12, 0.05, mos_default
if not beginner:
    with st.sidebar.expander("Valuation assumptions", expanded=False):
        disc = st.slider("Discount rate (cost of equity)", 0.09, 0.16, 0.12, 0.005, format="%.3f")
        tg = st.slider("Terminal growth", 0.03, 0.07, 0.05, 0.005, format="%.3f")
        mos = st.slider("Margin of safety", 0.0, 0.40, mos_default, 0.05, help=G["Margin of safety"])
params = ValuationParams(discount_rate=disc, terminal_growth=tg, margin_of_safety=mos)

if st.sidebar.button("🔄 Refresh live data"):
    st.cache_data.clear()
    st.rerun()

st.sidebar.markdown("---")
st.sidebar.caption("Screening aid only, not investment advice. Verify with annual reports, "
                   "shareholding filings and a SEBI-registered adviser before investing.")

tab_stock, tab_pf, tab_screen, tab_learn = st.tabs(["🔍 Check a stock", "💼 My portfolio", "📊 Find bargains",
                                                   "📘 Learn the basics"])


# ---------------------------------------------------------------- helpers
def light_card(rec: dict, summary: str):
    color_key, label = friendly(rec["verdict"])
    color, dot = LIGHT[color_key]
    st.markdown(
        f"""<div style="border-left:10px solid {color};background:rgba(0,0,0,0.035);padding:18px 22px;border-radius:8px">
        <div style="font-size:30px;font-weight:700;color:{C_TEXT}">{dot} {label}</div>
        <div style="font-size:17px;line-height:1.55;color:{C_TEXT};margin-top:6px">{summary}</div>
        </div>""", unsafe_allow_html=True)


def verdict_card(rec: dict, total):
    color, icon = STATUS.get(rec.get("status", "warning"), STATUS["warning"])
    reasons = "".join(f"<li>{r}</li>" for r in rec.get("reasons", []))
    st.markdown(
        f"""<div style="border-left:6px solid {color};background:rgba(0,0,0,0.02);padding:12px 18px;border-radius:6px">
        <div style="font-size:13px;color:{C_MUTED}">Framework verdict</div>
        <div style="font-size:22px;font-weight:700;color:{C_TEXT}">{icon} {rec['verdict']}</div>
        <div style="font-size:15px;color:{C_TEXT};margin:4px 0 8px">{rec.get('headline','')}</div>
        <ul style="color:{C_TEXT};margin:0 0 0 18px">{reasons}</ul>
        <div style="font-size:13px;color:{C_MUTED};margin-top:8px">Score band: {score_band(total)}</div>
        </div>""", unsafe_allow_html=True)


def price_chart(snap, rec):
    h = snap.history.iloc[-500:]
    close = snap.history["Close"]
    d50 = close.rolling(50).mean().loc[h.index]
    d200 = close.rolling(200).mean().loc[h.index]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=h.index, y=h["Close"], name="Price", line=dict(color=C_PRICE, width=2)))
    fig.add_trace(go.Scatter(x=h.index, y=d50, name="50-day average", line=dict(color=C_DMA50, width=2)))
    fig.add_trace(go.Scatter(x=h.index, y=d200, name="200-day average", line=dict(color=C_DMA200, width=2)))
    if rec.get("fair_value"):
        fig.add_hline(y=rec["fair_value"], line=dict(color=C_MUTED, dash="dash", width=1.5),
                      annotation_text=f"Fair value {inr(rec['fair_value'])}", annotation_position="top left")
    if rec.get("entry_price"):
        fig.add_hrect(y0=0, y1=rec["entry_price"], fillcolor="#0aac23", opacity=0.08, line_width=0)
        fig.add_hline(y=rec["entry_price"], line=dict(color="#0aac23", width=1.5),
                      annotation_text=f"Buy zone ≤ {inr(rec['entry_price'])}", annotation_position="bottom left")
    lo = min(h["Close"].min(), rec.get("entry_price") or 1e18) * 0.92
    hi = max(h["Close"].max(), rec.get("fair_value") or 0) * 1.05
    fig.update_layout(height=400, margin=dict(l=10, r=10, t=30, b=10), hovermode="x unified",
                      legend=dict(orientation="h", y=1.08, x=0), yaxis=dict(range=[lo, hi], title="₹",
                      gridcolor="#eeeeee"), xaxis=dict(gridcolor="#eeeeee"), plot_bgcolor="white")
    return fig


def score_chart(sc):
    cats = sc["categories"]
    names = list(WEIGHTS.keys())[::-1]
    vals = [cats[n].score if cats[n].score is not None else 0 for n in names]
    labels = [f"{n} ({int(WEIGHTS[n]*100)}%)" for n in names]
    fig = go.Figure(go.Bar(x=vals, y=labels, orientation="h", marker=dict(color=C_PRICE, cornerradius=4),
                           text=[f"{v:.1f}" for v in vals], textposition="outside",
                           hovertemplate="%{y}: %{x:.1f}/10<extra></extra>"))
    fig.update_layout(height=320, margin=dict(l=10, r=30, t=10, b=10), xaxis=dict(range=[0, 10.8], title="Score / 10",
                      gridcolor="#eeeeee"), plot_bgcolor="white", bargap=0.35)
    return fig


def run_screener(symbols: list[str], max_workers: int = 3):
    """Fetch + analyse every symbol; store the table in session_state."""
    snaps, failed = {}, []
    bar = st.progress(0.0, text="Fetching data…")
    get_benchmark()
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(get_snapshot, x): x for x in symbols}
        for i, f in enumerate(as_completed(futs), 1):
            x = futs[f]
            try:
                sn = f.result()
                if sn.error:
                    failed.append(x)
                else:
                    snaps[x] = sn
            except Exception:
                failed.append(x)
            bar.progress(i / len(symbols), text=f"Fetched {i}/{len(symbols)}")
    bar.empty()

    first = {x: analyze(sn, Governance(), params) for x, sn in snaps.items()}
    pe_rows = [(r["metrics"]["sector"], r["metrics"]["pe"]) for r in first.values()
               if "metrics" in r and r["metrics"].get("pe") and 0 < r["metrics"]["pe"] < 150]
    sector_pe = (pd.DataFrame(pe_rows, columns=["sector", "pe"]).groupby("sector")["pe"].median().to_dict()
                 if pe_rows else {})
    st.session_state["sector_pe"] = sector_pe

    rows = []
    for x, sn in snaps.items():
        r = analyze(sn, Governance(), params, sector_pe.get(sn.info.get("sector")))
        if "error" in r:
            failed.append(x)
            continue
        m, rec, sc, v = r["metrics"], r["rec"], r["score"], r["valuation"]
        hist = sorted(g for g in (m.get("eps_cagr"), m.get("pat_cagr"), m.get("revenue_cagr")) if g is not None)
        fv, eb = rec.get("fair_value"), rec.get("entry_price")
        ck, cl = friendly(rec["verdict"])
        rows.append({"Symbol": x, "Company": m["name"], "Sector": m["sector"], "Price": m["price"],
                     "Fair value": fv, "Upside %": None if rec.get("upside") is None else rec["upside"] * 100,
                     "Buy below": eb, "Call": f"{LIGHT[ck][1]} {cl}",
                     "Below fair value": bool(fv and m["price"] <= fv),
                     "Below buy price": bool(eb and m["price"] <= eb),
                     "Price implies growth %": None if v.get("implied_growth") is None else v["implied_growth"] * 100,
                     "Past growth %": hist[len(hist) // 2] * 100 if hist else None,
                     "P/E": m.get("pe"), "Hist P/E": m.get("hist_pe_median"),
                     "Sector P/E": sector_pe.get(m["sector"]), "ROE %": None if m.get("roe") is None else m["roe"] * 100,
                     "RSI": m.get("rsi"), "Score": sc["total"], "Verdict": rec["verdict"],
                     "Quality": m.get("quality", False), "Red flags": len(rec.get("flags", [])),
                     "Fair value uncertain": bool(v.get("warning"))})
    st.session_state["screen"] = pd.DataFrame(rows)
    st.session_state["screen_failed"] = failed
    st.session_state["screen_time"] = datetime.now(IST)



# ---------------------------------------------------------------- tab 1: check a stock
with tab_stock:
    labels = [f"{r.name} ({r.symbol})" for r in ALL_STOCKS.itertuples()]
    default = labels.index("Tata Consultancy Services (TCS)") if "Tata Consultancy Services (TCS)" in labels else 0
    c1, c2 = st.columns([3, 2])
    pick = c1.selectbox("Search by company name", labels, index=default,
                        help="Click and start typing a name, e.g. 'asian' for Asian Paints.")
    custom = c2.text_input("Not in the list? Type its NSE symbol", "", placeholder="e.g. POLYCAB, ARE&M, DIXON")
    symbol = (custom.strip() or pick.rsplit("(", 1)[1].rstrip(")")).upper()

    with st.expander("Optional: governance checks (from the annual report and NSE shareholding pattern)"):
        st.caption("Free market data doesn't include these. Leave them as they are if you don't know; "
                   "fill them in when you can, because they can turn a 'buy' into 'stay away'.")
        g1, g2, g3 = st.columns(3)
        pledge = g1.number_input("Promoter shares pledged (%)", 0.0, 100.0, 0.0, 1.0, help=G["Promoter pledge"])
        trend = g1.selectbox("Promoter holding over the last 4 quarters", ["Stable", "Increasing", "Decreasing"])
        auditor = g2.checkbox("Auditor raised concerns or resigned")
        rpt = g2.checkbox("Worrying deals with promoters' other companies")
        mgmt = g3.slider("How much do you trust the management? (0-10)", 0, 10, 6)
        moat_on = g3.checkbox("Rate the company's competitive edge myself")
        moat = g3.slider("Competitive edge (0-10)", 0, 10, 6, disabled=not moat_on)
    gov = Governance(pledge_pct=pledge, auditor_concern=auditor, related_party_concern=rpt,
                     promoter_trend=trend, management_rating=mgmt, moat_rating=moat if moat_on else None)

    with st.spinner(f"Fetching {to_yahoo(symbol)}…"):
        snap = get_snapshot(symbol)
    if snap.error:
        st.error(snap.error + " Check the symbol on nseindia.com, or try again in a minute.")
    else:
        peer_pe = st.session_state.get("sector_pe", {}).get(snap.info.get("sector"))
        res = analyze(snap, gov, params, peer_pe)
        m, val, sc, rec = res["metrics"], res["valuation"], res["score"], res["rec"]

        st.subheader(f"{m['name']}  ·  {snap.symbol}")
        st.caption(f"{m['sector']} · {m['industry']} · fetched {datetime.now(IST):%d %b %Y %H:%M} IST")

        light_card(rec, plain_summary(m, val, sc, rec))
        st.write("")

        k = st.columns(4)
        k[0].metric("Current price", inr(m["price"], 2), help=G["Current price"])
        k[1].metric("Fair value (our estimate)", inr(rec.get("fair_value")),
                    None if rec.get("upside") is None else f"{rec['upside']*100:+.1f}% vs price", help=G["Fair value"])
        k[2].metric("Good price to buy at", inr(rec.get("entry_price")),
                    None if rec.get("dip_needed") is None else
                    ("Already there" if rec["dip_needed"] == 0 else f"needs a {rec['dip_needed']*100:.0f}% fall"),
                    delta_color="off", help=G["Buy price"])
        k[3].metric("Score", "—" if sc["total"] is None else f"{sc['total']:.0f}/100", help=G["Score"])

        # ------------------------------------------------ growth check (both modes)
        ig = val.get("implied_growth")
        hist_g = sorted(g for g in (m.get("eps_cagr"), m.get("pat_cagr"), m.get("revenue_cagr")) if g is not None)
        q = st.columns(3)
        q[0].metric("Growth the price assumes", "—" if ig is None else f"{ig*100:.0f}% a year", help=G["Price implies growth"])
        q[1].metric("Growth it has delivered", "—" if not hist_g else f"{hist_g[len(hist_g)//2]*100:.0f}% a year", help=G["CAGR"])
        q[2].metric("Quality business?", "Yes" if m.get("quality") else "No",
                    help="Yes = strong returns on capital (ROE 15%+, or 14%+ / ROA 1.5%+ for banks), modest debt "
                         "and profits backed by cash.")

        # warnings in plain words
        warns = [explain_flag(f) for f in rec.get("flags", [])] + size_liquidity_warnings(m, snap.history)
        if warns:
            st.markdown("#### ⚠️ Things to be careful about")
            for w in warns:
                st.warning(w)

        # ------------------------------------------------ plan your investment
        st.markdown("#### 💰 Plan your investment")
        p1, p2 = st.columns([1, 2])
        amount = p1.number_input("How much do you want to put in this stock? (₹)", 0, 10_000_000, 50_000, 5_000)
        total_pf = p1.number_input("Total of all your investments (₹, optional)", 0, 1_000_000_000, 0, 50_000,
                                   help="Used only to warn you if this stock would be too large a share.")
        with p1.expander("Am I ready to invest? (quick checklist)", expanded=False):
            ticks = [st.checkbox(q, key=f"ready_{i}") for i, q in enumerate(READINESS)]
        plan = investment_plan(rec, m["price"], amount)
        with p2:
            if plan["steps"]:
                rows = [{"Step": i + 1, "When": s["when"], "Price": inr(s["price"]), "Shares": s["shares"],
                         "Approx. cost": inr(s["cost"])} for i, s in enumerate(plan["steps"])]
                st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
                st.caption(f"Total invested ≈ {inr(plan['spent'])}, left over ≈ {inr(plan['left'])}. "
                           "Brokerage, STT and other charges are extra.")
            if plan.get("note"):
                st.info(plan["note"])
            if total_pf and amount and amount / (total_pf + amount) > 0.10:
                st.warning(f"This would be {amount/(total_pf+amount)*100:.0f}% of your investments in one stock. "
                           "Many investors keep any single stock under 10%.")
            if not all(ticks):
                st.caption("Tick every item in the checklist before you invest. If one doesn't apply to you, "
                           "an index fund or a fixed deposit may suit that money better.")

        # ------------------------------------------------ vs index fund
        cmp_rows = returns_vs_index(snap.history, snap.benchmark)
        if cmp_rows:
            st.markdown("#### 📊 This stock vs a Nifty 50 index fund")
            st.caption(G["Index fund"])
            tbl = pd.DataFrame([{"Period": f"Last {r['years']} year{'s' if r['years'] > 1 else ''}",
                                 "This stock (per year)": pct(r["stock"]),
                                 "Nifty 50 (per year)": pct(r["nifty"]),
                                 "Winner": "—" if r["nifty"] is None else ("This stock" if r["stock"] > r["nifty"] else "Nifty 50")}
                                for r in cmp_rows])
            st.dataframe(tbl, hide_index=True, width="stretch")
            longest = cmp_rows[-1]
            if longest["nifty"] is not None:
                gap = longest["stock"] - longest["nifty"]
                st.write(("Over the last {y} years this stock beat a simple index fund by {g:.1f}% a year."
                          if gap > 0 else
                          "Over the last {y} years a simple index fund did better than this stock, by {g:.1f}% a year. "
                          "Past returns don't predict the future, but ask yourself why you'd pick this over the index.")
                         .format(y=longest["years"], g=abs(gap) * 100))
            st.caption("Stock returns include dividends where Yahoo provides them; the Nifty figure is the price index "
                       "without dividends (about 1-1.5% a year lower than an index fund's total return).")

        st.markdown("#### 📈 Price history")
        st.caption("Green zone = good buying range. Dashed line = our fair value. "
                   + G["Moving average (DMA)"])
        st.plotly_chart(price_chart(snap, rec), width="stretch")

        if beginner:
            with st.expander("Want to see why? Show the scorecard"):
                st.plotly_chart(score_chart(sc), width="stretch")
                st.caption("Each bar is out of 10. Switch to Expert view in the sidebar for every factor and the valuation maths.")
        else:
            st.markdown("---")
            verdict_card(rec, sc["total"])
            if rec.get("tranches"):
                st.info("**Staggered buying plan:** " + " → ".join(inr(x) for x in rec["tranches"]))
            left, right = st.columns([1, 1])
            with left:
                st.markdown("#### Weighted scorecard")
                st.plotly_chart(score_chart(sc), width="stretch")
                st.caption(f"Data coverage {sc['coverage']*100:.0f}% of weighted factors.")
            with right:
                st.markdown("#### Intrinsic value build-up")
                vt = pd.DataFrame([{"Method": k_, "Value / share": inr(v),
                                    "Weight": f"{val.get('weights', {}).get(k_, 0)*100:.0f}%"}
                                   for k_, v in val["methods"].items()])
                if not vt.empty:
                    st.dataframe(vt, hide_index=True, width="stretch")
                if val.get("warning"):
                    st.warning(val["warning"])
                if m.get("eps_derived"):
                    st.caption("Yahoo had no annual EPS, so EPS history was worked out as net profit ÷ shares.")
                hpe = "—" if not m.get("hist_pe_median") else "%.1f" % m["hist_pe_median"]
                cpe = "—" if not m.get("pe") else "%.1f" % m["pe"]
                fpe = "—" if not val.get("fair_pe") else "%.1f" % val["fair_pe"]
                st.caption(f"Growth assumed: {pct(val['growth_used'])} (historical median, 20% haircut) · "
                           f"fair P/E used: {fpe} · own historical P/E: {hpe} · current P/E: {cpe}"
                           + (f" · sector median P/E {peer_pe:.1f}" if peer_pe else ""))
                t = st.columns(3)
                t[0].metric("RSI (14)", "—" if m.get("rsi") is None else f"{m['rsi']:.0f}", help=G["RSI"])
                t[1].metric("vs 200-DMA", "—" if not m.get("dma200") else f"{(m['price']/m['dma200']-1)*100:+.1f}%")
                t[2].metric("Nearest support", inr(m.get("nearest_support")))
                t = st.columns(3)
                t[0].metric("52-week high", inr(m["high52"]))
                t[1].metric("52-week low", inr(m["low52"]))
                t[2].metric("Analyst target", inr(m.get("analyst_target")))
            st.markdown("#### Factor detail")
            for name, cat in sc["categories"].items():
                sc_txt = "n/a" if cat.score is None else "%.1f/10" % cat.score
                with st.expander(f"{name} — {sc_txt}  (weight {int(WEIGHTS[name]*100)}%)"):
                    df = pd.DataFrame(cat.factors, columns=["Factor", "Value", "Score /10"])
                    df["Score /10"] = df["Score /10"].map(lambda x: "no data" if x is None else f"{x:.1f}")
                    st.dataframe(df, hide_index=True, width="stretch")
            st.caption("Not available from free data, so check manually: order book, capacity expansion, customer and "
                       "geographic concentration, contingent liabilities, quarterly FII/DII/MF holding changes.")


# ---------------------------------------------------------------- tab: my portfolio
SIG_ICON = {"Add more": "🟢", "Hold": "🔵", "Hold, review": "🟡", "Trim": "🟠", "Review for exit": "🔴"}


def sector_bar(sw: dict):
    items = sorted(sw.items(), key=lambda x: x[1])
    fig = go.Figure(go.Bar(x=[v * 100 for _, v in items], y=[k for k, _ in items], orientation="h",
                           marker=dict(color=C_PRICE, cornerradius=4), text=[f"{v*100:.0f}%" for _, v in items],
                           textposition="outside", hovertemplate="%{y}: %{x:.1f}%<extra></extra>"))
    fig.update_layout(height=max(220, 34 * len(items) + 60), margin=dict(l=10, r=40, t=10, b=10),
                      xaxis=dict(title="% of portfolio value", gridcolor="#eeeeee",
                                 range=[0, max(v for _, v in items) * 100 * 1.2]),
                      plot_bgcolor="white", bargap=0.35)
    return fig


with tab_pf:
    st.markdown("### Review my portfolio")
    st.caption("Upload the holdings file you download from your broker (Zerodha, Groww, Upstox, Angel One and most "
               "others work). Only the stock, quantity and average price are used. The file is read while you use "
               "the app and is not saved anywhere. Remove your client ID or PAN first if you prefer.")
    u1, u2 = st.columns([3, 1])
    up = u1.file_uploader("Holdings file (CSV or Excel)", type=["csv", "xlsx", "xls", "txt"])
    u2.download_button("⬇ Blank template", template_csv(), "holdings_template.csv", "text/csv",
                       help="Fill this in by hand if your broker's file doesn't work.")

    if up is not None and st.session_state.get("pf_file") != (up.name, up.size):
        hold, notes = parse_holdings(up.getvalue(), up.name, ALL_STOCKS)
        hold["Held over 1 year?"] = False
        st.session_state.update(pf_file=(up.name, up.size), pf_hold=hold, pf_notes=notes, pf_result=None)

    hold = st.session_state.get("pf_hold")
    if hold is not None:
        for n_ in st.session_state.get("pf_notes", []):
            st.warning(n_)
        st.markdown("**Check your holdings.** Fix any symbol, add buy prices, and tick the stocks you've held for "
                    "more than a year (used only for the tax estimate).")
        edited = st.data_editor(hold, num_rows="dynamic", hide_index=True, width="stretch", key="pf_editor",
                                column_config={"Qty": st.column_config.NumberColumn(min_value=0, step=1),
                                               "Avg price": st.column_config.NumberColumn("Avg buy price (₹)", min_value=0),
                                               "Held over 1 year?": st.column_config.CheckboxColumn()})
        if st.button("▶ Analyse my portfolio", type="primary"):
            rows_in = edited[(edited["Symbol"].astype(str).str.strip() != "") & (edited["Qty"].fillna(0) > 0)]
            syms = rows_in["Symbol"].astype(str).str.upper().str.strip().tolist()
            bar = st.progress(0.0, text="Fetching your stocks…")
            get_benchmark()
            snaps = {}
            with ThreadPoolExecutor(max_workers=3) as ex:
                futs = {ex.submit(get_snapshot, x): x for x in syms}
                for i, f in enumerate(as_completed(futs), 1):
                    try:
                        snaps[futs[f]] = f.result()
                    except Exception:
                        pass
                    bar.progress(i / max(len(syms), 1), text=f"Fetched {i}/{len(syms)}")
            bar.empty()
            peers = st.session_state.get("sector_pe", {})
            res_rows, failed = [], []
            for _, h in rows_in.iterrows():
                sym = str(h["Symbol"]).upper().strip()
                sn = snaps.get(sym)
                if sn is None or sn.error:
                    failed.append(sym)
                    continue
                r = analyze(sn, Governance(), params, peers.get(sn.info.get("sector")))
                res_rows.append({"sym": sym, "h": h, "r": r})
            total_value = sum(x["r"]["metrics"]["price"] * float(x["h"]["Qty"]) for x in res_rows)
            out = []
            for x in res_rows:
                m, rec, v, h = x["r"]["metrics"], x["r"]["rec"], x["r"]["valuation"], x["h"]
                qty, avg = float(h["Qty"]), (float(h["Avg price"]) if pd.notna(h["Avg price"]) else None)
                value = m["price"] * qty
                w = value / total_value if total_value else 0
                sig, why = holding_signal(m["price"], rec, w, bool(v.get("warning")))
                tax, tax_note = tax_if_sold(m["price"], avg, qty, bool(h.get("Held over 1 year?")))
                out.append({"Signal": f"{SIG_ICON.get(sig, '')} {sig}", "Stock": m["name"], "Symbol": x["sym"],
                            "Sector": m["sector"], "Qty": qty, "Avg buy": avg, "Price": m["price"], "Value": value,
                            "Weight %": w * 100,
                            "P&L": None if avg is None else (m["price"] - avg) * qty,
                            "P&L %": None if not avg else (m["price"] / avg - 1) * 100,
                            "Fair value": rec.get("fair_value"), "Buy below": rec.get("entry_price"),
                            "Score": x["r"]["score"]["total"], "Why": why,
                            "Tax if sold now": tax, "Tax note": tax_note, "_sig": sig})
            st.session_state["pf_result"] = (pd.DataFrame(out), failed, datetime.now(IST))

    res = st.session_state.get("pf_result")
    if res:
        pdf, failed, when = res
        if failed:
            st.warning("No data for: " + ", ".join(failed) + ". Check these symbols on nseindia.com.")
        if not pdf.empty:
            st.caption(f"Analysed {when:%d %b %Y %H:%M} IST with live prices.")
            inv = (pdf["Avg buy"] * pdf["Qty"]).sum(min_count=1)
            val_now = pdf["Value"].sum()
            k = st.columns(4)
            k[0].metric("Current value", inr(val_now))
            k[1].metric("Invested", inr(inv) if pd.notna(inv) else "—")
            if pd.notna(inv) and inv:
                k[2].metric("Profit / loss", inr(val_now - inv), f"{(val_now/inv-1)*100:+.1f}%")
            counts = pdf["_sig"].value_counts()
            k[3].metric("Signals", " · ".join(f"{SIG_ICON.get(s_, '')}{c}" for s_, c in counts.items()))

            st.markdown("#### What the framework says about each holding")
            order = {"Review for exit": 0, "Trim": 1, "Add more": 2, "Hold, review": 3, "Hold": 4}
            show = pdf.assign(_o=pdf["_sig"].map(order)).sort_values(["_o", "Weight %"], ascending=[True, False])
            cols = ["Signal", "Stock", "Weight %", "Price", "Avg buy", "P&L %", "Fair value", "Buy below", "Why"]
            if not beginner:
                cols += ["Score", "Qty", "Value", "P&L", "Tax if sold now", "Tax note", "Sector"]
            fmt = {"Weight %": "{:.1f}", "Price": "₹{:,.0f}", "Avg buy": "₹{:,.0f}", "P&L %": "{:+.1f}",
                   "Fair value": "₹{:,.0f}", "Buy below": "₹{:,.0f}", "Score": "{:.0f}", "Qty": "{:,.0f}",
                   "Value": "₹{:,.0f}", "P&L": "₹{:,.0f}", "Tax if sold now": "₹{:,.0f}"}
            st.dataframe(show[cols].style.format({c_: f_ for c_, f_ in fmt.items() if c_ in cols}, na_rep="—"),
                         hide_index=True, width="stretch", height=min(600, 38 + 35 * len(show)))
            st.caption("🟢 Add more · 🔵 Hold · 🟡 Hold but review · 🟠 Trim · 🔴 Review for exit. "
                       "Before selling, check the tax: gains on shares held 12 months or less are taxed at 20%; "
                       "after 12 months at 12.5%, with the first ₹1.25 lakh of long-term gains each year tax-free "
                       "(plus surcharge and 4% cess). Selling a loss-making stock can offset gains elsewhere.")
            if beginner:
                with st.expander("Tax if you sold today (estimate)"):
                    st.dataframe(show[["Stock", "P&L", "Tax if sold now", "Tax note"]].style.format(
                        {"P&L": "₹{:,.0f}", "Tax if sold now": "₹{:,.0f}"}, na_rep="—"), hide_index=True, width="stretch")

            # ---- diversification
            sw = (pdf.groupby("Sector")["Value"].sum() / val_now).to_dict()
            st.markdown("#### How your money is spread")
            d1, d2 = st.columns([3, 2])
            d1.plotly_chart(sector_bar(sw), width="stretch")
            with d2:
                big_stock = pdf.sort_values("Weight %", ascending=False).iloc[0]
                big_sec = max(sw.items(), key=lambda x: x[1])
                msgs = []
                if big_stock["Weight %"] > 15:
                    msgs.append(f"**{big_stock['Stock']}** is {big_stock['Weight %']:.0f}% of your portfolio. "
                                "One bad result could hurt a lot.")
                if big_sec[1] > 0.30:
                    msgs.append(f"**{big_sec[0]}** is {big_sec[1]*100:.0f}% of your money. A sector slowdown would hit you hard.")
                if len(pdf) < 8:
                    msgs.append(f"You hold {len(pdf)} stocks. 10-20 across different sectors usually spreads risk better, "
                                "or use an index fund for the core.")
                if len(sw) <= 3:
                    msgs.append(f"Only {len(sw)} sector(s). Look at the ideas below for other sectors.")
                for mm in msgs or ["Your portfolio is reasonably spread across stocks and sectors."]:
                    st.info(mm)

            # ---- ideas
            st.markdown("#### 🛒 If you have money to invest: stocks that fit your portfolio")
            st.caption("Looks for stocks below fair value with no warning signs, a score of 60+ and a reliable fair "
                       "value, that you don't already own. Sectors you lack rank higher; sectors you're heavy in rank lower.")
            i1, i2, i3 = st.columns([1, 1, 1])
            amt = i1.number_input("Money to invest now (₹)", 0, 100_000_000, 100_000, 10_000)
            idea_list = i2.selectbox("Look in", ["Both lists (114)", "Nifty 50", "Large & midcaps (64)"])
            how_many = i3.slider("How many ideas", 3, 10, 6)
            have = st.session_state.get("screen")
            label = "▶ Find stocks to buy" if have is None else "🔄 Re-check the market"
            if st.button(label):
                lists = {"Both lists (114)": [UNIVERSE, MIDCAPS], "Nifty 50": [UNIVERSE], "Large & midcaps (64)": [MIDCAPS]}
                run_screener(pd.concat(lists[idea_list])["symbol"].drop_duplicates().tolist(), 3)
                have = st.session_state.get("screen")
            if have is not None:
                ideas = suggest_buys(have, sw, set(pdf["Symbol"]), amt, n=how_many)
                if ideas.empty:
                    st.info("Nothing passes all the checks right now. That's useful too: no need to force a purchase. "
                            "An index fund is a sensible place for money while you wait.")
                else:
                    ideas = ideas.assign(Call=ideas["Call"])
                    cols = ["Company", "Sector", "Price", "Fair value", "Upside %", "Buy below", "Score", "Call",
                            "Why it fits", "Suggested amount", "Shares"]
                    st.dataframe(ideas[cols].style.format({"Price": "₹{:,.0f}", "Fair value": "₹{:,.0f}",
                                 "Upside %": "{:+.1f}", "Buy below": "₹{:,.0f}", "Score": "{:.0f}",
                                 "Suggested amount": "₹{:,.0f}"}, na_rep="—"), hide_index=True, width="stretch")
                    st.caption(f"Market checked {st.session_state['screen_time']:%d %b %Y %H:%M} IST. Money is split "
                               "equally as a starting point. Open each in 'Check a stock' for its buying plan, and "
                               "check governance (pledging, auditor) before buying.")


# ---------------------------------------------------------------- tab 2: find bargains
with tab_screen:
    st.markdown("### Find stocks trading below fair value")
    st.caption("Checks every stock in the chosen list, then lets you filter. The first run takes 1-2 minutes per "
               "50 stocks; results are kept for 30 minutes, so changing filters afterwards is instant.")
    s1, s2 = st.columns([3, 1])
    universe_choice = s1.radio("Stock list", ["Nifty 50", "Large & midcaps (64)", "Both (114)", "Custom list"],
                               horizontal=True)
    max_workers = s2.slider("Parallel requests", 1, 6, 3, help="Lower this if Yahoo rate-limits you.")
    if universe_choice == "Custom list":
        raw = st.text_area("NSE symbols, comma separated", "ARE&M, EXIDEIND, POLYCAB, DIXON, HAL, PIDILITIND")
        symbols = [x.strip().upper() for x in raw.split(",") if x.strip()]
    else:
        parts = []
        if universe_choice in ("Nifty 50", "Both (114)"):
            parts.append(UNIVERSE)
        if universe_choice in ("Large & midcaps (64)", "Both (114)"):
            parts.append(MIDCAPS)
        symbols = pd.concat(parts)["symbol"].drop_duplicates().tolist()

    if st.button(f"▶ Check {len(symbols)} stocks", type="primary"):
        run_screener(symbols, max_workers)

    df = st.session_state.get("screen")
    if df is not None and not df.empty:
        st.caption(f"Last run {st.session_state['screen_time']:%d %b %Y %H:%M} IST · {len(df)} stocks checked")
        k = st.columns(3)
        k[0].metric("Stocks checked", len(df))
        k[1].metric("Below fair value", int(df["Below fair value"].sum()), help=G["Fair value"])
        k[2].metric("At a good buy price", int(df["Below buy price"].sum()), help=G["Buy price"])

        st.markdown("#### Filters")
        f1, f2, f3 = st.columns([2, 1, 1])
        show = f1.radio("Show", ["Below fair value", "At a good buy price", "All stocks"], horizontal=True)
        min_score = f2.slider("Minimum score", 0, 90, 55, 5, help=G["Score"])
        min_up = f3.slider("Minimum upside to fair value (%)", 0, 50, 0, 5)
        f4, f5, f6 = st.columns([2, 1, 1])
        sectors = sorted(df["Sector"].dropna().unique())
        pick_sec = f4.multiselect("Sectors (empty = all)", sectors)
        no_flags = f5.checkbox("Hide stocks with warning signs", True)
        quality_only = f6.checkbox("Quality businesses only", beginner,
                                   help="ROE 15%+ (banks: ROE 14%+ or ROA 1.5%+), modest debt, profits backed by cash")
        sure_only = f6.checkbox("Hide uncertain fair values", beginner,
                                help="Hides stocks where our two valuation methods disagree by more than 2x")

        view = df.copy()
        if show == "Below fair value":
            view = view[view["Below fair value"]]
        elif show == "At a good buy price":
            view = view[view["Below buy price"]]
        view = view[(view["Score"].fillna(0) >= min_score)]
        if min_up > 0 or show != "All stocks":
            view = view[view["Upside %"].fillna(-999) >= min_up]
        if pick_sec:
            view = view[view["Sector"].isin(pick_sec)]
        if no_flags:
            view = view[view["Red flags"] == 0]
        if quality_only:
            view = view[view["Quality"]]
        if sure_only:
            view = view[~view["Fair value uncertain"]]
        view = view.sort_values(["Upside %", "Score"], ascending=False, na_position="last")

        st.markdown(f"#### {len(view)} stocks match")
        if beginner:
            cols = ["Company", "Symbol", "Sector", "Price", "Fair value", "Upside %", "Buy below", "Score", "Call"]
        else:
            cols = ["Symbol", "Company", "Sector", "Price", "Fair value", "Upside %", "Buy below", "Score", "Verdict",
                    "Price implies growth %", "Past growth %", "P/E", "Hist P/E", "Sector P/E", "ROE %", "RSI",
                    "Quality", "Red flags", "Fair value uncertain"]
        fmt = {"Price": "₹{:,.0f}", "Fair value": "₹{:,.0f}", "Buy below": "₹{:,.0f}", "Upside %": "{:+.1f}",
               "Price implies growth %": "{:.0f}", "Past growth %": "{:.0f}", "P/E": "{:.1f}", "Hist P/E": "{:.1f}",
               "Sector P/E": "{:.1f}", "ROE %": "{:.1f}", "RSI": "{:.0f}", "Score": "{:.0f}"}
        if view.empty:
            st.info("No stock matches these filters. Try 'All stocks', lower the minimum score, "
                    "or untick 'Quality businesses only'.")
        else:
            st.dataframe(view[cols].style.format({k_: v_ for k_, v_ in fmt.items() if k_ in cols}, na_rep="—"),
                         hide_index=True, width="stretch", height=min(640, 38 + 35 * len(view)))
        st.caption("Pick any company in the 'Check a stock' tab for the full plain-English explanation and an investment plan."
                   + ("" if beginner else " Read 'Price implies growth %' against 'Past growth %': when the first is far "
                      "higher, the market expects much faster growth than the company has delivered."))
        st.download_button("⬇ Download this list (CSV)", view[cols].to_csv(index=False).encode(),
                           "stock_list.csv", "text/csv")
        if st.session_state.get("screen_failed"):
            st.warning("No data for: " + ", ".join(sorted(set(st.session_state["screen_failed"]))))


# ---------------------------------------------------------------- tab 3: learn
with tab_learn:
    st.markdown("### Words you'll see in this app")
    st.caption("Hover over the ⓘ next to any number in the app to see these explanations in place.")
    g_cols = st.columns(2)
    for i, (term, text) in enumerate(GLOSSARY.items()):
        with g_cols[i % 2].expander(term):
            st.write(text)
    st.markdown("### Five rules before you buy any stock")
    st.markdown("""
1. **Keep an emergency fund first:** 6 months of expenses in a savings account or FD.
2. **Only invest money you won't need for 3+ years.** Shares can fall 30% or more and take years to recover.
3. **Never borrow to buy shares.**
4. **Spread your money out:** keep any single stock under about 10% of your investments, and avoid putting everything in one sector.
5. **Know why you're buying.** If you can't explain in two sentences what the company does and why it will earn more in five years, an index fund may be a better choice.
""")
    st.markdown("---")
    st.markdown("### How the app decides (full method)")
    st.markdown((ROOT / "METHODOLOGY.md").read_text(encoding="utf-8"))
