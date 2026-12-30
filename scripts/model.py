"""Voorspellingsmodel: verwachte doelpunten per team -> Poisson-kansen voor alle markten.

Stappen per wedstrijd
1. Basis: aanval thuisploeg x verdediging uitploeg (laatste 10 wedstrijden), en andersom.
2. xG uit de laatste 10 wordt erdoorheen gemengd (minder ruis dan echte goals).
3. Thuisvoordeel.
4. Vorm: de goals voor/tegen in de laatste 5 wedstrijden tellen extra mee naast de laatste 10
   (en optioneel punten per wedstrijd laatste 5 vs laatste 10).
5. H2H: alleen onderlinge duels van het afgelopen jaar (filter in run_daily); vanaf min_h2h duels telt het
   onderlinge doelpuntengemiddelde mee, zwaarder naarmate er meer recente duels zijn (vol gewicht bij gewenst_h2h).
6. Blessures/schorsingen verlagen de verwachte doelpunten van het betreffende team.
7. Poisson-verdeling van uitslagen -> kans per markt.
8. Kans wordt deels gemengd met de marktkans (zonder bookmakermarge) voor betere kalibratie.
"""
import math

MARKT_NAMEN = {
    "1": "Thuiswinst", "X": "Gelijkspel", "2": "Uitwinst",
    "1X": "Dubbele kans 1X", "X2": "Dubbele kans X2", "12": "Dubbele kans 12",
    "over05": "Over 0.5", "over15": "Over 1.5", "over25": "Over 2.5 goals", "over35": "Over 3.5",
    "under05": "Under 0.5", "under15": "Under 1.5", "under25": "Under 2.5", "under35": "Under 3.5",
    "btts": "Beide teams scoren", "btts_nee": "BTTS nee",
    "over25_btts": "Over 2.5 + BTTS",
    "thuis_over15": "{thuis} over 1.5 goals", "thuis_over25": "{thuis} over 2.5 goals",
    "uit_over15": "{uit} over 1.5 goals", "uit_over25": "{uit} over 2.5 goals",
    "btts_thuiswin": "BTTS + {thuis} wint", "btts_uitwin": "BTTS + {uit} wint",
}

# volgorde van de markttabel in de app
TABEL = ["1", "X", "2", "1X", "X2", "over05", "over15", "over25", "over35", "under15", "under25", "under35",
         "btts", "btts_nee", "over25_btts", "thuis_over15", "thuis_over25", "uit_over15", "uit_over25",
         "btts_thuiswin", "btts_uitwin"]


def _avg(*vals):
    v = [x for x in vals if x is not None]
    return sum(v) / len(v) if v else None


def _clip(x, lo, hi):
    return max(lo, min(hi, x))


