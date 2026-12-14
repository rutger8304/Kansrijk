"""Optionele API-Football-client (https://www.api-football.com/documentation-v3).

Wordt alleen gebruikt voor de wedstrijden die het model al als kandidaat heeft gekozen:
- blessures/schorsingen (/injuries)
- odds voor markten die FootyStats niet levert (teamgoals, BTTS + winst, over 2.5 + BTTS)
Zo blijft het aantal verzoeken laag (ongeveer 1 + 2 per wedstrijd).
"""
import difflib
import re
import unicodedata

from net import get_json

BASE = "https://v3.football.api-sports.io"

_STOP = {"fc", "cf", "sc", "ac", "afc", "cd", "ud", "sd", "fk", "sk", "if", "bk", "club", "de", "the",
         "calcio", "football", "futebol", "clube", "sporting", "real", "1", "united", "city"}


def norm(name):
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    words = [w for w in s.split() if w not in _STOP] or s.split()
    return " ".join(words)


def sim(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 0.95
    return difflib.SequenceMatcher(None, a, b).ratio()


class ApiFootball:
    def __init__(self, key, log=print):
        self.key = key
        self.log = log
        self.requests = 0
        self._fixtures = None

    def _get(self, path, **params):
        self.requests += 1
        data = get_json(f"{BASE}/{path}", params, headers={"x-apisports-key": self.key})
        errs = data.get("errors")
        if errs and (isinstance(errs, dict) and errs or isinstance(errs, list) and errs):
            raise RuntimeError(f"API-Football: {errs}")
        return data.get("response", [])

    def fixtures_on(self, date, timezone):
        if self._fixtures is None:
            self._fixtures = self._get("fixtures", date=date, timezone=timezone)
        return self._fixtures

    def find_fixture(self, date, timezone, home, away, kickoff_unix=None):
        best, best_score = None, 0.0
        for f in self.fixtures_on(date, timezone):
            th, ta = f["teams"]["home"]["name"], f["teams"]["away"]["name"]
            score = (sim(home, th) + sim(away, ta)) / 2
            ts = (f.get("fixture") or {}).get("timestamp")
            if kickoff_unix and ts and abs(int(ts) - int(kickoff_unix)) > 3 * 3600:
                score -= 0.3
            if score > best_score:
                best, best_score = f, score
        return best if best_score >= 0.72 else None

    def injuries(self, fixture_id, home_id, away_id):
        """Aantal spelers dat zeker mist (+ namen) per kant."""
        out = {"thuis": [], "uit": []}
        for row in self._get("injuries", fixture=fixture_id):
            p, t = row.get("player") or {}, row.get("team") or {}
            if (p.get("type") or "").lower().startswith("questionable"):
                continue  # twijfelgevallen tellen we niet mee
            side = "thuis" if t.get("id") == home_id else "uit" if t.get("id") == away_id else None
            if side:
                out[side].append(f"{p.get('name')} ({p.get('reason') or 'afwezig'})")
        return out

    def odds(self, fixture_id, bookmaker_id=8):
        rows = self._get("odds", fixture=fixture_id, bookmaker=bookmaker_id)
        if not rows:
            rows = self._get("odds", fixture=fixture_id)  # elke bookmaker
        if not rows:
            return {}
        bookies = rows[0].get("bookmakers") or []
        if not bookies:
            return {}
        bets = bookies[0].get("bets") or []
        return parse_bets(bets)


def _odd(v):
    try:
        x = float(v)
        return x if x > 1.0 else None
    except (TypeError, ValueError):
        return None


def parse_bets(bets):
    o = {}
    for bet in bets:
        name = (bet.get("name") or "").lower()
        vals = {str(v.get("value")).lower().strip(): _odd(v.get("odd")) for v in bet.get("values") or []}
        if name == "match winner":
            o["1"], o["X"], o["2"] = vals.get("home"), vals.get("draw"), vals.get("away")
        elif name == "goals over/under":
            for n in ("0.5", "1.5", "2.5", "3.5"):
                k = n.replace(".", "")
                o["over" + k], o["under" + k] = vals.get("over " + n), vals.get("under " + n)
        elif name == "double chance":
            o["1X"], o["X2"], o["12"] = vals.get("home/draw"), vals.get("draw/away"), vals.get("home/away")
        elif name == "both teams score":
            o["btts"] = vals.get("yes")
        elif name == "total - home":
            o["thuis_over15"], o["thuis_over25"] = vals.get("over 1.5"), vals.get("over 2.5")
        elif name == "total - away":
            o["uit_over15"], o["uit_over25"] = vals.get("over 1.5"), vals.get("over 2.5")
        elif name == "results/both teams score":
            o["btts_thuiswin"], o["btts_uitwin"] = vals.get("home/yes"), vals.get("away/yes")
        elif "both teams" in name and ("total" in name or "goals" in name):
            for k, v in vals.items():
                if "yes" in k and ("2.5" in k) and ("o" in k.split("/")[0] or "over" in k):
                    o["over25_btts"] = v
    return {k: v for k, v in o.items() if v}
