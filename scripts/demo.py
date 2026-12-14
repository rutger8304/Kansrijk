"""Nepdata met dezelfde vorm als de echte API's, om de app te testen zonder sleutel.
De teams en odds zijn verzonnen; dit zijn GEEN echte voorspellingen."""
import math
import random
import time

LEAGUES = {
    1: ("Nederland - Eredivisie", ["PSV", "Ajax", "Feyenoord", "AZ", "FC Twente", "FC Utrecht", "NEC", "Go Ahead Eagles", "Heerenveen", "Sparta"]),
    2: ("Nederland - Eerste Divisie", ["Cambuur", "De Graafschap", "Willem II", "Roda JC", "ADO Den Haag", "Den Bosch"]),
    3: ("Engeland - Premier League", ["Arsenal", "Liverpool", "Man City", "Chelsea", "Newcastle", "Aston Villa", "Brighton", "Everton"]),
    4: ("Engeland - Championship", ["Leeds", "Sheffield Utd", "Middlesbrough", "Norwich", "Coventry", "Watford"]),
    5: ("Spanje - La Liga", ["Real Madrid", "Barcelona", "Atlético", "Athletic Club", "Villarreal", "Betis"]),
    6: ("Duitsland - Bundesliga", ["Bayern", "Leverkusen", "Dortmund", "Leipzig", "Stuttgart", "Frankfurt"]),
    7: ("Italië - Serie A", ["Inter", "Napoli", "Juventus", "Milan", "Atalanta", "Roma"]),
    8: ("Portugal - Primeira Liga", ["Benfica", "Porto", "Sporting", "Braga"]),
    9: ("Turkije - Süper Lig", ["Galatasaray", "Fenerbahçe", "Beşiktaş", "Trabzonspor"]),
    10: ("Mexico - Liga MX", ["América", "Tigres", "Monterrey", "Cruz Azul"]),
}


class FakeFootyStats:
    """Simuleert per competitie een vorig seizoen en een half huidig seizoen."""

    def __init__(self, datum, seed=None):
        self.rng = random.Random(seed or datum)
        self.teams, self.games, self.matches = {}, {}, []
        tid, gid = 100, 900000
        now = int(time.time())
        for lid, (_, names) in LEAGUES.items():
            ids = []
            for i, n in enumerate(names):
                strength = 1.0 + 0.9 * (len(names) - i) / len(names) + self.rng.uniform(-0.25, 0.25)
                self.teams[tid] = {"id": tid, "name": n, "league": lid, "att": strength, "def": 2.6 - strength}
                ids.append(tid)
                tid += 1
            for sid, rounds, start in ((lid * 10, 2 * (len(ids) - 1) * 2, now - 400 * 86400),
                                       (lid * 10 + 1, 3 * (len(ids) - 1), now - 120 * 86400)):
                rows = []
                for r in range(rounds):
                    order = ids[:]
                    self.rng.shuffle(order)
                    for k in range(0, len(order) - 1, 2):
                        h, a = order[k], order[k + 1]
                        lh, la = self._lams(h, a)
                        hg, ag = self._poisson(lh), self._poisson(la)
                        hth = sum(self.rng.random() < 0.44 for _ in range(hg))
                        hta = sum(self.rng.random() < 0.44 for _ in range(ag))
                        rows.append({"id": gid, "homeID": h, "awayID": a, "status": "complete",
                                     "team_a_corners": self.rng.randint(2, 9), "team_b_corners": self.rng.randint(1, 7),
                                     "team_a_cards_num": self.rng.randint(0, 4), "team_b_cards_num": self.rng.randint(0, 4),
                                     "home_name": self.teams[h]["name"], "away_name": self.teams[a]["name"],
                                     "date_unix": start + r * 4 * 86400, "homeGoalCount": hg, "awayGoalCount": ag,
                                     "ht_goals_team_a": hth, "ht_goals_team_b": hta})
                        gid += 1
                self.games[sid] = rows
        base = now + 3600
        mid = 5000
        for lid, (_, names) in LEAGUES.items():
            ids = [t for t, v in self.teams.items() if v["league"] == lid]
            self.rng.shuffle(ids)
            for k in range(0, len(ids) - 1, 2):
                h, a = ids[k], ids[k + 1]
                self.matches.append(self._make_match(mid, h, a, base + self.rng.randint(0, 10) * 3600, lid * 10 + 1))
                mid += 1

    def _lams(self, h, a):
        H, A = self.teams[h], self.teams[a]
        return 1.35 * H["att"] / 1.45 * A["def"] / 1.15 * 1.05, 1.15 * A["att"] / 1.45 * H["def"] / 1.15 * 0.95

    def _make_match(self, mid, h, a, ko, sid):
        lh, la = self._lams(h, a)
        lh *= self.rng.uniform(0.7, 1.3)  # de 'bookmaker' zit er in de demo soms flink naast
        la *= self.rng.uniform(0.7, 1.3)
        import model
        p = model.market_probs(lh, la)

        def o(x, margin=1.06):
            return round(max(1.02, 1 / (x * margin)), 2)
        m = {"id": mid, "homeID": h, "awayID": a, "status": "incomplete", "date_unix": ko,
             "home_name": self.teams[h]["name"], "away_name": self.teams[a]["name"], "competition_id": sid,
             "stadium_name": self.teams[h]["name"] + " Stadion",
             "match_url": "/demo/" + self.teams[h]["name"].lower().replace(" ", "-") + "-vs-" + self.teams[a]["name"].lower().replace(" ", "-") + "-h2h-stats",
             "odds_ft_1": o(p["1"]), "odds_ft_x": o(p["X"]), "odds_ft_2": o(p["2"]),
             "odds_btts_yes": o(p["btts"]), "odds_btts_no": o(p["btts_nee"])}
        for n in ("05", "15", "25", "35"):
            m[f"odds_ft_over{n}"] = o(p["over" + n])
            m[f"odds_ft_under{n}"] = o(p["under" + n])
        return m

    def league_names(self):
        out = {}
        for lid, (name, _) in LEAGUES.items():
            out[lid * 10] = out[lid * 10 + 1] = name
        return out

    def league_seasons(self):
        return [{"label": name, "seasons": [lid * 10 + 1, lid * 10]} for lid, (name, _) in LEAGUES.items()]

    def team_names(self, sid):
        return {t: v["name"] for t, v in self.teams.items()}

    def league_matches(self, sid):
        return self.games.get(sid, [])

    def matches_on(self, date, timezone):
        return self.matches

    def match(self, match_id):
        for m in self.matches:
            if m["id"] == match_id:
                return dict(m)  # H2H komt in de demo uit de competitiedata
        r = random.Random(match_id)
        return {"id": match_id, "status": "complete", "homeGoalCount": r.choice([0, 1, 1, 2, 2, 3, 4]),
                "awayGoalCount": r.choice([0, 0, 1, 1, 2, 3])}

    def _poisson(self, lam):
        L, k, p = math.exp(-lam), 0, 1.0
        while True:
            p *= self.rng.random()
            if p <= L:
                return k
            k += 1

    def last_x(self, team_id):
        t = self.teams[team_id]
        return {10: {"id": team_id, "name": t["name"], "last_x_match_num": 10, "stats": {
            "xg_for_avg_overall": round(t["att"] * 1.2 * self.rng.uniform(0.9, 1.1), 2),
            "xg_against_avg_overall": round(t["def"] * 1.1 * self.rng.uniform(0.9, 1.1), 2),
            "xg_for_avg_home": round(t["att"] * 1.3, 2), "xg_against_avg_home": round(t["def"] * 1.0, 2),
            "xg_for_avg_away": round(t["att"] * 1.1, 2), "xg_against_avg_away": round(t["def"] * 1.2, 2)}}}


