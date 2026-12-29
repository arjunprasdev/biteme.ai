"""Turns raw meal logs + habit events into a compact, explainable habit profile.

Pure function (no IO) so it is unit-testable and cheap to recompute after every log.
Every insight carries the evidence count it is based on; with sparse data we say so instead of guessing."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from statistics import median

from app.services.timeutil import tz


def _n(item: dict, key: str) -> float:
    try:
        return float((item.get("nutrition") or {}).get(key) or 0)
    except (TypeError, ValueError):
        return 0.0


def build_habit_profile(meals: list[dict], events: list[dict], targets: dict, *, today: date,
                        tzname: str | None) -> tuple[dict, list[dict]]:
    z = tz(tzname)
    by_day: dict[date, dict] = defaultdict(lambda: {"kcal": 0.0, "protein_g": 0.0, "sugar_g": 0.0, "sodium_mg": 0.0,
                                                    "fibre_g": 0.0, "items": 0})
    slot_minutes: dict[str, list[int]] = defaultdict(list)
    food_counter: Counter[str] = Counter()
    tag_counter: Counter[str] = Counter()
    tag_counter_all: Counter[str] = Counter()
    items_7 = 0
    meals_7 = 0
    out_7 = 0
    items_all = 0
    meals_all = 0
    out_all = 0
    weekly: dict[date, dict] = {}
    week_ago = today - timedelta(days=6)
    month_ago = today - timedelta(days=27)

    for m in meals:
        d = m["local_date"] if isinstance(m["local_date"], date) else date.fromisoformat(str(m["local_date"]))
        eaten = m["eaten_at"] if isinstance(m["eaten_at"], datetime) else datetime.fromisoformat(str(m["eaten_at"]))
        lt = eaten.astimezone(z)
        slot_minutes[m["slot"]].append(lt.hour * 60 + lt.minute)
        meals_all += 1
        if d >= month_ago:
            week = d - timedelta(days=d.weekday())
            bucket = weekly.setdefault(week, {"days": set(), "snacks": 0, "meals": 0, "out": 0, "fried": 0, "items": 0, "daily": {}})
            bucket["days"].add(d)
            bucket["meals"] += 1
            bucket["out"] += 1 if m.get("location") == "restaurant" else 0
            bucket["snacks"] += 1 if m.get("slot") == "snack" else 0
            for it in m.get("items") or []:
                bucket["items"] += 1
                bucket["fried"] += sum(1 for tag in it.get("tags") or [] if tag == "fried")
                day_bucket = bucket["daily"].setdefault(d, {"items": 0, "fried": 0})
                day_bucket["items"] += 1
                day_bucket["fried"] += sum(1 for tag in it.get("tags") or [] if tag == "fried")
        out_all += 1 if m.get("location") == "restaurant" else 0
        in_week = d >= week_ago
        if in_week:
            meals_7 += 1
            out_7 += 1 if m.get("location") == "restaurant" else 0
        for it in m.get("items") or []:
            day = by_day[d]
            for k in ("kcal", "protein_g", "sugar_g", "sodium_mg", "fibre_g"):
                day[k] += _n(it, k)
            day["items"] += 1
            food_counter[(it.get("name") or "").strip().lower()] += 1
            items_all += 1
            for t in it.get("tags") or []:
                tag_counter_all[t] += 1
            if in_week:
                items_7 += 1
                for t in it.get("tags") or []:
                    tag_counter[t] += 1

    days_all = sorted(by_day)
    days_28 = [d for d in days_all if d >= month_ago]
    days_7 = [d for d in days_all if d >= week_ago and d < today]   # completed days in last 7d
    days_completed_all = [d for d in days_all if d < today]
    use_recent_window = len(days_7) >= 3 or not days_completed_all
    insight_days = days_7 if use_recent_window else days_completed_all
    tk, tp = float(targets.get("kcal") or 2000), float(targets.get("protein_g") or 60)

    def avg(key: str, days: list[date]) -> float | None:
        return round(sum(by_day[d][key] for d in days) / len(days), 1) if days else None

    on_target = [d for d in days_7 if abs(by_day[d]["kcal"] - tk) <= 0.12 * tk]
    protein_hit = [d for d in days_7 if by_day[d]["protein_g"] >= 0.9 * tp]
    on_target_insight = on_target if use_recent_window else [d for d in insight_days if abs(by_day[d]["kcal"] - tk) <= 0.12 * tk]
    protein_hit_insight = protein_hit if use_recent_window else [d for d in insight_days if by_day[d]["protein_g"] >= 0.9 * tp]

    # logging streak: consecutive days with >=1 log, ending today (or yesterday if nothing yet today)
    streak, cur = 0, today if today in by_day else today - timedelta(days=1)
    while cur in by_day:
        streak += 1
        cur -= timedelta(days=1)

    ev = Counter(e["type"] for e in events)
    for event in events:
        if event.get("type") != "followup_answered" or not (event.get("payload") or {}).get("skipped_meal"):
            continue
        created = event.get("created_at")
        if not created:
            continue
        event_day = created.astimezone(z).date() if isinstance(created, datetime) else date.fromisoformat(str(created)[:10])
        week = event_day - timedelta(days=event_day.weekday())
        if week in weekly:
            weekly[week]["skipped"] = weekly[week].get("skipped", 0) + 1
    active_weeks = [bucket for bucket in weekly.values() if bucket["days"]]
    def weekly_average(field: str) -> float:
        if not active_weeks:
            return 0.0
        return round(sum(bucket.get(field, 0) / len(bucket["days"]) for bucket in active_weeks) / len(active_weeks), 1)
    def weekly_fried_share() -> float:
        weekly_shares = []
        for bucket in active_weeks:
            daily = [day["fried"] / day["items"] for day in bucket["daily"].values() if day["items"]]
            if daily:
                weekly_shares.append(sum(daily) / len(daily))
        return round(sum(weekly_shares) / len(weekly_shares), 2) if weekly_shares else 0.0
    answered = ev.get("followup_answered", 0)
    chosen_from_reco = ev.get("reco_item_chosen", 0)
    sent = ev.get("followup_sent", 0)

    n_days = len(days_all)
    confidence = "cold" if n_days < 3 else ("warming" if n_days < 7 else "established")
    avg_protein_insight = avg("protein_g", insight_days)
    stats = {
        "confidence": confidence,
        "days_logged_total": n_days,
        "days_logged_28": len(days_28),
        "days_logged_7": len([d for d in days_all if d >= week_ago]),
        "streak_days": streak,
        "avg_kcal_7": avg("kcal", days_7),
        "avg_protein_7": avg("protein_g", days_7),
        "avg_sugar_7": avg("sugar_g", days_7),
        "avg_sodium_7": avg("sodium_mg", days_7),
        "avg_fibre_7": avg("fibre_g", days_7),
        "avg_kcal_all": avg("kcal", days_completed_all),
        "avg_protein_all": avg("protein_g", days_completed_all),
        "avg_fibre_all": avg("fibre_g", days_completed_all),
        "kcal_on_target_days_7": len(on_target),
        "protein_hit_days_7": len(protein_hit),
        "completed_days_7": len(days_7),
        "protein_gap_avg": round(tp - avg_protein_insight, 1) if avg_protein_insight is not None else None,
        "fried_share_7": round(tag_counter["fried"] / items_7, 2) if items_7 else (
            round(tag_counter_all["fried"] / items_all, 2) if not use_recent_window and items_all else None
        ),
        "sweet_share_7": round(tag_counter["sweet"] / items_7, 2) if items_7 else (
            round(tag_counter_all["sweet"] / items_all, 2) if not use_recent_window and items_all else None
        ),
        "eat_out_share_7": round(out_7 / meals_7, 2) if meals_7 else (
            round(out_all / meals_all, 2) if not use_recent_window and meals_all else None
        ),
        "slot_time_median": {s: int(median(v)) for s, v in slot_minutes.items() if v},
        "top_foods": [f for f, _ in food_counter.most_common(6) if f],
        "followups_answered": answered,
        "followups_sent": sent,
        "reco_follow_rate": round(chosen_from_reco / answered, 2) if answered else None,
        "avg_skipped_meals_week": weekly_average("skipped"),
        "avg_snacks_week": weekly_average("snacks"),
        # All weekly-rhythm frequencies use the same denominator: logged days in that week.
        # The final value is averaged across every week that had at least one logged day.
        "avg_fried_share_week": weekly_fried_share(),
        "avg_eating_out_share_week": weekly_average("out"),
    }
    insight_stats = {
        **stats,
        "completed_days_7": len(insight_days),
        "kcal_on_target_days_7": len(on_target_insight),
        "protein_hit_days_7": len(protein_hit_insight),
        "avg_sodium_7": stats["avg_sodium_7"] if use_recent_window else avg("sodium_mg", insight_days),
    }
    insights = derive_insights(insight_stats, targets, recent=use_recent_window)
    for insight in insights:
        key = insight["id"]
        evidence = []
        for meal in meals:
            meal_day = date.fromisoformat(str(meal["local_date"]))
            if key in ("protein_gap", "sodium_high", "on_track") and meal_day not in insight_days:
                continue
            if use_recent_window and key in ("eats_out", "fried_heavy", "sweet_heavy") and meal_day < week_ago:
                continue
            if key == "eats_out" and meal.get("location") != "restaurant":
                continue
            if key in ("fried_heavy", "sweet_heavy"):
                tag = "fried" if key == "fried_heavy" else "sweet"
                if not any(tag in (i.get("tags") or []) for i in meal.get("items", [])):
                    continue
            if key == "streak" and meal_day < cur + timedelta(days=1):
                continue
            if meal.get("id"):
                evidence.append(str(meal["id"]))
        insight["meal_ids"] = evidence
    return stats, insights


def derive_insights(s: dict, targets: dict, *, recent: bool = True) -> list[dict]:
    """Rule-based, evidence-carrying insights. `nudge` keys are consumed by the ranking engine."""
    out: list[dict] = []
    if s["confidence"] == "cold":
        out.append({"id": "cold_start", "tone": "info", "nudge": None, "evidence": s.get("days_logged_total", s["days_logged_28"]),
                    "text": "Log a few meals and BiteMe.ai will start learning your patterns."})
        return out
    cd = s["completed_days_7"]
    period = "this week" if recent else "in your logged meals"
    if cd >= 3 and s["protein_gap_avg"] is not None and s["protein_gap_avg"] > 10:
        out.append({"id": "protein_gap", "tone": "focus", "nudge": "protein", "evidence": cd,
                    "text": f"You've been about {round(s['protein_gap_avg'])} g short on protein per day "
                            f"(hit it {s['protein_hit_days_7']} of {cd} days)."})
    if s["fried_share_7"] is not None and s["fried_share_7"] >= 0.3:
        out.append({"id": "fried_heavy", "tone": "focus", "nudge": "less_fried", "evidence": cd,
                    "text": f"{round(s['fried_share_7'] * 100)}% of what you logged {period} was fried."})
    if s["sweet_share_7"] is not None and s["sweet_share_7"] >= 0.25:
        out.append({"id": "sweet_heavy", "tone": "focus", "nudge": "less_sugar", "evidence": cd,
                    "text": f"Sweets showed up often {period} — we'll favour lower-sugar picks."})
    if s["avg_sodium_7"] and s["avg_sodium_7"] > float(targets.get("sodium_mg") or 2000) * 1.1:
        out.append({"id": "sodium_high", "tone": "focus", "nudge": "less_salt", "evidence": cd,
                    "text": "Your sodium has been running above target."})
    if cd >= 3 and s["kcal_on_target_days_7"] >= max(2, cd // 2):
        out.append({"id": "on_track", "tone": "win", "nudge": None, "evidence": cd,
                    "text": f"Calories on target {s['kcal_on_target_days_7']} of {cd} days. Nice rhythm."})
    if s["streak_days"] >= 3:
        out.append({"id": "streak", "tone": "win", "nudge": None, "evidence": s["streak_days"],
                    "text": f"{s['streak_days']}-day logging streak."})
    if s["eat_out_share_7"] is not None and s["eat_out_share_7"] >= 0.4:
        out.append({"id": "eats_out", "tone": "info", "nudge": None, "evidence": cd,
                    "text": "You eat out often — menu scans will matter most for you."})
    return out
