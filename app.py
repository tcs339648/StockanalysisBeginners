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
from analyzer.pipeline import analyze
from analyzer.scoring import WEIGHTS, Governance, score_band
from analyzer.valuation import ValuationParams

st.set_page_config(page_title="Stock Advisor — NSE", page_icon="📈", layout="wide")

ROOT = Path(__file__).parent
UNIVERSE = load_universe(str(ROOT / "data" / "nifty50.csv"))
MIDCAPS = load_universe(str(ROOT / "data" / "large_midcaps.csv"))
IST = ZoneInfo("Asia/Kolkata")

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

with st.sidebar.expander("Valuation assumptions", expanded=False):
    disc = st.slider("Discount rate (cost of equity)", 0.09, 0.16, 0.12, 0.005, format="%.3f")
    tg = st.slider("Terminal growth", 0.03, 0.07, 0.05, 0.005, format="%.3f")
    mos = st.slider("Margin of safety", 0.0, 0.40, 0.20, 0.05,
                    help="Discount to fair value required before 'Buy now'. Use 25-35% for small caps.")
params = ValuationParams(discount_rate=disc, terminal_growth=tg, margin_of_safety=mos)

if st.sidebar.button("🔄 Refresh live data"):
    st.cache_data.clear()
    st.rerun()

st.sidebar.markdown("---")
st.sidebar.caption("Screening aid only, not investment advice. Verify with annual reports, "
                   "shareholding filings and a SEBI-registered adviser before investing.")

tab_stock, tab_screen, tab_method = st.tabs(["🔍 Analyse a stock", "📊 Value screener", "📘 Methodology"])


# ---------------------------------------------------------------- helpers
def verdict_card(rec: dict, total):
    color, icon = STATUS.get(rec.get("status", "warning"), STATUS["warning"])
    reasons = "".join(f"<li>{r}</li>" for r in rec.get("reasons", []))
    st.markdown(
        f"""<div style="border-left:8px solid {color};background:rgba(0,0,0,0.03);padding:16px 20px;border-radius:6px">
        <div style="font-size:13px;color:{C_MUTED}">Recommendation</div>
        <div style="font-size:28px;font-weight:700;color:{C_TEXT}">{icon} {rec['verdict']}</div>
        <div style="font-size:16px;color:{C_TEXT};margin:4px 0 8px">{rec.get('headline','')}</div>
        <ul style="color:{C_TEXT};margin:0 0 0 18px">{reasons}</ul>
        <div style="font-size:13px;color:{C_MUTED};margin-top:8px">Score band: {score_band(total)}</div>
        </div>""", unsafe_allow_html=True)