class FakeApiFootball:
    requests = 0

    def find_fixture(self, date, tz, home, away, ko=None):
        self.requests += 1
        return {"fixture": {"id": hash((home, away)) % 100000}, "teams": {"home": {"id": 1}, "away": {"id": 2}}}

    def injuries(self, fid, hid, aid):
        r = random.Random(fid)
        names = ["J. de Vries (knie)", "M. Silva (hamstring)", "L. Müller (geschorst)", "K. Mensah (enkel)"]
        return {"thuis": r.sample(names, r.choice([0, 0, 1, 2])), "uit": r.sample(names, r.choice([0, 1, 1, 3]))}

    def odds(self, fid, bookmaker_id=8):
        r = random.Random(fid + 1)
        return {"thuis_over15": round(r.uniform(1.6, 3.2), 2), "uit_over15": round(r.uniform(1.9, 4.0), 2),
                "btts_thuiswin": round(r.uniform(2.8, 6.0), 2), "over25_btts": round(r.uniform(2.0, 3.5), 2)}


def fake_history(today):
    """Een paar afgerekende demodagen zodat het resultaten-tabblad iets toont."""
    import datetime as dt
    r = random.Random(7)
    out = []
    markten = [("1", "Thuiswinst"), ("over25", "Over 2.5 goals"), ("btts", "Beide teams scoren"),
               ("thuis_over15", "Thuisploeg over 1.5 goals")]
    teams = [n for _, (_, names) in LEAGUES.items() for n in names]
    for d in range(1, 8):
        datum = (dt.date.fromisoformat(today) - dt.timedelta(days=d)).isoformat()
        for lijst, n, lo, hi in (("veilig", 10, 1.5, 1.85), ("value", 5, 1.9, 2.8)):
            for _ in range(n):
                k, naam = r.choice(markten)
                odd = round(r.uniform(lo, hi), 2)
                kans = min(0.85, 1 / odd * r.uniform(1.0, 1.12))
                h, a = r.sample(teams, 2)
                out.append({"match_id": r.randint(1, 10**6), "thuis": h, "uit": a, "competitie": "Demo",
                            "aftrap": f"{datum}T20:00:00+01:00", "markt": k, "markt_naam": naam, "odd": odd,
                            "kans": round(kans, 3), "value": round(kans * odd - 1, 3), "datum": datum, "lijst": lijst,
                            "uitslag": "gewonnen" if r.random() < kans * 0.97 else "verloren",
                            "score": f"{r.randint(0, 3)}-{r.randint(0, 2)}"})
    return out
