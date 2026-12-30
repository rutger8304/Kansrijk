"""Teamprofielen uit alle competitiewedstrijden (huidig + vorig seizoen).

Hieruit komen: vorm en laatste uitslagen, L10 overall/thuis/uit, percentages zoals op FootyStats
(overs, BTTS, clean sheets, niet gescoord, overs per helft, gescoord/tegen-lijnen), corners en kaarten,
stand, competitiegemiddelden, trends, onderlinge duels en de verdeling van goals per helft.
"""
from collections import defaultdict

from footystats import first, fnum


def _cards(r, side):
    n = fnum(first(r, f"team_{side}_cards_num"))
    if n is not None:
        return n
    y, rd = fnum(first(r, f"team_{side}_yellow_cards")), fnum(first(r, f"team_{side}_red_cards"))
    return None if y is None else y + (rd or 0)


def build_pool(fs, log=print):
    """Geeft (wedstrijden per team, stand per seizoen-id, teamnamen, competitiegemiddelden)."""
    per_team = defaultdict(list)
    tables, names, league_avg = {}, {}, {}
    for lg in fs.league_seasons():
        for i, sid in enumerate(lg["seasons"][:2]):
            try:
                rows = fs.league_matches(sid)
            except RuntimeError as e:
                log("  league-matches mislukt", sid, e)
                continue
            done, missing_names = [], False
            for r in rows:
                for k_id, k_name in (("homeID", "home_name"), ("awayID", "away_name")):
                    n = first(r, k_name)
                    if n:
                        names[r.get(k_id)] = n
                    elif r.get(k_id) not in names:
                        missing_names = True
                if r.get("status") != "complete":
                    continue
                hg, ag = fnum(r.get("homeGoalCount")), fnum(r.get("awayGoalCount"))
                if hg is None or ag is None:
                    continue
                g = {
                    "id": r.get("id"), "t": int(fnum(first(r, "date_unix"), 0) or 0), "sid": sid,
                    "h": r.get("homeID"), "a": r.get("awayID"), "hg": int(hg), "ag": int(ag),
                    "hth": fnum(first(r, "ht_goals_team_a")), "hta": fnum(first(r, "ht_goals_team_b")),
                    "ch": fnum(first(r, "team_a_corners")), "ca": fnum(first(r, "team_b_corners")),
                    "kh": _cards(r, "a"), "ka": _cards(r, "b"),
                }
                done.append(g)
                per_team[g["h"]].append(g)
                per_team[g["a"]].append(g)
            if missing_names and i == 0:
                try:
                    names.update({k: v for k, v in fs.team_names(sid).items() if k not in names})
                except RuntimeError as e:
                    log("  league-teams mislukt", sid, e)
            if i == 0:
                tables[sid] = standings(done)
                league_avg[sid] = league_averages(done)
    for v in per_team.values():
        v.sort(key=lambda g: g["t"], reverse=True)
    return per_team, tables, names, league_avg


def standings(games):
    t = defaultdict(lambda: {"p": 0, "gd": 0, "gp": 0})
    for g in games:
        for tid, f, a in ((g["h"], g["hg"], g["ag"]), (g["a"], g["ag"], g["hg"])):
            r = t[tid]
            r["gp"] += 1
            r["gd"] += f - a
            r["p"] += 3 if f > a else 1 if f == a else 0
    order = sorted(t.items(), key=lambda kv: (kv[1]["p"], kv[1]["gd"]), reverse=True)
    return {tid: dict(r, pos=i + 1, n=len(order)) for i, (tid, r) in enumerate(order)}


def _pct(x, n):
    return round(100 * x / n) if n else None


def _avg(vals):
    v = [x for x in vals if x is not None]
    return round(sum(v) / len(v), 2) if len(v) >= 3 else None


def league_averages(games):
    if not games:
        return None
    n = len(games)
    corners = [g["ch"] + g["ca"] for g in games if g["ch"] is not None and g["ca"] is not None]
    cards = [g["kh"] + g["ka"] for g in games if g["kh"] is not None and g["ka"] is not None]
    return {
        "n": n,
        "o15": _pct(sum(g["hg"] + g["ag"] > 1 for g in games), n),
        "o25": _pct(sum(g["hg"] + g["ag"] > 2 for g in games), n),
        "btts": _pct(sum(g["hg"] > 0 and g["ag"] > 0 for g in games), n),
        "goals": round(sum(g["hg"] + g["ag"] for g in games) / n, 2),
        "corners": _avg(corners), "kaarten": _avg(cards),
        "thuiswinst": _pct(sum(g["hg"] > g["ag"] for g in games), n),
    }


