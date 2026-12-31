# ==============================================================================
# MediaVault Pro v7.1 — Activity Heatmap & Consumption Trend Analytics
# (database/repositories/media/analytics.py)
# ==============================================================================

from datetime import datetime, timedelta

from database.connection import DB_LOCK, get_db_connection
from database.repositories.media.helpers import _safe_int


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

    # 12-week trend (Monday-aligned buckets)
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