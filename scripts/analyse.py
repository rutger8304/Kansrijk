"""Analyse van afgeronde picks: wat wist het model vooraf, wat gebeurde er, waarom ging het (vermoedelijk) fout
en welke markten kwamen wel uit. Schrijft per dag docs/data/analyse/dagen/<datum>.json en een totaaloverzicht
docs/data/analyse/totaal.json. Een geschreven verhaal en lessen (door Claude toegevoegd) blijven bewaard.

Gebruik: python scripts/analyse.py
"""
import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from settle import won  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "data"
ARCH = DATA / "archief"
OUT = DATA / "analyse"
CFG = json.loads((ROOT / "config.json").read_text())
TOEGESTAAN = set(CFG["markten"])
OVERS = {"over05", "over15", "over25", "over35", "over25_btts", "thuis_over15", "thuis_over25", "uit_over15", "uit_over25"}


# ---------------------------------------------------------------- profielen van vóór de wedstrijd
def profiel(mid, datum):
    p = ARCH / datum / f"{mid}.json"
    if p.exists():
        return json.loads(p.read_text())
    # terugval: laatste versie in de git-geschiedenis
    try:
        commits = subprocess.run(["git", "log", "--format=%h", "--", f"docs/data/w/{mid}.json"], cwd=ROOT,
                                 capture_output=True, text=True, timeout=30).stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        commits = []
    for c in commits:
        for ref in (f"{c}^", c):
            r = subprocess.run(["git", "show", f"{ref}:docs/data/w/{mid}.json"], cwd=ROOT, capture_output=True, text=True)
            if r.returncode == 0 and r.stdout.strip():
                try:
                    w = json.loads(r.stdout)
                except ValueError:
                    continue
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps(w, ensure_ascii=False, separators=(",", ":")))
                return w
    return None


def markt(w, key):
    return next((m for m in (w or {}).get("markten", []) if m["key"] == key), None)


def fav_odd(w):
    o = [m["odd"] for m in (w or {}).get("markten", []) if m["key"] in ("1", "2") and m["odd"]]
    return min(o) if o else None


# ---------------------------------------------------------------- redenen
def redenen(x, w, hg, ag):
    """Mogelijke redenen (bij fout) of bevestigingen (bij goed). Geeft [(soort, tekst)]."""
    k = x["markt"]
    goed = x["uitslag"] == "gewonnen"
    out = []
    kans, odd = x.get("kans") or 0, x.get("odd") or 0
    if not w:
        return [("info", "Geen profiel van vóór de wedstrijd gevonden")]
    T, U = w["thuis"], w["uit"]
    tv, uv = T.get("thuis") or T.get("venue") or {}, U.get("uit") or U.get("venue") or {}
    lam = sum(w.get("verwacht") or [0, 0])
    tot = hg + ag
    z = w.get("h2h") or {}
    implied = (1 / odd) / 1.05 if odd else None

    if kans < 0.55:
        out.append(("muntworp", f"Lage kans ({kans:.0%}): bijna een muntworp"))
    if implied and kans - implied > 0.08:
        out.append(("tegen_bookmaker", f"Model ({kans:.0%}) veel positiever dan de bookmaker ({implied:.0%})"))
    if z.get("n", 0) < 5:
        out.append(("weinig_h2h", f"Maar {z.get('n', 0)} onderlinge duels"))
    if abs(tot - lam) >= 2.5:
        out.append(("verrassing", f"Uitslag ({tot} goals) week sterk af van de verwachting ({lam:.1f})"))

    if k in OVERS or k == "btts":
        o25 = [v for v in (tv.get("o25"), uv.get("o25")) if v is not None]
        if o25 and sum(o25) / len(o25) < 50:
            out.append(("lage_score_context", f"Thuis/uit-statistiek wees op weinig goals (over 2.5 gem. {sum(o25) / len(o25):.0f}%)"))
        for team, opp, side in ((T, U, "uit"), (U, T, "thuis")):
            ov = (opp.get(side) or {})
            if ov.get("gc") is not None and ov["gc"] <= 0.8:
                out.append(("sterke_defensie", f"{opp['naam']} kreeg {side} maar {ov['gc']:.1f} goals per wedstrijd tegen"))
    if k == "btts":
        f = fav_odd(w)
        if f and f < 1.5:
            out.append(("btts_vs_favoriet", f"BTTS terwijl één team grote favoriet was (odd {f:.2f})"))
    if k in ("1", "X", "2", "1X", "X2", "12"):
        if z.get("n", 0) >= 5 and k in ("X2", "2") and z.get("w", 0) / z["n"] >= 0.6:
            out.append(("h2h_tegen", f"Thuisploeg won {z['w']} van {z['n']} onderlinge duels"))
        if z.get("n", 0) >= 5 and k in ("1X", "1") and z.get("l", 0) / z["n"] >= 0.6:
            out.append(("h2h_tegen", f"Uitploeg won {z['l']} van {z['n']} onderlinge duels"))

    if goed:
        return [("bevestigd", "Goed voorspeld")] + out
    if not out:
        out.append(("pech", "Geen duidelijke waarschuwing vooraf: binnen de normale spreiding"))
    return out


