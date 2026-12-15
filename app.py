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

tab_stock, tab_screen, tab_learn = st.tabs(["🔍 Check a stock", "📊 Find bargains", "📘 Learn the basics"])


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
