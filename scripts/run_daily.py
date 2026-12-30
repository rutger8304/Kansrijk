"""Dagelijkse run: haalt wedstrijden op, voorspelt, kiest de beste picks en schrijft JSON voor de app.

Gebruik:
    FOOTYSTATS_KEY=... [APIFOOTBALL_KEY=...] python scripts/run_daily.py
    python scripts/run_daily.py --demo            (nepdata, om de app te bekijken)
    python scripts/run_daily.py --datum 2026-12-20
"""
import argparse
import datetime as dt
import json
import math
import os
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))

import model  # noqa: E402
from footystats import FootyStats, first, fnum, h2h_from_match, odds_from_match, odds_velden, team_profile  # noqa: E402
from profiles import build_pool, h2h_from_pool, team_profile_from_pool  # noqa: E402
from settle import settle_history  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "data"


LOG = []
ODDS_VELDEN = {}   # welke odds-velden FootyStats meestuurt, met het aantal wedstrijden (voor de runlog)


def log(*a):
    line = " ".join(str(x) for x in a)
    LOG.append(line)
    print(line, flush=True)


def get_profile(fs, tid, side, sid, pool, tables, names, lastx_cache, need):
    """Profiel uit de competitiewedstrijden, aangevuld met xG uit FootyStats' 'laatste 10'."""
    if tid not in lastx_cache:
        try:
            lastx_cache[tid] = team_profile(fs.last_x(tid))
        except RuntimeError as e:
            log("  lastx mislukt", tid, e)
            lastx_cache[tid] = None
    lx = lastx_cache[tid]
    games = pool.get(tid, [])
    p = team_profile_from_pool(tid, games, side, (tables.get(sid) or {}).get(tid), sid, names) if games else None
    if p and p["gespeeld"] >= need:
        if lx:
            p["xg_for"], p["xg_against"], p["xg_split"] = lx.get("xg_for"), lx.get("xg_against"), lx.get("xg_split")
        return p
    if lx and lx["gespeeld"] >= need:  # terugval: alleen FootyStats' samenvatting
        lx = dict(lx, kaart=(p or {}).get("kaart"), ht_share=None)
        return lx
    return None


def analyse_match(m, fs, cfg, pool, tables, names, lastx_cache):
    hid, aid = m.get("homeID"), m.get("awayID")
    sid = int(first(m, "competition_id", "season", default=0) or 0)
    need = cfg["eisen"]["min_wedstrijden_per_team"]
    home = get_profile(fs, hid, "home", sid, pool, tables, names, lastx_cache, need)
    away = get_profile(fs, aid, "away", sid, pool, tables, names, lastx_cache, need)
    if not home or not away:
        return None, f"minder dan {need} gespeelde wedstrijden"

    try:
        detail = fs.match(m["id"])
        if isinstance(detail, list):
            detail = detail[0] if detail else {}
    except RuntimeError:
        detail = {}
    h2h_alle = h2h_from_match(detail, hid, aid) or h2h_from_pool(pool, hid, aid)
    h2h = recente_h2h(h2h_alle, fnum(first(m, "date_unix")), cfg)
    for k in set(odds_velden(detail)) | set(odds_velden(m)):
        ODDS_VELDEN[k] = ODDS_VELDEN.get(k, 0) + 1
    odds = odds_from_match(detail or {}) or {}
    odds.update({k: v for k, v in odds_from_match(m).items() if k not in odds})

    home = dict(home, naam=first(m, "home_name", default=names.get(hid) or home.get("naam") or "Thuis"))
    away = dict(away, naam=first(m, "away_name", default=names.get(aid) or away.get("naam") or "Uit"))
    for t in (home, away):
        k = t.get("kaart")
        if k and k.get("trends"):
            k["trends"] = [(toon, txt.replace("Dit team", t["naam"])) for toon, txt in k["trends"]]
    return {"m": m, "sid": sid, "home": home, "away": away, "h2h": h2h, "h2h_alle": h2h_alle, "h2h_min": h2h_min(cfg),
            "odds": odds, "injuries": None}, None


def recente_h2h(h2h, ko, cfg):
    """Alleen onderlinge duels van de laatste h2h_max_dagen dagen tellen mee voor het model."""
    max_d = cfg["eisen"].get("h2h_max_dagen")
    if not max_d:
        return list(h2h or [])
    grens = (ko or dt.datetime.now().timestamp()) - max_d * 86400
    return [g for g in (h2h or []) if len(g) > 2 and g[2] and g[2] >= grens]


def h2h_min(cfg):
    return cfg["eisen"].get("min_h2h", cfg["eisen"]["gewenst_h2h"])