def expected_goals(home, away, h2h, injuries, cfg):
    """Geeft (lambda_thuis, lambda_uit, redenen)."""
    m = cfg["model"]
    redenen = []

    # 1. aanval x verdediging, laatste 10
    att_h = _avg(home["scored"].get("home"), home["scored"].get("overall"), home["scored"].get("overall"))
    def_a = _avg(away["conceded"].get("away"), away["conceded"].get("overall"), away["conceded"].get("overall"))
    att_a = _avg(away["scored"].get("away"), away["scored"].get("overall"), away["scored"].get("overall"))
    def_h = _avg(home["conceded"].get("home"), home["conceded"].get("overall"), home["conceded"].get("overall"))
    if None in (att_h, def_a, att_a, def_h):
        return None

    # 1b. vorm in goals: de laatste 5 wedstrijden tellen extra mee
    w5 = m.get("gewicht_laatste5", 0)
    if w5:
        l5h, l5a = home.get("l5") or {}, away.get("l5") or {}
        if l5h.get("gs") is not None and l5h.get("gc") is not None:
            att_h = (1 - w5) * att_h + w5 * l5h["gs"]
            def_h = (1 - w5) * def_h + w5 * l5h["gc"]
        if l5a.get("gs") is not None and l5a.get("gc") is not None:
            att_a = (1 - w5) * att_a + w5 * l5a["gs"]
            def_a = (1 - w5) * def_a + w5 * l5a["gc"]
        for team, l5 in ((home, l5h), (away, l5a)):
            l10 = team["scored"].get("overall")
            if l5.get("gs") is not None and l10 is not None and abs(l5["gs"] - l10) >= 0.5:
                redenen.append(f"{team['naam']} scoorde de laatste 5 wedstrijden {l5['gs']:.1f} per wedstrijd "
                               f"(laatste 10: {l10:.1f})")
    lam_h = (att_h + def_a) / 2
    lam_a = (att_a + def_h) / 2

    # 2. xG
    w = m["gewicht_xg"]
    xg_h = _avg(home.get("xg_for"), away.get("xg_against"))
    xg_a = _avg(away.get("xg_for"), home.get("xg_against"))
    if xg_h and xg_a and home.get("xg_for") and away.get("xg_for"):
        lam_h = (1 - w) * lam_h + w * xg_h
        lam_a = (1 - w) * lam_a + w * xg_a

    # 3. thuisvoordeel (alleen het deel dat niet al in de thuis/uit-splitsing zit)
    lam_h *= 1 + m["thuisvoordeel"] / 2
    lam_a *= 1 - m["thuisvoordeel"] / 2

    # 4. vorm
    for team, key, label in ((home, "h", home["naam"]), (away, "a", away["naam"])):
        if team.get("ppg5") is not None and team.get("ppg10") is not None:
            diff = team["ppg5"] - team["ppg10"]
            f = _clip(1 + m["gewicht_vorm"] * diff, 0.93, 1.07)
            if key == "h":
                lam_h *= f
            else:
                lam_a *= f
            if abs(diff) >= 0.4:
                redenen.append(f"{label} in {'stijgende' if diff > 0 else 'dalende'} vorm "
                               f"({team['ppg5']:.1f} ptn/wedstrijd laatste 5 vs {team['ppg10']:.1f} laatste 10)")

    # 5. H2H
    gewenst = cfg["eisen"]["gewenst_h2h"]
    if h2h and len(h2h) >= cfg["eisen"].get("min_h2h", gewenst):
        hh = sum(g[0] for g in h2h) / len(h2h)
        ha = sum(g[1] for g in h2h) / len(h2h)
        wh = m["gewicht_h2h"] * min(len(h2h), gewenst) / gewenst
        lam_h = (1 - wh) * lam_h + wh * hh
        lam_a = (1 - wh) * lam_a + wh * ha
        wins = sum(1 for g in h2h if g[0] > g[1])
        losses = sum(1 for g in h2h if g[0] < g[1])
        btts = sum(1 for g in h2h if g[0] > 0 and g[1] > 0)
        o25 = sum(1 for g in h2h if g[0] + g[1] > 2)
        redenen.append(f"H2H afgelopen jaar, {len(h2h)} duels: {wins}W {len(h2h) - wins - losses}G {losses}V voor {home['naam']}, "
                       f"BTTS {btts}x, over 2.5 {o25}x")

    # 6. blessures
    if injuries:
        for side, label in (("thuis", home["naam"]), ("uit", away["naam"])):
            n = len(injuries.get(side) or [])
            if n:
                f = 1 - min(n * m["blessure_per_speler"], m["blessure_max"])
                if side == "thuis":
                    lam_h *= f
                else:
                    lam_a *= f
                redenen.append(f"{label} mist {n} speler(s): " + ", ".join(injuries[side][:3]) + ("…" if n > 3 else ""))

    redenen.insert(0, f"Verwacht: {home['naam']} {lam_h:.2f} - {lam_a:.2f} {away['naam']} "
                      f"(laatste 10: {att_h:.1f}/{def_h:.1f} vs {att_a:.1f}/{def_a:.1f} gescoord/tegen)")
    return _clip(lam_h, 0.15, 4.5), _clip(lam_a, 0.15, 4.5), redenen


def _pois(k, lam):
    return math.exp(-lam) * lam ** k / math.factorial(k)


def market_probs(lam_h, lam_a, max_goals=10):
    ph = [_pois(i, lam_h) for i in range(max_goals + 1)]
    pa = [_pois(j, lam_a) for j in range(max_goals + 1)]
    p = {k: 0.0 for k in MARKT_NAMEN}
    for i, a in enumerate(ph):
        for j, b in enumerate(pa):
            q = a * b
            t = i + j
            btts = i > 0 and j > 0
            if i > j: p["1"] += q
            elif i == j: p["X"] += q
            else: p["2"] += q
            for n, lim in (("05", 0), ("15", 1), ("25", 2), ("35", 3)):
                if t > lim: p["over" + n] += q
            if btts: p["btts"] += q
            if btts and t > 2: p["over25_btts"] += q
            if i > 1: p["thuis_over15"] += q
            if i > 2: p["thuis_over25"] += q
            if j > 1: p["uit_over15"] += q
            if j > 2: p["uit_over25"] += q
            if btts and i > j: p["btts_thuiswin"] += q
            if btts and j > i: p["btts_uitwin"] += q
    total = sum(ph) * sum(pa)
    p = {k: v / total for k, v in p.items()}
    for n in ("05", "15", "25", "35"):
        p["under" + n] = 1 - p["over" + n]
    p["btts_nee"] = 1 - p["btts"]
    p["1X"], p["X2"], p["12"] = p["1"] + p["X"], p["X"] + p["2"], p["1"] + p["2"]
    return p