def summary(games, tid, names=None):
    """Statistieken over een reeks wedstrijden vanuit het perspectief van team tid."""
    if not games:
        return None
    n = len(games)
    w = d = l = gs = gc = 0
    c = defaultdict(int)
    fh_n = 0
    cor_f, cor_a, crd_f, crd_a = [], [], [], []
    seq, lijst = [], []
    for g in games:
        home = g["h"] == tid
        f, a = (g["hg"], g["ag"]) if home else (g["ag"], g["hg"])
        tot = f + a
        gs += f
        gc += a
        r = "W" if f > a else "G" if f == a else "V"
        seq.append(r)
        w += r == "W"
        d += r == "G"
        l += r == "V"
        for k, lim in (("05", 0), ("15", 1), ("25", 2), ("35", 3)):
            c["o" + k] += tot > lim
            c["s" + k] += f > lim     # team zelf scoorde meer dan
            c["c" + k] += a > lim     # team kreeg meer dan
        c["btts"] += f > 0 and a > 0
        c["wbtts"] += f > a and a > 0          # gewonnen én beide teams scoorden
        c["lbtts"] += a > f and f > 0          # verloren én beide teams scoorden
        c["o25btts"] += f > 0 and a > 0 and tot > 2
        c["cs"] += a == 0
        c["fts"] += f == 0
        if g["hth"] is not None and g["hta"] is not None:
            fh_n += 1
            h1 = g["hth"] + g["hta"]
            h2 = tot - h1
            for k, lim in (("05", 0), ("15", 1), ("25", 2)):
                c["h1_" + k] += h1 > lim
                c["h2_" + k] += h2 > lim
            hf = g["hth"] if home else g["hta"]
            ha = g["hta"] if home else g["hth"]
            c["btts_h1"] += hf > 0 and ha > 0
            c["btts_h2"] += (f - hf) > 0 and (a - ha) > 0
        ch, ca = (g["ch"], g["ca"]) if home else (g["ca"], g["ch"])
        if ch is not None and ca is not None:
            cor_f.append(ch)
            cor_a.append(ca)
            c["cor_n"] += 1
            for k, lim in (("85", 8.5), ("95", 9.5), ("105", 10.5)):
                c["cor" + k] += ch + ca > lim
        kh, ka = (g["kh"], g["ka"]) if home else (g["ka"], g["kh"])
        if kh is not None and ka is not None:
            crd_f.append(kh)
            crd_a.append(ka)
            c["crd_n"] += 1
            for k, lim in (("35", 3.5), ("45", 4.5)):
                c["crd" + k] += kh + ka > lim
        opp = g["a"] if home else g["h"]
        lijst.append({"t": g["t"], "thuis": home, "tegen": (names or {}).get(opp, "Tegenstander"),
                      "score": f"{g['hg']}-{g['ag']}", "r": r})
    out = {
        "n": n, "w": w, "d": d, "l": l,
        "gs": round(gs / n, 2), "gc": round(gc / n, 2), "tot": round((gs + gc) / n, 2),
        "ppg": round((3 * w + d) / n, 2), "win": _pct(w, n),
        "btts": _pct(c["btts"], n), "cs": _pct(c["cs"], n), "fts": _pct(c["fts"], n),
        "wbtts": _pct(c["wbtts"], n), "lbtts": _pct(c["lbtts"], n), "o25btts": _pct(c["o25btts"], n),
        "verlies": _pct(l, n),
        "reeks": seq[::-1],      # oud -> nieuw
        "laatste": lijst[:10],   # nieuw -> oud
    }
    for k in ("05", "15", "25", "35"):
        out["o" + k], out["s" + k], out["c" + k] = _pct(c["o" + k], n), _pct(c["s" + k], n), _pct(c["c" + k], n)
    if fh_n >= 5:
        for k in ("05", "15", "25"):
            out["h1_" + k], out["h2_" + k] = _pct(c["h1_" + k], fh_n), _pct(c["h2_" + k], fh_n)
        out["fhg"] = out["h1_05"]
        out["btts_h1"], out["btts_h2"] = _pct(c["btts_h1"], fh_n), _pct(c["btts_h2"], fh_n)
    if c["cor_n"] >= 5:
        out["cor_f"], out["cor_a"] = _avg(cor_f), _avg(cor_a)
        out["cor_t"] = round(out["cor_f"] + out["cor_a"], 2)
        for k in ("85", "95", "105"):
            out["cor" + k] = _pct(c["cor" + k], c["cor_n"])
    if c["crd_n"] >= 5:
        out["crd_f"], out["crd_a"] = _avg(crd_f), _avg(crd_a)
        out["crd_t"] = round(out["crd_f"] + out["crd_a"], 2)
        for k in ("35", "45"):
            out["crd" + k] = _pct(c["crd" + k], c["crd_n"])
    return out


def _streak(games, tid, cond):
    n = 0
    for g in games:
        home = g["h"] == tid
        f, a = (g["hg"], g["ag"]) if home else (g["ag"], g["hg"])
        if not cond(f, a):
            break
        n += 1
    return n