def score_match(a, cfg):
    res = model.expected_goals(a["home"], a["away"], a["h2h"], a["injuries"], cfg)
    if not res:
        a["picks"] = []
        return
    lam_h, lam_a, redenen = res
    p_model = model.market_probs(lam_h, lam_a, cfg["model"]["max_goals"])
    implied = model.market_implied(a["odds"])
    hv = (a["home"].get("kaart") or {}).get("venue")
    av = (a["away"].get("kaart") or {}).get("venue")
    m = a["m"]
    potentials = {}
    for pk in ("btts", "o15", "o25", "o35"):
        v = fnum(first(m, f"{pk}_potential"))
        if v is not None and 0 < v <= 100:
            potentials[pk] = v / 100
    stats = model.stat_probs(hv, av, a["h2h"], h2h_min(cfg), potentials, cfg["eisen"]["gewenst_h2h"],
                             (a["home"].get("l5"), a["away"].get("l5")), cfg["model"].get("gewicht_laatste5", 0))
    p = model.blend(p_model, implied, cfg["model"]["gewicht_markt"], stats, cfg["model"].get("gewicht_statistiek", 0))
    a.update(lam=(round(lam_h, 2), round(lam_a, 2)), redenen=redenen, p=p,
             timing=model.goal_timing(lam_h, lam_a, a["home"].get("ht_share"), a["away"].get("ht_share")))
    h2h_ok = len(a["h2h"]) >= h2h_min(cfg)
    a["patronen"] = model.patronen(a["home"], a["away"], a["h2h"], cfg)
    picks = []
    for k in cfg["markten"]:
        odd = a["odds"].get(k)
        if odd:
            picks.append({
                "markt": k, "markt_naam": naam(k, a), "odd": round(odd, 2),
                "kans": round(p[k], 4), "kans_model": round(p_model[k], 4),
                "value": round(p[k] * odd - 1, 4), "h2h_ok": h2h_ok, "patroon": a["patronen"].get(k),
            })
    a["picks"] = picks


def match_url(m):
    u = first(m, "match_url")
    if not u:
        return None
    u = str(u)
    return u if u.startswith("http") else "https://footystats.org" + ("" if u.startswith("/") else "/") + u


def naam(k, a):
    return model.MARKT_NAMEN[k].format(thuis=a["home"]["naam"], uit=a["away"]["naam"])


def score_mix(c):
    """Balans tussen kans en value, voor 'Interessant vandaag' en 'beste optie'."""
    return c["kans"] + min(c["value"], 0.20) - (0 if c.get("h2h_ok", True) else 0.02)


def select(candidates, cfg, locked=None):
    """Vult de lijsten in de volgorde van config.json; een wedstrijd komt maar in één lijst.
    locked = picks die al vaststaan (wedstrijd begonnen), per lijst."""
    eisen = cfg["eisen"]
    locked = locked or {}
    used = {p["match_id"] for L in locked.values() for p in L}
    out = {}
    for lnaam, L in cfg["lijsten"].items():
        min_kans = L.get("min_kans", eisen.get("min_kans_veilig", 0.6))
        base_value = L.get("min_value", eisen.get("min_value", 0))

        def ok(c, min_value):
            if c["match_id"] in used:
                return False
            if L.get("alleen_markten") and c["markt"] not in L["alleen_markten"]:
                return False
            if c["odd"] < L["min_odd"] or (L.get("max_odd") and c["odd"] > L["max_odd"]):
                return False
            return c["kans"] >= min_kans and c["value"] >= min_value

        def key(c):
            pen = 0 if c["h2h_ok"] else 0.02
            if L["sorteer_op"] == "kans":
                return (c["kans"] - pen, c["value"])
            if L["sorteer_op"] == "value":
                return (min(c["value"], 0.25) + 0.3 * c["kans"] - pen, c["kans"])
            return (score_mix(c), c["kans"])

        lijst = [dict(p, gestart=True) for p in locked.get(lnaam, [])][: L["aantal"]]
        if L.get("stappen"):
            # stappen: eerst kanshebbers (patroon), dan strengere en daarna ruimere eisen om de lijst te vullen
            passes = []
            for st in L["stappen"]:
                def ok_stap(c, st=st):
                    if st.get("patroon") and not c.get("patroon"):
                        return False
                    if c["match_id"] in used or (L.get("alleen_markten") and c["markt"] not in L["alleen_markten"]):
                        return False
                    if c["odd"] < st.get("min_odd", L["min_odd"]) or (L.get("max_odd") and c["odd"] > L["max_odd"]):
                        return False
                    return c["kans"] >= st.get("min_kans", min_kans) and c["value"] >= st.get("min_value", base_value)
                passes.append((ok_stap, st.get("label"), bool(st.get("patroon"))))
        else:
            passes = [((lambda c, mv=mv: ok(c, mv)), label, False) for mv, label in
                      [(base_value, None)] + ([(-0.03, "geen value")] if L.get("opvullen") and base_value > -0.03 else [])]
        for check, label, is_patroon in passes:
            for c in sorted((c for c in candidates if check(c)), key=key, reverse=True):
                if len(lijst) >= L["aantal"]:
                    break
                if c["match_id"] in used:
                    continue
                c = dict(c)
                if is_patroon:
                    c["label"] = "Kanshebber"
                elif label:
                    c["label"] = label
                lijst.append(c)
                used.add(c["match_id"])
            if len(lijst) >= L["aantal"]:
                break
        out[lnaam] = {"titel": L["titel"], "picks": lijst}
    return out


