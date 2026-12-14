"""FSRS-5 memory model; deterministic day intervals at 90% retention."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math

DECAY = -0.5
FACTOR = 19 / 81
DEFAULT_W = (
    0.40255, 1.18385, 3.173, 15.69105, 7.1949, 0.5345, 1.4604, 0.0046,
    1.54575, 0.1192, 1.01925, 1.9395, 0.11, 0.29605, 2.2698, 0.2315,
    2.9898, 0.51655, 0.6621,
)


def _number(value, fallback=0.0):
    try:
        n = float(value) if not isinstance(value, bool) else fallback
    except (TypeError, ValueError, OverflowError):
        return fallback
    return n if math.isfinite(n) else fallback


def _count(value):
    return max(0, int(_number(value)))


def _difficulty(value):
    return min(10.0, max(1.0, value))


def migrate_legacy_srs(prev: dict | None) -> dict:
    data = prev if isinstance(prev, dict) else {}
    s, d = (_number(data.get(k)) for k in ("stability", "difficulty"))
    state = data.get("fsrs_state")
    reviews = _count(data.get("review_count"))
    if s > 0 and d > 0 and state in ("new", "learning", "review", "relearning"):
        return dict(fsrs_state=state, stability=max(0.1, s), difficulty=_difficulty(d),
                    lapses=_count(data.get("lapses")), reps=_count(data.get("reps", reviews)))
    days = _number(data.get("interval_days"))
    # A new card's 1-day display placeholder is not prior study history.
    if (state == "new" and not reviews and not _count(data.get("reps"))) or (not reviews and days <= 0):
        return dict(fsrs_state="new", stability=0.0, difficulty=0.0, reps=0, lapses=0)
    ease = _number(data.get("ease"), 2.0)
    return dict(fsrs_state="review" if days >= 1 else "learning", stability=max(1.0, days),
                difficulty=round(_difficulty(5.5 - (ease - 2.0) * 3.0), 4), reps=reviews, lapses=0)


def _utc(dt):
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _elapsed(data, now):
    for key in ("last_reviewed_at", "updated_at"):
        stamp = data.get(key)
        if isinstance(stamp, str):
            try:
                return max(0, (now - _utc(datetime.fromisoformat(stamp.replace("Z", "+00:00")))).days)
            except (ValueError, OverflowError):
                pass
    return min(36500, _count(data.get("interval_days")))


def schedule_fsrs(prev: dict | None, rating: int, *, now_dt: datetime | None = None,
                  immediate_due: bool = False) -> dict:
    if type(rating) is not int or rating not in (1, 2, 3, 4):
        raise ValueError("rating 须为 1 到 4 的整数")
    now = _utc(now_dt or datetime.now(timezone.utc))
    data = prev if isinstance(prev, dict) else {}
    memory = migrate_legacy_srs(data)
    w = DEFAULT_W
    s = min(36500.0, memory["stability"])
    d = memory["difficulty"]
    first = s == 0 or memory["fsrs_state"] == "new"
    if first:
        stability = w[rating - 1]
        difficulty = _difficulty(w[4] - math.exp(w[5] * (rating - 1)) + 1)
    else:
        days = _elapsed(data, now)
        recall = (1 + FACTOR * days / s) ** DECAY
        damped = d - w[6] * (rating - 3) * (10 - d) / 9
        difficulty = _difficulty(w[7] * (w[4] - math.exp(3 * w[5]) + 1) + (1 - w[7]) * damped)
        if days == 0:
            stability = s * math.exp(w[17] * (rating - 3 + w[18]))
        elif rating == 1:
            stability = min(s, w[11] * d ** -w[12] * ((s + 1) ** w[13] - 1)
                            * math.exp(w[14] * (1 - recall)))
        else:
            multiplier = w[15] if rating == 2 else w[16] if rating == 4 else 1
            stability = s * (1 + math.exp(w[8]) * (11 - d) * s ** -w[9]
                             * math.expm1(w[10] * (1 - recall)) * multiplier)
    stability = min(36500.0, max(0.1, stability))
    interval = 1 if rating == 1 else max(1, round(stability))
    # Guarantee a distinct day for consecutive successful Good/Easy reviews
    # even when same-day S values near zero round to the same whole day.
    if not first and rating >= 3:
        interval = min(36500, max(interval, _count(data.get("interval_days")) + 1))
    due = now if rating == 1 and immediate_due else now + timedelta(days=interval)
    state = "review"
    if rating == 1:
        state = "relearning" if s else "learning"
    elif rating == 2 and memory["fsrs_state"] != "review":
        state = "relearning" if memory["fsrs_state"] == "relearning" else "learning"
    return dict(interval_days=interval, ease=round(min(2.6, max(1.3, 2.5 - (difficulty - 3) * 0.15)), 2),
                next_review_at=due.isoformat(), stability=stability, difficulty=difficulty,
                fsrs_state=state, lapses=memory["lapses"] + int(rating == 1 and s > 0),
                reps=memory["reps"] + 1, last_rating=rating, scheduler="fsrs-v5",
                last_reviewed_at=now.isoformat())


def preview_ratings(prev: dict | None, *, now_dt: datetime | None = None) -> dict[str, dict]:
    now = now_dt or datetime.now(timezone.utc)
    result = {}
    for r in range(1, 5):
        days = schedule_fsrs(prev, r, now_dt=now, immediate_due=True)["interval_days"]
        result[str(r)] = dict(rating=r, interval_days=days, label="今日重练" if r == 1 else f"{days} 天")
    return result