def goal_timing(lam_h, lam_a, share_h=None, share_a=None):
    """Kans op een goal in de 1e en 2e helft. share = deel van de goals dat voor rust valt."""
    shares = [x for x in (share_h, share_a) if x]
    share = 0.5 * 0.44 + 0.5 * (sum(shares) / len(shares)) if shares else 0.44  # krimp naar het gemiddelde
    share = _clip(share, 0.35, 0.52)
    tot = lam_h + lam_a
    return {"fhg": 1 - math.exp(-tot * share), "shg": 1 - math.exp(-tot * (1 - share)), "share": share}


def market_implied(odds):
    """Marktkansen zonder bookmakermarge."""
    out = {}
    if all(odds.get(k) for k in ("1", "X", "2")):
        inv = {k: 1 / odds[k] for k in ("1", "X", "2")}
        s = sum(inv.values())
        out.update({k: v / s for k, v in inv.items()})
    pairs = [("over" + n, "under" + n) for n in ("05", "15", "25", "35")] + [("btts", "btts_nee")]
    for a, b in pairs:
        if odds.get(a) and odds.get(b):
            s = 1 / odds[a] + 1 / odds[b]
            out[a], out[b] = (1 / odds[a]) / s, (1 / odds[b]) / s
    for k, v in odds.items():
        if k not in out and k in MARKT_NAMEN:
            out[k] = min(0.97, (1 / v) / 1.05)
    return out


UITSLAG = {"1", "X", "2", "1X", "X2", "12"}


def stat_probs(hv, av, h2h=None, min_h2h=5, potentials=None, gewenst_h2h=5, l5=None, w5=0.0):
    """Kansen uit de echte frequenties: thuisploeg in thuiswedstrijden, uitploeg in uitwedstrijden (laatste 10),
    aangevuld met de laatste 5 wedstrijden van beide ploegen (gewicht w5) en met de onderlinge duels als dat er
    minstens min_h2h zijn (bij gewenst_h2h duels of meer voor een derde, bij minder naar verhouding minder)."""
    if not hv or not av:
        return {}

    def avg(a, b):
        return None if a is None or b is None else (a + b) / 200

    hh, wh = None, 0.0
    if h2h and len(h2h) >= min_h2h:
        wh = min(len(h2h), gewenst_h2h) / gewenst_h2h / 3
        n = len(h2h)
        hh = {"o" + k: sum(g[0] + g[1] > lim for g in h2h) / n for k, lim in (("05", 0), ("15", 1), ("25", 2), ("35", 3))}
        hh["btts"] = sum(g[0] > 0 and g[1] > 0 for g in h2h) / n

    h5, a5 = l5 or (None, None)

    def mix(v, key):
        if v is None:
            return v
        if w5 and h5 and a5 and h5.get(key) is not None and a5.get(key) is not None:
            v = (1 - w5) * v + w5 * (h5[key] + a5[key]) / 200
        if hh is None:
            return v
        return (1 - wh) * v + wh * hh[key]

    out = {}
    for n in ("05", "15", "25", "35"):
        v = mix(avg(hv.get("o" + n), av.get("o" + n)), "o" + n)
        if v is not None:
            out["over" + n], out["under" + n] = v, 1 - v
    v = mix(avg(hv.get("btts"), av.get("btts")), "btts")
    if v is not None:
        out["btts"], out["btts_nee"] = v, 1 - v
    # combimarkten: hoe vaak won het team mét BTTS, en hoe vaak verloor de tegenstander mét BTTS
    v = avg(hv.get("wbtts"), av.get("lbtts"))
    if v is not None:
        out["btts_thuiswin"] = v
    v = avg(av.get("wbtts"), hv.get("lbtts"))
    if v is not None:
        out["btts_uitwin"] = v
    v = avg(hv.get("o25btts"), av.get("o25btts"))
    if v is not None:
        out["over25_btts"] = v
    # FootyStats' eigen kanspercentages ("potentials") tellen voor een derde mee waar ze er zijn
    for key, pk in (("btts", "btts"), ("over15", "o15"), ("over25", "o25"), ("over35", "o35")):
        pv = (potentials or {}).get(pk)
        if pv is not None and key in out:
            out[key] = (2 * out[key] + pv) / 3
            other = {"btts": "btts_nee", "over15": "under15", "over25": "under25", "over35": "under35"}[key]
            out[other] = 1 - out[key]
    # teamgoals: wat het team zelf maakt en wat de tegenstander weggeeft
    for team, opp, side in ((hv, av, "thuis"), (av, hv, "uit")):
        for n in ("15", "25"):
            v = avg(team.get("s" + n), opp.get("c" + n))
            if v is not None:
                out[f"{side}_over{n}"] = v
    return out


