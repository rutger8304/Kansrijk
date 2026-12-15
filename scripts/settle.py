"""Rekent eerdere picks af zodra de wedstrijd gespeeld is, zodat de app een eerlijke trefzekerheid toont."""
import datetime as dt

from footystats import fnum


def won(markt, h, a):
    btts = h > 0 and a > 0
    t = h + a
    r = {
        "1": h > a, "X": h == a, "2": a > h, "1X": h >= a, "X2": a >= h, "12": h != a,
        "btts": btts, "btts_nee": not btts, "over25_btts": btts and t > 2,
        "thuis_over15": h > 1, "thuis_over25": h > 2, "uit_over15": a > 1, "uit_over25": a > 2,
        "btts_thuiswin": btts and h > a, "btts_uitwin": btts and a > h,
    }
    for n, lim in (("05", 0), ("15", 1), ("25", 2), ("35", 3)):
        r["over" + n], r["under" + n] = t > lim, t <= lim
    return r[markt]


def settle_history(history, fs, now, max_calls=80, uitslagen=None, log=print):
    uitslagen = uitslagen or {}
    cache, calls = {}, 0
    calls_box = [0]

    def fetch(mid):
        if mid in uitslagen:
            hg, ag = uitslagen[mid]
            return {"status": "complete", "homeGoalCount": hg, "awayGoalCount": ag}
        if mid not in cache:
            if calls_box[0] >= max_calls:
                return None
            calls_box[0] += 1
            try:
                d = fs.match(mid)
                cache[mid] = d[0] if isinstance(d, list) and d else d
            except RuntimeError:
                cache[mid] = None
        return cache[mid]

    for h in history:
        if h.get("uitslag") is not None or not h.get("combi"):
            continue
        for b in h.get("benen", []):
            if b.get("uitslag") is not None:
                continue
            ko = b.get("aftrap")
            if ko and dt.datetime.fromisoformat(ko) > now - dt.timedelta(hours=2):
                continue
            d = fetch(b["match_id"])
            if not d:
                continue
            if d.get("status") in ("canceled", "suspended"):
                b["uitslag"] = "vervallen"
            elif d.get("status") == "complete":
                hg, ag = fnum(d.get("homeGoalCount")), fnum(d.get("awayGoalCount"))
                if hg is not None and ag is not None:
                    b["score"] = f"{int(hg)}-{int(ag)}"
                    b["uitslag"] = "gewonnen" if won(b["markt"], hg, ag) else "verloren"
        res = [b.get("uitslag") for b in h.get("benen", [])]
        if "verloren" in res:
            h["uitslag"] = "verloren"
        elif res and all(r in ("gewonnen", "vervallen") for r in res):
            if all(r == "vervallen" for r in res):
                h["uitslag"] = "vervallen"
            else:
                h["uitslag"] = "gewonnen"
                odd = 1.0
                for b in h["benen"]:
                    if b.get("uitslag") == "gewonnen":
                        odd *= b["odd"]
                h["odd"] = round(odd, 2)  # afgelaste benen tellen als 1.00
        h["score"] = " · ".join(b.get("score") or "?" for b in h.get("benen", []))
    calls = calls_box[0]

    for h in history:
        if h.get("uitslag") is not None or h.get("combi"):
            continue
        ko = h.get("aftrap")
        if ko and dt.datetime.fromisoformat(ko) > now - dt.timedelta(hours=2):
            continue
        mid = h["match_id"]
        if mid in uitslagen:
            d = {"status": "complete", "homeGoalCount": uitslagen[mid][0], "awayGoalCount": uitslagen[mid][1]}
        else:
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
        if status not in ("complete", "canceled", "suspended"):
            log(f"  nog niet af te rekenen: {h.get('thuis')} - {h.get('uit')} (status {status})")
        if status in ("canceled", "suspended"):
            h["uitslag"] = "vervallen"
        elif status == "complete":
            hg, ag = fnum(d.get("homeGoalCount")), fnum(d.get("awayGoalCount"))
            if hg is None or ag is None:
                continue
            h["score"] = f"{int(hg)}-{int(ag)}"
            h["uitslag"] = "gewonnen" if won(h["markt"], hg, ag) else "verloren"