def make_combis(candidates, cfg, datum, prev=None, now_iso="", bezet=None):
    """Double en triple van de dag.
    - elke wedstrijd komt maar in één combi voor, en niet in een combi als hij al een losse pick is;
    - binnen een combi bij voorkeur elke markt anders (dus niet drie keer over 1.5);
    - de totaalodd ligt rond een doel (double ~2, triple ~3); binnen die marge wint de hoogste kans.
    Een combi waarvan een been al begonnen is, blijft staan."""
    from itertools import combinations
    cc = cfg.get("combi") or {}
    bezet = set(bezet or ())
    max_odd_been = cc.get("max_odd_been")
    pool = []
    for c in candidates:
        if c["match_id"] in bezet and cc.get("niet_in_losse_picks", True):
            continue
        if c["kans"] < cc.get("min_kans_been", 0.75) or c["odd"] < cc.get("min_odd_been", 1.12):
            continue
        if max_odd_been and c["odd"] > max_odd_been:
            continue
        if c["value"] < cc.get("min_value_been", -0.06):
            continue
        pool.append(c)
    # per wedstrijd hooguit de 3 kansrijkste markten, en in totaal de 30 kansrijkste benen
    per = {}
    for c in sorted(pool, key=lambda c: c["kans"], reverse=True):
        if len(per.setdefault(c["match_id"], [])) < 3:
            per[c["match_id"]].append(c)
    pool = sorted((c for L in per.values() for c in L), key=lambda c: c["kans"], reverse=True)[:30]

    def beste(C, verboden, uniek=None):
        if uniek is None:
            # eerst met verschillende markten; lukt dat niet (rustige dag), dan mag een markt dubbel
            return (beste(C, verboden, True) if cc.get("verschillende_markten", True) else None) or beste(C, verboden, False)
        top = None
        doel = C.get("doel_odd")
        for combo in combinations([c for c in pool if c["match_id"] not in verboden], C["benen"]):
            if len({b["match_id"] for b in combo}) < len(combo):
                continue
            if uniek and len({b["markt"] for b in combo}) < len(combo):
                continue
            odd = kans = 1.0
            for b in combo:
                odd *= b["odd"]
                kans *= b["kans"]
            if odd < C["min_odd"] or (C.get("max_odd") and odd > C["max_odd"]):
                continue
            sleutel = (round(kans, 3), -abs(odd - doel) if doel else 0)
            if top is None or sleutel > top[0]:
                top = (sleutel, kans, odd, combo)
        return top

    def maak(naam, C, top):
        _, kans, odd, combo = top
        return {
            "titel": C["titel"], "id": f"{naam}-{datum}", "odd": round(odd, 2), "kans": round(kans, 4),
            "value": round(kans * odd - 1, 4),
            "benen": [{k: b.get(k) for k in ("match_id", "thuis", "uit", "competitie", "aftrap", "markt",
                                             "markt_naam", "odd", "kans", "value", "url")} for b in combo],
        }

    out = {}
    namen = [n for n in ("double", "triple") if cc.get(n)]
    vast = set()
    for naam in namen:
        oud = (prev or {}).get(naam)
        if oud and any(b.get("aftrap") and b["aftrap"] <= now_iso for b in oud.get("benen", [])):
            out[naam] = dict(oud, gestart=True)
            vast |= {b["match_id"] for b in oud.get("benen", [])}
    open_ = [n for n in namen if n not in out]
    if len(open_) == 1:
        top = beste(cc[open_[0]], bezet | vast)
        if top:
            out[open_[0]] = maak(open_[0], cc[open_[0]], top)
    elif len(open_) == 2:
        # beide volgordes proberen en de combinatie met de hoogste gezamenlijke kans nemen
        keuzes = []
        for eerst, dan in (open_, open_[::-1]):
            t1 = beste(cc[eerst], bezet | vast)
            if not t1:
                continue
            t2 = beste(cc[dan], bezet | vast | {b["match_id"] for b in t1[3]})
            keuzes.append((t1[1] * (t2[1] if t2 else 0.0), bool(t2), eerst, t1, dan, t2))
        if keuzes:
            _, _, eerst, t1, dan, t2 = max(keuzes, key=lambda k: (k[1], k[0]))
            out[eerst] = maak(eerst, cc[eerst], t1)
            if t2:
                out[dan] = maak(dan, cc[dan], t2)
    return out


