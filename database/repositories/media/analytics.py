# ==============================================================================
# MediaVault Pro v7.1 — Activity Heatmap, Consumption Trends & Yearly Wrapped
# (database/repositories/media/analytics.py)
# ==============================================================================

from datetime import datetime, timedelta

from database.connection import DB_LOCK, get_db_connection
from database.repositories.media.helpers import _safe_int
from database.repositories.media.queries import get_all_items

_MONTH_LABELS = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]
_WEEKDAY_NAMES = [
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
]


def get_consumption_activity(user_id: str, days: int = 365) -> dict:
    """
    Aggregates `consumption_log` into a GitHub-style daily activity heatmap,
    current/longest daily streaks, and 12-week chapter/episode trends.
    """
    days = max(30, min(int(days or 365), 730))
    today = datetime.now().date()
    start_date = today - timedelta(days=days - 1)
    start_iso = start_date.strftime("%Y-%m-%d")

    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT log_date, media_type, units_added
                FROM consumption_log
                WHERE user_id = ? AND log_date >= ?
                ORDER BY log_date ASC
                """,
                (user_id, start_iso),
            )
            rows = cur.fetchall()

    daily_totals = {}
    daily_breakdown = {}
    total_units = 0
    chapters_total = 0
    episodes_total = 0

    for r in rows:
        d_str = str(r["log_date"])[:10]
        mtype = str(r["media_type"] or "anime").lower()
        units = max(0, _safe_int(r["units_added"], 0))
        if units <= 0:
            continue
        daily_totals[d_str] = daily_totals.get(d_str, 0) + units
        b = daily_breakdown.setdefault(d_str, {"chapters": 0, "episodes": 0})
        if mtype in ("manga", "novel"):
            b["chapters"] += units
            chapters_total += units
        else:
            b["episodes"] += units
            episodes_total += units
        total_units += units

    # Compute current & longest daily streaks across all logged days
    active_dates = sorted(daily_totals.keys())
    longest_streak = 0
    run_streak = 0
    prev_date = None
    for d_str in active_dates:
        try:
            cur_d = datetime.strptime(d_str, "%Y-%m-%d").date()
        except ValueError:
            continue
        if prev_date is not None and (cur_d - prev_date).days == 1:
            run_streak += 1
        else:
            run_streak = 1
        if run_streak > longest_streak:
            longest_streak = run_streak
        prev_date = cur_d

    current_streak = 0
    check_d = today
    if check_d.strftime("%Y-%m-%d") not in daily_totals:
        check_d = today - timedelta(days=1)
    while check_d.strftime("%Y-%m-%d") in daily_totals:
        current_streak += 1
        check_d -= timedelta(days=1)

    # 12-week trend
    weekly_trend = []
    for w_idx in range(11, -1, -1):
        w_end = today - timedelta(days=w_idx * 7)
        w_start = w_end - timedelta(days=6)
        w_ch = 0
        w_ep = 0
        cursor_d = w_start
        while cursor_d <= w_end:
            ds = cursor_d.strftime("%Y-%m-%d")
            bd = daily_breakdown.get(ds)
            if bd:
                w_ch += bd["chapters"]
                w_ep += bd["episodes"]
            cursor_d += timedelta(days=1)
        weekly_trend.append({
            "label": w_start.strftime("%b %d"),
            "start": w_start.strftime("%Y-%m-%d"),
            "end": w_end.strftime("%Y-%m-%d"),
            "chapters": w_ch,
            "episodes": w_ep,
            "total": w_ch + w_ep,
        })

    return {
        "days": days,
        "start_date": start_iso,
        "end_date": today.strftime("%Y-%m-%d"),
        "daily": [
            {
                "date": d,
                "total": daily_totals[d],
                "chapters": daily_breakdown[d]["chapters"],
                "episodes": daily_breakdown[d]["episodes"],
            }
            for d in active_dates
        ],
        "active_days": len(active_dates),
        "total_units": total_units,
        "chapters_total": chapters_total,
        "episodes_total": episodes_total,
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "weekly_trend": weekly_trend,
    }


def get_yearly_wrapped(user_id: str, year: int = None) -> dict:
    """
    Generates an annual MediaVault Wrapped recap powered by `consumption_log`
    and dated milestones (`started_at`, `completed_at`, `last_consumed_at`).
    """
    current_yr = datetime.now().year
    target_year = int(year) if year and 2000 <= int(year) <= current_yr + 1 else current_yr
    yr_prefix = f"{target_year:04d}-"

    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT DISTINCT substr(log_date, 1, 4) AS yr
                FROM consumption_log
                WHERE user_id = ? AND length(log_date) >= 4
                """,
                (user_id,),
            )
            log_years = {
                int(r["yr"]) for r in cur.fetchall() if str(r["yr"] or "").isdigit()
            }

            cur.execute(
                """
                SELECT log_date, media_type, units_added
                FROM consumption_log
                WHERE user_id = ? AND log_date >= ? AND log_date <= ?
                ORDER BY log_date ASC
                """,
                (user_id, f"{target_year:04d}-01-01", f"{target_year:04d}-12-31"),
            )
            log_rows = cur.fetchall()

    all_items = get_all_items(user_id, include_archived=True, include_trashed=False)
    item_years = set()
    for it in all_items:
        for df in ("started_at", "completed_at", "last_consumed_at"):
            val = str(it.get(df) or "")[:4]
            if val.isdigit():
                yr_int = int(val)
                if 2000 <= yr_int <= current_yr + 1:
                    item_years.add(yr_int)

    available_years = sorted(log_years | item_years | {current_yr, target_year}, reverse=True)

    daily_totals = {}
    monthly = [{"month": m, "chapters": 0, "episodes": 0, "total": 0} for m in _MONTH_LABELS]
    weekday_totals = {d: 0 for d in _WEEKDAY_NAMES}
    chapters_total = 0
    episodes_total = 0
    est_minutes = 0

    for r in log_rows:
        d_str = str(r["log_date"])[:10]
        mtype = str(r["media_type"] or "anime").lower()
        units = max(0, _safe_int(r["units_added"], 0))
        if units <= 0:
            continue

        daily_totals[d_str] = daily_totals.get(d_str, 0) + units
        try:
            dt = datetime.strptime(d_str, "%Y-%m-%d").date()
            m_idx = dt.month - 1
            wd_name = _WEEKDAY_NAMES[dt.weekday()]
        except ValueError:
            continue

        weekday_totals[wd_name] += units
        monthly[m_idx]["total"] += units
        if mtype in ("manga", "novel"):
            monthly[m_idx]["chapters"] += units
            chapters_total += units
            est_minutes += units * 4
        elif mtype == "movie":
            monthly[m_idx]["episodes"] += units
            episodes_total += units
            est_minutes += units * 115
        elif mtype == "tv":
            monthly[m_idx]["episodes"] += units
            episodes_total += units
            est_minutes += units * 45
        else:
            monthly[m_idx]["episodes"] += units
            episodes_total += units
            est_minutes += units * 24

    total_units = chapters_total + episodes_total
    active_dates = sorted(daily_totals.keys())

    longest_streak = 0
    run_streak = 0
    prev_d = None
    best_day = None
    for d_str in active_dates:
        tot = daily_totals[d_str]
        if best_day is None or tot > best_day["total"]:
            best_day = {"date": d_str, "total": tot}
        try:
            cur_d = datetime.strptime(d_str, "%Y-%m-%d").date()
        except ValueError:
            continue
        if prev_d is not None and (cur_d - prev_d).days == 1:
            run_streak += 1
        else:
            run_streak = 1
        if run_streak > longest_streak:
            longest_streak = run_streak
        prev_d = cur_d

    busiest_month = max(monthly, key=lambda x: x["total"]) if total_units > 0 else None
    if busiest_month and busiest_month["total"] <= 0:
        busiest_month = None

    busiest_weekday_name = max(weekday_totals, key=lambda k: weekday_totals[k]) if total_units > 0 else ""
    busiest_weekday = (
        {"day": busiest_weekday_name, "total": weekday_totals[busiest_weekday_name]}
        if busiest_weekday_name and weekday_totals[busiest_weekday_name] > 0
        else None
    )

    completed_in_year = []
    active_in_year = []
    by_type_completed = {}

    for it in all_items:
        comp_at = str(it.get("completed_at") or "")
        start_at = str(it.get("started_at") or "")
        last_at = str(it.get("last_consumed_at") or "")

        if it.get("status") == "Completed" and comp_at.startswith(yr_prefix):
            completed_in_year.append(it)
            mt = it.get("type") or "anime"
            by_type_completed[mt] = by_type_completed.get(mt, 0) + 1

        if comp_at.startswith(yr_prefix) or start_at.startswith(yr_prefix) or last_at.startswith(yr_prefix):
            active_in_year.append(it)

    genre_pool = active_in_year if active_in_year else all_items
    genre_counts = {}
    for it in genre_pool:
        for g in (it.get("genres") or []):
            clean_g = str(g or "").strip()
            if clean_g:
                genre_counts[clean_g] = genre_counts.get(clean_g, 0) + 1
    top_genres = [
        {"genre": g, "count": c}
        for g, c in sorted(genre_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
    ]

    scored_pool = [it for it in active_in_year if _safe_int(it.get("score"), 0) > 0]
    avg_score = (
        round(sum(_safe_int(it.get("score"), 0) for it in scored_pool) / len(scored_pool), 2)
        if scored_pool
        else 0.0
    )

    top_rated_pool = sorted(
        [it for it in (active_in_year or all_items) if _safe_int(it.get("score"), 0) >= 8],
        key=lambda x: (-_safe_int(x.get("score"), 0), -_safe_int(x.get("progress"), 0), str(x.get("title") or "").lower()),
    )[:6]
    top_rated = [
        {
            "id": it["id"],
            "title": it.get("title", ""),
            "type": it.get("type", "anime"),
            "score": _safe_int(it.get("score"), 0),
            "status": it.get("status", ""),
            "thumbnail": it.get("thumbnail", ""),
        }
        for it in top_rated_pool
    ]

    return {
        "year": target_year,
        "available_years": available_years,
        "total_units": total_units,
        "chapters_total": chapters_total,
        "episodes_total": episodes_total,
        "est_hours": round(est_minutes / 60.0, 1),
        "active_days": len(active_dates),
        "longest_streak": longest_streak,
        "best_day": best_day,
        "busiest_month": busiest_month,
        "busiest_weekday": busiest_weekday,
        "monthly": monthly,
        "completed_count": len(completed_in_year),
        "active_titles_count": len(active_in_year),
        "by_type_completed": by_type_completed,
        "average_score": avg_score,
        "top_genres": top_genres,
        "genre_scope": "year" if active_in_year else "all_time",
        "top_rated": top_rated,
    }