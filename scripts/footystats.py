"""FootyStats API-client (https://footystats.org/api/documentations).

De documentatie is op een paar punten onvolledig, dus velden worden defensief gelezen:
als een veldnaam ontbreekt, wordt een alternatief geprobeerd.
"""
from net import get_json

BASE = "https://api.football-data-api.com"


class FootyStats:
    def __init__(self, key):
        self.key = key
        self.last_pager = None
        self._league_names = None

    calls = []  # samenvatting van elke API-aanroep (zonder sleutel), voor het runverslag

    def _get(self, path, **params):
        try:
            data = get_json(f"{BASE}/{path}", {"key": self.key, **params})
        except RuntimeError as e:
            FootyStats.calls.append({"pad": path, "params": params, "fout": str(e)[:300]})
            raise
        info = {"pad": path, "params": params}
        if isinstance(data, dict):
            info["velden"] = sorted(data.keys())[:15]
            for k in ("success", "message", "metadata", "pager"):
                if k in data:
                    info[k] = str(data[k])[:300]
            d = data.get("data")
            info["aantal"] = len(d) if isinstance(d, (list, dict)) else None
            if isinstance(d, list) and d and isinstance(d[0], dict):
                info["voorbeeld_velden"] = sorted(d[0].keys())[:60]
        if len(FootyStats.calls) < 400:
            FootyStats.calls.append(info)
        self.last_pager = data.get("pager") if isinstance(data, dict) else None
        if isinstance(data, dict) and data.get("success") is False:
            raise RuntimeError(f"FootyStats-fout bij {path}: {data.get('message') or data}")
        return data.get("data", data) if isinstance(data, dict) else data

    # ---- competities -------------------------------------------------
    def league_names(self):
        """Map season_id/competition_id -> 'Land - Competitie' voor je gekozen competities."""
        if self._league_names is None:
            names = {}
            try:
                leagues = self._get("league-list", chosen_leagues_only="true")
            except RuntimeError:
                leagues = []
            for lg in leagues or []:
                label = lg.get("name") or lg.get("league_name") or "Onbekend"
                country = lg.get("country")
                if country and country.lower() not in label.lower():
                    label = f"{country} - {label}"
                for s in lg.get("season", []) or []:
                    if s.get("id") is not None:
                        names[int(s["id"])] = label
            self._league_names = names
        return self._league_names

    def league_seasons(self):
        """[{label, seasons:[huidig_id, vorig_id]}] voor je gekozen competities."""
        out = []
        try:
            leagues = self._get("league-list", chosen_leagues_only="true")
        except RuntimeError:
            leagues = []
        for lg in leagues or []:
            seasons = sorted(lg.get("season", []) or [], key=lambda s: str(s.get("year", "")), reverse=True)
            ids = [int(s["id"]) for s in seasons if s.get("id") is not None]
            if ids:
                out.append({"label": lg.get("name"), "seasons": ids[:2]})
        return out

    def team_names(self, season_id):
        rows = self._get("league-teams", season_id=season_id) or []
        return {r.get("id"): first(r, "english_name", "name", "full_name") for r in rows if r.get("id") is not None}

    def league_matches(self, season_id):
        out, page = [], 1
        while True:
            rows = self._get("league-matches", season_id=season_id, max_per_page=1000, page=page) or []
            out.extend(rows)
            max_page = int((self.last_pager or {}).get("max_page") or 1)
            if page >= max_page or not rows or page >= 10:
                break
            page += 1
        return out

    # ---- wedstrijden -------------------------------------------------
    def matches_on(self, date, timezone):
        out, page = [], 1
        while True:
            rows = self._get("todays-matches", date=date, timezone=timezone, page=page) or []
            out.extend(rows)
            max_page = int((self.last_pager or {}).get("max_page") or 1)
            if page >= max_page or not rows or page >= 10:
                break
            page += 1
        return out

    def match(self, match_id):
        return self._get("match", match_id=match_id)

    def last_x(self, team_id):
        """Geeft {aantal_wedstrijden: blok} voor de laatste 5/6/10 van een team."""
        rows = self._get("lastx", team_id=team_id)
        if isinstance(rows, dict):
            rows = [rows]
        out = {}
        for r in rows or []:
            n = int(fnum(r.get("last_x_match_num"), 0) or fnum((r.get("stats") or {}).get("seasonMatchesPlayed_overall"), 0) or 0)
            out[n] = r
        return out


# ---------- veld-helpers --------------------------------------------------

def first(d, *keys, default=None):
    for k in keys:
        if d is None:
            break
        v = d.get(k)
        if v not in (None, "", -1, "-1"):
            return v
    return default


def fnum(v, default=None):
    try:
        x = float(v)
        return x if x >= 0 else default
    except (TypeError, ValueError):
        return default