def bewaar_markten(datum, wedstrijden, gestart, uitslagen):
    mdir = DATA / "markten"
    mdir.mkdir(parents=True, exist_ok=True)
    path = mdir / f"{datum}.json"
    store = json.loads(path.read_text()) if path.exists() else {}
    for w in wedstrijden:
        key = str(w["id"])
        if w["id"] in gestart and key in store:
            continue  # al begonnen: de waarden van vóór de aftrap houden
        store[key] = {"c": w["competitie"], "t": w["thuis"]["naam"], "u": w["uit"]["naam"], "a": w["aftrap"],
                      "v": w["verwacht"], "s": (store.get(key) or {}).get("s"),
                      "m": {m["key"]: [m["kans"], m["odd"]] for m in w["markten"]}}
    path.write_text(json.dumps(store, ensure_ascii=False, separators=(",", ":")))
    # uitslagen invullen voor de afgelopen 14 dagen
    for f in sorted(mdir.glob("*.json"))[-14:]:
        d = json.loads(f.read_text())
        changed = False
        for key, e in d.items():
            if e.get("s") is None and int(key) in uitslagen:
                hg, ag = uitslagen[int(key)]
                e["s"] = f"{hg}-{ag}"
                changed = True
        if changed:
            f.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")))


def team_card(t):
    k = t.get("kaart") or {}
    return {"naam": t["naam"], "positie": k.get("positie"), "van": k.get("van"), "punten": k.get("punten"), "doelsaldo": k.get("doelsaldo"),
            "vorm": k.get("vorm") or [], "l10": k.get("l10"), "venue": k.get("venue"), "thuis": k.get("thuis"), "uit": k.get("uit"),
            "seizoen": k.get("seizoen"), "trends": k.get("trends") or [],
            "ppg10": t.get("ppg10"), "xg": [t.get("xg_for"), t.get("xg_against")], "xg_split": t.get("xg_split"), "l5": t.get("l5")}