def patronen(home, away, h2h, cfg=None):
    """Kanshebbers: markten waar de laatste 5, de thuis/uit-reeks (laatste 10) en de recente H2H allemaal dezelfde
    kant op wijzen. Geeft {markt: reden}. Werkt met percentages (0-100) uit de teamprofielen."""
    pc = (cfg or {}).get("patronen") or {}
    l5_min, venue_min, h2h_min = pc.get("laatste5", 80), pc.get("reeks", 60), pc.get("h2h", 50)
    th, ut = home.get("l5") or {}, away.get("l5") or {}
    tv, uv = (home.get("kaart") or {}).get("venue") or {}, (away.get("kaart") or {}).get("venue") or {}
    if not th.get("n") or not ut.get("n") or not tv or not uv:
        return {}
    hn, an = home.get("naam", "Thuis"), away.get("naam", "Uit")
    h2h = list(h2h or [])

    def h2h_ok(f, n_txt):
        """H2H mag niet tegenspreken; als er recente duels zijn, moet minstens h2h_min% het patroon laten zien."""
        if not h2h:
            return True, ""
        k = sum(1 for g in h2h if f(g[0], g[1]))
        ok = 100 * k / len(h2h) >= h2h_min
        return ok, f", H2H {k}/{len(h2h)} {n_txt}" if ok else ""

    def n5(pct, team):
        return round((pct or 0) * (team.get("n") or 5) / 100)

    out = {}
    regels = [
        ("btts", "btts", "BTTS", lambda a, b: a > 0 and b > 0),
        ("over25", "o25", "over 2.5", lambda a, b: a + b > 2),
    ]
    for key, f, txt, cond in regels:
        if all(x.get(f) is not None for x in (th, ut, tv, uv)) and th[f] >= l5_min and ut[f] >= l5_min \
                and tv[f] >= venue_min and uv[f] >= venue_min:
            ok, extra = h2h_ok(cond, txt)
            if ok:
                out[key] = (f"{txt} in {n5(th[f], th)}/5 ({hn}) en {n5(ut[f], ut)}/5 ({an}) van de laatste 5, "
                            f"thuis/uit-reeks {tv[f]:.0f}% en {uv[f]:.0f}%{extra}")
    # teamgoals: team maakt zelf vaak 2+ en de tegenstander krijgt vaak 2+ tegen
    for key, team, opp, tl5, ol5, tvn, ovn, naam_t, idx in (
            ("thuis_over15", home, away, th, ut, tv, uv, hn, 0), ("uit_over15", away, home, ut, th, uv, tv, an, 1)):
        vals = (tl5.get("s15"), ol5.get("c15"), tvn.get("s15"), ovn.get("c15"))
        if None in vals:
            continue
        if tl5["s15"] >= pc.get("teamgoals_laatste5", 60) and ol5["c15"] >= pc.get("teamgoals_laatste5", 60) \
                and tvn["s15"] >= venue_min and ovn["c15"] >= pc.get("teamgoals_tegen", 50):
            ok, extra = h2h_ok(lambda a, b, i=idx: (a, b)[i] >= 2, f"met 2+ goals van {naam_t}")
            if ok:
                out[key] = (f"{naam_t} scoorde 2+ in {n5(tl5['s15'], tl5)}/5 van de laatste 5, tegenstander kreeg 2+ tegen in "
                            f"{n5(ol5['c15'], ol5)}/5; thuis/uit-reeks {tvn['s15']:.0f}% / {ovn['c15']:.0f}%{extra}")
    return out


def blend(model_p, implied, weight, stats=None, w_stat=0.0):
    """Mengt model, bookmaker en echte statistiek. weight is een getal of {'uitslag': x, 'goals': y}."""
    stats = stats or {}
    out = {}
    for k, v in model_p.items():
        wm = weight if isinstance(weight, (int, float)) else weight["uitslag" if k in UITSLAG else "goals"]
        parts = [(v, 1.0)]
        if k in implied:
            parts.append((implied[k], wm))
        if k in stats and k not in UITSLAG:
            parts.append((stats[k], w_stat))
        rest = 1.0 - sum(w for _, w in parts[1:])
        parts[0] = (v, max(rest, 0.2))
        tot = sum(w for _, w in parts)
        out[k] = sum(p * w for p, w in parts) / tot
    # dubbele kans consistent houden met de gemengde 1X2 (en met eigen odds als die er zijn)
    for k, (x, y) in {"1X": ("1", "X"), "X2": ("X", "2"), "12": ("1", "2")}.items():
        base = out["1"] + out["X"] + out["2"]
        dc = (out[x] + out[y]) / base
        out[k] = 0.5 * dc + 0.5 * implied[k] if k in implied else dc
    return out
