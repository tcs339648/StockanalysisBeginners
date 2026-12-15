"""One call that runs the whole framework for a stock."""
from __future__ import annotations

from .data import Snapshot
from .metrics import compute_metrics
from .recommend import recommend
from .scoring import Governance, score_stock
from .valuation import ValuationParams, intrinsic_value


def analyze(snap: Snapshot, gov: Governance | None = None, params: ValuationParams | None = None,
            peer_pe: float | None = None) -> dict:
    gov = gov or Governance()
    params = params or ValuationParams()
    if snap.error:
        return {"error": snap.error, "symbol": snap.symbol}
    m = compute_metrics(snap)
    val = intrinsic_value(m, params, peer_pe)
    sc = score_stock(m, val, gov, peer_pe)
    rec = recommend(m, val, sc, gov)
    return {"symbol": snap.symbol, "metrics": m, "valuation": val, "score": sc, "rec": rec}