def price_chart(snap, m, rec):
    h = snap.history.iloc[-500:]
    close = snap.history["Close"]
    d50 = close.rolling(50).mean().loc[h.index]
    d200 = close.rolling(200).mean().loc[h.index]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=h.index, y=h["Close"], name="Price", line=dict(color=C_PRICE, width=2)))
    fig.add_trace(go.Scatter(x=h.index, y=d50, name="50-DMA", line=dict(color=C_DMA50, width=2)))
    fig.add_trace(go.Scatter(x=h.index, y=d200, name="200-DMA", line=dict(color=C_DMA200, width=2)))
    if rec.get("fair_value"):
        fig.add_hline(y=rec["fair_value"], line=dict(color=C_MUTED, dash="dash", width=1.5),
                      annotation_text=f"Fair value {inr(rec['fair_value'])}", annotation_position="top left")
    if rec.get("entry_price"):
        fig.add_hrect(y0=0, y1=rec["entry_price"], fillcolor="#0aac23", opacity=0.08, line_width=0)
        fig.add_hline(y=rec["entry_price"], line=dict(color="#0aac23", width=1.5),
                      annotation_text=f"Entry price ≤ {inr(rec['entry_price'])}", annotation_position="bottom left")
    lo = min(h["Close"].min(), rec.get("entry_price") or 1e18) * 0.92
    hi = max(h["Close"].max(), rec.get("fair_value") or 0) * 1.05
    fig.update_layout(height=420, margin=dict(l=10, r=10, t=30, b=10), hovermode="x unified",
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


# ---------------------------------------------------------------- tab 1
with tab_stock:
    c1, c2 = st.columns([2, 3])
    with c1:
        options = [f"{r.symbol} — {r.name}" for r in UNIVERSE.itertuples()]
        pick = st.selectbox("Pick a Nifty 50 stock", options, index=options.index("TCS — Tata Consultancy Services"))
    with c2:
        custom = st.text_input("…or type any NSE symbol (e.g. ARE&M, POLYCAB, DIXON)", "")
    symbol = (custom.strip() or pick.split(" — ")[0]).upper()

    with st.expander("🧑‍⚖️ Governance & management inputs (check annual report / NSE shareholding pattern)", expanded=False):
        g1, g2, g3 = st.columns(3)
        pledge = g1.number_input("Promoter shares pledged (%)", 0.0, 100.0, 0.0, 1.0)
        trend = g1.selectbox("Promoter holding trend (last 4 quarters)", ["Stable", "Increasing", "Decreasing"])
        auditor = g2.checkbox("Auditor qualification / resignation / accounting concern")
        rpt = g2.checkbox("Concerning related-party transactions")
        mgmt = g3.slider("Management track record & capital allocation", 0, 10, 6)
        moat_on = g3.checkbox("Rate competitive advantage manually")
        moat = g3.slider("Moat rating", 0, 10, 6, disabled=not moat_on)
    gov = Governance(pledge_pct=pledge, auditor_concern=auditor, related_party_concern=rpt,
                     promoter_trend=trend, management_rating=mgmt, moat_rating=moat if moat_on else None)

    peer_pe = None
    peers = st.session_state.get("sector_pe", {})

    with st.spinner(f"Fetching {to_yahoo(symbol)}…"):
        snap = get_snapshot(symbol)
    if snap.error:
        st.error(snap.error)
    else:
        sector = snap.info.get("sector")
        peer_pe = peers.get(sector)
        res = analyze(snap, gov, params, peer_pe)
        m, val, sc, rec = res["metrics"], res["valuation"], res["score"], res["rec"]

        st.subheader(f"{m['name']}  ·  {snap.symbol}")
        st.caption(f"{m['sector']} · {m['industry']} · fetched {datetime.now(IST):%d %b %Y %H:%M} IST"
                   + (f" · sector median P/E {peer_pe:.1f} (from screener)" if peer_pe else ""))

        k = st.columns(5)
        k[0].metric("Current price", inr(m["price"], 2))
        k[1].metric("Estimated fair value", inr(rec.get("fair_value")),
                    None if rec.get("upside") is None else f"{rec['upside']*100:+.1f}% vs price")
        k[2].metric("Buy at or below", inr(rec.get("entry_price")))
        k[3].metric("Dip needed", "—" if rec.get("dip_needed") is None else
                    ("None — already there" if rec["dip_needed"] == 0 else pct(rec["dip_needed"])))
        k[4].metric("Framework score", "—" if sc["total"] is None else f"{sc['total']:.0f}/100",
                    help=f"Data coverage {sc['coverage']*100:.0f}% of weighted factors")
        k[4].caption(f"Data coverage {sc['coverage']*100:.0f}%")

        verdict_card(rec, sc["total"])
        if rec.get("tranches"):
            st.info("**Staggered buying plan:** " + " → ".join(inr(x) for x in rec["tranches"])
                    + "  (equal amounts at each level)")

        st.plotly_chart(price_chart(snap, m, rec), width="stretch")

        left, right = st.columns([1, 1])
        with left:
            st.markdown("#### Weighted scorecard")
            st.plotly_chart(score_chart(sc), width="stretch")
        with right:
            st.markdown("#### Intrinsic value build-up")
            vt = pd.DataFrame([{"Method": k_, "Value / share": inr(v),
                                "Weight": f"{val['weights'].get(k_, 0)*100:.0f}%"} for k_, v in val["methods"].items()])
            if not vt.empty:
                st.dataframe(vt, hide_index=True, width="stretch")
            hpe = "—" if not m.get("hist_pe_median") else "%.1f" % m["hist_pe_median"]
            cpe = "—" if not m.get("pe") else "%.1f" % m["pe"]
            fpe = "—" if not val.get("fair_pe") else "%.1f" % val["fair_pe"]
            if m.get("eps_derived"):
                st.caption("Yahoo had no annual EPS, so EPS history was worked out as net profit ÷ shares.")
            st.caption(f"Growth assumed: {pct(val['growth_used'])} (historical median, 20% haircut) · "
                       f"fair P/E used: {fpe} · own historical P/E: {hpe} · current P/E: {cpe}")
            if val.get("warning"):
                st.warning(val["warning"])
            ig = val.get("implied_growth")
            hist_g = sorted(g for g in (m.get("eps_cagr"), m.get("pat_cagr"), m.get("revenue_cagr")) if g is not None)
            q = st.columns(3)
            q[0].metric("Price implies EPS growth", "—" if ig is None else f"{ig*100:.0f}% / yr",
                        help="Growth needed for 10 years so that, at a 20x exit P/E, today's price earns your discount rate")
            q[1].metric("Growth delivered recently", "—" if not hist_g else f"{hist_g[len(hist_g)//2]*100:.0f}% / yr")
            q[2].metric("Quality business", "Yes" if m.get("quality") else "No",
                        help="ROE ≥ 15%, debt/equity < 1, operating cash flow ≥ 70% of profit")
            t = st.columns(3)
            t[0].metric("RSI (14)", "—" if m.get("rsi") is None else f"{m['rsi']:.0f}")
            t[1].metric("vs 200-DMA", "—" if not m.get("dma200") else f"{(m['price']/m['dma200']-1)*100:+.1f}%")
            t[2].metric("Nearest support", inr(m.get("nearest_support")))
            t = st.columns(3)
            t[0].metric("52-week high", inr(m["high52"]))
            t[1].metric("52-week low", inr(m["low52"]))
            t[2].metric("Analyst target", inr(m.get("analyst_target")))

        st.markdown("#### Factor detail")
        for name, cat in sc["categories"].items():
            sc_txt = "n/a" if cat.score is None else "%.1f/10" % cat.score
            label = f"{name} — {sc_txt}  (weight {int(WEIGHTS[name]*100)}%)"
            with st.expander(label):
                df = pd.DataFrame(cat.factors, columns=["Factor", "Value", "Score /10"])
                df["Score /10"] = df["Score /10"].map(lambda x: "no data" if x is None else f"{x:.1f}")
                st.dataframe(df, hide_index=True, width="stretch")

        st.caption("Not available from free data, so check manually: order book, capacity expansion, customer and "
                   "geographic concentration, contingent liabilities, quarterly FII/DII/MF holding changes.")


# ---------------------------------------------------------------- tab 2
with tab_screen:
    st.markdown("### Find stocks trading below fair value")
    st.caption("Runs the full framework on every stock in the chosen list, then lets you filter the results. "
               "The first run takes 1-2 minutes per 50 stocks; results are cached for 30 minutes, "
               "so changing filters afterwards is instant. Governance inputs are neutral here; check them per stock.")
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

    if st.button(f"▶ Run screener on {len(symbols)} stocks", type="primary"):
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

        # pass 1: sector median P/E for peer valuation (factor 23)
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
            rows.append({"Symbol": x, "Company": m["name"], "Sector": m["sector"], "Price": m["price"],
                         "Fair value": fv, "Upside %": None if rec.get("upside") is None else rec["upside"] * 100,
                         "Buy below": eb,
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
        st.caption(f"Last run {st.session_state['screen_time']:%d %b %Y %H:%M} IST · {len(df)} stocks analysed")
        k = st.columns(3)
        k[0].metric("Stocks analysed", len(df))
        k[1].metric("Below fair value", int(df["Below fair value"].sum()))
        k[2].metric("Below buy price (with margin of safety)", int(df["Below buy price"].sum()))

        st.markdown("#### Filters")
        f1, f2, f3 = st.columns([2, 1, 1])
        show = f1.radio("Show", ["Below fair value", "Below buy price (margin of safety)", "All stocks"], horizontal=True)
        min_score = f2.slider("Minimum score", 0, 90, 55, 5)
        min_up = f3.slider("Minimum upside to fair value (%)", 0, 50, 0, 5)
        f4, f5, f6 = st.columns([2, 1, 1])
        sectors = sorted(df["Sector"].dropna().unique())
        pick_sec = f4.multiselect("Sectors (empty = all)", sectors)
        no_flags = f5.checkbox("Hide stocks with red flags", True)
        quality_only = f6.checkbox("Quality businesses only", False,
                                   help="ROE ≥ 15%, debt/equity < 1, operating cash flow ≥ 70% of profit")
        sure_only = f6.checkbox("Hide uncertain fair values", False,
                                help="Hides stocks where the earnings and cash-flow methods disagree by more than 2x")

        view = df.copy()
        if show == "Below fair value":
            view = view[view["Below fair value"]]
        elif show.startswith("Below buy price"):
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
        cols = ["Symbol", "Company", "Sector", "Price", "Fair value", "Upside %", "Buy below", "Score", "Verdict",
                "Price implies growth %", "Past growth %", "P/E", "Hist P/E", "Sector P/E", "ROE %", "RSI",
                "Quality", "Red flags", "Fair value uncertain"]
        fmt = {"Price": "₹{:,.0f}", "Fair value": "₹{:,.0f}", "Buy below": "₹{:,.0f}", "Upside %": "{:+.1f}",
               "Price implies growth %": "{:.0f}", "Past growth %": "{:.0f}", "P/E": "{:.1f}", "Hist P/E": "{:.1f}",
               "Sector P/E": "{:.1f}", "ROE %": "{:.1f}", "RSI": "{:.0f}", "Score": "{:.0f}"}
        if view.empty:
            st.info("No stock matches these filters. Try 'All stocks' or lower the minimum score.")
        else:
            st.dataframe(view[cols].style.format(fmt, na_rep="—"), hide_index=True, width="stretch",
                         height=min(640, 38 + 35 * len(view)))
        st.caption("Read 'Price implies growth %' against 'Past growth %': when the first is far higher, the "
                   "market expects much faster growth than the company has delivered. "
                   "Open any symbol in the 'Analyse a stock' tab for the full breakdown.")
        st.download_button("⬇ Download filtered list (CSV)", view[cols].to_csv(index=False).encode(),
                           "below_fair_value.csv", "text/csv")
        if st.session_state.get("screen_failed"):
            st.warning("No data for: " + ", ".join(sorted(set(st.session_state["screen_failed"]))))


# ---------------------------------------------------------------- tab 3
with tab_method:
    st.markdown((ROOT / "METHODOLOGY.md").read_text(encoding="utf-8"))
