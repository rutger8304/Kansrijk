"""Rekent eerdere picks af zodra de wedstrijd gespeeld is, zodat de app een eerlijke trefzekerheid toont."""
import datetime as dt

from footystats import fnum


def won(markt, h, a):
    btts = h > 0 and a > 0
    return {
        "1": h > a, "X": h == a, "2": a > h,
        "over25": h + a > 2, "btts": btts, "over25_btts": btts and h + a > 2,
        "thuis_over15": h > 1, "thuis_over25": h > 2, "uit_over15": a > 1, "uit_over25": a > 2,
        "btts_thuiswin": btts and h > a, "btts_uitwin": btts and a > h,
    }[markt]


def settle_history(history, fs, now, max_calls=80):
    cache, calls = {}, 0
    for h in history:
        if h.get("uitslag") is not None:
            continue
        ko = h.get("aftrap")
        if ko and dt.datetime.fromisoformat(ko) > now - dt.timedelta(hours=2):
            continue
        mid = h["match_id"]
        if mid not in cache:
            if calls >= max_calls:
                break
            calls += 1
            try:
                d = fs.match(mid)
                cache[mid] = d[0] if isinstance(d, list) and d else d
            except RuntimeError:
                cache[mid] = None
        d = cache[mid]
        if not d:
            continue
        status = d.get("status")
        if status in ("canceled", "suspended"):
            h["uitslag"] = "vervallen"
        elif status == "complete":
            hg, ag = fnum(d.get("homeGoalCount")), fnum(d.get("awayGoalCount"))
            if hg is None or ag is None:
                continue
            h["score"] = f"{int(hg)}-{int(ag)}"
            h["uitslag"] = "gewonnen" if won(h["markt"], hg, ag) else "verloren"