def uitgekomen(w, hg, ag, x):
    """Toegestane markten met odd die wél uitkwamen, gesorteerd op kans vooraf."""
    res = []
    for m in (w or {}).get("markten", []):
        if not m.get("odd") or m["key"] not in TOEGESTAAN or m["key"] == x["markt"]:
            continue
        try:
            if won(m["key"], hg, ag):
                res.append({"naam": m["naam"], "odd": m["odd"], "kans": m["kans"]})
        except KeyError:
            pass
    return sorted(res, key=lambda m: -m["kans"])[:4]


def signalen(w):
    if not w:
        return []
    T, U = w["thuis"], w["uit"]
    tv, uv = T.get("thuis") or {}, U.get("uit") or {}
    s = [f"Verwacht {w['verwacht'][0]} – {w['verwacht'][1]}"]
    if tv and uv:
        s.append(f"{T['naam']} thuis: {tv.get('gs')} voor / {tv.get('gc')} tegen, O2.5 {tv.get('o25')}%, BTTS {tv.get('btts')}%")
        s.append(f"{U['naam']} uit: {uv.get('gs')} voor / {uv.get('gc')} tegen, O2.5 {uv.get('o25')}%, BTTS {uv.get('btts')}%")
    z = w.get("h2h")
    if z:
        s.append(f"H2H {z['n']}: {z['w']}W {z['d']}G {z['l']}V, {z['gpm']} goals p/w, O2.5 {z['o25']}%, BTTS {z['btts']}%")
    f = fav_odd(w)
    if f:
        s.append(f"Odd favoriet: {f:.2f}")
    return s


# ---------------------------------------------------------------- hoofdprogramma
def score_tuple(s):
    try:
        a, b = s.split("-")
        return int(a), int(b)
    except (ValueError, AttributeError):
        return None


def analyse_pick(x):
    sc = score_tuple(x.get("score"))
    w = profiel(x["match_id"], x["datum"])
    item = {k: x.get(k) for k in ("datum", "lijst", "thuis", "uit", "competitie", "aftrap", "markt", "markt_naam",
                                  "odd", "kans", "value", "uitslag", "score")}
    item["verwacht"] = (w or {}).get("verwacht")
    item["redenen"] = redenen(x, w, *sc) if sc else []
    item["uitgekomen"] = uitgekomen(w, *sc, x) if sc and x["uitslag"] == "verloren" else []
    item["signalen"] = signalen(w)
    return item


