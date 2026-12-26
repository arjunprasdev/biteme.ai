"""Turns stored recommendation rows into the shared Response Envelope (UI + voice)."""
from app.db.repos import recos
from app.domain.models import Card, Envelope, Nutrition, RankedItem, RecommendationCardData


def card_data(user_id: str, sid: str) -> RecommendationCardData | None:
    s = recos.get_session(user_id, sid)
    if not s:
        return None
    data = RecommendationCardData(session_id=str(s["id"]), kind=s["kind"], restaurant_name=s.get("restaurant_name"),
                                  meal_slot=s["meal_slot"],
                                  meal_budget_kcal=int(s["context_snapshot"]["meal_budget"]["kcal"]),
                                  relative_best=s["relative_best"])
    rows = recos.get_items(sid)
    data.total_items = len(rows)
    for r in rows:
        item = RankedItem(id=str(r["id"]), name=r["name"], name_original=r.get("name_raw"),
                          description=r.get("description"), price=r.get("price"), veg=r.get("veg"),
                          bucket=r["bucket"], score=float(r["score"]), breakdown=r["score_breakdown"] or {},
                          nutrition=Nutrition(**r["nutrition"]), reason=r.get("reason"),
                          adjustments=r.get("adjustments") or [], excluded_reason=r.get("excluded_reason"))
        getattr(data, r["bucket"]).append(item)
    return data


def speech_for(d: RecommendationCardData) -> str:
    if not d.best:
        return "I couldn't find a good match on this menu. Want to try another photo?"
    b = d.best[0]
    lead = "Best available here" if d.relative_best else "Your best pick"
    extra = len(d.best) - 1 + len(d.better)
    tail = f" I've put {extra} more options on screen." if extra > 0 else ""
    reason = f" {b.reason.rstrip('.')}." if b.reason else ""
    return f"{lead} is {b.name}, about {b.nutrition.kcal_low} to {b.nutrition.kcal_high} calories.{reason}{tail}"


def envelope(user_id: str, sid: str, language: str = "en-IN") -> Envelope | None:
    d = card_data(user_id, sid)
    if not d:
        return None
    return Envelope(speech_text=speech_for(d), language_code=language,
                    cards=[Card(type="recommendation", data=d.model_dump())], expects_reply=True,
                    session={"recommendation_session_id": sid})
