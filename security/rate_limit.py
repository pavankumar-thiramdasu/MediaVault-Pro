# ==============================================================================
# MediaVault Pro v6.2 — Exponential Backoff Brute-Force Login Rate Limiter
# ==============================================================================
# [STUDY NOTE]:
# - Tracks failed login attempts per IP (`ip:<addr>`) and per username
#   (`acct:<username>`) in the SQLite `login_throttles` table.
# - After 5 failed attempts, enforces an exponential cooldown (30s, 60s, 120s...).
# ==============================================================================

from datetime import datetime, timezone

MAX_THROTTLE_ATTEMPTS = 5
THROTTLE_BASE_SECONDS = 30


def is_throttled(cur, key: str, now_ts: float):
    """
    Checks if `key` is currently locked out in `login_throttles`.
    Returns (throttled: bool, remaining_wait_seconds: int).
    """
    cur.execute("SELECT locked_until_ts FROM login_throttles WHERE throttle_key = ?", (key,))
    row = cur.fetchone()
    if not row:
        return False, 0
    until_ts = float(row[0] or 0.0)
    if until_ts > now_ts:
        return True, max(1, int(until_ts - now_ts))
    return False, 0


def check_and_update_throttle(cur, key: str, now_ts: float, success: bool):
    """
    Clears throttle state on successful login, or increments attempt counter and
    calculates exponential lockout timestamp on failed login.
    Returns (allowed_now: bool, wait_seconds: int).
    """
    cur.execute("SELECT attempts, locked_until_ts FROM login_throttles WHERE throttle_key = ?", (key,))
    row = cur.fetchone()
    if success:
        if row:
            cur.execute("DELETE FROM login_throttles WHERE throttle_key = ?", (key,))
        return True, 0

    attempts = (int(row[0]) if row else 0) + 1
    locked_until_ts = float(row[1]) if row else 0.0
    if attempts >= MAX_THROTTLE_ATTEMPTS:
        exponent = min(attempts - MAX_THROTTLE_ATTEMPTS, 5)
        wait_seconds = THROTTLE_BASE_SECONDS * (2 ** exponent)
        locked_until_ts = now_ts + wait_seconds

    cur.execute(
        """
        INSERT OR REPLACE INTO login_throttles (throttle_key, attempts, locked_until_ts, updated_at)
        VALUES (?, ?, ?, ?)
        """,
        (key, attempts, locked_until_ts, datetime.now(timezone.utc).isoformat()),
    )
    rem_wait = max(0, int(locked_until_ts - now_ts))
    return (rem_wait == 0), rem_wait