def main():
    history = json.loads((DATA / "history.json").read_text()) if (DATA / "history.json").exists() else []
    done = [x for x in history if x.get("uitslag") in ("gewonnen", "verloren")]
    (OUT / "dagen").mkdir(parents=True, exist_ok=True)

    per_dag = defaultdict(list)
    for x in done:
        if x.get("combi"):
            benen = []
            for b in x.get("benen", []):
                bb = dict(b, datum=x["datum"], lijst=x["lijst"])
                if b.get("uitslag") in ("gewonnen", "verloren"):
                    benen.append(analyse_pick(bb))
                else:
                    benen.append({k: b.get(k) for k in ("thuis", "uit", "markt_naam", "odd", "kans", "uitslag", "score")})
            per_dag[x["datum"]].append({k: x.get(k) for k in ("datum", "lijst", "odd", "kans", "uitslag", "score")}
                                       | {"combi": True, "benen": benen})
        else:
            per_dag[x["datum"]].append(analyse_pick(x))

    # totaaloverzicht
    singles = [p for ps in per_dag.values() for p in ps if not p.get("combi")]
    combis = [p for ps in per_dag.values() for p in ps if p.get("combi")]

    def stats(lst):
        n = len(lst)
        g = sum(p["uitslag"] == "gewonnen" for p in lst)
        winst = sum((p["odd"] - 1) if p["uitslag"] == "gewonnen" else -1 for p in lst)
        verw = sum(p.get("kans") or 0 for p in lst)
        return {"n": n, "goed": g, "raak": round(g / n, 3) if n else None, "verwacht": round(verw / n, 3) if n else None,
                "winst": round(winst, 2), "roi": round(winst / n, 3) if n else None}

    def groep(key):
        d = defaultdict(list)
        for p in singles:
            d[key(p)].append(p)
        return {k: stats(v) for k, v in sorted(d.items(), key=lambda kv: -len(kv[1]))}

    def band(p):
        k = p.get("kans") or 0
        return "80%+" if k >= .8 else "70-80%" if k >= .7 else "60-70%" if k >= .6 else "55-60%" if k >= .55 else "<55%"

    tags = defaultdict(lambda: {"fout": 0, "goed": 0})
    for p in singles:
        for soort, _ in p.get("redenen", []):
            tags[soort]["fout" if p["uitslag"] == "verloren" else "goed"] += 1

    totaal = {
        "bijgewerkt": max(per_dag) if per_dag else None,
        "dagen": sorted(per_dag, reverse=True),
        "losse_picks": stats(singles),
        "combis": stats(combis),
        "per_lijst": groep(lambda p: p["lijst"]),
        "per_markt": groep(lambda p: p["markt_naam"] if p["markt"] not in ("thuis_over15", "uit_over15", "thuis_over25", "uit_over25", "btts_thuiswin", "btts_uitwin") else {"thuis_over15": "Teamgoals over 1.5", "uit_over15": "Teamgoals over 1.5", "thuis_over25": "Teamgoals over 2.5", "uit_over25": "Teamgoals over 2.5", "btts_thuiswin": "BTTS + winst", "btts_uitwin": "BTTS + winst"}[p["markt"]]),
        "per_kans": groep(band),
        "per_competitie": groep(lambda p: p.get("competitie") or "?"),
        "redenen": dict(sorted(tags.items(), key=lambda kv: -kv[1]["fout"])),
    }
    oud = json.loads((OUT / "totaal.json").read_text()) if (OUT / "totaal.json").exists() else {}
    totaal["lessen"] = oud.get("lessen", [])  # door Claude bijgehouden
    (OUT / "totaal.json").write_text(json.dumps(totaal, ensure_ascii=False, indent=1))

    for datum, picks in per_dag.items():
        p = OUT / "dagen" / f"{datum}.json"
        oud = json.loads(p.read_text()) if p.exists() else {}
        s = [x for x in picks if not x.get("combi")]
        dag = {"datum": datum, "samenvatting": stats(s), "combis": stats([x for x in picks if x.get("combi")]),
               "picks": sorted(picks, key=lambda x: (x.get("uitslag") != "verloren", x.get("aftrap") or "")),
               "verhaal": oud.get("verhaal"), "lessen": oud.get("lessen", [])}
        p.write_text(json.dumps(dag, ensure_ascii=False, indent=1))
    print(f"Analyse: {len(singles)} losse picks en {len(combis)} combi's over {len(per_dag)} dagen")


if __name__ == "__main__":
    main()