def match_card(a, tz, leagues, picks_by_match, league_avg, toegestaan=()):
    m, p = a["m"], a["p"]
    ko = fnum(first(m, "date_unix"))
    markten = []
    for k in model.TABEL:
        kans = p.get(k)
        if kans is None:
            continue
        odd = a["odds"].get(k)
        markten.append({"key": k, "naam": naam(k, a), "kans": round(kans, 4),
                        "fair": round(1 / kans, 2) if kans > 0.005 else None,
                        "odd": round(odd, 2) if odd else None,
                        "value": round(kans * odd - 1, 4) if odd else None})
    h2h = a["h2h"]                      # alleen recente duels: die telt het model mee
    alle = a.get("h2h_alle") or h2h      # alles, voor de lijst met vorige resultaten
    h2h_info = None
    if alle:
        n = len(h2h)
        hn, an = a["home"]["naam"], a["away"]["naam"]
        recent = {id(g) for g in h2h}

        def pc(f):
            return round(100 * sum(f(g) for g in h2h) / n) if n else None
        h2h_info = {
            "n": n, "n_alle": len(alle), "min": a.get("h2h_min", 5),
            "w": sum(g[0] > g[1] for g in h2h), "d": sum(g[0] == g[1] for g in h2h), "l": sum(g[0] < g[1] for g in h2h),
            "gpm": round(sum(g[0] + g[1] for g in h2h) / n, 2) if n else None,
            "btts": pc(lambda g: g[0] > 0 and g[1] > 0),
            "o15": pc(lambda g: g[0] + g[1] > 1),
            "o25": pc(lambda g: g[0] + g[1] > 2),
            "o35": pc(lambda g: g[0] + g[1] > 3),
            "cs_t": sum(g[1] == 0 for g in h2h), "cs_u": sum(g[0] == 0 for g in h2h),
            "wedstrijden": [{
                "datum": dt.datetime.fromtimestamp(g[2], tz).date().isoformat() if len(g) > 2 and g[2] else None,
                "thuis": hn if (len(g) < 4 or g[3]) else an, "uit": an if (len(g) < 4 or g[3]) else hn,
                "score": f"{int(g[0])}-{int(g[1])}" if (len(g) < 4 or g[3]) else f"{int(g[1])}-{int(g[0])}",
                "r": "W" if g[0] > g[1] else "G" if g[0] == g[1] else "V",
                "oud": id(g) not in recent,
            } for g in alle],
        }

    # beste optie: vooral kans, value telt beperkt mee; niet tegen de bookmaker in gokken
    opties = [m for m in markten if m["key"] in toegestaan and m["odd"] and m["odd"] >= 1.30
              and m["kans"] >= 0.60 and m["value"] >= -0.05]
    beste = max(opties, key=lambda m: m["kans"] + 0.5 * min(m["value"], 0.10)) if opties else None

    tm = a["timing"]
    badges = []
    ph, pa = a["home"].get("ppg10") or 0, a["away"].get("ppg10") or 0
    badges.append("Beide teams 1.00+ PPG" if ph >= 1 and pa >= 1 else "Minstens één team onder 1.00 PPG")
    if tm["shg"] - tm["fhg"] > 0.12:
        badges.append("Voorkeur 2e helft")
    if len(h2h) < a.get("h2h_min", 5):
        badges.append("Weinig recente H2H")

    overs = [x for x in markten if x["key"].startswith("over") and x["key"] != "over05"]
    sterk = max(overs, key=lambda x: x["kans"]) if overs else None
    val = [x for x in markten if x["value"] is not None and x["value"] > 0 and x["kans"] >= 0.4]
    best = max(val, key=lambda x: x["value"]) if val else None
    tekst = []
    if sterk:
        tekst.append(f"{sterk['naam']} is de sterkste over-kans met {sterk['kans'] * 100:.1f}%.")
    if best:
        tekst.append(f"Beste value: {best['naam']} @ {best['odd']:.2f} ({best['value'] * 100:+.1f}%).")
    else:
        tekst.append("Geen markt met positieve value bij een kans van 40%+.")

    # samenvatting zoals FootyStats: thuisstats van de thuisploeg + uitstats van de uitploeg
    hv, av = (a["home"].get("kaart") or {}).get("venue") or {}, (a["away"].get("kaart") or {}).get("venue") or {}

    def both(k):
        x, y = hv.get(k), av.get(k)
        return None if x is None or y is None else round((x + y) / 2, 2)
    samenvatting = {k: both(k) for k in ("o15", "o25", "btts", "tot", "crd_t", "cor_t")}
    lam_h, lam_a = a["lam"]
    return {
        "id": m["id"],
        "stadion": first(m, "stadium_name"),
        "url": match_url(m),
        "samenvatting": samenvatting,
        "competitie_gem": league_avg.get(a["sid"]),
        "scoort": {"thuis": round(1 - math.exp(-lam_h), 4), "uit": round(1 - math.exp(-lam_a), 4)},
        "competitie": leagues.get(a["sid"], "Competitie"),
        "aftrap": dt.datetime.fromtimestamp(ko, tz).isoformat() if ko else None,
        "thuis": team_card(a["home"]), "uit": team_card(a["away"]),
        "verwacht": a["lam"], "h2h": h2h_info, "blessures": a["injuries"],
        "timing": {"fhg": round(tm["fhg"], 4), "shg": round(tm["shg"], 4)},
        "markten": markten, "badges": badges, "tekst": " ".join(tekst), "redenen": a["redenen"],
        "picks": picks_by_match.get(m["id"], []),
        "beste": beste,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--datum")
    args = ap.parse_args()

    cfg = json.loads((ROOT / "config.json").read_text())
    tz = ZoneInfo(cfg["timezone"])
    now = dt.datetime.now(tz)
    datum = args.datum or now.date().isoformat()

    if args.demo:
        import demo
        fs, af = demo.FakeFootyStats(datum), demo.FakeApiFootball()
    else:
        key = os.environ.get("FOOTYSTATS_KEY")
        if not key:
            sys.exit("FOOTYSTATS_KEY ontbreekt (zet hem als GitHub-secret of omgevingsvariabele).")
        fs = FootyStats(key)
        af = None
        if cfg["api_football"]["gebruiken"] and os.environ.get("APIFOOTBALL_KEY"):
            from apifootball import ApiFootball
            af = ApiFootball(os.environ["APIFOOTBALL_KEY"], log=log)

    DATA.mkdir(parents=True, exist_ok=True)
    hist_path = DATA / "history.json"
    history = json.loads(hist_path.read_text()) if hist_path.exists() else []
    if args.demo and not history:
        history = demo.fake_history(datum)

    # 1. competitiedata (vorm, stand, H2H)
    leagues = fs.league_names()
    log(f"Competities in je pakket: {len(set(leagues.values()))} ({len(leagues)} seizoenen)")
    pool, tables, names, league_avg = build_pool(fs, log)
    log(f"Competitiedata: {len(pool)} teams")

    # 2. uitslagen van eerdere picks bijwerken (eerst uit de competitiedata, anders per wedstrijd opvragen)
    uitslagen = {g["id"]: (g["hg"], g["ag"]) for games in pool.values() for g in games}
    try:
        open_voor = sum(1 for h in history if h.get("uitslag") is None)
        settle_history(history, fs, now, uitslagen=uitslagen, log=log)
        log(f"Afgerekend: {open_voor - sum(1 for h in history if h.get('uitslag') is None)} picks")
    except Exception as e:
        log("Afrekenen mislukt:", e)
    matches = fs.matches_on(datum, cfg["timezone"])
    log(f"{len(matches)} wedstrijden op {datum}")

    lastx_cache, analysed, skipped = {}, [], {}
    for m in matches:
        if (m.get("status") or "incomplete") in ("complete", "canceled", "suspended"):
            continue
        ko = fnum(first(m, "date_unix"))
        gestart = bool(ko and ko < time.time() - 600 and not args.demo)
        a, reden = analyse_match(m, fs, cfg, pool, tables, names, lastx_cache)
        if a:
            a["gestart"] = gestart  # bezig: wel tonen, niet meer als nieuwe pick kiezen
            analysed.append(a)
        else:
            skipped[reden] = skipped.get(reden, 0) + 1

    # 3. voorlopige scores, dan blessures/extra odds voor de beste kandidaten
    for a in analysed:
        score_match(a, cfg)
    if af:
        # cache per dag: latere runs gebruiken eerder opgehaalde blessures/odds en sparen zo verzoeken
        cache_path = DATA / "af_cache.json"
        cache = {}
        if cache_path.exists():
            try:
                cache = json.loads(cache_path.read_text())
            except ValueError:
                cache = {}
        if cache.get("datum") != datum:
            cache = {"datum": datum, "verbruikt": 0, "wedstrijden": {}}
        budget = cfg["api_football"].get("max_verzoeken_per_dag", 95)
        todo = [a for a in analysed if not a.get("gestart")]
        def prioriteit(a):  # kansrijk voor een veilige markt óf voor winst/BTTS-specials
            veilig = max([p["kans"] for p in a["picks"]] + [0])
            pp = a.get("p") or {}
            special = max(pp.get("btts_thuiswin", 0), pp.get("btts_uitwin", 0), pp.get("over25_btts", 0) * 0.8,
                          pp.get("1", 0) * 0.7, pp.get("2", 0) * 0.7)
            return max(veilig, special * 1.6)
        top = sorted(todo, key=prioriteit, reverse=True)
        for a in top[: cfg["api_football"]["max_wedstrijden"]]:
            key = str(a["m"]["id"])
            hit = cache["wedstrijden"].get(key)
            try:
                if hit is None:
                    if cache["verbruikt"] + af.requests + 4 > budget:
                        log("  API-Football: dagbudget bereikt, rest zonder blessuredata")
                        break
                    fx = af.find_fixture(datum, cfg["timezone"], a["home"]["naam"], a["away"]["naam"], first(a["m"], "date_unix"))
                    if not fx:
                        cache["wedstrijden"][key] = {"gevonden": False}
                        continue
                    fid = fx["fixture"]["id"]
                    hit = {"gevonden": True, "fid": fid,
                           "injuries": af.injuries(fid, fx["teams"]["home"]["id"], fx["teams"]["away"]["id"]),
                           "odds": af.odds(fid, cfg["api_football"]["bookmaker_id"])}
                    cache["wedstrijden"][key] = hit
                if not hit.get("gevonden"):
                    continue
                a["injuries"] = hit["injuries"]
                a["odds"].update({k: v for k, v in hit["odds"].items() if k not in a["odds"]})
                score_match(a, cfg)
            except RuntimeError as e:
                log("  API-Football:", e)
                if any(w in str(e).lower() for w in ("plan", "access", "limit", "season")):
                    log("  -> API-Football-abonnement/limiet dekt dit niet; verder zonder blessuredata.")
                    break
        cache["verbruikt"] += af.requests
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")))
        log(f"API-Football: {af.requests} verzoeken deze run, {cache['verbruikt']} vandaag")

    analysed = [a for a in analysed if a.get("p")]

    # 4. kandidaten en selectie
    candidates = []
    UPGRADE = {"over15": ["over25", "over25_btts"], "over25": ["over25_btts", "btts_fav"], "btts": ["over25_btts", "btts_fav"],
               "1": ["btts_thuiswin"], "2": ["btts_uitwin"], "1X": ["1"], "X2": ["2"],
               "thuis_over15": ["thuis_over25"], "uit_over15": ["uit_over25"]}

    def upgrade(a, k):
        """Tot 2 verwante markten met een hogere odd (bijv. BTTS → over 2.5 + BTTS of favoriet wint + BTTS)."""
        pp = a.get("p") or {}
        out = []
        for u in UPGRADE.get(k, []):
            if u == "btts_fav":
                u = "btts_thuiswin" if pp.get("1", 0) >= pp.get("2", 0) else "btts_uitwin"
            kans = pp.get(u)
            if kans and kans >= 0.28:
                odd = a["odds"].get(u)
                out.append({"markt": u, "naam": naam(u, a), "kans": round(kans, 4), "fair": round(1 / kans, 2),
                            "odd": round(odd, 2) if odd else None, "value": round(kans * odd - 1, 4) if odd else None})
        return out[:2] or None

    for a in analysed:
        if a.get("gestart"):
            continue
        m = a["m"]
        ko = fnum(first(m, "date_unix"))
        for p in a["picks"]:
            candidates.append(dict(
                p, match_id=m["id"], thuis=a["home"]["naam"], uit=a["away"]["naam"],
                competitie=leagues.get(a["sid"], "Competitie"),
                aftrap=dt.datetime.fromtimestamp(ko, tz).isoformat() if ko else None,
                verwacht=a["lam"], h2h_aantal=len(a["h2h"]), blessures=a["injuries"], url=match_url(m),
                upgrade=upgrade(a, p["markt"]),
                vorm=[(a["home"].get("kaart") or {}).get("vorm", [])[-5:], (a["away"].get("kaart") or {}).get("vorm", [])[-5:]],
            ))
    # picks van een eerdere run vandaag waarvan de wedstrijd al begonnen is, blijven staan
    locked = {}
    prev_path = DATA / "predictions.json"
    if prev_path.exists():
        try:
            prev = json.loads(prev_path.read_text())
            if prev.get("datum") == datum:
                now_iso = now.isoformat()
                for lnaam, L in (prev.get("lijsten") or {}).items():
                    locked[lnaam] = [p for p in L.get("picks", []) if p.get("aftrap") and p["aftrap"] <= now_iso]
        except (ValueError, OSError):
            pass
    lijsten = select(candidates, cfg, locked)
    prev_combis = None
    if prev_path.exists():
        try:
            prev = json.loads(prev_path.read_text())
            prev_combis = prev.get("combis") if prev.get("datum") == datum else None
        except (ValueError, OSError):
            pass
    losse = {p["match_id"] for L in lijsten.values() for p in L["picks"]}
    combis = make_combis(candidates, cfg, datum, prev_combis, now.isoformat(), bezet=losse)
    picks_by_match = {}
    for lnaam, L in lijsten.items():
        for p in L["picks"]:
            picks_by_match.setdefault(p["match_id"], []).append({"lijst": lnaam, "markt": p["markt"]})

    wedstrijden = sorted((match_card(a, tz, leagues, picks_by_match, league_avg, set(cfg["markten"])) for a in analysed),
                         key=lambda w: (w["aftrap"] or "", w["competitie"]))

    result = {
        "datum": datum,
        "gegenereerd": now.isoformat(timespec="minutes"),
        "demo": bool(args.demo),
        "instellingen": {k: {"min_kans": L.get("min_kans"), "min_odd": L["min_odd"], "titel": L["titel"]} for k, L in cfg["lijsten"].items()},
        "statistiek": {"wedstrijden": len(matches), "geanalyseerd": len(analysed), "overgeslagen": skipped,
                       "blessuredata": af is not None},
        "lijsten": lijsten,
        "combis": combis,
        # lichte lijst voor het overzicht; het volledige profiel staat per wedstrijd in data/w/<id>.json
        "wedstrijden": [{k: w[k] for k in ("id", "competitie", "aftrap", "verwacht", "badges", "timing", "picks", "beste", "url")}
                        | {"thuis": {"naam": w["thuis"]["naam"]}, "uit": {"naam": w["uit"]["naam"]},
                           "markten": [m for m in w["markten"] if m["key"] in ("over25", "btts")]}
                        for w in wedstrijden],
    }
    (DATA / "predictions.json").write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    wdir = DATA / "w"
    wdir.mkdir(exist_ok=True)
    for f in wdir.glob("*.json"):
        f.unlink()
    for w in wedstrijden:
        (wdir / f"{w['id']}.json").write_text(json.dumps(w, ensure_ascii=False, separators=(",", ":")))
    # archief: profielen van wedstrijden met een pick blijven bewaard voor de analyse achteraf
    met_pick = {p["match_id"] for L in lijsten.values() for p in L["picks"]}
    met_pick |= {b["match_id"] for c in combis.values() for b in c["benen"]}
    adir = DATA / "archief" / datum
    for w in wedstrijden:
        if w["id"] in met_pick and not any(p.get("gestart") for L in lijsten.values() for p in L["picks"] if p["match_id"] == w["id"]):
            adir.mkdir(parents=True, exist_ok=True)
            (adir / f"{w['id']}.json").write_text(json.dumps(w, ensure_ascii=False, separators=(",", ":")))

    # alle markten van alle wedstrijden bewaren (kans + odd vóór de aftrap) voor de kansenscan in de analyse
    try:
        bewaar_markten(datum, wedstrijden, {a["m"]["id"] for a in analysed if a.get("gestart")}, uitslagen)
    except Exception as e:
        log("Markten bewaren mislukt:", e)

    # 5. geschiedenis
    now_iso = now.isoformat()
    history = [h for h in history if h.get("datum") != datum or (h.get("aftrap") and h["aftrap"] <= now_iso)]
    al = {(h["match_id"], h["lijst"]) for h in history if h.get("datum") == datum}
    for lnaam, L in lijsten.items():
        for p in L["picks"]:
            if (p["match_id"], lnaam) in al:
                continue
            history.append({k: p.get(k) for k in ("match_id", "thuis", "uit", "competitie", "aftrap", "markt",
                                                  "markt_naam", "odd", "kans", "value", "patroon", "label")} | {"datum": datum, "lijst": lnaam, "uitslag": None})
    for cnaam, cb in combis.items():
        if (cb["id"], cnaam) in al:
            continue
        history.append({"match_id": cb["id"], "combi": True, "lijst": cnaam, "datum": datum, "uitslag": None,
                        "aftrap": min(b["aftrap"] for b in cb["benen"] if b.get("aftrap")) if cb["benen"] else None,
                        "thuis": cb["titel"], "uit": "", "markt": "combi",
                        "markt_naam": " + ".join(f"{b['thuis']}–{b['uit']}: {b['markt_naam']}" for b in cb["benen"]),
                        "odd": cb["odd"], "kans": cb["kans"], "value": cb["value"],
                        "benen": [dict(b, uitslag=None) for b in cb["benen"]]})
    history = history[-3000:]
    hist_path.write_text(json.dumps(history, ensure_ascii=False, separators=(",", ":")))
    if ODDS_VELDEN:
        log("FootyStats odds-velden (aantal wedstrijden):",
            ", ".join(f"{k} {n}" for k, n in sorted(ODDS_VELDEN.items(), key=lambda kv: -kv[1])))
    log("Klaar:", {k: len(v["picks"]) for k, v in lijsten.items()}, {k: (v["odd"], v["kans"]) for k, v in combis.items()},
        f"{len(wedstrijden)} wedstrijdprofielen")
    # runverslag (zonder API-sleutels) zodat problemen achteraf te zien zijn
    (DATA / "runlog.json").write_text(json.dumps({"tijd": now.isoformat(timespec="minutes"), "datum": datum, "log": LOG,
                                                 "footystats": getattr(FootyStats, "calls", [])[:400]},
                                                ensure_ascii=False, indent=1))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        LOG.append("FOUT: " + traceback.format_exc())
        print(LOG[-1], flush=True)
        try:
            DATA.mkdir(parents=True, exist_ok=True)
            import datetime as _dt
            (DATA / "runlog.json").write_text(json.dumps({"fout": True, "tijd": _dt.datetime.now().isoformat(timespec="minutes"),
                                                         "sleutel_lengte": len(os.environ.get("FOOTYSTATS_KEY", "")), "log": LOG,
                                                         "footystats": getattr(FootyStats, "calls", [])[-50:]},
                                                        ensure_ascii=False, indent=1))
        finally:
            sys.exit(1)
