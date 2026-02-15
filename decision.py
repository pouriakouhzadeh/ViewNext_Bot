from config import RISK_TRIGGER_CONF, NOT_BAND, BUY_THRESHOLD, SELL_THRESHOLD

def decide(*, llm_json: dict, price: dict | None = None, indicators: dict | None = None, **kwargs) -> dict:
    score = float(llm_json.get("score", 0.0))
    risk_mode = bool(llm_json.get("risk_mode", False))
    risk_conf = float(llm_json.get("risk_confidence", 0.0))

    if risk_mode and risk_conf >= RISK_TRIGGER_CONF:
        score = -1.0
        label = "NOT"
        disable_trading = True
    else:
        disable_trading = False
        if abs(score) < NOT_BAND:
            label = "NOT"
        elif score >= BUY_THRESHOLD:
            label = "YES"
        elif score <= SELL_THRESHOLD:
            label = "NO"
        else:
            label = "NOT"

    per_article = llm_json.get("per_article") or []
    top_sources = [{"title": a.get("title",""), "url": a.get("url","")} for a in per_article[:3]]

    return {
        "score": max(-1.0, min(1.0, score)),
        "label": label,
        "disable_trading": disable_trading,
        "risk_mode": bool(risk_mode),
        "risk_confidence": max(0.0, min(1.0, risk_conf)),
        "reasons": (llm_json.get("reasons") or [])[:6],
        "top_sources": top_sources
    }