def odds_from_match(m):
    """Haal alle odds die FootyStats levert uit een match-object."""
    o = {
        "1": fnum(first(m, "odds_ft_1")),
        "X": fnum(first(m, "odds_ft_x", "odds_ft_X")),
        "2": fnum(first(m, "odds_ft_2")),
        "btts": fnum(first(m, "odds_btts_yes")),
        "btts_nee": fnum(first(m, "odds_btts_no")),
    }
    for n in ("05", "15", "25", "35"):
        o[f"over{n}"] = fnum(first(m, f"odds_ft_over{n}"))
        o[f"under{n}"] = fnum(first(m, f"odds_ft_under{n}"))
    # dubbele kans (FootyStats levert die bij veel wedstrijden mee)
    o["1X"] = fnum(first(m, "odds_doublechance_1x", "odds_doublechance_1X", "odds_dc_1x"))
    o["X2"] = fnum(first(m, "odds_doublechance_x2", "odds_doublechance_X2", "odds_dc_x2"))
    o["12"] = fnum(first(m, "odds_doublechance_12", "odds_dc_12"))
    # teamgoals, als FootyStats ze meestuurt (team_a = thuisploeg, team_b = uitploeg)
    for n in ("15", "25"):
        o[f"thuis_over{n}"] = fnum(first(m, f"odds_team_a_over{n}", f"odds_home_over{n}", f"odds_team_a_goals_over{n}"))
        o[f"uit_over{n}"] = fnum(first(m, f"odds_team_b_over{n}", f"odds_away_over{n}", f"odds_team_b_goals_over{n}"))
    return {k: v for k, v in o.items() if v and v > 1.0}


def odds_velden(m):
    """Namen van alle odds-velden met een waarde in een FootyStats-wedstrijd (voor de runlog)."""
    return sorted(k for k, v in (m or {}).items() if str(k).startswith("odds_") and fnum(v) not in (None, 0.0))


def team_profile(blocks):
    """Zet de lastx-blokken om naar de getallen die het model nodig heeft.
    Gebruikt het blok van de laatste 10 (of het grootste beschikbare)."""
    if not blocks:
        return None
    n10 = 10 if 10 in blocks else max(blocks)
    lastx = blocks[n10]
    s = lastx.get("stats") or {}
    played = n10 or int(fnum(first(s, "seasonMatchesPlayed_overall"), 0) or 0)

    conceded, scored = {}, {}
    for side in ("overall", "home", "away"):
        c = fnum(first(s, f"seasonConcededAVG_{side}"))
        sc = fnum(first(s, f"seasonScoredAVG_{side}"))
        tot = fnum(first(s, f"seasonAVG_{side}"))
        if sc is None and tot is not None and c is not None:
            sc = max(tot - c, 0.0)
        scored[side], conceded[side] = sc, c

    ppg5, l5 = None, None
    if 5 in blocks:
        s5 = blocks[5].get("stats") or {}
        ppg5 = fnum(first(s5, "seasonPPG_overall"))
        gs5, gc5 = fnum(first(s5, "seasonScoredAVG_overall")), fnum(first(s5, "seasonConcededAVG_overall"))
        if gs5 is not None and gc5 is not None:
            l5 = {"n": 5, "gs": gs5, "gc": gc5}
    return {
        "id": lastx.get("id"),
        "naam": first(lastx, "english_name", "name", "full_name", default="?"),
        "gespeeld": played,
        "scored": scored,
        "conceded": conceded,
        "xg_for": fnum(first(s, "xg_for_avg_overall")),
        "xg_against": fnum(first(s, "xg_against_avg_overall")),
        "xg_split": {side: [fnum(first(s, f"xg_for_avg_{side}")), fnum(first(s, f"xg_against_avg_{side}"))]
                     for side in ("overall", "home", "away")},
        "ppg10": fnum(first(s, "seasonPPG_overall")),
        "ppg5": ppg5,
        "l5": l5,
        "btts_pct": fnum(first(s, "seasonBTTSPercentage_overall")),
        "over25_pct": fnum(first(s, "seasonOver25Percentage_overall")),
    }


def h2h_from_match(detail, home_id, away_id):
    """Lijst eerdere onderlinge duels als (doelpunten thuisploeg-van-nu, doelpunten uitploeg-van-nu)."""
    h = (detail or {}).get("h2h") or {}
    prev = h.get("previous_matches_ids") or []
    games = []
    for g in prev:
        a, b = g.get("team_a_id"), g.get("team_b_id")
        ga, gb = fnum(g.get("team_a_goals")), fnum(g.get("team_b_goals"))
        if ga is None or gb is None:
            continue
        t = int(fnum(g.get("date_unix"), 0) or 0)
        if a == home_id:
            games.append((ga, gb, t, True))
        elif b == home_id:
            games.append((gb, ga, t, False))
    games.sort(key=lambda x: x[2], reverse=True)
    return games[:10]