def trends(tid, naam, games, side):
    """Korte zinnen zoals 'Team Trends' op FootyStats. Geeft [(toon, tekst)], toon = op/neer/neutraal."""
    out = []
    venue = [g for g in games if (g["h"] == tid) == (side == "home")]
    plek = "thuis" if side == "home" else "uit"
    l5 = games[:5]
    if len(l5) == 5:
        s = summary(l5, tid)
        pts = 3 * s["w"] + s["d"]
        goals = round(s["gs"] * 5)
        btts = round(s["btts"] * 5 / 100)
        out.append(("neutraal", f"{naam} pakte {pts} punten uit de laatste 5 wedstrijden ({pts / 5:.1f} per wedstrijd). "
                                f"Scoorde {goals} keer, BTTS viel in {btts} van die 5."))
    rules = [
        (venue, lambda f, a: f >= a, 3, "op", f"{naam} is {plek} al {{n}} wedstrijden ongeslagen."),
        (venue, lambda f, a: f <= a, 3, "neer", f"{naam} wint {plek} al {{n}} wedstrijden niet."),
        (venue, lambda f, a: f > 0, 4, "op", f"{naam} scoorde in de laatste {{n}} {plek}wedstrijden."),
        (venue, lambda f, a: f == 0, 2, "neer", f"{naam} scoorde de laatste {{n}} {plek}wedstrijden niet."),
        (venue, lambda f, a: a == 0, 2, "op", f"{naam} hield {plek} {{n}} keer op rij de nul."),
        (venue, lambda f, a: a > 0, 5, "neer", f"{naam} kreeg in de laatste {{n}} {plek}wedstrijden telkens een tegengoal."),
        (games, lambda f, a: f >= a, 4, "op", f"{naam} is al {{n}} wedstrijden ongeslagen."),
        (games, lambda f, a: f < a, 3, "neer", f"{naam} verloor de laatste {{n}} wedstrijden."),
        (games, lambda f, a: f > a, 3, "op", f"{naam} won de laatste {{n}} wedstrijden."),
        (games, lambda f, a: f + a >= 2, 4, "op", f"In de laatste {{n}} wedstrijden van {naam} vielen telkens 2 of meer goals."),
        (games, lambda f, a: f + a <= 2, 4, "neer", f"De laatste {{n}} wedstrijden van {naam} eindigden met hooguit 2 goals."),
        (games, lambda f, a: f > 0 and a > 0, 3, "op", f"BTTS in de laatste {{n}} wedstrijden van {naam}."),
    ]
    unbeaten_venue = _streak(venue, tid, lambda f, a: f >= a) >= 3
    for i, (gl, cond, minimum, toon, txt) in enumerate(rules):
        if i == 1 and unbeaten_venue:
            continue  # 'ongeslagen' en 'wint niet' tegelijk is verwarrend (reeks gelijke spelen)
        n = _streak(gl, tid, cond)
        if n >= minimum:
            out.append((toon, txt.format(n=n)))
    return out[:6]


def team_profile_from_pool(tid, games, side, table_row, current_sid, names=None):
    """side = 'home' of 'away' (de kant in de wedstrijd van vandaag)."""
    if not games:
        return None
    last10 = games[:10]
    home10 = [g for g in games if g["h"] == tid][:10]
    away10 = [g for g in games if g["a"] == tid][:10]
    venue = home10 if side == "home" else away10
    season = [g for g in games if g["sid"] == current_sid]
    o = summary(last10, tid, names)
    th, ut = summary(home10, tid, names), summary(away10, tid, names)
    v = th if side == "home" else ut
    s = summary(season, tid)
    if s:
        s.pop("laatste", None)
    last5 = summary(games[:5], tid)

    ht = tot = 0
    for g in last10:
        if g["hth"] is None or g["hta"] is None:
            continue
        ht += g["hth"] + g["hta"]
        tot += g["hg"] + g["ag"]

    vk = "home" if side == "home" else "away"
    return {
        "id": tid,
        "gespeeld": o["n"],
        "scored": {"overall": o["gs"], vk: v["gs"] if v else None},
        "conceded": {"overall": o["gc"], vk: v["gc"] if v else None},
        "ppg10": o["ppg"], "ppg5": last5["ppg"] if last5 else None,
        "l5": {k: last5.get(k) for k in ("n", "gs", "gc", "o05", "o15", "o25", "o35", "btts", "s15", "c15", "ppg")} if last5 else None,
        "ht_share": (ht / tot) if tot >= 8 else None,
        "kaart": {
            "positie": table_row.get("pos") if table_row else None,
            "van": table_row.get("n") if table_row else None,
            "punten": table_row.get("p") if table_row else None,
            "doelsaldo": table_row.get("gd") if table_row else None,
            "vorm": o["reeks"],
            "l10": o, "venue": v, "thuis": th, "uit": ut, "seizoen": s,
            "trends": trends(tid, (names or {}).get(tid, "Dit team"), games, side),
        },
    }


def h2h_from_pool(per_team, hid, aid):
    """[(goals thuisploeg-van-nu, goals uitploeg-van-nu, datum, speelde thuisploeg-van-nu thuis)]"""
    games = [g for g in per_team.get(hid, []) if {g["h"], g["a"]} == {hid, aid}]
    return [(g["hg"], g["ag"], g["t"], True) if g["h"] == hid else (g["ag"], g["hg"], g["t"], False) for g in games[:10]]
